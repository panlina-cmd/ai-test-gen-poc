#!/usr/bin/env python3
"""Validate a clean Worker Session request without performing external writes."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
from typing import Any


REQUIRED = {
    "schema_version", "run_key", "request_id", "worker", "stage", "attempt",
    "skill", "target", "input_artifacts", "expected_outputs", "session_policy",
    "resume",
}
PRE_CI_POLICY_FIELD = "pre_ci_policy"
PRE_CI_POLICY_FIELDS = {"mode", "adapter", "skip_reason"}
PRE_CI_MODES = {"BEST_EFFORT", "REQUIRED", "SKIP"}
PRE_CI_ADAPTERS = {"AUTO", "FL_STG", "LOCAL_PROXY", "SHARED_STG"}
STAGE_CONTRACT = {
    "COLLECT_CONTEXT": {
        "worker": "CONTEXT",
        "skill": "fpr-build-context-bundle",
        "inputs": {"meegle_item"},
        "outputs": {"context_bundle", "context_handoff", "worker_result"},
    },
    "GENERATE_TEST": {
        "worker": "TESTGEN",
        "skill": "fpr-generate-service-test",
        "inputs": {"context_bundle", "context_handoff"},
        "outputs": {"test_document", "test_pr", "test_run_handoff", "worker_result"},
    },
    "EXECUTE_TEST": {
        "worker": "RUNNER",
        "skill": "fpr-run-service-test",
        "inputs": {"test_run_handoff", "test_pr"},
        "outputs": {"ci_run", "ci_report", "case_evidence", "worker_result"},
    },
    "EVALUATE": {
        "worker": "RUNNER",
        "skill": "fpr-run-service-test",
        "inputs": {"ci_run", "ci_report", "case_evidence"},
        "outputs": {"test_document", "evaluation", "worker_result"},
    },
}
ALLOWED_MUTATIONS = {
    "CREATE_DURABLE_ARTIFACT",
    "CREATE_TEST_PR",
    "UPDATE_TEST_PR",
    "TRIGGER_INTERNAL_CI",
    "UPDATE_TEST_DOCUMENT_BYTES",
}
STAGE_MUTATIONS = {
    "COLLECT_CONTEXT": {"CREATE_DURABLE_ARTIFACT"},
    "GENERATE_TEST": {
        "CREATE_DURABLE_ARTIFACT", "CREATE_TEST_PR", "UPDATE_TEST_PR",
        "UPDATE_TEST_DOCUMENT_BYTES",
    },
    "EXECUTE_TEST": {
        "CREATE_DURABLE_ARTIFACT", "UPDATE_TEST_PR", "TRIGGER_INTERNAL_CI",
        "UPDATE_TEST_DOCUMENT_BYTES",
    },
    "EVALUATE": {
        "CREATE_DURABLE_ARTIFACT", "UPDATE_TEST_PR", "TRIGGER_INTERNAL_CI",
        "UPDATE_TEST_DOCUMENT_BYTES",
    },
}


def _validate_pre_ci_policy(policy: Any, errors: list[str]) -> None:
    if not isinstance(policy, dict) or set(policy) != PRE_CI_POLICY_FIELDS:
        errors.append("pre_ci_policy must contain mode, adapter, and skip_reason")
        return
    mode = policy.get("mode")
    if mode not in PRE_CI_MODES:
        errors.append("pre_ci_policy.mode must be BEST_EFFORT, REQUIRED, or SKIP")
    adapter = policy.get("adapter")
    if adapter not in PRE_CI_ADAPTERS:
        errors.append(
            "pre_ci_policy.adapter must be AUTO, FL_STG, LOCAL_PROXY, or SHARED_STG"
        )
    skip_reason = policy.get("skip_reason")
    if mode == "SKIP":
        if not isinstance(skip_reason, str) or not skip_reason.strip():
            errors.append("pre_ci_policy.skip_reason is required for SKIP")
    elif skip_reason is not None:
        errors.append("pre_ci_policy.skip_reason must be null unless mode is SKIP")


def _validate_artifacts(values: Any, target_commit: str, errors: list[str]) -> None:
    if not isinstance(values, list) or not values:
        errors.append("input_artifacts must be a non-empty array")
        return
    for index, artifact in enumerate(values):
        prefix = f"input_artifacts[{index}]"
        fields = {"type", "uri", "sha256", "commit"}
        if not isinstance(artifact, dict) or set(artifact) != fields:
            errors.append(f"{prefix} must contain type, uri, sha256, and commit")
            continue
        if not isinstance(artifact.get("type"), str) or not artifact["type"].strip():
            errors.append(f"{prefix}.type must be non-empty")
        if not str(artifact.get("uri", "")).startswith("https://"):
            errors.append(f"{prefix}.uri must be a durable HTTPS URI")
        if not re.fullmatch(r"[a-f0-9]{64}", str(artifact.get("sha256", ""))):
            errors.append(f"{prefix}.sha256 must be a SHA-256")
        if artifact.get("commit") != target_commit:
            errors.append(f"{prefix}.commit must equal the target commit")


def validate_worker_request(data: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["worker request root must be an object"]
    stage = data.get("stage")
    expected_fields = REQUIRED | (
        {PRE_CI_POLICY_FIELD} if stage == "GENERATE_TEST" else set()
    )
    if set(data) != expected_fields:
        errors.append(f"worker request fields must be exactly {sorted(expected_fields)}")
    if data.get("schema_version") != "worker-request-v1":
        errors.append("schema_version must be worker-request-v1")
    if not re.fullmatch(r"[a-f0-9]{64}", str(data.get("run_key", ""))):
        errors.append("run_key must be a lowercase SHA-256")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,127}", str(data.get("request_id", ""))):
        errors.append("request_id must be a stable lowercase identifier")

    contract = STAGE_CONTRACT.get(stage)
    if contract is None:
        errors.append("stage is unsupported")
    else:
        if data.get("worker") != contract["worker"]:
            errors.append(f"worker {data.get('worker')!r} does not own stage {stage!r}")
        if data.get("skill") != contract["skill"]:
            errors.append(f"skill {data.get('skill')!r} does not own stage {stage!r}")
        outputs = data.get("expected_outputs")
        if not isinstance(outputs, list) or any(not isinstance(item, str) or not item for item in outputs):
            errors.append("expected_outputs must contain non-empty strings")
        else:
            for required in sorted(contract["outputs"] - set(outputs)):
                errors.append(f"expected_outputs requires {required}")

    if stage == "GENERATE_TEST":
        if PRE_CI_POLICY_FIELD not in data:
            errors.append("GENERATE_TEST requires pre_ci_policy")
        else:
            _validate_pre_ci_policy(data[PRE_CI_POLICY_FIELD], errors)
    elif PRE_CI_POLICY_FIELD in data:
        errors.append("pre_ci_policy is only allowed for GENERATE_TEST")

    attempt = data.get("attempt")
    if not isinstance(attempt, int) or isinstance(attempt, bool) or not 1 <= attempt <= 3:
        errors.append("attempt must be an integer from 1 to 3")

    target = data.get("target")
    target_commit = ""
    if not isinstance(target, dict) or set(target) != {"repository", "commit", "pr_url"}:
        errors.append("target must contain repository, commit, and optional pr_url")
    else:
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", str(target.get("repository", ""))):
            errors.append("target.repository must be owner/repository")
        target_commit = str(target.get("commit", ""))
        if not re.fullmatch(r"[a-f0-9]{40}", target_commit):
            errors.append("target.commit must be a full lowercase commit SHA")
        pr_url = target.get("pr_url")
        if pr_url is not None and not str(pr_url).startswith("https://github.com/"):
            errors.append("target.pr_url must be null or a GitHub URL")
    _validate_artifacts(data.get("input_artifacts"), target_commit, errors)
    if contract is not None and isinstance(data.get("input_artifacts"), list):
        artifact_types = {
            artifact_type for artifact in data["input_artifacts"]
            if isinstance(artifact, dict)
            for artifact_type in [artifact.get("type")]
            if isinstance(artifact_type, str)
        }
        for required in sorted(contract["inputs"] - artifact_types):
            errors.append(f"input_artifacts requires {required} for {stage}")

    policy = data.get("session_policy")
    policy_fields = {"clean_session", "pass_conversation", "allowed_mutations"}
    if not isinstance(policy, dict) or set(policy) != policy_fields:
        errors.append("session_policy must contain clean_session, pass_conversation, and allowed_mutations")
    else:
        if policy.get("clean_session") is not True:
            errors.append("session_policy.clean_session must be true")
        if policy.get("pass_conversation") is not False:
            errors.append("session_policy.pass_conversation must be false")
        mutations = policy.get("allowed_mutations")
        invalid_mutation = not isinstance(mutations, list) or any(
            not isinstance(item, str) or item not in ALLOWED_MUTATIONS for item in mutations
        )
        if invalid_mutation:
            errors.append("session_policy.allowed_mutations contains an external or unsupported mutation")
        elif stage in STAGE_MUTATIONS:
            disallowed = sorted(set(mutations) - STAGE_MUTATIONS[stage])
            if disallowed:
                errors.append(
                    f"session_policy.allowed_mutations {disallowed} are not allowed for {stage}"
                )

    resume = data.get("resume")
    if resume is not None:
        fields = {"resume_token", "expected_state"}
        if not isinstance(resume, dict) or set(resume) != fields:
            errors.append("resume must be null or contain resume_token and expected_state")
        elif any(not isinstance(resume.get(field), str) or not resume[field].strip() for field in fields):
            errors.append("resume fields must be non-empty strings")
    return errors


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: validate_worker_request.py <worker-request.json>", file=sys.stderr)
        return 2
    data = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    errors = validate_worker_request(data)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("Worker request is valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
