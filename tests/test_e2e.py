"""End-to-end pipeline test against the FastAPI service.

Drives all 6 endpoints in mock mode and verifies the expected state
transitions for the Pricing Sandbox fixture.

Mocks engaged for this test:
    POC_FAKE_LLM=1          → canned LLM responses from fixtures/mock-*.json
    POC_FAKE_GITHUB=1       → in-memory FakePR backend
    POC_USE_FIXTURE_PRD=1   → fixtures/pricing-sandbox-prd.txt instead of Lark API
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from tools.test_gen import github_client, service

LARK_URL = "https://traveloka.sg.larksuite.com/wiki/RBB4w5jdLiVytEkWMJelj6xWgFZ"
REFINE_FEEDBACK = (
    "AC4 needs to also cover the case where Simulation Flag is true "
    "but no draft rule exists for the flightId"
)


@pytest.fixture
def client(tmp_path):
    # Ensure mock envs are on for this test process.
    os.environ["POC_FAKE_LLM"] = "1"
    os.environ["POC_FAKE_GITHUB"] = "1"
    os.environ["POC_USE_FIXTURE_PRD"] = "1"
    github_client.reset_for_tests()
    app = service.create_app(db_path=tmp_path / "state.db")
    return TestClient(app)


def test_full_pipeline_runs_to_finalized(client):
    # ── 1. POST /v1/runs — extract step ─────────────────────────────────
    r = client.post("/v1/runs", json={
        "lark_doc_url": LARK_URL,
        "thread_id": "thr_test_001",
        "requester": "ekin",
    })
    assert r.status_code == 201, r.text
    body = r.json()
    run_id = body["run_id"]
    acs = body["extracted_acs"]
    assert len(acs) == 7
    by_id = {a["id"]: a for a in acs}
    assert by_id["AC6"]["needs_clarification"] is True
    assert by_id["AC7"]["needs_clarification"] is True
    assert body["status"] == "extracted"

    # ── 2. POST /v1/runs/{id}/confirm — generate + filter + create PR ───
    r = client.post(f"/v1/runs/{run_id}/confirm")
    assert r.status_code == 200, r.text
    confirm = r.json()
    assert confirm["status"] == "confirmed"
    assert confirm["pr_url"].startswith("https://github.com/")
    assert confirm["files_count"] == 9   # 2 .feature + 7 .json fixtures
    fr = confirm["filter_report"]
    # 7 scenarios in (AC3 has 3, AC4 has 4) → 7 should pass mock filters.
    assert fr["summary"]["input_count"] == 7
    assert fr["summary"]["output_count"] == 7
    assert fr["summary"]["pass_rate"] == 1.0
    skipped_ids = {s["ac_id"] for s in confirm["skipped_acs"]}
    assert {"AC1", "AC2", "AC5", "AC7"}.issubset(skipped_ids)
    assert "AC3" in confirm["ac_to_scenario_map"]
    assert "AC4" in confirm["ac_to_scenario_map"]
    assert len(confirm["ac_to_scenario_map"]["AC3"]) == 3
    assert len(confirm["ac_to_scenario_map"]["AC4"]) == 4

    # ── 3. POST /v1/runs/{id}/refine ────────────────────────────────────
    r = client.post(f"/v1/runs/{run_id}/refine", json={"feedback_text": REFINE_FEEDBACK})
    assert r.status_code == 200, r.text
    refine = r.json()
    assert refine["status"] == "refined"
    assert refine["commit_sha"]
    assert refine["intent"] == "ADD"
    ops = refine["operations"]
    assert len(ops) >= 1
    # The mock-refine fixture adds a new scenario ("DraftRuleNotFoundFallback")
    # to the draft pricing feature file.
    new_scenario_paths = [
        op["path"] for op in ops if op["type"] == "ADD"
    ]
    assert any("routeNSign-draftPricing.feature" in p for p in new_scenario_paths)
    assert refine["refine_count"] == 1

    # ── 4. POST /v1/runs/{id}/finalize ──────────────────────────────────
    r = client.post(f"/v1/runs/{run_id}/finalize")
    assert r.status_code == 200, r.text
    fin = r.json()
    assert fin["status"] == "finalized"
    assert fin["is_draft"] is False
    assert fin["refine_count"] == 1

    # ── 5. GET /v1/runs/{id} ────────────────────────────────────────────
    r = client.get(f"/v1/runs/{run_id}")
    assert r.status_code == 200, r.text
    final = r.json()
    assert final["status"] == "finalized"
    assert final["acs_version"] == 1
    assert final["refine_count"] == 1
    assert final["acs_confirmed"] is True


def test_state_machine_blocks_refine_after_finalize(client):
    """Once finalized, refine MUST be rejected — refine is locked."""
    r = client.post("/v1/runs", json={"lark_doc_url": LARK_URL})
    run_id = r.json()["run_id"]
    client.post(f"/v1/runs/{run_id}/confirm")
    client.post(f"/v1/runs/{run_id}/finalize")

    r = client.post(f"/v1/runs/{run_id}/refine", json={"feedback_text": "anything"})
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["error_code"] == "INVALID_STATE"


def test_retry_re_extracts_acs(client):
    r = client.post("/v1/runs", json={"lark_doc_url": LARK_URL})
    run_id = r.json()["run_id"]

    r2 = client.post(f"/v1/runs/{run_id}/retry")
    assert r2.status_code == 200, r2.text
    assert r2.json()["acs_version"] == 2
    assert r2.json()["status"] == "extracted"


def test_unknown_run_returns_404(client):
    r = client.get("/v1/runs/run_does_not_exist")
    assert r.status_code == 404


def test_refine_cap_returns_429(client):
    r = client.post("/v1/runs", json={"lark_doc_url": LARK_URL})
    run_id = r.json()["run_id"]
    client.post(f"/v1/runs/{run_id}/confirm")

    # Hit /refine 10 times and confirm the 11th call is rejected with 429.
    for _ in range(10):
        r = client.post(f"/v1/runs/{run_id}/refine", json={"feedback_text": "x"})
        assert r.status_code == 200, r.text
    r = client.post(f"/v1/runs/{run_id}/refine", json={"feedback_text": "x"})
    assert r.status_code == 429, r.text
    assert r.json()["error_code"] == "REFINE_CAP"
