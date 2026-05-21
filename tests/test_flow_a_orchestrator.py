"""Tests for Flow A orchestrator — uses mock GitHub + mock LLM."""
import os

os.environ["POC_FAKE_LLM"] = "1"
os.environ["POC_FAKE_GITHUB"] = "1"
os.environ["POC_FAKE_LARK_IM"] = "1"

import pytest
from tools.test_gen.flow_a.orchestrator import generate_spec, approve_spec, refine_spec
from tools.test_gen import github_client


@pytest.fixture(autouse=True)
def reset_github_client():
    """Reset the singleton between tests."""
    github_client._singleton = None
    yield
    github_client._singleton = None


@pytest.fixture
def domain_context():
    return {
        "service": "fprtckt",
        "api_base_paths": ["/api/pricing/"],
        "invariants": ["totalFare > 0 for valid requests"],
    }


@pytest.fixture
def pr_with_diff():
    gh = github_client.get_client()
    gh.seed_pr(
        pr_number=42,
        title="feat: add bundling pricing bulk",
        body="Implements calculateBundlingPricingBulk",
        branch="feat/bundling-pricing",
        diff="diff --git a/src/main/java/Pricing.java b/src/main/java/Pricing.java\n+public Response calculateBundlingPricingBulk(Request req) {",
        changed_files=[{
            "filename": "src/main/java/Pricing.java",
            "status": "modified",
            "patch": "+public Response calculateBundlingPricingBulk(Request req) {",
        }],
    )
    return 42


def test_generate_spec_creates_spec_file(pr_with_diff, domain_context):
    result = generate_spec(pr_number=42, domain_context=domain_context)
    assert result["spec_path"].endswith("spec.yaml")
    assert "pr-42" in result["spec_path"]
    assert result["spec"] is not None
    assert result["pr_comment_id"] is not None


def test_approve_spec_generates_feature(pr_with_diff, domain_context):
    # First generate spec
    generate_spec(pr_number=42, domain_context=domain_context)

    # Then approve it
    result = approve_spec(pr_number=42, domain_context=domain_context)
    assert result["feature_path"].endswith(".feature")
    assert result["files_committed"] >= 1  # at minimum the .feature file


def test_refine_spec_with_feedback(pr_with_diff, domain_context):
    # First generate spec
    generate_spec(pr_number=42, domain_context=domain_context)

    # Refine with feedback
    result = refine_spec(
        pr_number=42,
        feedback="Add more boundary test cases for negative amounts",
        domain_context=domain_context,
    )
    assert result["spec_path"].endswith("spec.yaml")
    assert result["spec"] is not None
