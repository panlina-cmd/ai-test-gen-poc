"""Step 1 — AC extractor unit tests.

We feed the real Pricing Sandbox PRD fixture through the extractor
(in mock-LLM mode) and verify both:

  - the response shape (extractor doesn't drop any of the canned ACs)
  - our normalisation rules (confidence < 0.7 ⇒ needs_clarification + question)

These tests deliberately don't try to validate the LLM's *reasoning*
quality — that's the job of `tests/test_filter.py` and the E2E suite.
"""
from __future__ import annotations

import yaml
from pathlib import Path

from tools.test_gen import ac_extractor, lark_docs

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DOMAIN_CONTEXT = yaml.safe_load((PROJECT_ROOT / "domain-context.yaml").read_text())


def _fetch_doc():
    return lark_docs.fetch_lark_doc(
        "https://traveloka.sg.larksuite.com/wiki/RBB4w5jdLiVytEkWMJelj6xWgFZ"
    )


def test_extractor_returns_seven_acs():
    doc = _fetch_doc()
    result = ac_extractor.extract_acs(doc, DOMAIN_CONTEXT)
    assert len(result["extracted_acs"]) == 7
    ids = [a["id"] for a in result["extracted_acs"]]
    assert ids == ["AC1", "AC2", "AC3", "AC4", "AC5", "AC6", "AC7"]


def test_low_confidence_acs_force_clarification():
    doc = _fetch_doc()
    result = ac_extractor.extract_acs(doc, DOMAIN_CONTEXT)
    by_id = {a["id"]: a for a in result["extracted_acs"]}
    # AC6 (0.55) and AC7 (0.60) are below 0.7.
    assert by_id["AC6"]["needs_clarification"] is True
    assert by_id["AC6"]["clarification_question"]
    assert by_id["AC7"]["needs_clarification"] is True
    assert by_id["AC7"]["clarification_question"]


def test_test_type_partition():
    doc = _fetch_doc()
    result = ac_extractor.extract_acs(doc, DOMAIN_CONTEXT)
    by_id = {a["id"]: a for a in result["extracted_acs"]}
    # Only AC3 + AC4 are service_test in the canned fixture.
    service_tests = [a for a in result["extracted_acs"] if a["test_type"] == "service_test"]
    assert {a["id"] for a in service_tests} == {"AC3", "AC4"}
    assert by_id["AC1"]["test_type"] == "e2e"
    assert by_id["AC5"]["test_type"] == "e2e"


def test_warnings_call_out_unmeasurable_claims():
    doc = _fetch_doc()
    result = ac_extractor.extract_acs(doc, DOMAIN_CONTEXT)
    joined = "\n".join(result["warnings"])
    assert "100% match" in joined
    assert "TBA" in joined or "Tool Interface" in joined


def test_validation_rejects_invalid_test_type():
    """The validator MUST reject unrecognised test_type values."""
    bogus = {
        "summary": "x",
        "extracted_acs": [
            {
                "id": "AC1",
                "given": "g", "when": "w", "then": "t",
                "confidence": 0.9,
                "test_type": "ui_test",  # invalid
                "needs_clarification": False,
            }
        ],
        "warnings": [],
    }
    try:
        ac_extractor._validate(bogus)  # pylint: disable=protected-access
    except ac_extractor.ExtractorError as e:
        assert "test_type" in str(e)
    else:
        raise AssertionError("expected ExtractorError")


def test_clarify_acs_returns_updated_full_list():
    current_acs = [
        {
            "id": "AC1",
            "given": "g1",
            "when": "w1",
            "then": "t1",
            "confidence": 0.9,
            "test_type": "service_test",
            "reasoning": "r1",
            "needs_clarification": False,
            "clarification_question": None,
        }
    ]

    result = ac_extractor.clarify_acs(
        current_acs,
        "加一个边界场景：金额为0时应该返回400错误",
        DOMAIN_CONTEXT,
    )

    assert result["understanding"]
    assert [a["id"] for a in result["updated_acs"]] == ["AC1", "AC2"]
    assert result["updated_acs"][1]["then"].startswith("The response returns 400")
    assert any(c["action"] == "added" and c["ac_id"] == "AC2" for c in result["changes"])
