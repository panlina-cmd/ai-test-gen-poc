"""Regression Pipeline Orchestrator — end-to-end POC.

Combines:
1. Seed Replay (dual-image diff)
2. AI Diff Classification (expected vs regression)
3. AI-generated supplementary test cases (via LangGraph pipeline)

Usage:
    python -m tools.test_gen.replay.regression_pipeline

Output saved to: /tmp/regression-report.md
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

# Ensure project root on path
_ROOT = Path(__file__).parent.parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def run_regression_pipeline(
    *,
    pr_context: str = None,
    api_filter: str = None,
    use_real_llm: bool = False,
    output_path: str = "/tmp/regression-report.md",
) -> str:
    """Run the full regression pipeline and return the markdown report.
    
    Steps:
    1. Load seeds (from mock / S3)
    2. Replay against old + new image
    3. AI classify diffs
    4. Generate supplementary regression test spec
    5. Output report
    """
    from .run_replay import replay_seeds, format_replay_report
    from .classify_diffs import classify_diffs, format_classification_report, MOCK_PR_CONTEXT
    
    pr_context = pr_context or MOCK_PR_CONTEXT
    start_time = time.time()
    
    print("=" * 70)
    print("🔄 REGRESSION PIPELINE — Full E2E POC")
    print("=" * 70)
    
    # ─── Step 0: Auto-detect affected APIs from PR ────────────────────────
    if not api_filter and pr_context:
        print("\n📌 Step 0: Auto-detect Affected APIs from PR")
        print("   Analyzing PR context to identify impacted endpoints...")
        detected_apis = _detect_affected_apis(pr_context)
        if detected_apis:
            api_filter = detected_apis
            print(f"   ✓ Detected APIs: {detected_apis}")
        else:
            print("   ⚠ Could not detect APIs, replaying all seeds")
    
    # ─── Step 1: Seed Replay ─────────────────────────────────────────────
    print("\n📌 Step 1: Seed Replay (dual-image diff)")
    print("   Loading seeds... (in prod: from S3 filtered by changed endpoints)")
    
    replay_results = replay_seeds(api_filter=api_filter)
    
    total = len(replay_results)
    with_diffs = sum(1 for r in replay_results if r["has_diff"])
    print(f"   ✓ Replayed {total} seeds, {with_diffs} have diffs")
    print(format_replay_report(replay_results))
    
    # ─── Step 2: AI Classification ────────────────────────────────────────
    print("\n📌 Step 2: AI Diff Classification")
    print("   Sending diffs + PR context to LLM...")
    
    classified_results = classify_diffs(replay_results, pr_context)
    
    classification_report = format_classification_report(classified_results)
    print(classification_report)
    
    # Count classifications
    regressions = []
    expected_changes = []
    for result in classified_results:
        for diff in result.get("diffs", []):
            c = diff.get("classification", "unknown")
            if c == "regression":
                regressions.append(diff)
            elif c == "expected_change":
                expected_changes.append(diff)
    
    # ─── Step 3: Generate supplementary regression test spec ──────────────
    print("\n📌 Step 3: AI-Generated Supplementary Regression Tests")
    print("   Generating test spec based on replay findings...")
    
    supplementary_spec = _generate_supplementary_tests(
        replay_results=classified_results,
        regressions=regressions,
        pr_context=pr_context,
    )
    
    print(f"   ✓ Generated spec ({len(supplementary_spec)} chars)")
    
    # ─── Step 4: Output Report ────────────────────────────────────────────
    elapsed = time.time() - start_time
    
    full_report = _build_full_report(
        classification_report=classification_report,
        supplementary_spec=supplementary_spec,
        regressions=regressions,
        expected_changes=expected_changes,
        total_seeds=total,
        elapsed=elapsed,
    )
    
    # Save to file
    Path(output_path).write_text(full_report, encoding="utf-8")
    print(f"\n📄 Full report saved to: {output_path}")
    
    # ─── Summary ──────────────────────────────────────────────────────────
    print(f"\n{'=' * 70}")
    print(f"🏁 REGRESSION PIPELINE COMPLETE ({elapsed:.1f}s)")
    print(f"{'=' * 70}")
    print(f"   Seeds replayed: {total}")
    print(f"   Diffs classified: {with_diffs}")
    print(f"   Regressions found: {len(regressions)}")
    print(f"   Expected changes: {len(expected_changes)}")
    print(f"   Verdict: {'❌ FAIL' if regressions else '✅ PASS'}")
    print(f"   Report: {output_path}")
    
    return full_report


def _detect_affected_apis(pr_context: str) -> list[str] | None:
    """Use LLM to detect which API endpoints are affected by a PR.
    
    Returns a list of endpoint path patterns (e.g., ["/v2/calculate", "/v1/rules"]),
    or None if detection fails.
    """
    from ..agents.llm_client import call_agent_llm

    system_prompt = """You are an API impact analyzer. Given a PR description and/or diff,
identify which REST API endpoints are likely affected by the changes.

Return ONLY a JSON array of endpoint path patterns. Examples:
- ["/v2/calculate", "/v1/rules"]
- ["/api/pricing/breakdown"]

Rules:
- Include endpoints that are directly modified (new fields, changed logic)
- Include endpoints whose underlying logic (services, repositories) is touched
- Use path patterns without query params
- If you cannot determine specific endpoints, return []

Return ONLY the JSON array, no explanation."""

    user_prompt = f"""PR Context:
{pr_context}

What API endpoints are affected by this PR?"""

    try:
        response = call_agent_llm(system_prompt, user_prompt)
        # Parse JSON array from response
        import re as _re
        # Extract JSON array from response (handle markdown code blocks)
        match = _re.search(r'\[.*?\]', response, _re.DOTALL)
        if match:
            endpoints = json.loads(match.group())
            if isinstance(endpoints, list) and all(isinstance(e, str) for e in endpoints):
                return endpoints
    except Exception as e:
        print(f"   ⚠ API detection failed: {e}")
    
    return None


def _generate_supplementary_tests(
    replay_results: list[dict],
    regressions: list[dict],
    pr_context: str,
) -> str:
    """Generate additional regression test cases based on replay findings."""
    from ..agents.llm_client import call_agent_llm
    
    # Build context from replay findings
    findings_summary = []
    for result in replay_results:
        if not result.get("has_diff"):
            continue
        findings_summary.append({
            "endpoint": result["endpoint"],
            "diffs": [
                {
                    "path": d["path"],
                    "type": d["type"],
                    "classification": d.get("classification", "unknown"),
                    "old": d.get("old_value"),
                    "new": d.get("new_value"),
                }
                for d in result.get("diffs", [])
            ],
        })
    
    system = """You are a Regression Test Generator for the fprtckt (Flight Pricing) service.

Based on seed replay findings, generate SUPPLEMENTARY regression test cases that:
1. Lock down the expected behavior (prevent future regressions on the same paths)
2. Add edge cases around the regression areas
3. Test the boundary between expected changes and potential regressions

## Output Format (YAML):
meta:
  trigger: regression
  mode: regression
  source: seed_replay

scenarios:
  - name: "descriptive name"
    intent: regression_guard | edge_case | boundary
    priority: P0 | P1 | P2
    seed_ref: "seed-id this is based on"
    environment_prep: ...
    steps:
      - action: call
        method: POST/GET
        endpoint: /path
        payload: '...'
    assertions:
      - layer: L1/L2
        type: status_code/jsonpath/schema
        ...
    regression_note: "Why this test exists — what regression it guards against"

Focus on:
- If a field became null that shouldn't → test that field is ALWAYS non-null
- If a value changed → test the exact new expected value AND boundary values
- If a new field was added → test it's present AND has valid type/range"""

    user = f"""## PR Context:
{pr_context}

## Seed Replay Findings:
{json.dumps(findings_summary, indent=2)}

## Regressions Found:
{json.dumps([{"path": r["path"], "type": r["type"], "old": r.get("old_value"), "new": r.get("new_value")} for r in regressions], indent=2)}

Generate supplementary regression test spec. Output YAML only."""

    spec = call_agent_llm(system, user, raw=True, temperature=0.2)
    
    # Clean markdown fences
    if spec.strip().startswith("```"):
        lines = spec.strip().split("\n")
        spec = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
    
    return spec


def _build_full_report(
    classification_report: str,
    supplementary_spec: str,
    regressions: list,
    expected_changes: list,
    total_seeds: int,
    elapsed: float,
) -> str:
    """Build the complete markdown report."""
    lines = [
        "# Regression Pipeline Report",
        "",
        f"**Generated:** {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"**Duration:** {elapsed:.1f}s",
        f"**Seeds:** {total_seeds}",
        f"**Verdict:** {'❌ FAIL' if regressions else '✅ PASS'}",
        "",
        "---",
        "",
        "## Part 1: Seed Replay Classification",
        "",
        classification_report,
        "",
        "---",
        "",
        "## Part 2: AI-Generated Supplementary Regression Tests",
        "",
        "These tests should be added to CI to guard against the regressions found:",
        "",
        "```yaml",
        supplementary_spec,
        "```",
        "",
        "---",
        "",
        "## Next Steps",
        "",
        "1. Fix the regression(s) listed above",
        "2. Add the supplementary tests to `tests/regression/`",
        "3. Re-run the pipeline to verify the fix",
        "",
        "---",
        "",
        "## Where This Runs (Production)",
        "",
        "| Environment | Trigger | Output |",
        "|-------------|---------|--------|",
        "| GitHub Actions | PR push / merge | PR comment + check status |",
        "| Local (this POC) | Manual | `/tmp/regression-report.md` |",
        "| Lark Bot | `@testgen regression <api>` | Thread reply |",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    # Check if we should use real LLM
    use_real = os.environ.get("POC_FAKE_LLM") != "1"
    
    if not os.environ.get("LLM_API_KEY") and use_real:
        print("⚠️  No LLM_API_KEY set. Running with POC_FAKE_LLM=1")
        os.environ["POC_FAKE_LLM"] = "1"
    
    run_regression_pipeline()
