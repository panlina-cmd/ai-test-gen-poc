"""Parse Karate test results from JUnit XML or Karate JSON summary.

Two parsers:
1. parse_karate_junit_xml() — parse JUnit XML from Gradle test output
2. parse_karate_json_summary() — parse Karate's own JSON summary

These are used by:
- orchestrator.run_tests(mode="local") — after running gradle locally
- ai-test-run.yml — the GHA workflow parses results directly in JS
"""
from __future__ import annotations

import json
import logging
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


def parse_karate_junit_xml(xml_path: Path) -> dict[str, Any]:
    """Parse Karate's JUnit XML output into our results format.

    Args:
        xml_path: Path to the junit XML file (e.g., build/test-results/test/TEST-ServiceTest.xml)

    Returns:
        {"total": int, "passed": int, "failed": int,
         "scenarios": [{"name": str, "status": str, "duration_ms": int, "error": str?}]}
    """
    tree = ET.parse(xml_path)
    root = tree.getroot()

    scenarios: list[dict[str, Any]] = []

    # Karate junit XML uses <testsuite> with <testcase> children
    for testsuite in ([root] if root.tag == "testsuite" else root.iter("testsuite")):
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

            scenario: dict[str, Any] = {
                "name": name,
                "classname": classname,
                "status": status,
                "duration_ms": duration_ms,
            }
            if error_msg:
                scenario["error"] = error_msg[:500]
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
