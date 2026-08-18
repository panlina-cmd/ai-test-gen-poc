"""Business-outcome and fault-hypothesis adequacy tests."""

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
DOCUMENT = load_module(
    "test_document_adequacy_validator",
    SKILL_DIR / "scripts" / "validate_test_document.py",
)
FIXTURES = load_module(
    "test_document_v12_fixtures",
    Path(__file__).with_name("test_test_document_v12.py"),
)


class TestSuiteAdequacyTest(unittest.TestCase):
    def validate(self, document: str):
        self.assertTrue(
            hasattr(DOCUMENT, "validate_test_suite_adequacy"),
            "validate_test_suite_adequacy must exist",
        )
        return DOCUMENT.validate_test_suite_adequacy(document)

    def test_complete_p0_outcomes_and_faults_are_sufficient(self):
        errors, verdict = self.validate(FIXTURES.valid_document())
        self.assertEqual([], errors)
        self.assertEqual("SUFFICIENT", verdict)

    def test_p0_rejects_weak_oracle(self):
        document = FIXTURES.valid_document().replace(
            "| TC-001 | SPECIFIC |", "| TC-001 | WEAK |", 1
        )
        errors, verdict = self.validate(document)
        self.assertIn("P0 Intent TI-001 requires SPECIFIC or RELATIONAL oracle", errors)
        self.assertEqual("INSUFFICIENT", verdict)

    def test_every_row_requires_bounded_fault_injection(self):
        document = FIXTURES.valid_document().replace(
            "DISABLE_PATH:safeguard.observer", "random mutation everywhere", 1
        )
        errors, verdict = self.validate(document)
        self.assertIn(
            "Test Suite Adequacy Intent TI-001 requires bounded Fault Injection",
            errors,
        )
        self.assertEqual("INSUFFICIENT", verdict)

    def test_missing_p0_outcome_is_insufficient_regardless_of_other_rows(self):
        document = FIXTURES.valid_document().replace(
            "| TI-001 | Preserve the business result while reporting a mismatch. | Safeguard observation changes the result. | TC-001 | SPECIFIC | DISABLE_PATH:safeguard.observer | EXECUTABLE |\n",
            "",
            1,
        )
        document = document.replace(
            "| TI-002 | Accept a valid zero without an anomaly.",
            "| TI-002 | Alternate zero outcome. | Alternate zero fault. | TC-002 | RELATIONAL | REMOVE_GUARD:zero.normalization | EXECUTABLE |\n"
            "| TI-002 | Accept a valid zero without an anomaly.",
            1,
        )
        errors, verdict = self.validate(document)
        self.assertIn("P0 Intent TI-001 has no Test Suite Adequacy row", errors)
        self.assertEqual("INSUFFICIENT", verdict)

    def test_one_case_may_cover_distinct_bounded_fault_hypotheses(self):
        document = FIXTURES.valid_document().replace(
            "| TI-001 | Preserve the business result while reporting a mismatch. | Safeguard observation changes the result. | TC-001 | SPECIFIC | DISABLE_PATH:safeguard.observer | EXECUTABLE |",
            "| TI-001 | Preserve the business result while reporting a mismatch. | Safeguard observation changes the result. | TC-001 | SPECIFIC | DISABLE_PATH:safeguard.observer | EXECUTABLE |\n"
            "| TI-001 | Request isolation is preserved. | Context leaks across requests. | TC-001 | RELATIONAL | DROP_CLEANUP:request.context | EXECUTABLE |",
            1,
        )
        document = document.replace(
            "| BH-002 | REQUIREMENT | AC-002 | Accept a valid zero without an anomaly.",
            "| BH-003 | REQUIREMENT | AC-001 | Request isolation is preserved. | Context leaks across requests. | Repeated request. | HIGH | PLANNED_CASE | TC-001 | https://traveloka.sg.larksuite.com/docx/context-13556239 |\n"
            "| BH-002 | REQUIREMENT | AC-002 | Accept a valid zero without an anomaly.",
            1,
        )
        errors, verdict = self.validate(document)
        self.assertEqual([], errors)
        self.assertEqual("SUFFICIENT", verdict)

    def test_missing_one_of_two_assigned_p0_behavior_pairs_is_insufficient(self):
        document = FIXTURES.valid_document().replace(
            "| BH-002 | REQUIREMENT | AC-002 | Accept a valid zero without an anomaly.",
            "| BH-003 | REQUIREMENT | AC-001 | Request isolation is preserved. | Context leaks across requests. | Repeated request. | HIGH | PLANNED_CASE | TC-001 | https://traveloka.sg.larksuite.com/docx/context-13556239 |\n"
            "| BH-002 | REQUIREMENT | AC-002 | Accept a valid zero without an anomaly.",
            1,
        )
        errors, verdict = self.validate(document)
        self.assertIn(
            "P0 adequacy is missing Behavior outcome/fault for TI-001: "
            "Request isolation is preserved. / Context leaks across requests.",
            errors,
        )
        self.assertEqual("INSUFFICIENT", verdict)

    def test_service_case_comparison_is_exact_not_substring(self):
        document = FIXTURES.valid_document().replace(
            "| TC-001 | SPECIFIC |", "| TC-00 | SPECIFIC |", 1
        )
        errors, verdict = self.validate(document)
        self.assertIn(
            "P0 Intent TI-001 Service Case must exactly match disposition Mapping",
            errors,
        )
        self.assertEqual("INSUFFICIENT", verdict)

    def test_needs_input_uses_blocked_gap_grammar_and_exact_service_case(self):
        document = FIXTURES.valid_document().replace(
            "| TI-001 | AC-001 | P0 | IN_SCOPE | GENERATED_CASE | TC-001 | SERVICE_TEST | FULL | https://github.com/traveloka/fpr-fprcoin/pull/9991 | TESTGEN | NONE |",
            "| TI-001 | AC-001 | P0 | IN_SCOPE | BLOCKED_CASE | TC-001 | NONE | NONE | https://github.com/traveloka/fpr-fprcoin/pull/9991 | DEV | owner must provide fixture |",
            1,
        ).replace(
            "| TC-001 | SPECIFIC | DISABLE_PATH:safeguard.observer | EXECUTABLE |",
            "| TC-001 | SPECIFIC | BLOCKED:GAP-1 | NEEDS_INPUT |",
            1,
        )
        errors, verdict = self.validate(document)
        self.assertEqual([], errors)
        self.assertEqual("SUFFICIENT", verdict)

    def test_extensible_bounded_operation_is_accepted(self):
        for fault_injection in (
            "ALTER_COMPARATOR:fare.selection",
            "ALTER_COMPARATOR:path/to/merger",
        ):
            with self.subTest(fault_injection=fault_injection):
                document = FIXTURES.valid_document().replace(
                    "DISABLE_PATH:safeguard.observer", fault_injection, 1
                )
                errors, verdict = self.validate(document)
                self.assertEqual([], errors)
                self.assertEqual("SUFFICIENT", verdict)

    def test_fault_injection_target_requires_alphanumeric_character(self):
        for fault_injection in (
            "ALTER_COMPARATOR:/",
            "ALTER_COMPARATOR:////",
            "ALTER_COMPARATOR:...",
            "ALTER_COMPARATOR:::",
            "ALTER_COMPARATOR:---",
        ):
            with self.subTest(fault_injection=fault_injection):
                document = FIXTURES.valid_document().replace(
                    "DISABLE_PATH:safeguard.observer", fault_injection, 1
                )
                errors, verdict = self.validate(document)
                self.assertIn(
                    "Test Suite Adequacy Intent TI-001 requires bounded Fault Injection",
                    errors,
                )
                self.assertEqual("INSUFFICIENT", verdict)

    def test_vague_operation_or_target_is_rejected_case_insensitively(self):
        for fault_injection in (
            "RANDOM:fare.selection",
            "MUTATE_ANYTHING:fare.selection",
            "ALTER_COMPARATOR:fare/everywhere",
            "ALTER_COMPARATOR:UNBOUNDED",
            "ALTER_COMPARATOR:fare_any",
        ):
            with self.subTest(fault_injection=fault_injection):
                document = FIXTURES.valid_document().replace(
                    "DISABLE_PATH:safeguard.observer", fault_injection, 1
                )
                errors, verdict = self.validate(document)
                self.assertIn(
                    "Test Suite Adequacy Intent TI-001 requires bounded Fault Injection",
                    errors,
                )
                self.assertEqual("INSUFFICIENT", verdict)


if __name__ == "__main__":
    unittest.main()
