"""Refine engine tests.

Cover the operation-application logic in isolation and the end-to-end
refine round driven through the mock LLM.
"""
from __future__ import annotations

import pytest

from tools.test_gen import refine_engine
from tools.test_gen.state_store import RunState

EXISTING_FEATURE = """\
@fprtckt @ai-generated @req-x @ignoreAtPRTest
Feature: existing

  Background:
    * url fprtckt.host
    * path '/api/foo'

  @positive
  Scenario: AC1a happy
    Given request {a:1}
    When method POST
    Then status 200
    And match response.value == 1
"""


def _mk_state(files=None) -> RunState:
    return RunState(
        run_id="run_test",
        status="confirmed",
        prd_title="Pricing Sandbox",
        prd_text="(test PRD body)",
        acs_versions=[{
            "version": 1,
            "acs": [{
                "id": "AC4", "given": "g", "when": "w", "then": "t",
                "test_type": "service_test", "needs_clarification": False,
                "confidence": 0.9, "reasoning": ""}],
            "summary": "x", "warnings": [], "ts": "now",
        }],
        current_files=files or [{"path": "service-test/existing.feature", "content": EXISTING_FEATURE}],
        ac_to_scenario_map={"AC4": ["AC1a happy"]},
    )


# ─── operation application ──────────────────────────────────────────────


def test_apply_add_new_file():
    state = _mk_state()
    new = refine_engine.apply_operations(
        state.current_files,
        [{"type": "ADD", "path": "service-test/new.json", "content": "{}\n"}],
    )
    paths = {f["path"] for f in new}
    assert "service-test/new.json" in paths


def test_apply_add_after_last_scenario():
    state = _mk_state()
    extra_scenario = "\n  @negative\n  Scenario: AC1b — error\n    Given request {a:bad}\n    When method POST\n    Then status 400\n    And match response.errorCode == 'BAD'\n"
    new = refine_engine.apply_operations(
        state.current_files,
        [{
            "type": "ADD",
            "path": "service-test/existing.feature",
            "search_marker": "<insert-after-last-scenario>",
            "content": extra_scenario,
        }],
    )
    body = next(f["content"] for f in new if f["path"] == "service-test/existing.feature")
    assert "AC1b" in body
    # Original happy scenario must still be there.
    assert "AC1a happy" in body


def test_apply_patch_search_replace():
    state = _mk_state()
    new = refine_engine.apply_operations(
        state.current_files,
        [{"type": "PATCH", "path": "service-test/existing.feature",
          "search": "match response.value == 1",
          "replace": "match response.value == 99"}],
    )
    body = next(f["content"] for f in new if f["path"] == "service-test/existing.feature")
    assert "value == 99" in body
    assert "value == 1\n" not in body


def test_apply_patch_unknown_search_raises():
    state = _mk_state()
    with pytest.raises(refine_engine.RefineError):
        refine_engine.apply_operations(
            state.current_files,
            [{"type": "PATCH", "path": "service-test/existing.feature",
              "search": "nonexistent text", "replace": "x"}],
        )


def test_apply_delete_removes_file():
    state = _mk_state()
    new = refine_engine.apply_operations(
        state.current_files,
        [{"type": "DELETE", "path": "service-test/existing.feature"}],
    )
    assert all(f["path"] != "service-test/existing.feature" for f in new)


def test_unknown_op_type_raises():
    state = _mk_state()
    with pytest.raises(refine_engine.RefineError):
        refine_engine.apply_operations(
            state.current_files,
            [{"type": "FROBNICATE", "path": "x"}],
        )


# ─── end-to-end refine round (mock LLM, mock filter target) ─────────────


def test_refine_uses_mock_fixture_and_appends_scenario(tmp_path):
    """In mock mode, refine() should consume mock-refine.json and apply
    the ADD-after-last-scenario operation onto the draft pricing file."""
    state = _mk_state(files=[
        {"path": "service-test/src/test/java/fprtckt/ai-generated/req-pricing-sandbox/routeNSign-draftPricing.feature",
         "content": EXISTING_FEATURE},
    ])
    result = refine_engine.refine(
        state,
        feedback="AC4 needs to also cover the case where Simulation Flag is true but no draft rule exists for the flightId",
        target_repo=tmp_path,  # empty corpus
    )
    assert result["intent"] == "ADD"
    paths = {f["path"] for f in result["files"]}
    assert any("routeNSign-draftPricing.feature" in p for p in paths)
    body = next(
        f["content"] for f in result["files"]
        if f["path"].endswith("routeNSign-draftPricing.feature")
    )
    assert "DraftRuleNotFound" in body or "no matching draft rule" in body


def test_refine_cap_blocks(tmp_path):
    state = _mk_state()
    state.refine_count = 99
    with pytest.raises(refine_engine.RefineCapExceeded):
        refine_engine.refine(state, feedback="add x", refine_cap=10, target_repo=tmp_path)
