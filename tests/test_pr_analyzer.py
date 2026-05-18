"""Tests for tools/test_gen/pr_analyzer.analyze_pr."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from tools.test_gen import github_client, pr_analyzer
from tools.test_gen.pr_analyzer import (
    _collect_changed_paths,
    _first_lark_url,
    _map_files_to_apis,
    _trim_diff,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MOCK_REPO = PROJECT_ROOT / "tools" / "test_gen" / "fixtures" / "mock_java_repo"
MOCK_DOMAIN = {
    "service": "fprtckt",
    "domain": "pricing",
    "key_concepts": ["pricing", "calculate"],
    "invariants": [],
    "api_base_paths": ["/api/pricing"],
    "code_paths": {
        "repo_root": str(MOCK_REPO),
        "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
        "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
        "feature_tests_glob": "service-test/**/*.feature",
        "mapping_annotations": [
            "@RequestMapping", "@PostMapping", "@GetMapping", "@DeleteMapping",
        ],
        "service_layer_glob": [
            "fpc-*/src/main/java/**/*Service.java",
            "fpc-*/src/main/java/**/*ServiceImpl.java",
        ],
        "feign_clients_glob": ["sdk/fpc-*/src/main/java/**/*Client.java"],
        "repository_glob": ["fpc-*/src/main/java/**/*Mapper.java"],
    },
}


@pytest.fixture(autouse=True)
def force_mock_clients(monkeypatch):
    monkeypatch.setenv("POC_FAKE_GITHUB", "1")
    monkeypatch.setenv("POC_FAKE_LLM", "1")
    github_client.reset_for_tests()
    yield
    github_client.reset_for_tests()


# ─────────────────────── helpers ───────────────────────


class TestCollectChangedPaths:
    def test_union_files_api_and_diff(self):
        files = [{"filename": "src/A.java"}]
        diff = "diff --git a/src/B.java b/src/B.java\n@@\n+x\n"
        out = _collect_changed_paths(files, diff)
        assert out == {"src/A.java", "src/B.java"}

    def test_handles_missing_inputs(self):
        assert _collect_changed_paths([], "") == set()


class TestMapFilesToApis:
    def test_exact_suffix_match(self):
        apis = [{
            "path": "/api/pricing/calculate", "method": "POST",
            "handler_method": "calc",
            "source_file": "fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/controller/PricingController.java",
        }]
        changed = {"fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/controller/PricingController.java"}
        out = _map_files_to_apis(changed, apis)
        assert len(out) == 1
        assert out[0].path == "/api/pricing/calculate"

    def test_short_path_matches_via_suffix(self):
        apis = [{
            "path": "/x", "method": "GET", "handler_method": "h",
            "source_file": "deep/nested/X.java",
        }]
        out = _map_files_to_apis({"X.java"}, apis)
        assert len(out) == 1

    def test_no_match_returns_empty(self):
        apis = [{"path": "/x", "method": "GET", "handler_method": "h",
                 "source_file": "deep/X.java"}]
        assert _map_files_to_apis({"deep/Y.java"}, apis) == []

    def test_resolves_interface_to_controller_via_tracer(self):
        """API discovered at an interface file should still match when the
        PR changes the implementing Controller class, via CallChainTracer's
        implementations index.
        """
        from tools.test_gen.call_chain import CallChainTracer
        tracer = CallChainTracer(str(MOCK_REPO), MOCK_DOMAIN)
        apis = [{
            "path": "/api/pricing/calculate", "method": "POST",
            "handler_method": "calculatePrice",
            "source_file": "fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/api/PricingApi.java",
        }]
        changed = {"fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/controller/PricingController.java"}
        out = _map_files_to_apis(changed, apis, tracer)
        assert len(out) == 1
        assert out[0].path == "/api/pricing/calculate"


class TestFirstLarkUrl:
    def test_picks_wiki_url(self):
        body = "PRD: https://traveloka.sg.larksuite.com/wiki/RBB4w5jdLiVytEkWMJelj6xWgFZ for context"
        assert _first_lark_url(body) == "https://traveloka.sg.larksuite.com/wiki/RBB4w5jdLiVytEkWMJelj6xWgFZ"

    def test_picks_docx_url(self):
        body = "see https://x.larksuite.com/docx/abc-DEF_123 for spec"
        assert _first_lark_url(body) == "https://x.larksuite.com/docx/abc-DEF_123"

    def test_none_when_missing(self):
        assert _first_lark_url("plain PR body") is None


class TestTrimDiff:
    def test_passthrough_when_small(self):
        assert _trim_diff("abc", max_chars=100) == "abc"

    def test_truncates_with_marker(self):
        out = _trim_diff("x" * 1000, max_chars=100)
        assert out.startswith("x" * 100)
        assert "[diff truncated" in out


# ─────────────────────── analyze_pr ───────────────────────


class TestAnalyzePr:
    def _seed_pricing_pr(self, body: str = "") -> int:
        gh = github_client.get_client()
        gh.seed_pr(
            pr_number=101,
            title="Refactor pricing handler",
            body=body,
            branch="feat/pricing",
            head_sha="head101",
            base_sha="base101",
            changed_files=[{
                "filename": "fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/controller/PricingController.java",
                "status": "modified",
                "patch": "@@ -1 +1 @@\n-old\n+new\n",
            }],
            diff="diff --git a/fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/controller/PricingController.java b/fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/controller/PricingController.java\n@@\n-old\n+new\n",
        )
        return 101

    def test_returns_affected_apis(self):
        self._seed_pricing_pr()
        result = pr_analyzer.analyze_pr(
            pr_number=101, domain_context=MOCK_DOMAIN,
            project_root=PROJECT_ROOT,
        )
        paths = {a["path"] for a in result["affected_apis"]}
        # PricingController hosts /api/pricing/calculate, /api/pricing/campaign/apply, etc.
        assert "/api/pricing/calculate" in paths
        assert result["pr"]["number"] == 101
        assert result["pr"]["title"].startswith("Refactor")

    def test_call_chains_populated_for_affected_apis(self):
        self._seed_pricing_pr()
        result = pr_analyzer.analyze_pr(
            pr_number=101, domain_context=MOCK_DOMAIN,
            project_root=PROJECT_ROOT,
        )
        # /api/pricing/calculate's handler calls pricingService.calculate
        chain = result["call_chains"].get("/api/pricing/calculate")
        assert chain is not None
        svc = {(c["class"], c["method"]) for c in chain.get("service_calls", [])}
        assert ("PricingService", "calculate") in svc

    def test_no_prd_when_body_has_no_lark_url(self):
        self._seed_pricing_pr(body="No PRD here")
        result = pr_analyzer.analyze_pr(
            pr_number=101, domain_context=MOCK_DOMAIN,
            project_root=PROJECT_ROOT,
        )
        assert result["prd_url"] is None
        assert result["acs"] is None

    def test_extracts_prd_url_from_body(self):
        self._seed_pricing_pr(
            body="PRD https://traveloka.sg.larksuite.com/wiki/RBB4w5jdLiVytEkWMJelj6xWgFZ",
        )
        # Skip the PRD fetch path: lark_docs may try to resolve via fixture
        # mode. Set the env var.
        os.environ["POC_USE_FIXTURE_PRD"] = "1"
        try:
            result = pr_analyzer.analyze_pr(
                pr_number=101, domain_context=MOCK_DOMAIN,
                project_root=PROJECT_ROOT,
            )
        finally:
            os.environ.pop("POC_USE_FIXTURE_PRD", None)
        assert result["prd_url"] == "https://traveloka.sg.larksuite.com/wiki/RBB4w5jdLiVytEkWMJelj6xWgFZ"
        # acs come from the mock LLM fixture (extract step)
        assert result["acs"] is not None
        assert len(result["acs"]) > 0

    def test_unknown_pr_returns_error_payload(self):
        result = pr_analyzer.analyze_pr(
            pr_number=999999, domain_context=MOCK_DOMAIN,
            project_root=PROJECT_ROOT,
        )
        assert result["affected_apis"] == []
        assert any("get_pr failed" in e for e in result["errors"])

    def test_unrelated_changed_files_yield_no_affected_apis(self):
        gh = github_client.get_client()
        gh.seed_pr(
            pr_number=202,
            changed_files=[{"filename": "README.md", "status": "modified", "patch": ""}],
            diff="diff --git a/README.md b/README.md\n@@\n+docs\n",
        )
        result = pr_analyzer.analyze_pr(
            pr_number=202, domain_context=MOCK_DOMAIN,
            project_root=PROJECT_ROOT,
        )
        assert result["affected_apis"] == []
