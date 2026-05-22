"""Tests for YAML spec → Karate .feature conversion."""
import pytest
from tools.test_gen.flow_a.spec_to_karate import convert_spec_to_karate


SAMPLE_SPEC = {
    "meta": {
        "trigger": "pr_push",
        "mode": "feature",
        "service": "fprtckt",
        "generated_at": "2026-05-21T10:00:00Z",
        "business_requirement": {
            "requirement": "Calculate bundling pricing for RT trips",
            "acceptance_criteria": [
                "Returns correct total fare for 2-leg RT",
                "Rejects single-leg request with 400",
            ],
        },
    },
    "seeds": [
        {
            "id": "seed_calculate_bundling",
            "source": "wiremock://mapping-bundling-01",
            "method": "POST",
            "endpoint": "/api/pricing/calculateBundlingPricingBulk",
            "description": "2-leg RT bundling calculation",
            "request_body": '{"tripType":"RT","legs":[{"origin":"CGK","dest":"SIN"},{"origin":"SIN","dest":"CGK"}]}',
        }
    ],
    "scenarios": [
        {
            "name": "AC1 — Correct total fare for 2-leg RT",
            "intent": "verify_requirement",
            "steps": [
                {
                    "action": "call",
                    "method": "POST",
                    "endpoint": "/api/pricing/calculateBundlingPricingBulk",
                    "seed": "seed_calculate_bundling",
                    "mutations": [
                        {"path": "$.legs[0].origin", "value": "JKT"}
                    ],
                }
            ],
            "assertions": [
                {"type": "status", "expected": 200},
                {"type": "jsonpath", "path": "$.result.totalFare.amount", "expected": "> 0"},
            ],
        },
        {
            "name": "AC2 — Single-leg rejected",
            "intent": "error_handling",
            "steps": [
                {
                    "action": "call",
                    "method": "POST",
                    "endpoint": "/api/pricing/calculateBundlingPricingBulk",
                    "seed": "seed_calculate_bundling",
                    "mutations": [
                        {"path": "$.legs", "value": [{"origin": "CGK", "dest": "SIN"}]}
                    ],
                }
            ],
            "assertions": [
                {"type": "status", "expected": 400},
            ],
        },
    ],
}


def test_convert_produces_feature_file():
    result = convert_spec_to_karate(SAMPLE_SPEC, pr_number=123)
    assert "feature_file" in result
    content = result["feature_file"]["content"]
    assert "@fprtckt" in content
    assert "@ai-generated" in content
    assert "Feature:" in content
    assert "Scenario:" in content
    assert "calculateBundlingPricingBulk" in content


def test_convert_produces_data_files():
    result = convert_spec_to_karate(SAMPLE_SPEC, pr_number=123)
    assert "data_files" in result
    assert len(result["data_files"]) >= 1
    for df in result["data_files"]:
        assert "path" in df
        assert "content" in df
        assert df["path"].endswith(".json")


def test_convert_feature_path_follows_convention():
    result = convert_spec_to_karate(SAMPLE_SPEC, pr_number=123)
    path = result["feature_file"]["path"]
    assert "ai-generated/pr-123/" in path
    assert path.endswith(".feature")


def test_convert_applies_mutations_in_data():
    result = convert_spec_to_karate(SAMPLE_SPEC, pr_number=123)
    data_files = result["data_files"]
    # Should have separate request files for mutated scenarios + base seed
    assert len(data_files) >= 2


def test_convert_assertions_to_karate_match():
    result = convert_spec_to_karate(SAMPLE_SPEC, pr_number=123)
    content = result["feature_file"]["content"]
    assert "status 200" in content or "status 400" in content
    # Range assertions use "assert", exact values use "match"
    assert "match" in content or "assert" in content
