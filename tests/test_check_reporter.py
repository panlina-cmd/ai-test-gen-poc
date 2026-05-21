"""Tests for GitHub Check reporter."""
import os

os.environ["POC_FAKE_GITHUB"] = "1"

import pytest
from tools.test_gen.flow_a.check_reporter import report_test_results
from tools.test_gen import github_client


@pytest.fixture(autouse=True)
def reset_github():
    github_client._singleton = None
    yield
    github_client._singleton = None


def test_report_success():
    results = {
        "total": 3,
        "passed": 3,
        "failed": 0,
        "scenarios": [
            {"name": "AC1 — Valid RT fare", "status": "passed", "duration_ms": 120},
            {"name": "AC2 — Single leg rejected", "status": "passed", "duration_ms": 80},
            {"name": "Regression — replay unchanged", "status": "passed", "duration_ms": 95},
        ],
    }
    report = report_test_results(
        head_sha="abc1234567890",
        pr_number=42,
        results=results,
    )
    assert report["conclusion"] == "success"
    assert "3/3 passed" in report["summary"]


def test_report_failure():
    results = {
        "total": 3,
        "passed": 2,
        "failed": 1,
        "scenarios": [
            {"name": "AC1 — Valid RT fare", "status": "passed", "duration_ms": 120},
            {"name": "AC2 — Single leg rejected", "status": "failed", "duration_ms": 80,
             "error": "Expected status 400 but got 200"},
            {"name": "Regression — replay unchanged", "status": "passed", "duration_ms": 95},
        ],
    }
    report = report_test_results(
        head_sha="abc1234567890",
        pr_number=42,
        results=results,
    )
    assert report["conclusion"] == "failure"
    assert "Expected status 400" in report["details"]
