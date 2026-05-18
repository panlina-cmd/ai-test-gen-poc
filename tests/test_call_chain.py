"""Tests for the Call Chain Tracer (tools/test_gen/call_chain.py).

Exercises the static-analysis paths that map a Controller handler method
to its one-hop service / feign / repository callees, against the same
mock Java repo used by the Code Analyzer tests.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools.test_gen.call_chain import (
    CallChainTracer,
    _extract_feign_target,
    _name_to_type_guess,
)

MOCK_REPO = (
    Path(__file__).resolve().parents[1]
    / "tools" / "test_gen" / "fixtures" / "mock_java_repo"
)
DOMAIN = {
    "code_paths": {
        "service_layer_glob": [
            "fpc-*/src/main/java/**/*Service.java",
            "fpc-*/src/main/java/**/*ServiceImpl.java",
        ],
        "feign_clients_glob": [
            "sdk/fpc-*/src/main/java/**/*Client.java",
        ],
        "repository_glob": [
            "fpc-*/src/main/java/**/*Mapper.java",
            "fpc-*/src/main/java/**/*Repository.java",
            "fpc-*/src/main/java/**/*Accessor.java",
        ],
    },
}


# ─────────────────────── trace_endpoint ───────────────────────


class TestTraceEndpoint:
    def test_finds_service_call_from_controller_handler(self):
        tracer = CallChainTracer(str(MOCK_REPO), DOMAIN)
        chain = tracer.trace_endpoint(
            "fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/controller/PricingController.java",
            "calculatePrice",
        )
        svc_classes = {c["class"] for c in chain["service_calls"]}
        svc_methods = {c["method"] for c in chain["service_calls"]}
        assert "PricingService" in svc_classes
        assert "calculate" in svc_methods

    def test_service_call_carries_source_file_and_snippet(self):
        tracer = CallChainTracer(str(MOCK_REPO), DOMAIN)
        chain = tracer.trace_endpoint(
            "fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/controller/PricingController.java",
            "calculatePrice",
        )
        # We index the *interface* (PricingService) by simple name, so the
        # snippet comes from the interface (empty body) or impl — the key
        # check is that we found *some* entry pointing at the right file.
        match = next(
            (c for c in chain["service_calls"] if c["method"] == "calculate"),
            None,
        )
        assert match is not None
        assert match["source_file"].endswith("PricingService.java") or match["source_file"].endswith("PricingServiceImpl.java")

    def test_multiple_methods_on_same_service_collapsed_distinctly(self):
        tracer = CallChainTracer(str(MOCK_REPO), DOMAIN)
        chain = tracer.trace_endpoint(
            "fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/controller/PricingController.java",
            "applyCampaign",
        )
        svc = chain["service_calls"]
        # Should pick up `pricingService.applyCampaign(request)` exactly once.
        applied = [c for c in svc if c["method"] == "applyCampaign"]
        assert len(applied) == 1

    def test_unknown_handler_returns_empty(self):
        tracer = CallChainTracer(str(MOCK_REPO), DOMAIN)
        chain = tracer.trace_endpoint(
            "fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/controller/PricingController.java",
            "doesNotExist",
        )
        assert chain == {
            "service_calls": [], "feign_calls": [], "repository_calls": [],
        }

    def test_unknown_controller_returns_empty(self):
        tracer = CallChainTracer(str(MOCK_REPO), DOMAIN)
        chain = tracer.trace_endpoint(
            "fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/controller/Missing.java",
            "anything",
        )
        assert chain == {
            "service_calls": [], "feign_calls": [], "repository_calls": [],
        }


# ─────────────────────── indexes ───────────────────────


class TestServiceIndex:
    def test_indexes_service_classes_by_simple_name(self):
        tracer = CallChainTracer(str(MOCK_REPO), DOMAIN)
        idx = tracer.service_index()
        assert "PricingService" in idx
        assert "PricingServiceImpl" in idx

    def test_service_methods_have_snippet(self):
        tracer = CallChainTracer(str(MOCK_REPO), DOMAIN)
        idx = tracer.service_index()
        impl = idx["PricingServiceImpl"]
        assert "calculate" in impl["methods"]
        snippet = impl["methods"]["calculate"]["snippet"]
        assert "featureControlClient.getThreshold" in snippet


class TestFeignIndex:
    def test_indexes_feign_clients_with_name(self):
        tracer = CallChainTracer(str(MOCK_REPO), DOMAIN)
        idx = tracer.feign_index()
        assert "FeatureControlClient" in idx
        assert idx["FeatureControlClient"]["target_service"] == "featureControlClient"

    def test_feign_classify_via_one_hop(self):
        """Service's call to a Feign client should surface when we trace
        through a controller that calls the service — but our tracer only
        looks one hop deep, so going Controller→Feign directly requires
        the Controller to have the client itself. Test the direct path.
        """
        # Build a synthetic controller body that calls the feign client
        # directly to validate the classification path.
        tracer = CallChainTracer(str(MOCK_REPO), DOMAIN)
        body = "double t = featureControlClient.getThreshold(\"k\");"
        types = {"featureControlClient": "FeatureControlClient"}
        bucket, entry = tracer._classify("FeatureControlClient", "getThreshold")
        assert bucket == "feign_calls"
        assert entry["class"] == "FeatureControlClient"
        assert entry["target_service"] == "featureControlClient"


class TestRepositoryIndex:
    def test_indexes_mappers(self):
        tracer = CallChainTracer(str(MOCK_REPO), DOMAIN)
        idx = tracer.repository_index()
        assert "PricingRuleMapper" in idx

    def test_repository_classify(self):
        tracer = CallChainTracer(str(MOCK_REPO), DOMAIN)
        bucket, entry = tracer._classify("PricingRuleMapper", "selectByRoute")
        assert bucket == "repository_calls"
        assert entry["class"] == "PricingRuleMapper"
        assert entry["method"] == "selectByRoute"


# ─────────────────────── helpers ───────────────────────


class TestFeignTargetExtraction:
    def test_literal_name(self):
        args = 'name = "myService", url = "${foo.url}"'
        assert _extract_feign_target(args, "") == "myService"

    def test_literal_value_alias(self):
        args = 'value = "anotherService"'
        assert _extract_feign_target(args, "") == "anotherService"

    def test_constant_reference_resolved_in_file(self):
        args = 'name = MyClient.FEIGN_NAME, configuration = X.class'
        content = '\nString FEIGN_NAME = "resolvedName";\n'
        assert _extract_feign_target(args, content) == "resolvedName"

    def test_constant_reference_unresolved_fallback(self):
        args = 'name = X.FEIGN_NAME'
        assert _extract_feign_target(args, "") == "X.FEIGN_NAME"

    def test_no_name(self):
        assert _extract_feign_target("", "") is None


class TestNameToTypeGuess:
    @pytest.mark.parametrize("receiver,expected", [
        ("pricingService", "PricingService"),
        ("featureControlClient", "FeatureControlClient"),
        ("pricingRuleMapper", "PricingRuleMapper"),
        ("userRepository", "UserRepository"),
        ("helperFoo", None),  # doesn't end in known suffix
        ("PricingService", None),  # already PascalCase, not a local
        ("x", None),  # too short / no suffix
        ("", None),
    ])
    def test_guesses(self, receiver, expected):
        assert _name_to_type_guess(receiver) == expected
