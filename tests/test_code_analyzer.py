"""Tests for the Code Analyzer module."""
from __future__ import annotations

from pathlib import Path

import pytest

from tools.test_gen.code_analyzer import CodeAnalyzer

MOCK_REPO = Path(__file__).resolve().parents[1] / "tools" / "test_gen" / "fixtures" / "mock_java_repo"


class TestApiDiscovery:
    def test_discovers_endpoints_from_api_interface(self):
        analyzer = CodeAnalyzer(
            repo_path=str(MOCK_REPO),
            domain_context={
                "code_paths": {
                    "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                    "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                    "mapping_annotations": [
                        "@RequestMapping", "@PostMapping", "@GetMapping",
                        "@PutMapping", "@DeleteMapping", "@PatchMapping",
                    ],
                }
            },
        )
        apis = analyzer.discover_apis()
        paths = {a["path"] for a in apis}
        assert "/api/pricing/calculate" in paths
        assert "/api/pricing/campaign/apply" in paths
        assert "/api/pricing/rules" in paths
        assert "/api/pricing/cache/{key}" in paths

    def test_extracts_http_methods(self):
        analyzer = CodeAnalyzer(
            repo_path=str(MOCK_REPO),
            domain_context={
                "code_paths": {
                    "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                    "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                    "mapping_annotations": [
                        "@RequestMapping", "@PostMapping", "@GetMapping",
                        "@PutMapping", "@DeleteMapping", "@PatchMapping",
                    ],
                }
            },
        )
        apis = analyzer.discover_apis()
        by_path = {a["path"]: a for a in apis}
        assert by_path["/api/pricing/calculate"]["method"] == "POST"
        assert by_path["/api/pricing/rules"]["method"] == "GET"
        assert by_path["/api/pricing/cache/{key}"]["method"] == "DELETE"

    def test_empty_repo_returns_empty_list(self, tmp_path):
        analyzer = CodeAnalyzer(
            repo_path=str(tmp_path),
            domain_context={"code_paths": {
                "api_interfaces_glob": "**/*Api.java",
                "controllers_glob": "**/*Controller.java",
                "mapping_annotations": ["@PostMapping"],
            }},
        )
        assert analyzer.discover_apis() == []


class TestCoverageMapping:
    def test_maps_feature_scenarios_to_api_paths(self):
        analyzer = CodeAnalyzer(
            repo_path=str(MOCK_REPO),
            domain_context={"code_paths": {
                "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                "feature_tests_glob": "service-test/**/*.feature",
                "mapping_annotations": [
                    "@RequestMapping", "@PostMapping", "@GetMapping",
                    "@PutMapping", "@DeleteMapping", "@PatchMapping",
                ],
            }},
        )
        coverage = analyzer.map_coverage()
        tested_paths = {c["api_path"] for c in coverage}
        assert "/api/pricing/calculate" in tested_paths

    def test_extracts_scenario_names(self):
        analyzer = CodeAnalyzer(
            repo_path=str(MOCK_REPO),
            domain_context={"code_paths": {
                "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                "feature_tests_glob": "service-test/**/*.feature",
                "mapping_annotations": [
                    "@RequestMapping", "@PostMapping", "@GetMapping",
                    "@PutMapping", "@DeleteMapping", "@PatchMapping",
                ],
            }},
        )
        coverage = analyzer.map_coverage()
        calc_entry = [c for c in coverage if c["api_path"] == "/api/pricing/calculate"]
        assert len(calc_entry) == 1
        scenario_names = [s["name"] for s in calc_entry[0]["scenarios"]]
        assert "Calculate price for OW domestic flight" in scenario_names
        assert "Calculate price with invalid currency" in scenario_names

    def test_ignores_reusable_scenarios(self):
        analyzer = CodeAnalyzer(
            repo_path=str(MOCK_REPO),
            domain_context={"code_paths": {
                "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                "feature_tests_glob": "service-test/**/*.feature",
                "mapping_annotations": [
                    "@RequestMapping", "@PostMapping", "@GetMapping",
                    "@PutMapping", "@DeleteMapping", "@PatchMapping",
                ],
            }},
        )
        coverage = analyzer.map_coverage()
        all_scenario_names = []
        for c in coverage:
            all_scenario_names.extend(s["name"] for s in c["scenarios"])
        assert "Assert calculate returns 200" not in all_scenario_names


class TestGapReport:
    def _make_analyzer(self):
        return CodeAnalyzer(
            repo_path=str(MOCK_REPO),
            domain_context={"code_paths": {
                "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                "feature_tests_glob": "service-test/**/*.feature",
                "mapping_annotations": [
                    "@RequestMapping", "@PostMapping", "@GetMapping",
                    "@PutMapping", "@DeleteMapping", "@PatchMapping",
                ],
            }},
        )

    def test_gap_report_structure(self):
        analyzer = self._make_analyzer()
        report = analyzer.generate_gap_report()
        assert "total_apis" in report
        assert "tested_apis" in report
        assert "untested_apis" in report
        assert "overall_coverage" in report
        assert "gaps" in report
        assert isinstance(report["gaps"], list)

    def test_identifies_untested_apis(self):
        analyzer = self._make_analyzer()
        report = analyzer.generate_gap_report()
        gap_paths = {g["path"] for g in report["gaps"]}
        assert "/api/pricing/campaign/apply" in gap_paths
        assert "/api/pricing/rules" in gap_paths
        assert "/api/pricing/cache/{key}" in gap_paths

    def test_tested_api_not_in_gaps(self):
        analyzer = self._make_analyzer()
        report = analyzer.generate_gap_report()
        gap_paths = {g["path"] for g in report["gaps"]}
        assert "/api/pricing/calculate" not in gap_paths

    def test_coverage_percentage(self):
        analyzer = self._make_analyzer()
        report = analyzer.generate_gap_report()
        assert report["total_apis"] == 4
        assert report["tested_apis"] == 1
        assert report["untested_apis"] == 3
        assert report["overall_coverage"] == "25%"


class TestAnalyzeBotCommand:
    def test_parse_analyze_command(self):
        from tools.test_gen.lark_bot import parse_command
        cmd = parse_command("@_user_1 analyze", "ou_bot_123")
        assert cmd.name == "analyze"
        assert cmd.args == []

    def test_parse_testgen_analyze_command(self):
        from tools.test_gen.lark_bot import parse_command
        cmd = parse_command("@_user_1 testgen analyze", "ou_bot_123")
        assert cmd.name == "analyze"
        assert cmd.args == []


class TestEnhancedExtraction:
    def test_render_prompt_with_code_includes_api_context(self):
        from tools.test_gen.ac_extractor import render_prompt_with_code

        doc = {"title": "Test PRD", "raw_text": "Implement pricing API", "url": "http://example.com"}
        domain_ctx = {
            "domain": "Flight pricing",
            "service": "fprtckt",
            "key_concepts": ["fare", "tax"],
            "invariants": ["fare > 0"],
            "api_base_paths": ["/api/pricing/"],
        }
        code_ctx = {
            "apis": [
                {"method": "POST", "path": "/api/pricing/calculate", "handler_method": "calculatePrice", "source_file": "PricingApi.java"},
            ],
            "coverage": [
                {"api_path": "/api/pricing/calculate", "scenario_count": 2, "scenarios": [{"name": "happy path"}]},
            ],
            "gaps": [
                {"method": "POST", "path": "/api/campaign/apply", "handler_method": "applyCampaign"},
            ],
        }

        prompt = render_prompt_with_code(doc, domain_ctx, code_ctx)
        assert "CODE CONTEXT" in prompt
        assert "/api/pricing/calculate" in prompt
        assert "/api/campaign/apply" in prompt
        assert "ZERO tests" in prompt
        assert "code_analysis" in prompt

    def test_code_context_from_analyzer(self):
        analyzer = CodeAnalyzer(
            repo_path=str(MOCK_REPO),
            domain_context={"code_paths": {
                "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                "feature_tests_glob": "service-test/**/*.feature",
                "mapping_annotations": [
                    "@RequestMapping", "@PostMapping", "@GetMapping",
                    "@PutMapping", "@DeleteMapping", "@PatchMapping",
                ],
            }},
        )
        ctx = analyzer.get_code_context()
        assert "apis" in ctx
        assert "coverage" in ctx
        assert "gaps" in ctx
        assert len(ctx["apis"]) == 4
        assert len(ctx["gaps"]) == 3
