"""Contract tests for TestGen knowledge retrieval evidence."""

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
    "test_document_knowledge_validator",
    SKILL_DIR / "scripts" / "validate_test_document.py",
)


def knowledge_section(
    qa_status: str = "HIT",
    qa_citation: str = "https://knowledge.example/qa/direct-fare",
    qa_telemetry: str = "kb-query:qa-001",
    qa_translation: str = "TRANSLATED",
    qa_disposition: str = "ADAPTED",
    qa_derived: str = "TI-001",
    qa_reason: str = "Converted the E2E route risk into a service-observable response oracle.",
) -> str:
    return f"""## Test Plan

### Test Knowledge Queries

| Query ID | Family | Required For | Question | Status | Citation | Telemetry ID |
|---|---|---|---|---|---|---|
| KQ-001 | QA_E2E_CASE | TI-001 | Which Direct Fare E2E cases expose route-selection risk? | {qa_status} | {qa_citation} | {qa_telemetry} |
| KQ-002 | BUSINESS_RULE | TI-001 | Which current rule defines the Direct Fare result? | NO_RELEVANT_KNOWLEDGE_FOUND | NONE | kb-query:rule-001 |
| KQ-003 | TEST_PATTERN | TI-001 | Which service-test pattern observes the result? | NO_RELEVANT_KNOWLEDGE_FOUND | NONE | kb-query:pattern-001 |

### Knowledge Disposition Ledger

| Knowledge ID | Type | Test Level | Query ID | Disposition | Derived Intents | Translation | Reason |
|---|---|---|---|---|---|---|---|
| KN-001 | QA_E2E_CASE | E2E | KQ-001 | {qa_disposition} | {qa_derived} | {qa_translation} | {qa_reason} |

### Knowledge Intent Matrix

| Intent ID | Risk | Query IDs | Lookup Status | Adopted Knowledge | Rejection Evidence |
|---|---|---|---|---|---|
| TI-001 | P0 | KQ-001, KQ-002, KQ-003 | COMPLETE | KN-001 | NONE |

### Intent Disposition Ledger

| Intent ID | Requirement IDs | Risk | Scope | Disposition | Mapping | Coverage Layer | Equivalence | Evidence | Owner | Unblock Condition |
|---|---|---|---|---|---|---|---|---|---|---|
| TI-001 | AC-001 | P0 | IN_SCOPE | GENERATED_CASE | TC-001 | SERVICE_TEST | FULL | https://github.com/traveloka/fpr-fprtckt/pull/1 | TESTGEN | NONE |

### Test Suite Adequacy

| Intent ID | Business Outcome | Fault Hypothesis | Service Case | Oracle Strength | Fault Injection | Verdict |
|---|---|---|---|---|---|---|
| TI-001 | Return the eligible Direct Fare result. | Route selection drops the eligible fare. | TC-001 | SPECIFIC | REMOVE_BRANCH:directFare.route | EXECUTABLE |
"""


class TestKnowledgeEvidence(unittest.TestCase):
    def validate(self, section: str):
        self.assertTrue(hasattr(DOCUMENT, "validate_test_knowledge"))
        return DOCUMENT.validate_test_knowledge(section)

    def test_complete_p0_knowledge_evidence_passes(self):
        self.assertEqual([], self.validate(knowledge_section()))

    def test_p0_requires_all_three_query_families(self):
        section = knowledge_section().replace(
            "| KQ-003 | TEST_PATTERN | TI-001 | Which service-test pattern observes the result? | NO_RELEVANT_KNOWLEDGE_FOUND | NONE | kb-query:pattern-001 |\n",
            "",
        )
        self.assertIn(
            "P0 Intent TI-001 is missing required knowledge family: TEST_PATTERN",
            self.validate(section),
        )

    def test_unavailable_required_p0_query_blocks(self):
        section = knowledge_section().replace(
            "| NO_RELEVANT_KNOWLEDGE_FOUND | NONE | kb-query:rule-001 |",
            "| UNAVAILABLE | NONE | kb-query:rule-001 |",
        )
        self.assertIn(
            "P0 Intent TI-001 has unavailable required knowledge query KQ-002",
            self.validate(section),
        )

    def test_unavailable_failure_history_is_optional(self):
        section = knowledge_section().replace(
            "| KQ-003 | TEST_PATTERN | TI-001 | Which service-test pattern observes the result? | NO_RELEVANT_KNOWLEDGE_FOUND | NONE | kb-query:pattern-001 |",
            "| KQ-003 | TEST_PATTERN | TI-001 | Which service-test pattern observes the result? | NO_RELEVANT_KNOWLEDGE_FOUND | NONE | kb-query:pattern-001 |\n"
            "| KQ-004 | FAILURE_HISTORY | TI-001 | Which historical defects affected Direct Fare? | UNAVAILABLE | NONE | kb-query:defect-001 |",
        ).replace(
            "| TI-001 | P0 | KQ-001, KQ-002, KQ-003 |",
            "| TI-001 | P0 | KQ-001, KQ-002, KQ-003, KQ-004 |",
        )
        self.assertEqual([], self.validate(section))

    def test_hit_requires_citation_and_telemetry(self):
        errors = self.validate(
            knowledge_section(qa_citation="NONE", qa_telemetry="NONE")
        )
        self.assertIn("HIT query KQ-001 requires a concrete citation", errors)
        self.assertIn("HIT query KQ-001 requires a telemetry ID", errors)

    def test_rejected_knowledge_has_no_intent_and_requires_reason(self):
        errors = self.validate(
            knowledge_section(
                qa_disposition="REJECTED_IRRELEVANT",
                qa_derived="TI-001",
                qa_translation="NOT_APPLICABLE",
                qa_reason="NONE",
            )
        )
        self.assertIn("Rejected knowledge KN-001 must not derive an Intent", errors)
        self.assertIn("Rejected knowledge KN-001 requires a concrete reason", errors)

    def test_qa_e2e_cannot_claim_service_test_equivalence(self):
        section = knowledge_section().replace(
            "| KN-001 | QA_E2E_CASE | E2E |",
            "| KN-001 | QA_E2E_CASE | SERVICE_TEST |",
        )
        self.assertIn(
            "QA E2E knowledge KN-001 must retain Test Level E2E",
            self.validate(section),
        )

    def test_translated_qa_requires_strong_service_oracle(self):
        section = knowledge_section().replace("| TC-001 | SPECIFIC |", "| TC-001 | WEAK |")
        self.assertIn(
            "Translated QA E2E knowledge KN-001 requires a P0/P1 Intent with SPECIFIC or RELATIONAL oracle",
            self.validate(section),
        )

    def test_integrated_validator_requires_knowledge_tables_at_planned_stage(self):
        test_document = (
            SKILL_DIR / "examples" / "test-document-13556239.md"
        ).read_text(encoding="utf-8")
        start = test_document.index("### Test Knowledge Queries")
        end = test_document.index("### Behavior and Risk Matrix")
        errors = DOCUMENT.validate_document(test_document[:start] + test_document[end:])
        self.assertIn(
            "Test Plan requires exactly one Test Knowledge Queries table with the canonical header",
            errors,
        )


if __name__ == "__main__":
    unittest.main()
