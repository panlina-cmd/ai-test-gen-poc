import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "SKILL.md"
GENERATION = ROOT / "references" / "generation-contract.md"
TEST_CONTRACT = ROOT / "references" / "test-contract.md"
DOCUMENT_CONTRACT = ROOT / "references" / "test-document-contract.md"
RETRIEVAL = ROOT / "references" / "test-knowledge-retrieval.md"
TEMPLATE = ROOT / "assets" / "test-document-template.md"
WIKI_TEMPLATE = ROOT / "assets" / "wiki-test-document-template.md"


class TestSkillKnowledgeContract(unittest.TestCase):
    def test_skill_allows_bounded_design_retrieval(self):
        text = SKILL.read_text(encoding="utf-8")
        self.assertIn("test-knowledge-retrieval.md", text)
        self.assertIn("During `DESIGN_TEST`", text)
        self.assertNotIn(
            "must not re-read Meegle, Lark, PRD, TDD, Knowledge Base sources",
            text,
        )

    def test_required_query_families_and_failure_policy_are_explicit(self):
        text = RETRIEVAL.read_text(encoding="utf-8")
        for family in ("QA_E2E_CASE", "BUSINESS_RULE", "TEST_PATTERN"):
            self.assertIn(family, text)
        self.assertIn("FAILURE_HISTORY", text)
        self.assertIn("NO_RELEVANT_KNOWLEDGE_FOUND", text)
        self.assertIn("P0", text)
        self.assertIn("NEEDS_INPUT", text)

    def test_contract_preserves_test_level_and_authority_boundaries(self):
        text = TEST_CONTRACT.read_text(encoding="utf-8")
        self.assertIn("QA E2E evidence never closes Service Test coverage", text)
        self.assertIn("SERVICE_TEST + FULL", text)
        self.assertIn("Current confirmed requirement", text)

    def test_generation_places_retrieval_after_preliminary_intents(self):
        text = GENERATION.read_text(encoding="utf-8")
        preliminary = text.index("preliminary Test Intent")
        retrieval = text.index("Test Knowledge Retrieval")
        self.assertLess(preliminary, retrieval)

    def test_document_contract_and_templates_name_canonical_tables(self):
        required_headers = (
            "Query ID | Family | Required For | Question | Status | Citation | Telemetry ID",
            "Knowledge ID | Type | Test Level | Query ID | Disposition | Derived Intents | Translation | Reason",
            "Intent ID | Risk | Query IDs | Lookup Status | Adopted Knowledge | Rejection Evidence",
        )
        for path in (DOCUMENT_CONTRACT, TEMPLATE, WIKI_TEMPLATE):
            text = path.read_text(encoding="utf-8")
            for header in required_headers:
                self.assertIn(header, text, str(path))


if __name__ == "__main__":
    unittest.main()
