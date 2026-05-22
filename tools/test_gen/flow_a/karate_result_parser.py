"""Parse Karate test results from JUnit XML or GitHub Actions API.

Two modes:
1. Local: Parse junit XML files from Karate's `target/` output
2. Remote: Poll GitHub Actions workflow run for completion, then download artifact

Feeds parsed results into check_reporter.report_test_results().
"""
from __future__ import annotations

import json
import logging
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Optional

from .. import github_client

log = logging.getLogger(__name__)


def parse_karate_junit_xml(xml_path: Path) -> dict[str, Any]:
    """Parse Karate's JUnit XML output into our results format.

    Args:
        xml_path: Path to the junit XML file (e.g., target/karate-reports/karate-summary.xml)

    Returns:
        {"total": int, "passed": int, "failed": int,
         "scenarios": [{"name": str, "status": str, "duration_ms": int, "error": str?}]}
    """
    tree = ET.parse(xml_path)
    root = tree.getroot()

    scenarios: list[dict[str, Any]] = []

    # Karate junit XML uses <testsuite> with <testcase> children
    for testsuite in root.iter("testsuite"):
        for testcase in testsuite.iter("testcase"):
            name = testcase.get("name", "unnamed")
            classname = testcase.get("classname", "")
            duration_s = float(testcase.get("time", "0"))
            duration_ms = int(duration_s * 1000)

            failure = testcase.find("failure")
            error = testcase.find("error")
            skipped = testcase.find("skipped")

            if failure is not None:
                status = "failed"
                error_msg = failure.get("message", "") or failure.text or ""
            elif error is not None:
                status = "failed"
                error_msg = error.get("message", "") or error.text or ""
            elif skipped is not None:
                status = "skipped"
                error_msg = ""
            else:
                status = "passed"
                error_msg = ""

            scenario = {
                "name": name,
                "classname": classname,
                "status": status,
                "duration_ms": duration_ms,
            }
            if error_msg:
                scenario["error"] = error_msg[:500]  # Truncate long errors
            scenarios.append(scenario)

    total = len(scenarios)
    passed = sum(1 for s in scenarios if s["status"] == "passed")
    failed = sum(1 for s in scenarios if s["status"] == "failed")

    return {
        "total": total,
        "passed": passed,
        "failed": failed,
        "scenarios": scenarios,
    }


def parse_karate_json_summary(json_path: Path) -> dict[str, Any]:
    """Parse Karate's JSON summary (karate-summary-json.txt).

    Alternative to XML parsing — Karate produces this alongside the JUnit output.
    """
    data = json.loads(json_path.read_text())
    scenarios: list[dict[str, Any]] = []

    for feature in data.get("featureSummary", []):
        for scenario in feature.get("scenarioResults", []):
            name = scenario.get("name", "unnamed")
            failed = scenario.get("failed", False)
            duration_ms = scenario.get("durationMillis", 0)

            entry: dict[str, Any] = {
                "name": name,
                "status": "failed" if failed else "passed",
                "duration_ms": duration_ms,
            }
            if failed and scenario.get("failureMessage"):
                entry["error"] = scenario["failureMessage"][:500]
            scenarios.append(entry)

    total = len(scenarios)
    passed = sum(1 for s in scenarios if s["status"] == "passed")
    failed_count = sum(1 for s in scenarios if s["status"] == "failed")

    return {
        "total": total,
        "passed": passed,
        "failed": failed_count,
        "scenarios": scenarios,
    }


def trigger_and_wait_for_tests(
    *,
    pr_number: int,
    repo: str = "traveloka/fpr-fprtckt",
    workflow_file: str = "ai-test-run.yml",
    head_sha: str,
    timeout_seconds: int = 600,
    poll_interval: int = 30,
) -> dict[str, Any]:
    """Trigger the AI test workflow in fpr-fprtckt and wait for results.

    1. Dispatch the ai-test-run.yml workflow via GitHub API
    2. Poll for workflow run completion
    3. Download test results artifact
    4. Parse and return results

    Returns: {"total", "passed", "failed", "scenarios", "workflow_run_url"}
    """
    gh = github_client.get_client()

    # 1. Trigger workflow dispatch
    log.info("Triggering %s in %s for PR #%d", workflow_file, repo, pr_number)
    dispatch_result = gh.trigger_workflow_dispatch(
        repo=repo,
        workflow_id=workflow_file,
        ref=f"refs/pull/{pr_number}/head",
        inputs={
            "pr_number": str(pr_number),
            "tag_filter": "@ai-generated",
        },
    )

    if not dispatch_result.get("success"):
        log.error("Failed to trigger workflow: %s", dispatch_result)
        return _empty_results("Workflow dispatch failed")

    # 2. Wait for the run to appear and complete
    log.info("Waiting for workflow run to start...")
    time.sleep(5)  # Brief delay for GitHub to register the run

    run_id = None
    deadline = time.time() + timeout_seconds

    while time.time() < deadline:
        runs = gh.list_workflow_runs(
            repo=repo,
            workflow_id=workflow_file,
            head_sha=head_sha,
            status="in_progress",
        )
        if runs:
            run_id = runs[0]["id"]
            break

        # Also check completed runs in case it finished quickly
        completed = gh.list_workflow_runs(
            repo=repo,
            workflow_id=workflow_file,
            head_sha=head_sha,
            status="completed",
        )
        if completed:
            run_id = completed[0]["id"]
            break

        time.sleep(poll_interval)

    if not run_id:
        log.error("Workflow run not found within timeout")
        return _empty_results("Workflow run not found")

    # 3. Wait for completion
    log.info("Found workflow run %d, waiting for completion...", run_id)
    while time.time() < deadline:
        run_status = gh.get_workflow_run(repo=repo, run_id=run_id)
        if run_status.get("status") == "completed":
            break
        time.sleep(poll_interval)
    else:
        return _empty_results(f"Workflow run {run_id} timed out")

    run_url = run_status.get("html_url", "")
    conclusion = run_status.get("conclusion", "unknown")

    # 4. Download test results artifact
    artifacts = gh.list_run_artifacts(repo=repo, run_id=run_id)
    test_artifact = next(
        (a for a in artifacts if "test-results" in a.get("name", "")),
        None,
    )

    if test_artifact:
        # Download and parse the artifact
        artifact_content = gh.download_artifact(
            repo=repo, artifact_id=test_artifact["id"]
        )
        results = _parse_artifact_results(artifact_content)
    else:
        # No artifact — infer from workflow conclusion
        log.warning("No test-results artifact found, inferring from conclusion")
        results = _infer_results_from_conclusion(conclusion)

    results["workflow_run_url"] = run_url
    return results


def _empty_results(error: str) -> dict[str, Any]:
    """Return empty results with an error."""
    return {
        "total": 0,
        "passed": 0,
        "failed": 0,
        "scenarios": [],
        "error": error,
    }


def _parse_artifact_results(content: bytes) -> dict[str, Any]:
    """Parse test results from a downloaded artifact (zip containing junit XML)."""
    import io
    import zipfile

    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
        # Look for junit XML files
        xml_files = [f for f in zf.namelist() if f.endswith(".xml")]
        if not xml_files:
            return _empty_results("No XML files in artifact")

        # Parse the first XML (usually karate-summary.xml or TEST-*.xml)
        xml_content = zf.read(xml_files[0])
        root = ET.fromstring(xml_content)

        scenarios: list[dict[str, Any]] = []
        for testsuite in ([root] if root.tag == "testsuite" else root.iter("testsuite")):
            for testcase in testsuite.iter("testcase"):
                name = testcase.get("name", "unnamed")
                duration_s = float(testcase.get("time", "0"))

                failure = testcase.find("failure")
                error = testcase.find("error")

                if failure is not None or error is not None:
                    status = "failed"
                    err_elem = failure if failure is not None else error
                    error_msg = err_elem.get("message", "") or err_elem.text or ""
                else:
                    status = "passed"
                    error_msg = ""

                entry: dict[str, Any] = {
                    "name": name,
                    "status": status,
                    "duration_ms": int(duration_s * 1000),
                }
                if error_msg:
                    entry["error"] = error_msg[:500]
                scenarios.append(entry)

        total = len(scenarios)
        passed = sum(1 for s in scenarios if s["status"] == "passed")
        failed = sum(1 for s in scenarios if s["status"] == "failed")

        return {"total": total, "passed": passed, "failed": failed, "scenarios": scenarios}

    except Exception as exc:
        log.error("Failed to parse artifact: %s", exc)
        return _empty_results(f"Artifact parse failed: {exc}")


def _infer_results_from_conclusion(conclusion: str) -> dict[str, Any]:
    """Infer results when no artifact is available."""
    if conclusion == "success":
        return {
            "total": 1,
            "passed": 1,
            "failed": 0,
            "scenarios": [{"name": "AI Test Suite", "status": "passed", "duration_ms": 0}],
        }
    else:
        return {
            "total": 1,
            "passed": 0,
            "failed": 1,
            "scenarios": [
                {
                    "name": "AI Test Suite",
                    "status": "failed",
                    "duration_ms": 0,
                    "error": f"Workflow concluded with: {conclusion}",
                }
            ],
        }
