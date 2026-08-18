"""Contract tests for Test Document v1.2 Intent dispositions."""

from __future__ import annotations

import importlib.util
import inspect
import json
from pathlib import Path
import tempfile
import unittest


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


SKILL_DIR = Path(__file__).resolve().parents[1]
DOCUMENT = load_module(
    "test_document_v12_validator",
    SKILL_DIR / "scripts" / "validate_test_document.py",
)


LEDGER = """### Intent Disposition Ledger

| Intent ID | Requirement IDs | Risk | Scope | Disposition | Mapping | Coverage Layer | Equivalence | Evidence | Owner | Unblock Condition |
|---|---|---|---|---|---|---|---|---|---|---|
| TI-001 | AC-001 | P0 | IN_SCOPE | GENERATED_CASE | TC-001 | SERVICE_TEST | FULL | https://github.com/traveloka/fpr-fprcoin/pull/9991 | TESTGEN | NONE |
| TI-002 | AC-002 | P1 | IN_SCOPE | GENERATED_CASE | TC-002 | SERVICE_TEST | FULL | https://github.com/traveloka/fpr-fprcoin/pull/9991 | TESTGEN | NONE |
"""

ADEQUACY = """### Test Suite Adequacy

| Intent ID | Business Outcome | Fault Hypothesis | Service Case | Oracle Strength | Fault Injection | Verdict |
|---|---|---|---|---|---|---|
| TI-001 | Preserve the business result while reporting a mismatch. | Safeguard observation changes the result. | TC-001 | SPECIFIC | DISABLE_PATH:safeguard.observer | EXECUTABLE |
| TI-002 | Accept a valid zero without an anomaly. | Zero is treated as missing. | TC-002 | RELATIONAL | REMOVE_GUARD:zero.presence | EXECUTABLE |
"""

PASSED_PRE_CI = """### Targeted Pre-CI Verification

| Policy | Adapter | Status | Candidate SHA | Cases | Missing Conditions | Reason | Evidence |
|---|---|---|---|---|---|---|---|
| BEST_EFFORT | FL_STG | PASSED | aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | TC-001, TC-002 | NONE | targeted runtime verification passed | https://github.com/traveloka/fpr-fprcoin/actions/runs/9999 |
"""


def non_run_pre_ci(policy: str = "BEST_EFFORT") -> str:
    return PASSED_PRE_CI.replace(
        "| BEST_EFFORT | FL_STG | PASSED | aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | TC-001, TC-002 | NONE | targeted runtime verification passed | https://github.com/traveloka/fpr-fprcoin/actions/runs/9999 |",
        f"| {policy} | AUTO | NOT_RUN | aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | TC-001, TC-002 | LOCAL_PROXY_PORT_NOT_LISTENING | candidate runtime unavailable | readiness-check:localhost-54325:not-listening |",
    )


def skipped_pre_ci(policy: str = "SKIP") -> str:
    return PASSED_PRE_CI.replace(
        "| BEST_EFFORT | FL_STG | PASSED | aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | TC-001, TC-002 | NONE | targeted runtime verification passed | https://github.com/traveloka/fpr-fprcoin/actions/runs/9999 |",
        f"| {policy} | AUTO | SKIPPED | aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | TC-001, TC-002 | SUPERVISOR_POLICY_SKIP | SUPERVISOR: operator explicitly disabled Pre-CI | SUPERVISOR: worker-request:generate-test-attempt-1 |",
    )


def reliability_report(
    verification_level: str = "STATIC_ONLY",
    executability: str = "MEDIUM",
) -> dict:
    def confidence(level: str = "HIGH") -> dict:
        return {"level": level, "evidence": ["fixture:pricing-sandbox"]}

    cases = []
    for case_id, intent_id in (("TC-001", "TI-001"), ("TC-002", "TI-002")):
        cases.append(
            {
                "id": case_id,
                "intentIds": [intent_id],
                "dimensions": {
                    "requirementEvidence": confidence(),
                    "codePath": confidence(),
                    "fixtureTrigger": confidence(),
                    "expectedResult": confidence(),
                    "executability": confidence(executability),
                },
                "findingCodes": [],
            }
        )
    return {
        "schemaVersion": "1.1.0",
        "workItemId": "13556239",
        "targetCommit": "a" * 40,
        "verificationLevel": verification_level,
        "deterministicChecks": [
            {"id": "PARSE", "status": "PASS", "evidence": ["report:parse"]}
        ],
        "cases": cases,
        "withheldIntents": [],
        "metrics": {"durationSeconds": 1, "inputTokens": 0, "outputTokens": 0},
    }


def valid_document() -> str:
    document = (
        SKILL_DIR / "examples" / "test-document-13556239.md"
    ).read_text(encoding="utf-8")
    return document.replace(
        "### Behavior and Risk Matrix",
        f"{LEDGER}\n{ADEQUACY}\n### Behavior and Risk Matrix",
        1,
    )


def document_with_reused_unit_test() -> str:
    document = valid_document()
    document = document.replace(
        'test_intent_ids: "TI-001, TI-002"',
        'test_intent_ids: "TI-001, TI-002, TI-003"',
        1,
    )
    document = document.replace(
        "| TI-002 | AC-002 | A valid zero is misclassified as anomalous. | AC-002, INV-002, EX-003 |",
        "| TI-002 | AC-002 | A valid zero is misclassified as anomalous. | AC-002, INV-002, EX-003 |\n"
        "| TI-003 | AC-003 | Existing unit coverage misses endpoint integration. | AC-003, SRC-003 |",
        1,
    )
    document = document.replace(
        "| TI-002 | AC-002 | P1 | IN_SCOPE | GENERATED_CASE | TC-002 | SERVICE_TEST | FULL | https://github.com/traveloka/fpr-fprcoin/pull/9991 | TESTGEN | NONE |",
        "| TI-002 | AC-002 | P1 | IN_SCOPE | GENERATED_CASE | TC-002 | SERVICE_TEST | FULL | https://github.com/traveloka/fpr-fprcoin/pull/9991 | TESTGEN | NONE |\n"
        "| TI-003 | AC-003 | P1 | IN_SCOPE | REUSED_SERVICE_TEST | service-test/src/test/java/fprtckt/existing.feature#Scenario: existing behavior@bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb | UNIT_TEST | FULL | https://github.com/traveloka/fpr-fprcoin/commit/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb | TESTGEN | NONE |",
        1,
    )
    document = document.replace(
        "| BH-002 | REQUIREMENT | AC-002 | Accept a valid zero without an anomaly. | Zero is treated as missing. | Valid zero boundary. | MEDIUM | PLANNED_CASE | TC-002 | https://traveloka.sg.larksuite.com/docx/context-13556239 |",
        "| BH-002 | REQUIREMENT | AC-002 | Accept a valid zero without an anomaly. | Zero is treated as missing. | Valid zero boundary. | MEDIUM | PLANNED_CASE | TC-002 | https://traveloka.sg.larksuite.com/docx/context-13556239 |\n"
        "| BH-003 | REQUIREMENT | AC-003 | Preserve existing endpoint behavior. | Unit coverage misses integration wiring. | Existing endpoint request. | MEDIUM | REUSED_EXISTING_COVERAGE | service-test/src/test/java/fprtckt/existing.feature#Scenario: existing behavior@bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb | https://traveloka.sg.larksuite.com/docx/context-13556239 |",
        1,
    )
    return document


class TestDocumentV12Test(unittest.TestCase):
    def test_generated_document_requires_reliability_artifact(self):
        errors = DOCUMENT.validate_document(valid_document())
        self.assertIn(
            "GENERATED and later stages require Generation Reliability evidence",
            errors,
        )

    def test_cli_accepts_generation_reliability_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            test_document_path = Path(directory) / "test-document.md"
            reliability_path = Path(directory) / "generation-reliability.json"
            test_document_path.write_text(valid_document(), encoding="utf-8")
            reliability_path.write_text(
                json.dumps(reliability_report()), encoding="utf-8"
            )
            self.assertEqual(
                0,
                DOCUMENT.main(
                    ["validate_test_document.py", str(test_document_path), str(reliability_path)]
                ),
            )

    def test_document_runs_reliability_confidence_cap(self):
        errors = DOCUMENT.validate_document(
            valid_document(),
            reliability=reliability_report("STATIC_ONLY", executability="HIGH"),
        )
        self.assertIn(
            "Reliability: STATIC_ONLY cannot support HIGH executability for TC-001",
            errors,
        )

    def test_non_executed_best_effort_requires_static_reliability(self):
        document = valid_document().replace(PASSED_PRE_CI, non_run_pre_ci(), 1)
        errors = DOCUMENT.validate_document(
            document, reliability=reliability_report("TARGETED_RUNTIME_PASS")
        )
        self.assertIn(
            "BEST_EFFORT + NOT_RUN requires Reliability verificationLevel STATIC_ONLY",
            errors,
        )

    def test_passed_rejects_arbitrary_runtime_evidence_token(self):
        invalid = PASSED_PRE_CI.replace(
            "https://github.com/traveloka/fpr-fprcoin/actions/runs/9999", "x", 1
        )
        errors = DOCUMENT.validate_document(
            valid_document().replace(PASSED_PRE_CI, invalid, 1),
            reliability=reliability_report(),
        )
        self.assertIn(
            "Targeted Pre-CI Verification PASSED Evidence must be durable https or sha256",
            errors,
        )

    def test_passed_accepts_sha256_runtime_evidence(self):
        sha_evidence = PASSED_PRE_CI.replace(
            "https://github.com/traveloka/fpr-fprcoin/actions/runs/9999",
            "sha256:" + "d" * 64,
            1,
        )
        self.assertEqual(
            [],
            DOCUMENT.validate_document(
                valid_document().replace(PASSED_PRE_CI, sha_evidence, 1),
                reliability=reliability_report(),
            ),
        )

    def test_shared_staging_pass_is_not_candidate_runtime_evidence(self):
        shared_staging = PASSED_PRE_CI.replace(
            "| BEST_EFFORT | FL_STG | PASSED | aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa |",
            "| BEST_EFFORT | SHARED_STG | PASSED | NOT_VERIFIED |",
            1,
        )
        self.assertEqual(
            [],
            DOCUMENT.validate_document(
                valid_document().replace(PASSED_PRE_CI, shared_staging, 1),
                reliability=reliability_report(
                    "STATIC_ONLY", executability="MEDIUM"
                ),
            ),
        )

    def test_non_executed_generation_rejects_formal_ci_reliability(self):
        document = valid_document().replace(PASSED_PRE_CI, non_run_pre_ci(), 1)
        errors = DOCUMENT.validate_document(
            document,
            reliability=reliability_report(
                "FORMAL_CI_PASS", executability="MEDIUM"
            ),
        )
        self.assertIn(
            "BEST_EFFORT + NOT_RUN requires Reliability verificationLevel STATIC_ONLY",
            errors,
        )

    def test_non_executed_fields_reject_case_insensitive_sentinels(self):
        replacements = {
            "Missing Conditions": ("LOCAL_PROXY_PORT_NOT_LISTENING", "none"),
            "Reason": ("candidate runtime unavailable", "unknown"),
            "Evidence": (
                "readiness-check:localhost-54325:not-listening",
                "not_available",
            ),
        }
        for field, (original, sentinel) in replacements.items():
            with self.subTest(field=field):
                document = valid_document().replace(
                    PASSED_PRE_CI, non_run_pre_ci().replace(original, sentinel, 1), 1
                )
                errors = DOCUMENT.validate_document(
                    document,
                    reliability=reliability_report(
                        "STATIC_ONLY", executability="MEDIUM"
                    ),
                )
                self.assertIn(
                    f"Targeted Pre-CI Verification NOT_RUN requires concrete {field}",
                    errors,
                )

    def test_skipped_rejects_prefixed_placeholder_evidence(self):
        for sentinel in ("NONE", "none", "N/A", "not_available", "UNKNOWN", " "):
            with self.subTest(sentinel=sentinel):
                skipped = skipped_pre_ci().replace(
                    "SUPERVISOR: worker-request:generate-test-attempt-1 |",
                    f"SUPERVISOR: {sentinel} |",
                    1,
                )
                errors = DOCUMENT.validate_document(
                    valid_document().replace(PASSED_PRE_CI, skipped, 1),
                    reliability=reliability_report(
                        "STATIC_ONLY", executability="MEDIUM"
                    ),
                )
                self.assertIn(
                    "Targeted Pre-CI Verification SKIPPED requires concrete Supervisor Evidence",
                    errors,
                )

    def test_skipped_requires_supervisor_evidence(self):
        skipped = skipped_pre_ci().replace(
            "SUPERVISOR: worker-request:generate-test-attempt-1",
            "worker-request:generate-test-attempt-1",
            1,
        )
        errors = DOCUMENT.validate_document(
            valid_document().replace(PASSED_PRE_CI, skipped, 1),
            reliability=reliability_report("STATIC_ONLY", executability="MEDIUM"),
        )
        self.assertIn(
            "Targeted Pre-CI Verification SKIPPED requires concrete Supervisor Evidence",
            errors,
        )

    def test_valid_v12_document_passes(self):
        self.assertEqual(
            [],
            DOCUMENT.validate_document(
                valid_document(), reliability=reliability_report()
            ),
        )

    def test_unit_test_cannot_close_service_intent(self):
        errors = DOCUMENT.validate_document(document_with_reused_unit_test())
        self.assertIn("REUSED_SERVICE_TEST requires SERVICE_TEST + FULL", errors)

    def test_every_declared_intent_has_exactly_one_disposition(self):
        document = valid_document().replace(
            "| TI-002 | AC-002 | P1 | IN_SCOPE | GENERATED_CASE | TC-002 | SERVICE_TEST | FULL | https://github.com/traveloka/fpr-fprcoin/pull/9991 | TESTGEN | NONE |\n",
            "",
            1,
        )
        errors = DOCUMENT.validate_document(document)
        self.assertIn(
            "Intent Disposition Ledger is missing declared Intent: TI-002",
            errors,
        )

    def test_reused_intent_does_not_require_a_test_plan_case(self):
        document = document_with_reused_unit_test().replace(
            "| UNIT_TEST | FULL |",
            "| SERVICE_TEST | FULL |",
            1,
        )
        self.assertEqual(
            [], DOCUMENT.validate_document(document, reliability=reliability_report())
        )

    def test_shared_requirement_does_not_assign_unmapped_behavior_risk(self):
        document = valid_document().replace(
            "| TI-002 | AC-002 | P1 |",
            "| TI-002 | AC-001, AC-002 | P1 |",
            1,
        ).replace(
            "| BH-002 | REQUIREMENT | AC-002 |",
            "| BH-002 | REQUIREMENT | AC-001 |",
            1,
        )
        self.assertEqual(
            [], DOCUMENT.validate_document(document, reliability=reliability_report())
        )

    def test_every_behavior_requires_an_exact_intent_assignment(self):
        document = valid_document().replace(
            "| BH-002 | REQUIREMENT | AC-002 | Accept a valid zero without an anomaly.",
            "| BH-003 | REQUIREMENT | AC-999 | Orphan reused behavior. | No ledger Intent owns this fault. | Existing endpoint request. | MEDIUM | REUSED_EXISTING_COVERAGE | service-test/orphan.feature#Scenario: orphan@cccccccccccccccccccccccccccccccccccccccc | https://traveloka.sg.larksuite.com/docx/context-13556239 |\n"
            "| BH-002 | REQUIREMENT | AC-002 | Accept a valid zero without an anomaly.",
            1,
        )
        errors = DOCUMENT.validate_document(document)
        self.assertIn(
            "Behavior and Risk Matrix BH-003 has no Intent assignment", errors
        )

    def test_reused_behavior_cannot_claim_a_generated_case_mapping(self):
        document = valid_document().replace(
            "| BH-002 | REQUIREMENT | AC-002 | Accept a valid zero without an anomaly.",
            "| BH-003 | REQUIREMENT | AC-999 | Wrong-layer reuse. | Reuse bypasses Service Test identity. | Existing endpoint request. | MEDIUM | REUSED_EXISTING_COVERAGE | TC-001 | https://traveloka.sg.larksuite.com/docx/context-13556239 |\n"
            "| BH-002 | REQUIREMENT | AC-002 | Accept a valid zero without an anomaly.",
            1,
        )
        errors = DOCUMENT.validate_document(document)
        self.assertIn(
            "Behavior and Risk Matrix BH-003 has no Intent assignment", errors
        )

    def test_generated_document_requires_targeted_pre_ci_outcome(self):
        document = valid_document().replace(PASSED_PRE_CI + "\n", "", 1)
        errors = DOCUMENT.validate_document(document)
        self.assertIn(
            "Generated Artifacts requires exactly one Targeted Pre-CI Verification table",
            errors,
        )

    def test_not_run_requires_concrete_missing_conditions(self):
        not_run = non_run_pre_ci().replace(
            "LOCAL_PROXY_PORT_NOT_LISTENING", "NONE", 1
        )
        errors = DOCUMENT.validate_document(
            valid_document().replace(PASSED_PRE_CI, not_run, 1)
        )
        self.assertIn(
            "Targeted Pre-CI Verification NOT_RUN requires concrete Missing Conditions",
            errors,
        )

    def test_not_run_requires_concrete_evidence(self):
        not_run = non_run_pre_ci().replace(
            "readiness-check:localhost-54325:not-listening", "NONE", 1
        )
        errors = DOCUMENT.validate_document(
            valid_document().replace(PASSED_PRE_CI, not_run, 1)
        )
        self.assertIn(
            "Targeted Pre-CI Verification NOT_RUN requires concrete Evidence",
            errors,
        )

    def test_not_run_requires_concrete_reason(self):
        not_run = non_run_pre_ci().replace(
            "candidate runtime unavailable", "NONE", 1
        )
        errors = DOCUMENT.validate_document(
            valid_document().replace(PASSED_PRE_CI, not_run, 1)
        )
        self.assertIn(
            "Targeted Pre-CI Verification NOT_RUN requires concrete Reason",
            errors,
        )

    def test_skipped_requires_supervisor_reason(self):
        skipped = PASSED_PRE_CI.replace(
            "| BEST_EFFORT | FL_STG | PASSED | aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | TC-001, TC-002 | NONE | targeted runtime verification passed | https://github.com/traveloka/fpr-fprcoin/actions/runs/9999 |",
            "| SKIP | AUTO | SKIPPED | aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | TC-001, TC-002 | SUPERVISOR_POLICY_SKIP | operator requested skip | worker-request:generate-test-attempt-1 |",
        )
        errors = DOCUMENT.validate_document(
            valid_document().replace(PASSED_PRE_CI, skipped, 1)
        )
        self.assertIn(
            "Targeted Pre-CI Verification SKIPPED requires a Supervisor reason",
            errors,
        )

    def test_skip_policy_requires_skipped_status(self):
        invalid = PASSED_PRE_CI.replace(
            "| BEST_EFFORT | FL_STG | PASSED |",
            "| SKIP | AUTO | PASSED |",
            1,
        )
        errors = DOCUMENT.validate_document(
            valid_document().replace(PASSED_PRE_CI, invalid, 1)
        )
        self.assertIn(
            "Targeted Pre-CI Verification SKIP policy requires SKIPPED status",
            errors,
        )

    def test_passed_requires_concrete_runtime_evidence(self):
        invalid = PASSED_PRE_CI.replace(
            "https://github.com/traveloka/fpr-fprcoin/actions/runs/9999",
            "NONE",
            1,
        )
        errors = DOCUMENT.validate_document(
            valid_document().replace(PASSED_PRE_CI, invalid, 1)
        )
        self.assertIn(
            "Targeted Pre-CI Verification PASSED requires concrete Evidence",
            errors,
        )

    def test_required_not_run_requires_blocking_generate_finding(self):
        errors = DOCUMENT.validate_document(
            valid_document().replace(PASSED_PRE_CI, non_run_pre_ci("REQUIRED"), 1)
        )
        self.assertIn(
            "Targeted Pre-CI Verification REQUIRED + NOT_RUN requires an "
            "OPEN BLOCKING Generate review finding",
            errors,
        )

    def test_required_skipped_requires_blocking_generate_finding(self):
        errors = DOCUMENT.validate_document(
            valid_document().replace(PASSED_PRE_CI, skipped_pre_ci("REQUIRED"), 1)
        )
        self.assertIn(
            "Targeted Pre-CI Verification REQUIRED + SKIPPED requires an "
            "OPEN BLOCKING Generate review finding",
            errors,
        )

    def test_targeted_runtime_reliability_requires_passed_pre_ci_evidence(self):
        parameters = inspect.signature(DOCUMENT.validate_document).parameters
        self.assertIn("reliability", parameters)
        reliability = reliability_report("TARGETED_RUNTIME_PASS", executability="HIGH")
        document = valid_document().replace(PASSED_PRE_CI, non_run_pre_ci(), 1)
        errors = DOCUMENT.validate_document(document, reliability=reliability)
        self.assertIn(
            "Reliability TARGETED_RUNTIME_PASS requires Targeted Pre-CI Status PASSED",
            errors,
        )

    def test_targeted_runtime_candidate_matches_reliability_target(self):
        reliability = reliability_report("TARGETED_RUNTIME_PASS", executability="HIGH")
        reliability["targetCommit"] = "b" * 40
        errors = DOCUMENT.validate_document(
            valid_document(), reliability=reliability
        )
        self.assertIn(
            "Targeted Pre-CI Candidate SHA must match Reliability targetCommit",
            errors,
        )


if __name__ == "__main__":
    unittest.main()
