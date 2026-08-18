#!/usr/bin/env python3
"""Validate one terminal-stage Meegle milestone payload."""

from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import sys
from typing import Any, Iterable, Mapping
from urllib.parse import parse_qsl, unquote, urlparse


STAGE_SUCCESS_RESULTS = {
    "COLLECT_CONTEXT": "CONTEXT_READY",
    "DESIGN_TEST": "TEST_PLANNED",
    "GENERATE_TEST": "TEST_GENERATED",
    "EXECUTE_TEST": "TEST_EXECUTED",
    "EVALUATE": "COMPLETED",
}

NEXT_STAGE = {
    "COLLECT_CONTEXT": "DESIGN_TEST",
    "DESIGN_TEST": "GENERATE_TEST",
    "GENERATE_TEST": "EXECUTE_TEST",
    "EXECUTE_TEST": "EVALUATE",
}

TERMINAL_RESULTS = {"NEEDS_INPUT", "NEEDS_REGENERATION", "FAILED"}
NOTIFICATION_RESULTS = {
    "COMPLETED",
    "FAILED",
    "NEEDS_INPUT",
    "NEEDS_REGENERATION",
}
SUCCESS_ARTIFACTS = {
    "COLLECT_CONTEXT": {"context_bundle", "context_handoff"},
    "DESIGN_TEST": {"test_plan"},
    "GENERATE_TEST": {"test_pr", "tested_commit"},
    "EXECUTE_TEST": {"tested_commit", "ci_report"},
    "EVALUATE": {"evaluation_evidence"},
}
KNOWN_ARTIFACT_TYPES = set().union(*SUCCESS_ARTIFACTS.values()) | {
    "github_ci_run",
    "ci_run",
}
SUCCESS_METRICS = {
    "COLLECT_CONTEXT": {
        "requirement_clarity",
        "business_coverage",
        "engineering_mapping",
        "evidence_traceability",
    },
    "DESIGN_TEST": {"planned_cases", "intent_plan_coverage"},
    "GENERATE_TEST": {"generated_tests", "intent_to_test_coverage"},
    "EXECUTE_TEST": {"executed_tests", "passing_tests"},
    "EVALUATE": {
        "requirement_coverage",
        "evidence_validity",
        "test_intent_readiness",
        "intent_to_test_coverage",
        "fault_detection_rate",
        "stability_rate",
        "effective_test_pr_rate",
        "generated_code_retention",
        "trigger_to_green_pr_lead_time_seconds",
    },
}
RATIO_METRICS = {
    "requirement_clarity",
    "business_coverage",
    "engineering_mapping",
    "evidence_traceability",
    "test_intent_readiness",
    "intent_plan_coverage",
    "intent_to_test_coverage",
    "requirement_coverage",
    "evidence_validity",
    "fault_detection_rate",
    "stability_rate",
    "effective_test_pr_rate",
    "generated_code_retention",
}
COUNT_METRICS = {"planned_cases", "generated_tests", "executed_tests", "passing_tests"}
LEAD_TIME_METRIC = "trigger_to_green_pr_lead_time_seconds"
SUPPORTED_FIELD_PURPOSES = {
    "current_stage",
    "gate",
    "test_document_url",
    "revision",
}
TOP_LEVEL_FIELDS = {
    "workflow_version",
    "run_key",
    "target_repository",
    "target_commit",
    "stage",
    "result",
    "gate",
    "started_at",
    "completed_at",
    "test_document",
    "artifacts",
    "metrics",
    "failure",
    "resume",
    "notification",
    "evidence_hash",
    "next_action",
    "field_updates",
    "idempotency_key",
}
DOCUMENT_FIELDS = {"revision", "url", "sha256"}
ARTIFACT_FIELDS = {
    "type",
    "url",
    "sha256",
    "repository",
    "commit_sha",
    "run_id",
    "head_sha",
    "workflow",
    "artifact_name",
    "provider",
}
FAILURE_FIELDS = {"code", "message", "details", "retryable"}
RESUME_FIELDS = {"phase_id", "owner", "expected_state", "verifier", "resume_token"}
ACTION_FIELDS = {"type", "target_stage", "message"}
NOTIFICATION_FIELDS = {
    "idempotency_key",
    "recipient",
    "status",
    "attempts",
    "message_id",
    "error",
}
NOTIFICATION_RECIPIENT_FIELDS = {"source", "open_id"}
NOTIFICATION_ERROR_FIELDS = {"code", "message", "retryable"}
NOTIFICATION_RECIPIENT_SOURCES = {
    "result_owner",
    "meegle_developer",
}
SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
NAME_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")
OPEN_ID_PATTERN = re.compile(r"ou_[A-Za-z0-9_-]+")
MESSAGE_ID_PATTERN = re.compile(r"om_[A-Za-z0-9_-]+")
RUN_KEY_TOKEN = r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}"
RUN_KEY_PATTERN = re.compile(":".join([RUN_KEY_TOKEN] * 4))
COMMIT_PATTERN = re.compile(r"[0-9a-f]{40}")
REPOSITORY_PATTERN = re.compile(r"[^/\s]+/[^/\s]+")
SECRET_PATTERN = re.compile(
    r"(?i)(?:password|passwd|secret|api[_-]?key|access[_-]?token|authorization)\s*[:=]\s*\S+"
    r"|\bbearer\s+[A-Za-z0-9._-]{8,}|\bAKIA[0-9A-Z]{16}\b|BEGIN [A-Z ]*PRIVATE KEY"
)
RAW_LOG_PATTERN = re.compile(
    r"(?i)\b(?:traceback|stack trace|raw log)\b|\bat\s+[A-Za-z_$][\w.$]*\([^)]*:\d+\)"
    r"|^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}.*\b(?:DEBUG|INFO|WARN|ERROR)\b"
)
SENSITIVE_QUERY_KEY = re.compile(
    r"(?i)(?:token|secret|password|passwd|signature|api[_-]?key|authorization)"
)


def compute_idempotency_key(payload: dict[str, Any]) -> str:
    """Return the stable retry key for a work item, stage, and result."""

    identity = "\n".join(
        str(payload.get(field, ""))
        for field in ("workflow_version", "run_key", "stage", "result")
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def compute_notification_key(
    payload: Mapping[str, Any], recipient_open_id: str
) -> str:
    """Return the stable delivery key for one milestone and recipient."""

    identity = f"{compute_idempotency_key(dict(payload))}\n{recipient_open_id}"
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def compute_evidence_hash(payload: Mapping[str, Any]) -> str:
    """Hash the milestone evidence without creating a document-hash cycle."""

    evidence = {
        "artifacts": payload.get("artifacts"),
        "metrics": payload.get("metrics"),
        "failure": payload.get("failure"),
        "resume": payload.get("resume"),
    }
    canonical = json.dumps(
        evidence, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _is_nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _validate_url(
    value: Any,
    field: str,
    allowed_hosts: set[str] | None,
    errors: list[str],
    *,
    allow_fragment: bool = False,
) -> None:
    if not _is_nonempty_string(value) or any(character.isspace() for character in value):
        errors.append(f"{field} must be an HTTPS URL")
        return
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        errors.append(f"{field} must be an HTTPS URL without embedded credentials")
        return
    hostname = (parsed.hostname or "").lower()
    if allowed_hosts is None:
        errors.append(f"{field} cannot be validated without an allowed host configuration")
    elif hostname not in allowed_hosts:
        errors.append(f"{field} hostname {hostname!r} is not an allowed host")
    if parsed.fragment and not allow_fragment:
        errors.append(f"{field} must not contain a fragment")
    for key, _ in parse_qsl(parsed.query, keep_blank_values=True):
        if SENSITIVE_QUERY_KEY.search(key):
            errors.append(f"{field} must not contain secret-like query parameters")


def _validate_safe_text(
    value: Any, field: str, max_length: int, errors: list[str]
) -> None:
    if not _is_nonempty_string(value):
        return
    if len(value) > max_length:
        errors.append(f"{field} must be at most {max_length} characters")
    if "\n" in value or "\r" in value:
        errors.append(f"{field} must be single-line")
    if SECRET_PATTERN.search(value):
        errors.append(f"{field} contains secret-like content")
    if RAW_LOG_PATTERN.search(value):
        errors.append(f"{field} contains raw-log or stack-trace content")


def _validate_notification(
    value: Any, payload: Mapping[str, Any], errors: list[str]
) -> None:
    result = payload.get("result")
    if value is None:
        return
    if result not in NOTIFICATION_RESULTS:
        errors.append(f"result {result!r} does not allow owner notification")
        return
    if not isinstance(value, dict):
        errors.append("notification must be null or an object")
        return
    if set(value) != NOTIFICATION_FIELDS:
        errors.append("notification must contain exactly the required fields")
        return

    recipient = value.get("recipient")
    if not isinstance(recipient, dict) or set(recipient) != NOTIFICATION_RECIPIENT_FIELDS:
        errors.append("notification.recipient must contain source and open_id")
        return
    if recipient.get("source") not in NOTIFICATION_RECIPIENT_SOURCES:
        errors.append("notification.recipient.source is unsupported")
    open_id = recipient.get("open_id")
    if not isinstance(open_id, str) or not OPEN_ID_PATTERN.fullmatch(open_id):
        errors.append("notification.recipient.open_id must be a Lark open_id")

    expected_key = compute_notification_key(payload, str(open_id))
    if value.get("idempotency_key") != expected_key:
        errors.append(
            "notification.idempotency_key does not match recipient and milestone"
        )

    attempts = value.get("attempts")
    if type(attempts) is not int or not 1 <= attempts <= 2:
        errors.append("notification.attempts must be an integer from 1 to at most 2")

    status = value.get("status")
    message_id = value.get("message_id")
    error = value.get("error")
    if status == "DELIVERED":
        if not isinstance(message_id, str) or not MESSAGE_ID_PATTERN.fullmatch(message_id):
            errors.append("DELIVERED notification requires a Lark message_id")
        if error is not None:
            errors.append("DELIVERED notification requires error to be null")
    elif status == "FAILED":
        if message_id is not None:
            errors.append("FAILED notification requires message_id to be null")
        if not isinstance(error, dict) or set(error) != NOTIFICATION_ERROR_FIELDS:
            errors.append("FAILED notification requires a structured error")
        else:
            if not _is_nonempty_string(error.get("code")):
                errors.append("notification.error.code must be a non-empty string")
            if not _is_nonempty_string(error.get("message")):
                errors.append("notification.error.message must be a non-empty string")
            _validate_safe_text(
                error.get("code"), "notification.error.code", 100, errors
            )
            _validate_safe_text(
                error.get("message"), "notification.error.message", 300, errors
            )
            if type(error.get("retryable")) is not bool:
                errors.append("notification.error.retryable must be boolean")
    else:
        errors.append("notification.status must be DELIVERED or FAILED")


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and SHA256_PATTERN.fullmatch(value) is not None


def _timestamp(value: Any, field: str, errors: list[str]) -> datetime | None:
    if not _is_nonempty_string(value):
        errors.append(f"{field} must be a non-empty ISO-8601 timestamp")
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        errors.append(f"{field} must be a valid ISO-8601 timestamp")
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        errors.append(f"{field} must include a timezone")
        return None
    return parsed


def _unknown_fields(
    value: Any, allowed: set[str], name: str, errors: list[str]
) -> None:
    if not isinstance(value, dict):
        return
    unknown = sorted(set(value) - allowed)
    if unknown:
        errors.append(f"{name} contains unknown fields: {', '.join(unknown)}")


def _validate_document(
    value: Any,
    allow_null: bool,
    allowed_hosts: set[str] | None,
    errors: list[str],
) -> None:
    if value is None and allow_null:
        return
    if not isinstance(value, dict):
        errors.append("a canonical test_document object is required for this milestone")
        return
    _unknown_fields(value, DOCUMENT_FIELDS, "test_document", errors)
    missing = DOCUMENT_FIELDS - set(value)
    if missing:
        errors.append(f"test_document is missing fields: {', '.join(sorted(missing))}")
    revision = value.get("revision")
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        errors.append("test_document.revision must be a positive integer")
    _validate_url(value.get("url"), "test_document.url", allowed_hosts, errors)
    if not _is_sha256(value.get("sha256")):
        errors.append("test_document.sha256 must be a raw lowercase 64-hex SHA-256 hash")


def _validate_artifacts(
    value: Any,
    stage: Any,
    is_success: bool,
    target_commit: str | None,
    target_repository: str | None,
    allowed_hosts: set[str] | None,
    errors: list[str],
) -> None:
    if not isinstance(value, list):
        errors.append("artifacts must be an array")
        return
    if is_success and not value:
        errors.append("a successful stage must contain its required artifact evidence")
    seen_urls: set[str] = set()
    seen_types: set[str] = set()
    github_repositories: set[str] = set()
    ci_run_ids: set[str] = set()
    ci_workflows: set[str] = set()
    for index, artifact in enumerate(value):
        prefix = f"artifacts[{index}]"
        if not isinstance(artifact, dict):
            errors.append(f"{prefix} must be an object")
            continue
        _unknown_fields(artifact, ARTIFACT_FIELDS, prefix, errors)
        artifact_type = artifact.get("type")
        if not _is_nonempty_string(artifact_type) or not NAME_PATTERN.fullmatch(artifact_type):
            errors.append(f"{prefix}.type must be a stable artifact type")
        elif artifact_type not in KNOWN_ARTIFACT_TYPES:
            errors.append(f"{prefix}.type is an unsupported artifact type: {artifact_type}")
        elif artifact_type in seen_types:
            errors.append(f"{prefix}.type duplicates artifact type: {artifact_type}")
        else:
            seen_types.add(artifact_type)
        url = artifact.get("url")
        provider = artifact.get("provider")
        is_codebuild = provider == "codebuild"
        _validate_url(
            url,
            f"{prefix}.url",
            allowed_hosts,
            errors,
            allow_fragment=is_codebuild and artifact_type in {"ci_run", "ci_report"},
        )
        if artifact_type in {
            "test_pr",
            "tested_commit",
            "github_ci_run",
            "ci_run",
            "ci_report",
            "evaluation_evidence",
        }:
            parsed = urlparse(url) if isinstance(url, str) else None
            hostname = (parsed.hostname or "").lower() if parsed else ""
            path = unquote(parsed.path) if parsed else ""
            repository = artifact.get("repository")
            commit_sha = artifact.get("commit_sha")
            if not _is_nonempty_string(repository) or not REPOSITORY_PATTERN.fullmatch(
                repository
            ):
                errors.append(f"{prefix}.repository must be owner/repository")
            else:
                github_repositories.add(repository)
                if target_repository and repository != target_repository:
                    errors.append(
                        f"{prefix}.repository must equal target_repository "
                        f"{target_repository!r}"
                    )
            if (
                not _is_nonempty_string(commit_sha)
                or not COMMIT_PATTERN.fullmatch(commit_sha)
            ):
                errors.append(
                    f"{prefix}.commit_sha must be a full 40-character lowercase Git OID"
                )
            elif target_commit and commit_sha != target_commit:
                errors.append(f"{prefix}.commit_sha must equal target_commit {target_commit!r}")
            expected_prefix = f"/{repository}/" if _is_nonempty_string(repository) else None
            is_generic_ci = artifact_type in {"ci_run", "ci_report"}
            effective_provider = provider or (
                "github_actions"
                if artifact_type in {"github_ci_run", "ci_report", "evaluation_evidence"}
                else None
            )
            if is_generic_ci and effective_provider not in {
                "github_actions",
                "codebuild",
                "other_internal",
            }:
                errors.append(
                    f"{prefix}.provider must be github_actions, codebuild, or other_internal"
                )
            if not is_generic_ci and hostname != "github.com":
                errors.append(f"{prefix}.{artifact_type} must use github.com")
            elif not is_generic_ci and expected_prefix and not path.startswith(expected_prefix):
                errors.append(f"{prefix}.url must match repository metadata {repository!r}")
            elif artifact_type == "test_pr" and not re.fullmatch(
                r"/[^/]+/[^/]+/pull/[1-9][0-9]*", path
            ):
                errors.append(f"{prefix}.test_pr must identify a GitHub pull request")
            elif artifact_type == "tested_commit":
                expected_path = (
                    rf"/[^/]+/[^/]+/commit/{re.escape(target_commit)}"
                    if target_commit
                    else r"(?!)"
                )
                if not re.fullmatch(expected_path, path):
                    errors.append(
                        f"{prefix}.tested_commit must identify target_commit "
                        f"{target_commit!r}"
                    )
            elif artifact_type == "github_ci_run" and not re.fullmatch(
                r"/[^/]+/[^/]+/actions/runs/[1-9][0-9]*", path
            ):
                errors.append(f"{prefix}.github_ci_run must identify a GitHub Actions run")
            elif artifact_type == "ci_report" and effective_provider == "github_actions" and not re.fullmatch(
                r"/[^/]+/[^/]+/actions/runs/[1-9][0-9]*/artifacts/[1-9][0-9]*",
                path,
            ):
                errors.append(f"{prefix}.{artifact_type} must identify a GitHub CI artifact")
            elif artifact_type == "evaluation_evidence" and not re.fullmatch(
                r"/[^/]+/[^/]+/actions/runs/[1-9][0-9]*/artifacts/[1-9][0-9]*",
                path,
            ):
                errors.append(f"{prefix}.{artifact_type} must identify a GitHub CI artifact")
            if artifact_type in {"github_ci_run", "ci_run", "ci_report", "evaluation_evidence"}:
                match = re.search(r"/actions/runs/([1-9][0-9]*)", path)
                run_id = artifact.get("run_id")
                if isinstance(run_id, bool) or not isinstance(run_id, (int, str)) or not str(run_id).strip():
                    errors.append(f"{prefix}.run_id must be a non-empty CI run or build ID")
                else:
                    normalized_run_id = str(run_id)
                    ci_run_ids.add(normalized_run_id)
                    if effective_provider == "github_actions" and (
                        not match or match.group(1) != normalized_run_id
                    ):
                        errors.append(f"{prefix}.run_id must match its GitHub URL")
                    if effective_provider == "codebuild" and normalized_run_id not in str(url):
                        errors.append(f"{prefix}.run_id must match its CodeBuild URL")
                head_sha = artifact.get("head_sha")
                if not _is_nonempty_string(head_sha) or not COMMIT_PATTERN.fullmatch(
                    head_sha
                ):
                    errors.append(f"{prefix}.head_sha must be a full 40-character Git OID")
                elif target_commit and head_sha != target_commit:
                    errors.append(
                        f"{prefix}.head_sha must equal target_commit {target_commit!r}"
                    )
                workflow = artifact.get("workflow")
                if not _is_nonempty_string(workflow):
                    errors.append(f"{prefix}.workflow must be non-empty")
                else:
                    ci_workflows.add(workflow)
                artifact_name = artifact.get("artifact_name")
                if artifact_type == "evaluation_evidence":
                    if artifact_name != "evaluation-result.json":
                        errors.append(
                            f"{prefix}.artifact_name must be evaluation-result.json"
                        )
                elif artifact_name is not None and not _is_nonempty_string(artifact_name):
                    errors.append(f"{prefix}.artifact_name must be non-empty when present")
        if isinstance(url, str) and url in seen_urls:
            errors.append(f"{prefix}.url duplicates another artifact link")
        elif isinstance(url, str):
            seen_urls.add(url)
        if "sha256" not in artifact:
            errors.append(f"{prefix}.sha256 is required")
        elif not _is_sha256(artifact["sha256"]):
            errors.append(f"{prefix}.sha256 must be a raw lowercase 64-hex SHA-256 hash")
        if artifact_type not in {
            "test_pr",
            "tested_commit",
            "github_ci_run",
            "ci_run",
            "ci_report",
            "evaluation_evidence",
        }:
            for field in (
                "repository",
                "commit_sha",
                "run_id",
                "head_sha",
                "workflow",
                "artifact_name",
                "provider",
            ):
                if field in artifact:
                    errors.append(f"{prefix}.{field} is only allowed for commit-bound CI evidence")
        elif artifact_type in {"test_pr", "tested_commit"}:
            for field in ("run_id", "head_sha", "workflow", "artifact_name", "provider"):
                if field in artifact:
                    errors.append(f"{prefix}.{field} is only allowed for GitHub CI evidence")
    if len(github_repositories) > 1:
        errors.append("GitHub evidence must use the same GitHub repository")
    if len(ci_run_ids) > 1:
        errors.append("Internal CI evidence must use the same run_id")
    if len(ci_workflows) > 1:
        errors.append("Internal CI evidence must use the same workflow")
    if is_success and stage in SUCCESS_ARTIFACTS:
        expected = SUCCESS_ARTIFACTS[stage]
        missing = sorted(expected - seen_types)
        allowed = set(expected)
        if stage == "EXECUTE_TEST":
            runner_types = seen_types & {"github_ci_run", "ci_run"}
            if len(runner_types) != 1:
                errors.append("EXECUTE_TEST requires exactly one ci_run artifact")
            allowed |= {"github_ci_run", "ci_run"}
        extra = sorted(seen_types - allowed)
        if missing:
            errors.append(f"{stage} is missing required artifact types: {', '.join(missing)}")
        if extra:
            errors.append(f"{stage} contains unsupported artifact types: {', '.join(extra)}")


def _validate_metrics(value: Any, required: bool, stage: Any, errors: list[str]) -> None:
    if not required:
        if value is not None:
            errors.append("metrics must be null for NEEDS_INPUT or FAILED")
        return
    if not isinstance(value, dict) or not value:
        errors.append("a successful stage requires non-empty metrics")
        return
    expected = SUCCESS_METRICS.get(stage, set())
    if set(value) != expected:
        errors.append(
            f"{stage} metrics must contain exactly the required metrics: "
            f"{', '.join(sorted(expected))}"
        )
    for name, metric in value.items():
        if not isinstance(name, str) or not NAME_PATTERN.fullmatch(name):
            errors.append(f"metrics contains an invalid key: {name!r}")
        if name in RATIO_METRICS:
            if isinstance(metric, bool) or not isinstance(metric, (int, float)):
                errors.append(f"metrics.{name} must be numeric, not boolean")
            elif not math.isfinite(metric) or not 0 <= metric <= 1:
                errors.append(f"metrics.{name} must be in [0, 1]")
        elif name == LEAD_TIME_METRIC:
            if isinstance(metric, bool) or not isinstance(metric, (int, float)):
                errors.append(f"metrics.{name} must be numeric, not boolean")
            elif not math.isfinite(metric) or metric < 0:
                errors.append(f"metrics.{name} must be finite and non-negative")
        elif name in COUNT_METRICS:
            if isinstance(metric, bool) or not isinstance(metric, int) or metric < 0:
                errors.append(f"metrics.{name} must be a non-negative integer")
    if stage == "EXECUTE_TEST" and all(
        isinstance(value.get(name), int) and not isinstance(value.get(name), bool)
        for name in ("executed_tests", "passing_tests")
    ):
        if value["executed_tests"] == 0:
            errors.append("metrics.executed_tests must be greater than zero for TEST_EXECUTED")
        if value["passing_tests"] > value["executed_tests"]:
            errors.append("metrics.passing_tests must not exceed metrics.executed_tests")


def _validate_failure(value: Any, required: bool, errors: list[str]) -> None:
    if not required:
        if value is not None:
            errors.append("failure must be null for a successful stage")
        return
    if not isinstance(value, dict):
        errors.append("NEEDS_INPUT or FAILED requires a structured failure object")
        return
    _unknown_fields(value, FAILURE_FIELDS, "failure", errors)
    missing = FAILURE_FIELDS - set(value)
    if missing:
        errors.append(f"failure is missing fields: {', '.join(sorted(missing))}")
    if not _is_nonempty_string(value.get("code")) or not NAME_PATTERN.fullmatch(
        value["code"]
    ):
        errors.append("failure.code must be a stable non-empty code")
    if not _is_nonempty_string(value.get("message")):
        errors.append("failure.message must explain the terminal result")
    _validate_safe_text(value.get("message"), "failure.message", 300, errors)
    details = value.get("details")
    if not isinstance(details, list) or not details or not all(
        _is_nonempty_string(detail) for detail in details
    ):
        errors.append("failure.details must be a non-empty string array")
    elif len(details) > 5:
        errors.append("failure.details must contain at most 5 items")
    if isinstance(details, list):
        for index, detail in enumerate(details):
            _validate_safe_text(detail, f"failure.details[{index}]", 500, errors)
    if not isinstance(value.get("retryable"), bool):
        errors.append("failure.retryable must be boolean")


def _validate_resume(value: Any, required: bool, errors: list[str]) -> None:
    if not required:
        if value is not None:
            errors.append("resume must be null unless result is NEEDS_INPUT")
        return
    if not isinstance(value, dict):
        errors.append("NEEDS_INPUT requires a deterministic resume cursor")
        return
    _unknown_fields(value, RESUME_FIELDS, "resume", errors)
    missing = RESUME_FIELDS - set(value)
    if missing:
        errors.append(f"resume is missing fields: {', '.join(sorted(missing))}")
    for field in sorted(RESUME_FIELDS):
        if not _is_nonempty_string(value.get(field)):
            errors.append(f"resume.{field} must be a non-empty string")
        else:
            _validate_safe_text(value[field], f"resume.{field}", 300, errors)
    phase_id = value.get("phase_id")
    if _is_nonempty_string(phase_id) and not NAME_PATTERN.fullmatch(phase_id):
        errors.append("resume.phase_id must be a stable identifier")
    token = value.get("resume_token")
    if _is_nonempty_string(token) and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{7,127}", token):
        errors.append("resume.resume_token must be an opaque 8-128 character token")


def _validate_action(payload: dict[str, Any], errors: list[str]) -> None:
    action = payload.get("next_action")
    if not isinstance(action, dict):
        errors.append("next_action must be an object")
        return
    _unknown_fields(action, ACTION_FIELDS, "next_action", errors)
    missing = ACTION_FIELDS - set(action)
    if missing:
        errors.append(f"next_action is missing fields: {', '.join(sorted(missing))}")
    if not _is_nonempty_string(action.get("message")):
        errors.append("next_action.message must be non-empty")
    _validate_safe_text(action.get("message"), "next_action.message", 300, errors)

    stage = payload.get("stage")
    result = payload.get("result")
    expected_type: str
    expected_target: str | None
    if result == "NEEDS_INPUT":
        expected_type, expected_target = "REQUEST_INPUT", stage
    elif result == "NEEDS_REGENERATION":
        failure = payload.get("failure")
        failure_code = failure.get("code") if isinstance(failure, dict) else None
        expected_type, expected_target = "REGENERATE", "DESIGN_TEST"
    elif result == "FAILED" or (stage == "EVALUATE" and result == "COMPLETED"):
        expected_type, expected_target = "STOP", None
    else:
        expected_type, expected_target = "ADVANCE", NEXT_STAGE.get(stage)
    if action.get("type") != expected_type:
        errors.append(f"next_action.type must be {expected_type} for {stage}/{result}")
    if action.get("target_stage") != expected_target:
        errors.append(
            f"next_action.target_stage must be {expected_target!r} for {stage}/{result}"
        )


def _validate_field_updates(
    value: Any,
    discovered_field_keys: set[str] | None,
    configured_field_bindings: Mapping[str, str] | None,
    payload: Mapping[str, Any],
    errors: list[str],
) -> None:
    if not isinstance(value, dict):
        errors.append("field_updates must be an object")
        return
    if value and discovered_field_keys is None:
        errors.append(
            "field_updates are forbidden when no discovered field configuration was supplied"
        )
    if value and configured_field_bindings is None:
        errors.append(
            "field_updates are forbidden when no configured field bindings were supplied"
        )
    bindings = dict(configured_field_bindings or {})
    unsupported_purposes = sorted(set(bindings) - SUPPORTED_FIELD_PURPOSES)
    if unsupported_purposes:
        errors.append(
            "configured field bindings contain unsupported purposes: "
            + ", ".join(unsupported_purposes)
        )
    binding_keys = list(bindings.values())
    if not all(_is_nonempty_string(key) for key in binding_keys):
        errors.append("configured field binding keys must be non-empty strings")
    if len(set(binding_keys)) != len(binding_keys):
        errors.append("configured field binding keys must be unique")
    undiscovered = sorted(set(value) - (discovered_field_keys or set()))
    if undiscovered:
        errors.append(
            f"field_updates contains undiscovered field keys: {', '.join(undiscovered)}"
        )
    unconfigured = sorted(set(value) - set(binding_keys))
    if unconfigured:
        errors.append(
            f"field_updates contains unconfigured field keys: {', '.join(unconfigured)}"
        )
    for key, field_value in value.items():
        if not _is_nonempty_string(key):
            errors.append("field_updates keys must be non-empty strings")
        if isinstance(field_value, (dict, list)):
            errors.append(f"field_updates.{key} must be a scalar value, not embedded content")
        if field_value is None or field_value == "" or (
            isinstance(field_value, float) and not math.isfinite(field_value)
        ):
            errors.append(f"field_updates.{key} must never clear or use a non-finite value")

    document = payload.get("test_document")
    expected_values = {
        "current_stage": payload.get("stage"),
        "gate": payload.get("gate"),
        "test_document_url": document.get("url") if isinstance(document, dict) else None,
        "revision": document.get("revision") if isinstance(document, dict) else None,
    }
    for purpose, key in bindings.items():
        if purpose not in SUPPORTED_FIELD_PURPOSES or key not in value:
            continue
        expected = expected_values[purpose]
        if expected is None:
            errors.append(
                f"field_updates.{key} cannot be written because {purpose} is unavailable"
            )
        elif type(value[key]) is not type(expected) or value[key] != expected:
            errors.append(
                f"field_updates.{key} must equal payload {purpose}: {expected!r}"
            )


def validate_payload(
    payload: Any,
    discovered_field_keys: Iterable[str] | None = None,
    configured_field_bindings: Mapping[str, str] | None = None,
    allowed_hosts: Iterable[str] | None = None,
) -> list[str]:
    """Return deterministic validation errors for a stage milestone payload."""

    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["payload must be a JSON object"]

    unknown = sorted(set(payload) - TOP_LEVEL_FIELDS)
    if unknown:
        errors.append(f"payload contains unknown top-level fields: {', '.join(unknown)}")
    missing = TOP_LEVEL_FIELDS - set(payload)
    if missing:
        errors.append(f"payload is missing top-level fields: {', '.join(sorted(missing))}")

    for field in ("workflow_version", "run_key"):
        if not _is_nonempty_string(payload.get(field)):
            errors.append(f"{field} must be a non-empty string")
    if _is_nonempty_string(payload.get("run_key")) and not RUN_KEY_PATTERN.fullmatch(
        payload["run_key"]
    ):
        errors.append(
            "run_key must match four colon-free tokens: "
            "workItemId:contextRevision:environmentVersion:workflowVersion"
        )
    elif _is_nonempty_string(payload.get("run_key")) and _is_nonempty_string(
        payload.get("workflow_version")
    ):
        workflow_token = payload["run_key"].rsplit(":", 1)[-1]
        if workflow_token != payload["workflow_version"]:
            errors.append("run_key workflowVersion token must equal workflow_version")

    stage = payload.get("stage")
    result = payload.get("result")
    if stage not in STAGE_SUCCESS_RESULTS:
        errors.append(f"stage must be one of: {', '.join(STAGE_SUCCESS_RESULTS)}")
    valid_result = result in {"NEEDS_INPUT", "FAILED"} or (
        result == "NEEDS_REGENERATION" and stage == "EVALUATE"
    ) or (
        stage in STAGE_SUCCESS_RESULTS and result == STAGE_SUCCESS_RESULTS[stage]
    )
    if not valid_result:
        errors.append(f"result {result!r} is not compatible with stage {stage!r}")

    gate = payload.get("gate")
    if result == "COMPLETED":
        expected_gate = "PASS"
    elif result in {"FAILED", "NEEDS_REGENERATION"}:
        expected_gate = "FAIL"
    else:
        expected_gate = "PENDING"
    if gate not in {"PENDING", "PASS", "FAIL"}:
        errors.append("gate must be one of: PENDING, PASS, FAIL")
    elif gate != expected_gate:
        errors.append(f"gate must be {expected_gate} for result {result}")

    started_at = _timestamp(payload.get("started_at"), "started_at", errors)
    completed_at = _timestamp(payload.get("completed_at"), "completed_at", errors)
    if started_at and completed_at and completed_at < started_at:
        errors.append("completed_at must not be before started_at")

    normalized_hosts = (
        {host.lower() for host in allowed_hosts} if allowed_hosts is not None else None
    )
    allow_missing_document = stage == "COLLECT_CONTEXT"
    _validate_document(
        payload.get("test_document"), allow_missing_document, normalized_hosts, errors
    )
    is_success = result not in TERMINAL_RESULTS
    target_commit = payload.get("target_commit")
    target_repository = payload.get("target_repository")
    context_ready = stage == "COLLECT_CONTEXT" and result == "CONTEXT_READY"
    post_context = stage != "COLLECT_CONTEXT"
    identity_required = context_ready or post_context
    if target_repository is None and identity_required:
        if context_ready:
            errors.append("target_repository is required for CONTEXT_READY")
        else:
            errors.append("target_repository is required after CONTEXT_READY")
    elif target_repository is not None and (
        not _is_nonempty_string(target_repository)
        or not REPOSITORY_PATTERN.fullmatch(target_repository)
    ):
        errors.append("target_repository must be owner/repository")
    commit_bound_types = {
        "test_pr",
        "tested_commit",
        "github_ci_run",
        "ci_run",
        "ci_report",
        "evaluation_evidence",
    }
    artifact_types = {
        item.get("type") for item in payload.get("artifacts", []) if isinstance(item, dict)
    }
    commit_required = identity_required or bool(artifact_types & commit_bound_types)
    if target_commit is None and commit_required:
        if context_ready:
            errors.append("target_commit is required for CONTEXT_READY")
        else:
            errors.append("target_commit is required after CONTEXT_READY")
    elif target_commit is not None and not COMMIT_PATTERN.fullmatch(str(target_commit)):
        if identity_required:
            errors.append("target_commit must be a full 40-character lowercase Git OID")
        else:
            errors.append("target_commit must be null or a full 40-character lowercase Git OID")
    _validate_artifacts(
        payload.get("artifacts"),
        stage,
        is_success,
        target_commit,
        target_repository,
        normalized_hosts,
        errors,
    )
    _validate_metrics(payload.get("metrics"), is_success, stage, errors)
    _validate_failure(payload.get("failure"), not is_success, errors)
    if result == "NEEDS_REGENERATION":
        failure = payload.get("failure")
        failure_code = failure.get("code") if isinstance(failure, dict) else None
        if failure_code not in {"WRONG_ORACLE", "WEAK_INTENT"}:
            errors.append(
                "NEEDS_REGENERATION failure.code must be WRONG_ORACLE or WEAK_INTENT"
            )
    _validate_resume(payload.get("resume"), result == "NEEDS_INPUT", errors)
    _validate_notification(payload.get("notification"), payload, errors)
    evidence_hash = payload.get("evidence_hash")
    if not _is_sha256(evidence_hash):
        errors.append("evidence_hash must be a raw lowercase 64-hex SHA-256 hash")
    elif evidence_hash != compute_evidence_hash(payload):
        errors.append("evidence_hash does not match canonical milestone evidence")
    _validate_action(payload, errors)
    discovered = set(discovered_field_keys) if discovered_field_keys is not None else None
    _validate_field_updates(
        payload.get("field_updates"),
        discovered,
        configured_field_bindings,
        payload,
        errors,
    )

    key = payload.get("idempotency_key")
    expected_key = compute_idempotency_key(payload)
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
        errors.append("idempotency_key must be a lowercase SHA-256 hash")
    elif key != expected_key:
        errors.append("idempotency_key does not match the deterministic identity")

    return errors


def _load_field_keys(path: Path | None, label: str) -> set[str] | None:
    if path is None:
        return None
    value = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(value, dict):
        value = value.get("field_keys")
    if not isinstance(value, list) or not all(_is_nonempty_string(item) for item in value):
        raise ValueError(
            f"{label} field config must be a JSON array or {{\"field_keys\": [...]}}"
        )
    return set(value)


def _load_field_bindings(path: Path | None) -> dict[str, str] | None:
    if path is None:
        return None
    value = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(value, dict) and "bindings" in value:
        value = value["bindings"]
    if not isinstance(value, dict) or not all(
        _is_nonempty_string(purpose) and _is_nonempty_string(key)
        for purpose, key in value.items()
    ):
        raise ValueError(
            "field binding config must be a JSON object or {\"bindings\": {...}}"
        )
    return value


def _load_allowed_hosts(path: Path) -> set[str]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(value, dict):
        value = value.get("allowed_hosts")
    if not isinstance(value, list) or not value or not all(
        _is_nonempty_string(host) and urlparse(f"https://{host}").hostname == host.lower()
        for host in value
    ):
        raise ValueError(
            "allowed host config must be a non-empty JSON array or {\"allowed_hosts\": [...]}"
        )
    return {host.lower() for host in value}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payload", type=Path, help="stage milestone JSON file")
    parser.add_argument(
        "--discovered-fields",
        type=Path,
        help="JSON field-key list returned by Meegle metadata discovery",
    )
    parser.add_argument(
        "--field-bindings",
        type=Path,
        help="JSON purpose-to-field-key bindings configured for workflow writes",
    )
    parser.add_argument(
        "--allowed-hosts",
        type=Path,
        default=Path(__file__).parents[1] / "assets" / "meegle-stage-update-allowed-hosts.json",
        help="JSON allowed-host list for durable HTTPS links",
    )
    args = parser.parse_args()
    try:
        payload = json.loads(args.payload.read_text(encoding="utf-8"))
        discovered = _load_field_keys(args.discovered_fields, "discovered")
        bindings = _load_field_bindings(args.field_bindings)
        allowed_hosts = _load_allowed_hosts(args.allowed_hosts)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"FAIL: {exc}")
        return 1
    errors = validate_payload(payload, discovered, bindings, allowed_hosts)
    if errors:
        print("FAIL")
        for error in errors:
            print(f"- {error}")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
