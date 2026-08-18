#!/usr/bin/env python3
"""Validate one publication-free result returned by a workflow Worker."""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any


REQUIRED = {
    "schema_version", "run_key", "request_id", "session_id", "worker_request_sha256",
    "worker", "stage", "result", "attempt", "started_at",
    "finished_at", "input_bindings", "output_artifacts", "evidence_links",
    "failure", "owner", "next_action", "publication_claims",
}
STAGE_WORKER = {
    "COLLECT_CONTEXT": "CONTEXT",
    "GENERATE_TEST": "TESTGEN",
    "EXECUTE_TEST": "RUNNER",
    "EVALUATE": "RUNNER",
}
ALLOWED_RESULTS = {
    "COLLECT_CONTEXT": {"CONTEXT_READY", "NEEDS_INPUT", "FAILED"},
    "GENERATE_TEST": {"TEST_GENERATED", "NEEDS_INPUT", "FAILED"},
    "EXECUTE_TEST": {"TEST_EXECUTED", "NEEDS_INPUT", "FAILED"},
    "EVALUATE": {"EVALUATION_PASSED", "EVALUATION_FAILED", "NEEDS_REGENERATION", "NEEDS_INPUT", "FAILED"},
}
REQUIRED_ARTIFACTS = {
    ("COLLECT_CONTEXT", "CONTEXT_READY"): {"context_bundle", "context_handoff"},
    ("GENERATE_TEST", "TEST_GENERATED"): {"test_document", "test_pr", "test_run_handoff"},
    ("EXECUTE_TEST", "TEST_EXECUTED"): {"ci_run", "ci_report", "case_evidence"},
    ("EVALUATE", "EVALUATION_PASSED"): {"test_document", "ci_run"},
    ("EVALUATE", "EVALUATION_FAILED"): {"test_document", "ci_run"},
    ("EVALUATE", "NEEDS_REGENERATION"): {"test_document", "regeneration_feedback"},
}
FAILURE_CLASSES = {
    "MISSING_CONTEXT", "TEST_DEFECT", "WEAK_INTENT", "WRONG_ORACLE",
    "PRODUCT_DEFECT", "ENVIRONMENT_FAILURE", "CONFIGURATION_FAILURE",
    "AGENT_FAILURE", "UNKNOWN",
}


def _valid_timestamp(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def _validate_artifacts(
    values: Any,
    field: str,
    errors: list[str],
    *,
    non_empty: bool = False,
) -> set[str]:
    kinds: set[str] = set()
    if not isinstance(values, list):
        errors.append(f"{field} must be an array")
        return kinds
    if non_empty and not values:
        errors.append(f"{field} must be a non-empty array")
    for index, artifact in enumerate(values):
        prefix = f"{field}[{index}]"
        required = {"type", "uri", "sha256", "commit"}
        if not isinstance(artifact, dict) or set(artifact) != required:
            errors.append(f"{prefix} must contain type, uri, sha256, and commit")
            continue
        artifact_type = artifact.get("type")
        if not isinstance(artifact_type, str) or not artifact_type.strip():
            errors.append(f"{prefix}.type must be non-empty")
        else:
            kinds.add(artifact_type)
        if not str(artifact.get("uri", "")).startswith("https://"):
            errors.append(f"{prefix}.uri must be a durable HTTPS URI")
        if not re.fullmatch(r"[a-f0-9]{64}", str(artifact.get("sha256", ""))):
            errors.append(f"{prefix}.sha256 must be a SHA-256")
        if not re.fullmatch(r"[a-f0-9]{40}", str(artifact.get("commit", ""))):
            errors.append(f"{prefix}.commit must be a full commit SHA")
    return kinds


def validate_worker_result(
    data: Any,
    request: Any = None,
    expected_request_sha256: Any = None,
    expected_session_id: Any = None,
) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["worker result root must be an object"]
    if set(data) != REQUIRED:
        errors.append(f"worker result fields must be exactly {sorted(REQUIRED)}")
    if data.get("schema_version") != "worker-result-v1":
        errors.append("schema_version must be worker-result-v1")
    if not re.fullmatch(r"[a-f0-9]{64}", str(data.get("run_key", ""))):
        errors.append("run_key must be a lowercase SHA-256")
    if not isinstance(data.get("request_id"), str) or not data["request_id"].strip():
        errors.append("request_id must be non-empty")
    if not isinstance(data.get("session_id"), str) or not data["session_id"].strip():
        errors.append("session_id must be non-empty")
    if not re.fullmatch(r"[a-f0-9]{64}", str(data.get("worker_request_sha256", ""))):
        errors.append("worker_request_sha256 must be a SHA-256")
    stage = data.get("stage")
    worker = data.get("worker")
    result = data.get("result")
    if stage not in STAGE_WORKER:
        errors.append("stage is unsupported")
    elif worker != STAGE_WORKER[stage]:
        errors.append(f"worker {worker!r} does not own stage {stage!r}")
    if stage in ALLOWED_RESULTS and result not in ALLOWED_RESULTS[stage]:
        errors.append("result is not allowed for stage")
    attempt = data.get("attempt")
    if not isinstance(attempt, int) or isinstance(attempt, bool) or not 1 <= attempt <= 3:
        errors.append("attempt must be an integer from 1 to 3")
    if not _valid_timestamp(data.get("started_at")):
        errors.append("started_at must be timezone-aware")
    if not _valid_timestamp(data.get("finished_at")):
        errors.append("finished_at must be timezone-aware")

    _validate_artifacts(data.get("input_bindings"), "input_bindings", errors, non_empty=True)
    output_kinds = _validate_artifacts(data.get("output_artifacts"), "output_artifacts", errors)
    if isinstance(data.get("output_artifacts"), list):
        output_commits = {
            artifact.get("commit")
            for artifact in data["output_artifacts"]
            if isinstance(artifact, dict) and "commit" in artifact
        }
        if len(output_commits) > 1:
            errors.append("all output_artifacts must bind to the same commit")
    required_kinds = REQUIRED_ARTIFACTS.get((stage, result), set())
    for kind in sorted(required_kinds - output_kinds):
        errors.append(f"output_artifacts requires {kind}")

    links = data.get("evidence_links")
    if not isinstance(links, list) or any(not isinstance(link, str) or not link.startswith("https://") for link in links):
        errors.append("evidence_links must contain only HTTPS links")
    failure_required = result in {"NEEDS_INPUT", "FAILED", "EVALUATION_FAILED", "NEEDS_REGENERATION"}
    failure = data.get("failure")
    if failure_required:
        fields = {"classification", "reason", "owner", "next_action"}
        if not isinstance(failure, dict) or set(failure) != fields:
            errors.append("failure must contain classification, reason, owner, and next_action")
        else:
            if failure.get("classification") not in FAILURE_CLASSES:
                errors.append("failure.classification is unsupported")
            for field in fields - {"classification"}:
                if not isinstance(failure.get(field), str) or not failure[field].strip():
                    errors.append(f"failure.{field} must be a non-empty string")
    elif failure is not None:
        errors.append("failure must be null for a successful result")
    for field in ("owner", "next_action"):
        if not isinstance(data.get(field), str) or not data[field].strip():
            errors.append(f"{field} must be a non-empty string")
    if data.get("publication_claims") != []:
        errors.append("publication_claims must be empty; Supervisor owns Meegle, Wiki, and notification publication")
    if request is not None:
        if not isinstance(request, dict):
            errors.append("request binding must be an object")
        else:
            for field in ("run_key", "request_id", "worker", "stage", "attempt"):
                if data.get(field) != request.get(field):
                    errors.append(f"result {field} must match worker request")
            if data.get("input_bindings") != request.get("input_artifacts"):
                errors.append("result input_bindings must exactly match worker request input_artifacts")
            target = request.get("target")
            target_commit = target.get("commit") if isinstance(target, dict) else None
            if isinstance(data.get("output_artifacts"), list) and any(
                isinstance(artifact, dict) and artifact.get("commit") != target_commit
                for artifact in data["output_artifacts"]
            ):
                errors.append("all output_artifacts must equal the worker request target commit")
    if expected_request_sha256 is not None and data.get("worker_request_sha256") != expected_request_sha256:
        errors.append("result worker_request_sha256 must match the exact worker-request.json bytes")
    if expected_session_id is not None and data.get("session_id") != expected_session_id:
        errors.append("result session_id must match the expected active Session")
    return errors


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print(
            "usage: validate_worker_result.py <worker-result.json> "
            "[worker-request.json] [expected-session-id]",
            file=sys.stderr,
        )
        return 2
    try:
        data = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        request_path = Path(argv[2]) if len(argv) >= 3 else None
        request = json.loads(request_path.read_text(encoding="utf-8")) if request_path else None
        request_sha256 = hashlib.sha256(request_path.read_bytes()).hexdigest() if request_path else None
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    expected_session_id = argv[3] if len(argv) == 4 else None
    errors = validate_worker_result(data, request, request_sha256, expected_session_id)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("Worker result is valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
