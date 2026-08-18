"""Cross-artifact Intent coverage reconciliation tests."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest


def load_module(name: str, path: Path):
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


SKILL_DIR = Path(__file__).resolve().parents[1]
COVERAGE = load_module(
    "intent_coverage_validator",
    SKILL_DIR / "scripts" / "validate_intent_coverage.py",
)


def context_with_acs(count: int = 3) -> str:
    rows = "\n".join(
        f"| AC-{number:03d} | current {number} | desired {number} | outcome {number} | endpoint | CONFIRMED | SRC-{number:03d} |"
        for number in range(1, count + 1)
    )
    return f"""# Context Bundle

## 2. Requirements and Scope

| ID | Current Behaviour | Desired Behaviour | Acceptance Criteria | Scope | Status | Evidence |
|---|---|---|---|---|---|---|
{rows}
"""


def coverage_document(count: int = 3) -> str:
    definitions = "\n".join(
        f"| TI-{number:03d} | AC-{number:03d} | fault {number} | SRC-{number:03d} |"
        for number in range(1, count + 1)
    )
    ledger = "\n".join(
        f"| TI-{number:03d} | AC-{number:03d} | {'P0' if number == 1 else 'P1'} | IN_SCOPE | GENERATED_CASE | TC-{number:03d} | SERVICE_TEST | FULL | https://github.com/traveloka/fpr-fprtckt/pull/1 | TESTGEN | NONE |"
        for number in range(1, count + 1)
    )
    return f"""# Service Test Document

## Test Plan

### Test Intent Definitions

| Test Intent | Requirement ID | Fault Hypothesis | Evidence |
|---|---|---|---|
{definitions}

### Intent Disposition Ledger

| Intent ID | Requirement IDs | Risk | Scope | Disposition | Mapping | Coverage Layer | Equivalence | Evidence | Owner | Unblock Condition |
|---|---|---|---|---|---|---|---|---|---|---|
{ledger}
"""


def manifest(count: int = 3) -> dict:
    return {
        "schemaVersion": "1.1.0",
        "implementationPr": 1,
        "requirementUrl": "https://project.larksuite.com/fpr/1",
        "generatedBy": {
            "runtime": "LOCAL_CODEX",
            "skill": "fpr-generate-service-test",
            "skillVersion": "1.2.0",
        },
        "testCases": [
            {
                "id": f"TC-{number:03d}",
                "title": f"case {number}",
                "feature": f"service-test/case-{number}.feature",
                "scenario": f"case {number}",
                "requirementIds": [f"AC-{number:03d}"],
                "execution": "AUTOMATED",
                "readiness": "READY",
                "prerequisiteIds": [],
            }
            for number in range(1, count + 1)
        ],
        "prerequisites": [],
        "blockedRequirements": [],
        "promotion": {
            "target": "PERMANENT_REGRESSION",
            "eligible": True,
            "mechanism": "REPOSITORY_FIXTURE",
            "rationale": "deterministic fixtures",
        },
    }


def reliability(count: int = 3) -> dict:
    confidence = lambda: {"level": "MEDIUM", "evidence": ["fixture:evidence"]}
    return {
        "schemaVersion": "1.1.0",
        "workItemId": "1",
        "targetCommit": "a" * 40,
        "verificationLevel": "STATIC_ONLY",
        "deterministicChecks": [
            {"id": "PARSE", "status": "PASS", "evidence": ["report:parse"]}
        ],
        "cases": [
            {
                "id": f"TC-{number:03d}",
                "intentIds": [f"TI-{number:03d}"],
                "dimensions": {
                    "requirementEvidence": confidence(),
                    "codePath": confidence(),
                    "fixtureTrigger": confidence(),
                    "expectedResult": confidence(),
                    "executability": confidence(),
                },
                "findingCodes": [],
            }
            for number in range(1, count + 1)
        ],
        "withheldIntents": [],
        "metrics": {"durationSeconds": 1, "inputTokens": 0, "outputTokens": 0},
    }


class IntentCoverageTest(unittest.TestCase):
    def validate(self, context, document, manifest_data, reliability_data):
        self.assertIsNotNone(COVERAGE, "validate_intent_coverage.py must exist")
        return COVERAGE.validate_intent_coverage(
            context, document, manifest_data, reliability_data
        )

    def test_every_context_ac_reaches_an_intent_disposition(self):
        errors = self.validate(
            context_with_acs(3), coverage_document(1), manifest(1), reliability(1)
        )
        self.assertIn(
            "Context acceptance criterion AC-002 has no Intent disposition", errors
        )
        self.assertIn(
            "Context acceptance criterion AC-003 has no Intent disposition", errors
        )

    def test_complete_reconciliation_passes(self):
        self.assertEqual(
            [],
            self.validate(
                context_with_acs(), coverage_document(), manifest(), reliability()
            ),
        )

    def test_extra_requirement_mapping_is_rejected(self):
        document = coverage_document().replace(
            "| TI-003 | AC-003 | P1",
            "| TI-003 | AC-999 | P1",
            1,
        )
        errors = self.validate(context_with_acs(), document, manifest(), reliability())
        self.assertIn(
            "Intent TI-003 references unknown Context acceptance criterion AC-999",
            errors,
        )

    def test_manifest_requirement_mapping_must_match_disposition(self):
        manifest_data = manifest()
        manifest_data["testCases"][0]["requirementIds"] = ["AC-002"]
        errors = self.validate(
            context_with_acs(), coverage_document(), manifest_data, reliability()
        )
        self.assertIn(
            "Manifest case TC-001 requirementIds contradict Intent dispositions",
            errors,
        )

    def test_reliability_cannot_emit_and_withhold_the_same_intent(self):
        reliability_data = reliability()
        reliability_data["withheldIntents"] = [
            {"intentId": "TI-001", "requirementIds": ["AC-001"]}
        ]
        errors = self.validate(
            context_with_acs(), coverage_document(), manifest(), reliability_data
        )
        self.assertIn(
            "Reliability intent TI-001 is both emitted and withheld", errors
        )

    def test_withheld_reliability_intent_must_match_ledger_disposition(self):
        reliability_data = reliability()
        reliability_data["cases"] = reliability_data["cases"][1:]
        reliability_data["withheldIntents"] = [
            {"intentId": "TI-001", "requirementIds": ["AC-001"]}
        ]
        errors = self.validate(
            context_with_acs(), coverage_document(), manifest(), reliability_data
        )
        self.assertIn(
            "Reliability withheld Intent TI-001 contradicts disposition GENERATED_CASE",
            errors,
        )

    def test_duplicate_reliability_intent_mapping_is_rejected(self):
        reliability_data = reliability()
        reliability_data["cases"][0]["intentIds"] = ["TI-001", "TI-001"]
        errors = self.validate(
            context_with_acs(), coverage_document(), manifest(), reliability_data
        )
        self.assertIn(
            "Reliability Case TC-001 maps duplicate Intent: TI-001", errors
        )

    def test_invalid_reliability_intent_member_is_not_silently_dropped(self):
        reliability_data = reliability()
        reliability_data["cases"][0]["intentIds"].append("BAD-INTENT")
        errors = self.validate(
            context_with_acs(), coverage_document(), manifest(), reliability_data
        )
        self.assertIn(
            "Reliability Case TC-001 has invalid intentId at index 1: BAD-INTENT",
            errors,
        )

    def test_mixed_manifest_requirement_members_return_errors_not_type_errors(self):
        manifest_data = manifest()
        manifest_data["testCases"][0]["requirementIds"].append(7)
        errors = self.validate(
            context_with_acs(), coverage_document(), manifest_data, reliability()
        )
        self.assertIn(
            "Manifest case TC-001 has invalid requirementId at index 1: 7", errors
        )

    def test_withheld_risk_and_scope_must_exactly_match_ledger(self):
        document = coverage_document().replace(
            "| TI-003 | AC-003 | P1 | IN_SCOPE | GENERATED_CASE | TC-003 | SERVICE_TEST | FULL | https://github.com/traveloka/fpr-fprtckt/pull/1 | TESTGEN | NONE |",
            "| TI-003 | AC-003 | P1 | IN_SCOPE | WITHHELD_LOW_CONFIDENCE | GAP-003 | NONE | NONE | https://github.com/traveloka/fpr-fprtckt/pull/1 | DEV | provide deterministic fixture |",
            1,
        )
        manifest_data = manifest()
        manifest_data["testCases"] = manifest_data["testCases"][:2]
        reliability_data = reliability()
        reliability_data["cases"] = reliability_data["cases"][:2]
        reliability_data["withheldIntents"] = [
            {
                "intentId": "TI-003",
                "requirementIds": ["AC-003"],
                "risk": "P2",
                "scope": "OUT_OF_SCOPE",
            }
        ]
        errors = self.validate(
            context_with_acs(), document, manifest_data, reliability_data
        )
        self.assertIn(
            "Reliability withheld Intent TI-003 risk P2 contradicts ledger P1", errors
        )
        self.assertIn(
            "Reliability withheld Intent TI-003 scope OUT_OF_SCOPE contradicts ledger IN_SCOPE",
            errors,
        )

    def test_manifest_test_cases_reports_scalar_member_by_index(self):
        manifest_data = manifest()
        manifest_data["testCases"].append("not-an-object")
        errors = self.validate(
            context_with_acs(), coverage_document(), manifest_data, reliability()
        )
        self.assertIn("manifest.testCases[3] must be an object", errors)

    def test_reliability_cases_reports_scalar_member_by_index(self):
        reliability_data = reliability()
        reliability_data["cases"].append(17)
        errors = self.validate(
            context_with_acs(), coverage_document(), manifest(), reliability_data
        )
        self.assertIn("reliability.cases[3] must be an object", errors)

    def test_reliability_withheld_intents_reports_null_member_by_index(self):
        reliability_data = reliability()
        reliability_data["withheldIntents"].append(None)
        errors = self.validate(
            context_with_acs(), coverage_document(), manifest(), reliability_data
        )
        self.assertIn("reliability.withheldIntents[0] must be an object", errors)


if __name__ == "__main__":
    unittest.main()
