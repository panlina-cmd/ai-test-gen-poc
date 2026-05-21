"""GitHub Check Run reporter — creates the test result card on PRs.

Produces a formatted Check Run with:
- Summary: pass/fail counts
- Details: per-scenario results with error messages for failures
- Conclusion: success/failure

The card appears alongside existing UT checks in the PR.
"""
from __future__ import annotations

from typing import Any

from .. import github_client

CHECK_NAME = "AI Integration Test"


def report_test_results(
    *,
    head_sha: str,
    pr_number: int,
    results: dict[str, Any],
) -> dict[str, Any]:
    """Create a GitHub Check Run with test results.

    Args:
        head_sha: The commit SHA to attach the check to.
        pr_number: For context in the report title.
        results: {total, passed, failed, scenarios: [{name, status, duration_ms, error?}]}

    Returns:
        {"conclusion": str, "summary": str, "details": str, "check_id": int}
    """
    total = results.get("total", 0)
    passed = results.get("passed", 0)
    failed = results.get("failed", 0)
    scenarios = results.get("scenarios", [])

    conclusion = "success" if failed == 0 else "failure"
    title = f"{'✅' if failed == 0 else '❌'} AI Tests: {passed}/{total} passed"

    summary_lines = [
        f"**{title}**",
        "",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| Total scenarios | {total} |",
        f"| Passed | {passed} |",
        f"| Failed | {failed} |",
        f"| PR | #{pr_number} |",
    ]
    summary = "\n".join(summary_lines)

    detail_lines = ["## Scenario Results\n"]
    for s in scenarios:
        status_icon = "✅" if s["status"] == "passed" else "❌"
        duration = f" ({s.get('duration_ms', '?')}ms)" if s.get("duration_ms") else ""
        detail_lines.append(f"- {status_icon} **{s['name']}**{duration}")
        if s.get("error"):
            detail_lines.append(f"  > {s['error']}")
    details = "\n".join(detail_lines)

    gh = github_client.get_client()
    check_result = gh.create_check_run(
        head_sha=head_sha,
        name=CHECK_NAME,
        title=title,
        summary=summary,
        conclusion=conclusion,
        details=details,
    )

    return {
        "conclusion": conclusion,
        "summary": summary,
        "details": details,
        "check_id": check_result.get("id"),
    }
