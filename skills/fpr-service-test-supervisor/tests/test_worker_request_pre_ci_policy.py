"""RED fixtures for Generate-stage Targeted Pre-CI policy validation."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import unittest


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


SKILL_DIR = Path(__file__).resolve().parents[1]
WORKER = load_module(
    "worker_request",
    SKILL_DIR / "scripts" / "validate_worker_request.py",
)
SCHEMA = json.loads(
    (SKILL_DIR / "assets" / "worker-request.schema.json").read_text(encoding="utf-8")
)


def generate_request_without_policy() -> dict:
    commit = "c" * 40
    return {
        "schema_version": "worker-request-v1",
        "run_key": "b" * 64,
        "request_id": "generate-test-attempt-1",
        "worker": "TESTGEN",
        "stage": "GENERATE_TEST",
        "attempt": 1,
        "skill": "fpr-generate-service-test",
        "target": {
            "repository": "traveloka/fpr-fprtckt",
            "commit": commit,
            "pr_url": "https://github.com/traveloka/fpr-fprtckt/pull/1",
        },
        "input_artifacts": [
            {
                "type": "context_bundle",
                "uri": "https://example.test/context-bundle.json",
                "sha256": "d" * 64,
                "commit": commit,
            },
            {
                "type": "context_handoff",
                "uri": "https://example.test/context-handoff.json",
                "sha256": "e" * 64,
                "commit": commit,
            },
        ],
        "expected_outputs": [
            "test_document",
            "test_pr",
            "test_run_handoff",
            "worker_result",
        ],
        "session_policy": {
            "clean_session": True,
            "pass_conversation": False,
            "allowed_mutations": ["CREATE_DURABLE_ARTIFACT", "CREATE_TEST_PR"],
        },
        "resume": None,
    }


def generate_request_with_policy(mode: str, skip_reason: str | None) -> dict:
    request = generate_request_without_policy()
    request["pre_ci_policy"] = {
        "mode": mode,
        "adapter": "AUTO",
        "skip_reason": skip_reason,
    }
    return request


class WorkerRequestPreCiPolicyTest(unittest.TestCase):
    def test_generate_request_requires_pre_ci_policy(self):
        errors = WORKER.validate_worker_request(generate_request_without_policy())
        self.assertIn("GENERATE_TEST requires pre_ci_policy", errors)

    def test_best_effort_auto_policy_is_valid_for_generate(self):
        errors = WORKER.validate_worker_request(
            generate_request_with_policy("BEST_EFFORT", None)
        )
        self.assertEqual([], errors)

    def test_required_auto_policy_is_valid_for_generate(self):
        errors = WORKER.validate_worker_request(
            generate_request_with_policy("REQUIRED", None)
        )
        self.assertEqual([], errors)

    def test_skip_requires_reason(self):
        request = generate_request_with_policy("SKIP", None)
        errors = WORKER.validate_worker_request(request)
        self.assertIn("pre_ci_policy.skip_reason is required for SKIP", errors)

    def test_skip_rejects_whitespace_only_reason(self):
        errors = WORKER.validate_worker_request(
            generate_request_with_policy("SKIP", " \t ")
        )
        self.assertIn("pre_ci_policy.skip_reason is required for SKIP", errors)

    def test_schema_skip_reason_requires_non_whitespace_character(self):
        skip_reason_schema = SCHEMA["properties"]["pre_ci_policy"]["allOf"][0]["then"][
            "properties"
        ]["skip_reason"]
        self.assertEqual(".*\\S.*", skip_reason_schema.get("pattern"))

    def test_best_effort_rejects_non_null_skip_reason(self):
        errors = WORKER.validate_worker_request(
            generate_request_with_policy("BEST_EFFORT", "not applicable")
        )
        self.assertIn(
            "pre_ci_policy.skip_reason must be null unless mode is SKIP", errors
        )

    def test_required_rejects_non_null_skip_reason(self):
        errors = WORKER.validate_worker_request(
            generate_request_with_policy("REQUIRED", "not applicable")
        )
        self.assertIn(
            "pre_ci_policy.skip_reason must be null unless mode is SKIP", errors
        )

    def test_skip_auto_policy_with_reason_is_valid_for_generate(self):
        errors = WORKER.validate_worker_request(
            generate_request_with_policy(
                "SKIP", "operator explicitly disabled Pre-CI for this run"
            )
        )
        self.assertEqual([], errors)

    def test_pre_ci_policy_is_rejected_outside_generate(self):
        request = generate_request_with_policy("BEST_EFFORT", None)
        request.update(
            {
                "request_id": "collect-context-attempt-1",
                "worker": "CONTEXT",
                "stage": "COLLECT_CONTEXT",
                "skill": "fpr-build-context-bundle",
                "input_artifacts": [
                    {
                        "type": "meegle_item",
                        "uri": "https://example.test/meegle-item",
                        "sha256": "f" * 64,
                        "commit": "c" * 40,
                    }
                ],
                "expected_outputs": [
                    "context_bundle", "context_handoff", "worker_result"
                ],
                "session_policy": {
                    "clean_session": True,
                    "pass_conversation": False,
                    "allowed_mutations": ["CREATE_DURABLE_ARTIFACT"],
                },
            }
        )
        errors = WORKER.validate_worker_request(request)
        self.assertIn("pre_ci_policy is only allowed for GENERATE_TEST", errors)


if __name__ == "__main__":
    unittest.main()
