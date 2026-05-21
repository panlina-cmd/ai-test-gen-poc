"""Full Regression Test Generator — generates comprehensive regression tests
from recorded seeds WITHOUT requiring old/new image comparison.

This is different from diff-based regression:
- Diff-based: Compares old vs new → finds what changed → generates guards for changes
- Full regression: Analyzes ALL recorded behaviors → generates tests that lock down
  the complete API contract as a safety net for future changes

Usage:
    python -m tools.test_gen.replay.full_regression

    # With real LLM:
    LLM_API_KEY=xxx python -m tools.test_gen.replay.full_regression

    # Filter by endpoint:
    python -m tools.test_gen.replay.full_regression --api /v2/calculate
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).parent.parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def run_full_regression(
    *,
    seeds: list[dict] = None,
    api_filter: str | list[str] = None,
    service_name: str = "flight-pricing",
    output_path: str = "/tmp/full-regression-spec.md",
    create_pr: bool = False,
) -> str:
    """Generate full regression test suite from recorded seeds.

    Steps:
    1. Load & filter seeds
    2. Analyze request/response patterns (cluster by endpoint + behavior)
    3. AI generates comprehensive regression test spec covering all behaviors
    4. Output YAML spec
    """
    from ..agents.llm_client import call_agent_llm

    # Load real seeds by default
    if seeds is None:
        import json
        seeds_path = Path(__file__).parent / "real_seeds.json"
        if seeds_path.exists():
            with open(seeds_path) as f:
                seeds = json.load(f)
        else:
            from .mock_seeds import MOCK_SEEDS
            seeds = MOCK_SEEDS

    start_time = time.time()

    print("=" * 70)
    print("🔒 FULL REGRESSION TEST GENERATOR")
    print(f"   Service: {service_name}")
    print("=" * 70)

    # ─── Step 1: Load & filter seeds ─────────────────────────────────────
    print("\n📌 Step 1: Load & Filter Seeds")

    if api_filter:
        if isinstance(api_filter, str):
            api_filter = [api_filter]
        seeds = [
            s for s in seeds
            if any(f.lower() in s["endpoint"].lower() for f in api_filter)
        ]

    print(f"   ✓ Loaded {len(seeds)} seeds")

    # ─── Step 2: Analyze patterns ────────────────────────────────────────
    print("\n📌 Step 2: Analyze Request/Response Patterns")

    patterns = _analyze_seed_patterns(seeds)
    print(f"   ✓ Found {len(patterns)} unique endpoint patterns")
    for p in patterns:
        print(f"     • {p['endpoint']} ({p['seed_count']} seeds)")
        print(f"       Response fields: {', '.join(p['response_fields'][:8])}")
        if p.get("status_codes"):
            print(f"       Status codes: {p['status_codes']}")

    # ─── Step 3: AI generates regression spec ────────────────────────────
    print("\n📌 Step 3: AI Generate Full Regression Test Spec")
    print("   Sending patterns + sample seeds to LLM...")

    spec = _generate_full_regression_spec(patterns, seeds, service_name, call_agent_llm)
    print(f"   ✓ Generated spec ({len(spec)} chars)")

    # ─── Step 4: Output ──────────────────────────────────────────────────
    elapsed = time.time() - start_time

    report = _build_report(spec, patterns, seeds, service_name, elapsed)
    Path(output_path).write_text(report, encoding="utf-8")

    print(f"\n📄 Full regression spec saved to: {output_path}")
    print(f"\n{'=' * 70}")
    print(f"🏁 FULL REGRESSION GENERATOR COMPLETE ({elapsed:.1f}s)")
    print(f"{'=' * 70}")
    print(f"   Seeds analyzed: {len(seeds)}")
    print(f"   Endpoint patterns: {len(patterns)}")
    print(f"   Output: {output_path}")

    # ─── Step 5 (optional): Create PR in fpr-fprtckt ────────────────────
    pr_url = None
    if create_pr:
        try:
            pr_url = _create_spec_pr(spec, patterns, service_name)
            print(f"   🔗 PR created: {pr_url}")
        except Exception as e:
            print(f"   ⚠️ PR creation failed: {e}")
            pr_url = f"❌ PR failed: {e}"

    if pr_url:
        report += f"\n\n---\n📎 **PR**: {pr_url}\n"

    return report


def _create_spec_pr(spec: str, patterns: list[dict], service_name: str) -> str:
    """Create a PR in fpr-fprtckt with the generated test spec.

    Uses GitHub CLI (gh) to:
    1. Clone/checkout fpr-fprtckt
    2. Create branch
    3. Add spec file to test-specs/ folder
    4. Push and create PR
    """
    import subprocess
    import tempfile
    from datetime import datetime

    REPO = "traveloka/fpr-fprtckt"
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    branch_name = f"ai-test-gen/regression-spec-{timestamp}"
    spec_dir = "test-specs/regression"
    spec_filename = f"full-regression-{timestamp}.yaml"
    spec_filepath = f"{spec_dir}/{spec_filename}"

    # Endpoints covered for PR description
    endpoints = [p["endpoint"] for p in patterns]
    endpoints_str = "\n".join(f"- `{e}`" for e in endpoints)

    def run(cmd, cwd=None):
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, cwd=cwd
        )
        if result.returncode != 0:
            raise RuntimeError(f"Command failed: {cmd}\n{result.stderr}")
        return result.stdout.strip()

    # Work in a temp directory
    work_dir = tempfile.mkdtemp(prefix="fprtckt-spec-pr-")

    # Clone (shallow) and create branch
    run(f"gh repo clone {REPO} {work_dir}/repo -- --depth=1", cwd=work_dir)
    repo_dir = f"{work_dir}/repo"

    run(f"git checkout -b {branch_name}", cwd=repo_dir)

    # Create test-specs directory if needed
    spec_full_dir = f"{repo_dir}/{spec_dir}"
    Path(spec_full_dir).mkdir(parents=True, exist_ok=True)

    # Write spec file
    spec_full_path = f"{repo_dir}/{spec_filepath}"
    Path(spec_full_path).write_text(spec, encoding="utf-8")

    # Commit
    run(f"git add {spec_filepath}", cwd=repo_dir)
    commit_msg = (
        f"feat(test): add AI-generated full regression spec\n\n"
        f"Generated by AI Test Gen Bot\n"
        f"Endpoints covered:\n{endpoints_str}\n\n"
        f"Co-authored-by: AI Test Gen Bot <bot@traveloka.com>"
    )
    run(f'git commit -m "{commit_msg}"', cwd=repo_dir)

    # Push and create PR
    run(f"git push origin {branch_name}", cwd=repo_dir)

    pr_body = (
        f"## 🤖 AI-Generated Full Regression Test Spec\n\n"
        f"**Endpoints covered:**\n{endpoints_str}\n\n"
        f"**Generated from:** {len(patterns)} endpoint patterns, real staging seeds\n\n"
        f"**What this does:**\n"
        f"- Locks down current API behavior as regression tests\n"
        f"- Covers: Happy Path, Field Presence, Type Guards, Value Ranges, "
        f"Business Logic, Edge Cases\n\n"
        f"---\n"
        f"_Auto-generated by `@testgen regression --full --pr`_"
    )

    pr_url = run(
        f'gh pr create --repo {REPO} --base main --head {branch_name} '
        f'--title "feat(test): AI-generated regression spec ({timestamp})" '
        f'--body "{pr_body}"',
        cwd=repo_dir,
    )

    # Cleanup
    import shutil
    shutil.rmtree(work_dir, ignore_errors=True)

    return pr_url


def _analyze_seed_patterns(seeds: list[dict]) -> list[dict]:
    """Cluster seeds by endpoint and extract response structure patterns."""
    from collections import defaultdict

    by_endpoint: dict[str, list[dict]] = defaultdict(list)
    for seed in seeds:
        by_endpoint[seed["endpoint"]].append(seed)

    patterns = []
    for endpoint, endpoint_seeds in by_endpoint.items():
        # Collect all response fields across seeds
        all_fields = set()
        status_codes = set()
        sample_responses = []

        for s in endpoint_seeds:
            resp = s.get("response", {})
            status_codes.add(resp.get("status", 200))
            body = resp.get("body", {})
            if isinstance(body, str):
                try:
                    body = json.loads(body)
                except (json.JSONDecodeError, TypeError):
                    body = {}
            all_fields.update(_extract_fields(body))
            if len(sample_responses) < 3:
                sample_responses.append({
                    "request": s["request"],
                    "response": resp,
                })

        patterns.append({
            "endpoint": endpoint,
            "seed_count": len(endpoint_seeds),
            "response_fields": sorted(all_fields),
            "status_codes": sorted(status_codes),
            "sample_responses": sample_responses,
            "request_variations": _extract_request_variations(endpoint_seeds),
        })

    return patterns


def _extract_fields(obj: Any, prefix: str = "$") -> set[str]:
    """Recursively extract all JSON paths from an object."""
    fields = set()
    if isinstance(obj, dict):
        for key, val in obj.items():
            path = f"{prefix}.{key}"
            fields.add(path)
            fields.update(_extract_fields(val, path))
    elif isinstance(obj, list) and obj:
        fields.add(f"{prefix}[]")
        # Analyze first element for structure
        fields.update(_extract_fields(obj[0], f"{prefix}[0]"))
    return fields


def _extract_request_variations(seeds: list[dict]) -> list[str]:
    """Identify how requests vary across seeds for the same endpoint."""
    variations = set()
    for seed in seeds:
        req = seed["request"]
        body = req.get("body", "")
        if body:
            try:
                parsed = json.loads(body) if isinstance(body, str) else body
                if isinstance(parsed, dict):
                    # Note which fields are present
                    variations.update(parsed.keys())
            except (json.JSONDecodeError, TypeError):
                pass
        # Check query params in path
        path = req.get("path", "")
        if "?" in path:
            params = path.split("?")[1]
            for p in params.split("&"):
                variations.add(f"query:{p.split('=')[0]}")
    return sorted(variations)


def _generate_full_regression_spec(
    patterns: list[dict],
    seeds: list[dict],
    service_name: str,
    call_llm,
) -> str:
    """Use LLM to generate comprehensive regression test spec."""

    system_prompt = """You are a regression test engineer. Given recorded API traffic patterns
(seeds), generate a comprehensive regression test suite in YAML format.

Your goal: Lock down ALL observed behaviors so any future code change that breaks existing
contracts will be caught.

For each endpoint, generate tests covering:
1. **Happy path** — normal request/response with all expected fields
2. **Field presence** — all response fields that currently exist must continue to exist
3. **Type assertions** — field types must not change (number stays number, array stays array)
4. **Value ranges** — observed value patterns (non-negative prices, valid status codes)
5. **Business logic** — relationships between fields (totalPrice = sum of components)
6. **Variations** — different request parameters should produce appropriate responses
7. **Edge cases** — boundary conditions inferred from the data

Output YAML format:
```yaml
meta:
  mode: full_regression
  service: <service_name>
  generated_from: seed_recordings
  seed_count: <N>

scenarios:
  - name: "descriptive test name"
    endpoint: "METHOD /path"
    intent: regression_lock  # or: field_presence | type_guard | business_logic | boundary
    priority: P0  # P0=critical, P1=important, P2=nice-to-have
    steps:
      - action: call
        method: POST
        endpoint: /path
        payload: '{...}'
    assertions:
      - layer: L1
        type: status_code
        expected: 200
      - layer: L2
        type: jsonpath
        path: $.fieldName
        operator: equals|not_null|type_is|greater_than|less_than|matches
        expected: <value>
    regression_note: "Why this test matters"
```

Generate at least 3-5 tests per endpoint pattern. Be thorough — these tests are the safety net."""

    # Build context from patterns
    patterns_context = []
    for p in patterns:
        ctx = {
            "endpoint": p["endpoint"],
            "seed_count": p["seed_count"],
            "response_fields": p["response_fields"],
            "status_codes": p["status_codes"],
            "request_variations": p["request_variations"],
            "samples": [],
        }
        for sample in p["sample_responses"]:
            ctx["samples"].append({
                "request": sample["request"],
                "response_body": sample["response"].get("body"),
                "response_status": sample["response"].get("status"),
            })
        patterns_context.append(ctx)

    user_prompt = f"""Service: {service_name}
Seeds analyzed: {len(seeds)}

## Endpoint Patterns & Sample Data:

{json.dumps(patterns_context, indent=2, default=str)}

Generate a comprehensive regression test suite that locks down all observed behaviors."""

    return call_llm(system_prompt, user_prompt)


def _build_report(
    spec: str,
    patterns: list[dict],
    seeds: list[dict],
    service_name: str,
    elapsed: float,
) -> str:
    """Build the full markdown report."""
    lines = [
        f"# Full Regression Test Spec — {service_name}",
        "",
        f"**Generated:** {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"**Duration:** {elapsed:.1f}s",
        f"**Seeds Analyzed:** {len(seeds)}",
        f"**Endpoints:** {len(patterns)}",
        "",
        "---",
        "",
        "## Endpoint Coverage",
        "",
        "| Endpoint | Seeds | Response Fields | Status Codes |",
        "|----------|-------|-----------------|--------------|",
    ]

    for p in patterns:
        fields_preview = ", ".join(p["response_fields"][:5])
        if len(p["response_fields"]) > 5:
            fields_preview += f" (+{len(p['response_fields'])-5} more)"
        lines.append(
            f"| `{p['endpoint']}` | {p['seed_count']} | {fields_preview} | {p['status_codes']} |"
        )

    lines.extend([
        "",
        "---",
        "",
        "## Generated Regression Tests",
        "",
        "```yaml",
        spec,
        "```",
        "",
        "---",
        "",
        "## Usage",
        "",
        "1. Save the YAML spec to `tests/regression/{service_name}.yaml`",
        "2. Run with: `python -m tools.test_gen.executor --spec tests/regression/{service_name}.yaml`",
        "3. Add to CI pipeline for continuous regression guard",
        "",
    ])

    return "\n".join(lines)


# ─── CLI Entry Point ─────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Generate full regression test suite")
    parser.add_argument("--api", help="Filter by API endpoint pattern")
    parser.add_argument("--service", default="flight-pricing", help="Service name")
    parser.add_argument("--output", default="/tmp/full-regression-spec.md", help="Output path")
    args = parser.parse_args()

    run_full_regression(
        api_filter=args.api,
        service_name=args.service,
        output_path=args.output,
    )
