"""RED fixtures for the Generation Reliability v1.1 quality gates."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


SKILL_DIR = Path(__file__).resolve().parents[1]
RELIABILITY = load_module(
    "generation_reliability",
    SKILL_DIR / "scripts" / "validate_generation_reliability.py",
)


def valid_report() -> dict:
    return {
        "schemaVersion": "1.1.0",
        "workItemId": "12361762",
        "targetCommit": "7" * 40,
        "verificationLevel": "STATIC_ONLY",
        "deterministicChecks": [{"id": "PARSE", "status": "PASS", "evidence": ["testClasses"]}],
        "cases": [case_with_executability("MEDIUM")],
        "withheldIntents": [],
        "metrics": {"durationSeconds": 1, "inputTokens": 0, "outputTokens": 0},
    }


def confidence(level: str) -> dict:
    return {"level": level, "evidence": ["fixture:pricing-sandbox"]}


def dimensions_with_low_fixture() -> dict:
    return {
        "requirementEvidence": confidence("HIGH"),
        "codePath": confidence("HIGH"),
        "fixtureTrigger": confidence("LOW"),
        "expectedResult": confidence("LOW"),
        "executability": confidence("MEDIUM"),
    }


def low_slice() -> dict:
    return {
        "id": "OS-001",
        "outcome": "combined AP/BP final selection",
        "observable": "response[0].connectingFare.adultFareOnePax.agentTotalFare",
        "confidence": "LOW",
        "evidence": ["gap:no-proven-final-value"],
        "disposition": "WITHHELD_LOW_CONFIDENCE",
    }


def complete_audit() -> dict:
    return {
        "inspectedFixtures": ["extensiveAPITest/connectingREST"],
        "attemptedTriggers": ["combined AP/BP envelope"],
        "attemptedOracles": ["relational live-versus-sandbox comparison"],
        "automationBlocker": "no deterministic combined-selection fixture",
        "owner": "DEV",
        "unblockCondition": "provide a pinned AP/BP fixture and expected final selection",
    }


def case_with_executability(level: str) -> dict:
    return {
        "id": "TC-001",
        "intentIds": ["TI-001"],
        "dimensions": {
            "requirementEvidence": confidence("HIGH"),
            "codePath": confidence("HIGH"),
            "fixtureTrigger": confidence("HIGH"),
            "expectedResult": confidence("HIGH"),
            "executability": confidence(level),
        },
        "findingCodes": [],
    }


def p1_in_scope_withheld_intent() -> dict:
    return {
        "intentId": "TI-005",
        "requirementIds": ["AC-004"],
        "risk": "P1",
        "scope": "IN_SCOPE",
        "reasonCode": "FIXTURE_NOT_PROVEN",
        "dimensions": dimensions_with_low_fixture(),
        "oracleSlices": [low_slice()],
        "withholdAudit": complete_audit(),
    }


class GenerationReliabilityV11Test(unittest.TestCase):
    def test_p0_in_scope_withheld_is_blocking(self):
        report = valid_report()
        report["withheldIntents"] = [{
            "intentId": "TI-004",
            "requirementIds": ["AC-003"],
            "risk": "P0",
            "scope": "IN_SCOPE",
            "reasonCode": "FIXTURE_NOT_PROVEN",
            "dimensions": dimensions_with_low_fixture(),
            "oracleSlices": [low_slice()],
            "withholdAudit": complete_audit(),
        }]
        errors, result = RELIABILITY.validate_reliability(report)
        self.assertIn("P0 in-scope intent TI-004 cannot be withheld", errors)
        self.assertEqual("FAIL", result["verdict"])

    def test_static_only_caps_executability_at_medium(self):
        report = valid_report()
        report["cases"] = [case_with_executability("HIGH")]
        errors, _ = RELIABILITY.validate_reliability(report)
        self.assertIn("STATIC_ONLY cannot support HIGH executability for TC-001", errors)

    def test_withheld_intent_requires_oracle_slices(self):
        report = valid_report()
        withheld = p1_in_scope_withheld_intent()
        del withheld["oracleSlices"]
        report["withheldIntents"] = [withheld]
        errors, result = RELIABILITY.validate_reliability(report)
        self.assertIn("TI-005.oracleSlices must be a non-empty array", errors)
        self.assertEqual("FAIL", result["verdict"])

    def test_withheld_intent_requires_withhold_audit(self):
        report = valid_report()
        withheld = p1_in_scope_withheld_intent()
        del withheld["withholdAudit"]
        report["withheldIntents"] = [withheld]
        errors, result = RELIABILITY.validate_reliability(report)
        self.assertIn("TI-005.withholdAudit must be an object", errors)
        self.assertEqual("FAIL", result["verdict"])

    def test_p1_in_scope_withheld_with_complete_low_evidence_passes_with_risk(self):
        report = valid_report()
        report["withheldIntents"] = [p1_in_scope_withheld_intent()]
        errors, result = RELIABILITY.validate_reliability(report)
        self.assertEqual([], errors)
        self.assertEqual("PASS_WITH_RISK", result["verdict"])

    def test_empty_cases_cannot_pass(self):
        report = valid_report()
        report["cases"] = []
        errors, result = RELIABILITY.validate_reliability(report)
        self.assertIn("cases must be a non-empty array", errors)
        self.assertEqual("FAIL", result["verdict"])

    def test_withheld_intent_rejects_unknown_fields(self):
        report = valid_report()
        withheld = p1_in_scope_withheld_intent()
        withheld["unexpected"] = "field"
        report["withheldIntents"] = [withheld]
        errors, result = RELIABILITY.validate_reliability(report)
        self.assertIn("unknown TI-005 field: unexpected", errors)
        self.assertEqual("FAIL", result["verdict"])

    def test_duplicate_oracle_slice_ids_follow_schema_behavior(self):
        report = valid_report()
        withheld = p1_in_scope_withheld_intent()
        withheld["oracleSlices"].append(low_slice())
        report["withheldIntents"] = [withheld]
        errors, result = RELIABILITY.validate_reliability(report)
        self.assertEqual([], errors)
        self.assertEqual("PASS_WITH_RISK", result["verdict"])


if __name__ == "__main__":
    unittest.main()
