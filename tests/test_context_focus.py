"""Tests for tools/test_gen/context_focus.derive_focus_apis."""
from __future__ import annotations

import pytest

from tools.test_gen.context_focus import derive_focus_apis


APIS = [
    {"method": "POST", "path": "/api/pricing/calculate", "handler_method": "calculatePrice"},
    {"method": "POST", "path": "/api/campaign/apply", "handler_method": "applyCampaign"},
    {"method": "GET",  "path": "/api/rules/list", "handler_method": "listRules"},
    {"method": "POST", "path": "/api/agent-fare-protector", "handler_method": "upsertAgentFareProtector"},
    {"method": "GET",  "path": "/internal/health", "handler_method": "health"},
]


class TestDeriveFocusApis:
    def test_explicit_path_in_prd(self):
        prd = "We add safeguard to /api/pricing/calculate so markup capping works."
        out = derive_focus_apis(prd_text=prd, all_apis=APIS)
        assert "/api/pricing/calculate" in out

    def test_handler_name_match_via_domain_concept(self):
        prd = "PM wants tighter campaign rules and partial discount handling."
        out = derive_focus_apis(
            prd_text=prd, all_apis=APIS,
            domain_context={"key_concepts": ["campaign"]},
        )
        assert "/api/campaign/apply" in out

    def test_word_in_handler_method(self):
        prd = "Allow upsertAgentFareProtector to accept partial updates."
        out = derive_focus_apis(prd_text=prd, all_apis=APIS)
        assert "/api/agent-fare-protector" in out

    def test_max_keep_bounds_output(self):
        # PRD mentions everything by word.
        prd = "pricing campaign rules agent-fare-protector internal health"
        out = derive_focus_apis(
            prd_text=prd, all_apis=APIS,
            domain_context={"key_concepts": ["pricing", "campaign", "rules"]},
            max_keep=2,
        )
        assert len(out) == 2

    def test_empty_prd_returns_empty(self):
        assert derive_focus_apis(prd_text="", all_apis=APIS) == []

    def test_empty_inventory_returns_empty(self):
        assert derive_focus_apis(prd_text="pricing", all_apis=[]) == []

    def test_no_match_returns_empty_when_no_llm_fallback(self):
        prd = "Totally unrelated content about cats and dogs."
        out = derive_focus_apis(prd_text=prd, all_apis=APIS)
        assert out == []

    def test_llm_fallback_invoked_when_heuristic_finds_too_few(self):
        prd = "Unrelated content."
        calls: list[str] = []

        def fake_llm(prompt: str) -> list[str]:
            calls.append(prompt)
            return ["/api/pricing/calculate"]

        out = derive_focus_apis(
            prd_text=prd, all_apis=APIS,
            llm_callable=fake_llm, min_keep_before_llm=1,
        )
        assert calls, "LLM fallback should have been invoked"
        assert out == ["/api/pricing/calculate"]

    def test_llm_failure_is_swallowed(self):
        prd = "Totally unrelated content about cats and dogs."

        def boom(prompt: str) -> list[str]:
            raise RuntimeError("network down")

        out = derive_focus_apis(
            prd_text=prd, all_apis=APIS,
            llm_callable=boom, min_keep_before_llm=1,
        )
        # Heuristic returned [], LLM failed → still [].
        assert out == []

    def test_dedupe_preserves_order(self):
        prd = "/api/pricing/calculate again /api/pricing/calculate"
        out = derive_focus_apis(prd_text=prd, all_apis=APIS)
        # /api/pricing/calculate appears once in the result
        assert out.count("/api/pricing/calculate") == 1


class TestCodeAnalyzerFocusApis:
    """Verify code_analyzer.get_code_context(focus_apis=...) wiring."""

    def test_focus_apis_filters_returned_context(self):
        from pathlib import Path
        from tools.test_gen.code_analyzer import CodeAnalyzer
        repo = Path(__file__).resolve().parents[1] / "tools" / "test_gen" / "fixtures" / "mock_java_repo"
        ca = CodeAnalyzer(repo_path=str(repo), domain_context={
            "code_paths": {
                "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                "feature_tests_glob": "service-test/**/*.feature",
                "mapping_annotations": [
                    "@RequestMapping", "@PostMapping", "@GetMapping",
                    "@DeleteMapping",
                ],
            },
        })
        full = ca.get_code_context()
        focused = ca.get_code_context(focus_apis=["calculate"])
        assert len(full["apis"]) > len(focused["apis"])
        for a in focused["apis"]:
            assert "calculate" in a["path"]

    def test_focus_apis_none_returns_full(self):
        from pathlib import Path
        from tools.test_gen.code_analyzer import CodeAnalyzer
        repo = Path(__file__).resolve().parents[1] / "tools" / "test_gen" / "fixtures" / "mock_java_repo"
        ca = CodeAnalyzer(repo_path=str(repo), domain_context={
            "code_paths": {
                "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                "feature_tests_glob": "service-test/**/*.feature",
                "mapping_annotations": [
                    "@RequestMapping", "@PostMapping", "@GetMapping",
                    "@DeleteMapping",
                ],
            },
        })
        full = ca.get_code_context()
        assert len(full["apis"]) > 0
        # focus_apis=[] is treated as falsy => same as None.
        assert len(ca.get_code_context(focus_apis=[])["apis"]) == len(full["apis"])
