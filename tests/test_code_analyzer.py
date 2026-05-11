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
