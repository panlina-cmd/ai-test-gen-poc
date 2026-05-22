"""Tests for Karate result parser."""
import tempfile
from pathlib import Path

from tools.test_gen.flow_a.karate_result_parser import (
    parse_karate_junit_xml,
    parse_karate_json_summary,
)


SAMPLE_JUNIT_XML = """\
<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="fprtckt.ai-generated.pr-1596" tests="3" failures="1" errors="0" time="2.5">
  <testcase name="Bundling Safeguard - Enabled, Warning Markup" classname="fprtckt.ai-generated" time="0.8">
  </testcase>
  <testcase name="Bundling Safeguard - Fallback Discount" classname="fprtckt.ai-generated" time="1.2">
    <failure message="Expected status 200 but got 500">
      com.intuit.karate.exception.KarateException: status check failed
    </failure>
  </testcase>
  <testcase name="TOBIP Safeguard - Warning" classname="fprtckt.ai-generated" time="0.5">
  </testcase>
</testsuite>
"""

SAMPLE_KARATE_JSON = """\
{
  "featureSummary": [
    {
      "name": "agentfare.feature",
      "scenarioResults": [
        {"name": "AC1 - Valid calculation", "failed": false, "durationMillis": 120},
        {"name": "AC2 - Fallback triggered", "failed": true, "durationMillis": 200, "failureMessage": "status was 500"}
      ]
    }
  ]
}
"""


def test_parse_junit_xml():
    with tempfile.NamedTemporaryFile(suffix=".xml", mode="w", delete=False) as f:
        f.write(SAMPLE_JUNIT_XML)
        f.flush()
        result = parse_karate_junit_xml(Path(f.name))

    assert result["total"] == 3
    assert result["passed"] == 2
    assert result["failed"] == 1
    assert len(result["scenarios"]) == 3
    failed_scenario = next(s for s in result["scenarios"] if s["status"] == "failed")
    assert "status 200" in failed_scenario["error"]


def test_parse_karate_json_summary():
    with tempfile.NamedTemporaryFile(suffix=".txt", mode="w", delete=False) as f:
        f.write(SAMPLE_KARATE_JSON)
        f.flush()
        result = parse_karate_json_summary(Path(f.name))

    assert result["total"] == 2
    assert result["passed"] == 1
    assert result["failed"] == 1
    failed_scenario = next(s for s in result["scenarios"] if s["status"] == "failed")
    assert "500" in failed_scenario["error"]
