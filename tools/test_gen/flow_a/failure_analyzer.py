"""AI Failure Analysis Agent — classifies test failures as test_bug vs code_bug.

After AI-generated tests run, this agent analyzes failures to determine:
- test_bug: The test assertion is wrong (expected values incorrect, wrong endpoint, etc.)
- code_bug: The test is correct and found a real issue in the code
- environment: Infrastructure/network/timeout issues unrelated to code or test logic

Usage:
    python -m tools.test_gen.flow_a.failure_analyzer \
        --report-url https://tqs-test-report.../karate-summary-json.txt \
        --feature-file path/to/connecting.feature \
        [--pr-number 1596] [--spec-file path/to/spec.yaml]

    # Or programmatically:
    from tools.test_gen.flow_a.failure_analyzer import analyze_failures
    result = analyze_failures(report_url=..., feature_content=..., spec_yaml=...)
"""
from __future__ import annotations

import json
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

ANALYSIS_SYSTEM_PROMPT = """\
You are a senior QA engineer analyzing test failures from AI-generated Karate integration tests.

Your job is to classify each failed scenario into one of:
- **test_bug**: The test assertion or setup is wrong. The expected value is incorrect, \
the request payload doesn't match what the API actually expects, or the jsonpath is wrong.
- **code_bug**: The test is correct (assertions make sense for the described scenario), \
and the actual response indicates a real bug or regression in the service code.
- **environment**: The failure is due to infrastructure (DNS, timeout, connection refused, \
503 errors, ECS issues) — not related to test logic or application code.

For each failure, provide:
1. classification (test_bug / code_bug / environment)
2. confidence (0-100)
3. reason (1-2 sentences explaining why)
4. suggestion (what to fix — either the test or what to investigate in code)

IMPORTANT GUIDELINES:
- If the actual value is consistently different from expected across multiple scenarios \
(e.g., all return 10000 instead of various expected values), it's likely test_bug — \
the AI generated incorrect expected values.
- If only one scenario fails while similar ones pass, lean toward code_bug.
- Status code mismatches (e.g., expected 200, got 500) are likely code_bug unless \
the endpoint path or method is clearly wrong.
- "match failed: EQUALS" with wildly different values (e.g., expected 300000 actual 10000) \
is likely test_bug — the AI hallucinated the expected value.

Output format: JSON array of objects, one per failed scenario.
"""


@dataclass
class FailureDetail:
    scenario_name: str
    line_number: int
    error_message: str
    expected: str = ""
    actual: str = ""


@dataclass
class AnalysisResult:
    scenario_name: str
    classification: str  # test_bug | code_bug | environment
    confidence: int
    reason: str
    suggestion: str


@dataclass
class FailureReport:
    total_scenarios: int
    passed: int
    failed: int
    failures: list[FailureDetail] = field(default_factory=list)
    analyses: list[AnalysisResult] = field(default_factory=list)
    report_url: str = ""
    raw_llm_response: str = ""


def parse_failures_from_html(html_content: str) -> list[FailureDetail]:
    """Extract failure details from Karate's feature-level HTML report."""
    failures = []

    # Extract failed scenario names from nav
    nav_items = re.findall(
        r'<div class="nav-item failed">\s*<a href="#\[(\d+):(\d+)\]">'
        r'<span>\[\d+:\d+\]</span>\s*<span>(.*?)</span></a>',
        html_content, re.DOTALL
    )

    # Extract match failure details
    match_failures = re.findall(
        r'feature:(\d+)\s+(And match|Then match|And assert|Then status)\s+'
        r'(.*?)\s+match failed:\s+(.*?)(?:\s+classpath:|$)',
        html_content
    )

    # Build failure details by correlating
    for idx, (scenario_idx, line, name) in enumerate(nav_items):
        detail = FailureDetail(
            scenario_name=name.strip(),
            line_number=int(line),
            error_message="",
        )

        # Find matching error for this scenario's line range
        for err_line, step_type, assertion_expr, error_info in match_failures:
            err_line_num = int(err_line)
            # Associate error if it's within reasonable range of scenario start
            next_scenario_line = int(nav_items[idx + 1][1]) if idx + 1 < len(nav_items) else 9999
            if int(line) <= err_line_num < next_scenario_line:
                # Parse EQUALS errors
                equals_match = re.search(
                    r'EQUALS.*?not equal.*?(\S+)\s+(\S+)', error_info
                )
                if equals_match:
                    detail.actual = equals_match.group(1)
                    detail.expected = equals_match.group(2)

                detail.error_message = f"{step_type} {assertion_expr} → {error_info.strip()}"
                break

        if not detail.error_message:
            detail.error_message = "Failed (details not extracted)"

        failures.append(detail)

    return failures


def parse_failures_from_json(json_data: dict, feature_path_filter: str = "ai-generated") -> tuple[list[FailureDetail], list[str]]:
    """Extract failure info from karate-summary-json.txt.

    Note: The JSON summary often only has counts (no per-scenario details).
    Returns (failures, feature_qualified_names) — use qualified names to fetch HTML.
    """
    failures = []
    failed_features = []

    for feature in json_data.get("featureSummary", []):
        rel_path = feature.get("relativePath", "")
        if feature_path_filter not in rel_path:
            continue

        if not feature.get("failed", False):
            continue

        # Track for HTML fallback
        pkg_name = feature.get("packageQualifiedName", "")
        if pkg_name:
            failed_features.append(pkg_name)

        # Try scenarioResults (may not exist in summary-only JSON)
        for scenario in feature.get("scenarioResults", []):
            if not scenario.get("failed", False):
                continue

            name = scenario.get("name", "unnamed")
            error_msg = scenario.get("failureMessage", "")
            line = scenario.get("line", 0)

            detail = FailureDetail(
                scenario_name=name,
                line_number=line,
                error_message=error_msg[:500] if error_msg else "Failed (no message)",
            )

            equals_match = re.search(r'not equal.*?(\S+)\s+(\S+)', error_msg)
            if equals_match:
                detail.actual = equals_match.group(1)
                detail.expected = equals_match.group(2)

            failures.append(detail)

    return failures, failed_features


def fetch_failures_from_feature_html(base_url: str, package_qualified_name: str) -> list[FailureDetail]:
    """Fetch the feature-level HTML report and parse failure details.

    Karate generates per-feature HTML at: {base_url}/{packageQualifiedName}.html
    """
    import httpx

    html_url = f"{base_url}/{package_qualified_name}.html"
    log.info("Fetching feature HTML: %s", html_url)

    try:
        r = httpx.get(html_url, timeout=30.0)
        r.raise_for_status()
    except Exception as e:
        log.warning("Could not fetch feature HTML: %s", e)
        return []

    return parse_failures_from_html(r.text)


def analyze_failures(
    failures: list[FailureDetail],
    feature_content: str = "",
    spec_yaml: str = "",
    pr_description: str = "",
) -> list[AnalysisResult]:
    """Call LLM to classify each failure.

    Args:
        failures: Parsed failure details
        feature_content: The .feature file content (for context)
        spec_yaml: The original YAML spec (if available)
        pr_description: PR title/body for understanding intent

    Returns:
        List of AnalysisResult with classification per failure
    """
    if not failures:
        return []

    from tools.test_gen.agents.llm_client import call_agent_llm

    # Build the user prompt with all context
    failure_text = "\n".join([
        f"  {i+1}. Scenario: {f.scenario_name}\n"
        f"     Line: {f.line_number}\n"
        f"     Error: {f.error_message}\n"
        f"     Expected: {f.expected or 'N/A'}\n"
        f"     Actual: {f.actual or 'N/A'}"
        for i, f in enumerate(failures)
    ])

    user_prompt = f"""## Failed Scenarios ({len(failures)} failures)

{failure_text}

"""
    if feature_content:
        # Truncate to avoid token limits
        truncated = feature_content[:4000] if len(feature_content) > 4000 else feature_content
        user_prompt += f"""## Karate Feature File Content
```gherkin
{truncated}
```

"""
    if spec_yaml:
        truncated = spec_yaml[:3000] if len(spec_yaml) > 3000 else spec_yaml
        user_prompt += f"""## Original YAML Spec (used to generate the feature)
```yaml
{truncated}
```

"""
    if pr_description:
        user_prompt += f"""## PR Description
{pr_description[:1000]}

"""

    user_prompt += """## Task
Analyze each failed scenario and classify it. Return a JSON array:
```json
[
  {
    "scenario_name": "...",
    "classification": "test_bug|code_bug|environment",
    "confidence": 85,
    "reason": "...",
    "suggestion": "..."
  }
]
```"""

    log.info("Calling LLM for failure analysis (%d failures)...", len(failures))
    response = call_agent_llm(
        system_prompt=ANALYSIS_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        temperature=0.1,
    )

    # Parse JSON from response (handle markdown code blocks)
    json_match = re.search(r'```(?:json)?\s*(\[.*?\])\s*```', response, re.DOTALL)
    if json_match:
        raw_json = json_match.group(1)
    else:
        # Try direct JSON parse
        raw_json = response.strip()
        if not raw_json.startswith('['):
            # Try to find array in response
            arr_match = re.search(r'\[.*\]', response, re.DOTALL)
            raw_json = arr_match.group(0) if arr_match else '[]'

    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as e:
        log.error("Failed to parse LLM response as JSON: %s", e)
        log.debug("Raw response: %s", response[:500])
        # Return default classification
        return [
            AnalysisResult(
                scenario_name=f.scenario_name,
                classification="unknown",
                confidence=0,
                reason=f"LLM parse error: {e}",
                suggestion="Manual review needed",
            )
            for f in failures
        ]

    results = []
    for item in parsed:
        results.append(AnalysisResult(
            scenario_name=item.get("scenario_name", "unknown"),
            classification=item.get("classification", "unknown"),
            confidence=item.get("confidence", 0),
            reason=item.get("reason", ""),
            suggestion=item.get("suggestion", ""),
        ))

    return results


def format_analysis_markdown(
    report: FailureReport,
    analyses: list[AnalysisResult],
) -> str:
    """Format analysis results as a GitHub-friendly markdown comment."""
    test_bugs = [a for a in analyses if a.classification == "test_bug"]
    code_bugs = [a for a in analyses if a.classification == "code_bug"]
    env_issues = [a for a in analyses if a.classification == "environment"]

    lines = [
        "### 🔍 AI Failure Analysis",
        "",
        f"**Summary:** {report.failed} failures analyzed — "
        f"{len(test_bugs)} test issues, {len(code_bugs)} potential code bugs, "
        f"{len(env_issues)} environment issues",
        "",
    ]

    if code_bugs:
        lines.append("#### 🐛 Potential Code Bugs (requires investigation)")
        lines.append("")
        lines.append("| Scenario | Confidence | Reason |")
        lines.append("|----------|-----------|--------|")
        for a in code_bugs:
            lines.append(f"| {a.scenario_name[:60]} | {a.confidence}% | {a.reason} |")
        lines.append("")

    if test_bugs:
        lines.append("#### 🧪 Test Issues (AI-generated assertions need fixing)")
        lines.append("")
        lines.append("| Scenario | Confidence | Suggestion |")
        lines.append("|----------|-----------|-----------|")
        for a in test_bugs:
            lines.append(f"| {a.scenario_name[:60]} | {a.confidence}% | {a.suggestion} |")
        lines.append("")

    if env_issues:
        lines.append("#### 🌐 Environment Issues")
        lines.append("")
        for a in env_issues:
            lines.append(f"- **{a.scenario_name}**: {a.reason}")
        lines.append("")

    if report.report_url:
        lines.append(f"[📊 Full Karate Report]({report.report_url})")

    return "\n".join(lines)


# ─── CLI Entry Point ────────────────────────────────────────────────────────

def main():
    import argparse
    import httpx

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    parser = argparse.ArgumentParser(description="Analyze AI test failures")
    parser.add_argument("--report-url", required=True, help="Karate report HTML URL")
    parser.add_argument("--feature-file", help="Path to .feature file")
    parser.add_argument("--spec-file", help="Path to original YAML spec")
    parser.add_argument("--pr-number", type=int, help="PR number for context")
    parser.add_argument("--output", choices=["markdown", "json"], default="markdown")
    args = parser.parse_args()

    # Fetch report
    json_url = args.report_url.replace("karate-summary.html", "karate-summary-json.txt")
    base_url = args.report_url.rsplit("/", 1)[0]  # directory URL
    log.info("Fetching report: %s", json_url)

    failures = []
    try:
        r = httpx.get(json_url, timeout=30.0)
        r.raise_for_status()
        report_data = r.json()

        # Try JSON first (may only have counts)
        failures, failed_features = parse_failures_from_json(report_data)

        # If JSON has no per-scenario details, fallback to feature HTML
        if not failures and failed_features:
            log.info("JSON has no scenario details, fetching feature HTML...")
            for pkg_name in failed_features:
                html_failures = fetch_failures_from_feature_html(base_url, pkg_name)
                failures.extend(html_failures)

    except Exception as e:
        log.warning("JSON fetch failed (%s), trying feature HTML directly...", e)
        # Try to guess feature HTML from report URL
        report_data = None

    if not failures:
        print("✅ No AI test failures found.")
        return

    log.info("Found %d failures to analyze", len(failures))

    # Load feature file content
    feature_content = ""
    if args.feature_file:
        feature_path = Path(args.feature_file)
        if feature_path.exists():
            feature_content = feature_path.read_text()

    # Load spec file
    spec_yaml = ""
    if args.spec_file:
        spec_path = Path(args.spec_file)
        if spec_path.exists():
            spec_yaml = spec_path.read_text()

    # Run analysis
    analyses = analyze_failures(
        failures=failures,
        feature_content=feature_content,
        spec_yaml=spec_yaml,
    )

    # Build report
    report = FailureReport(
        total_scenarios=0,
        passed=0,
        failed=len(failures),
        failures=failures,
        analyses=analyses,
        report_url=args.report_url,
    )

    if args.output == "markdown":
        print(format_analysis_markdown(report, analyses))
    else:
        output = {
            "failures": [
                {
                    "scenario": f.scenario_name,
                    "error": f.error_message,
                    "expected": f.expected,
                    "actual": f.actual,
                }
                for f in failures
            ],
            "analyses": [
                {
                    "scenario": a.scenario_name,
                    "classification": a.classification,
                    "confidence": a.confidence,
                    "reason": a.reason,
                    "suggestion": a.suggestion,
                }
                for a in analyses
            ],
        }
        print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
