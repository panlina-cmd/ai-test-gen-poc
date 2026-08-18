#!/usr/bin/env python3
"""Validate durable Supervisor state without performing external writes."""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any


REQUIRED = {
    "schema_version", "run_key", "work_item", "target", "workflow_version",
    "current_stage", "status", "attempt", "started_at", "updated_at",
    "active_session", "stage_history", "failure", "resume", "notification",
}
STAGES = ("COLLECT_CONTEXT", "GENERATE_TEST", "EXECUTE_TEST", "EVALUATE", "CLOSE")
STATUSES = {"RUNNING", "AWAITING_NEXT_STAGE", "NEEDS_INPUT", "COMPLETED", "FAILED"}
NEXT_STAGE = {
    ("COLLECT_CONTEXT", "CONTEXT_READY"): "GENERATE_TEST",
    ("GENERATE_TEST", "TEST_GENERATED"): "EXECUTE_TEST",
    ("EXECUTE_TEST", "TEST_EXECUTED"): "EVALUATE",
    ("EVALUATE", "EVALUATION_PASSED"): "CLOSE",
    ("EVALUATE", "EVALUATION_FAILED"): "CLOSE",
    ("EVALUATE", "NEEDS_REGENERATION"): "GENERATE_TEST",
}
TERMINAL_RESULTS = {"COMPLETED", "FAILED"}
FAILURE_CLASSES = {
    "MISSING_CONTEXT", "TEST_DEFECT", "WEAK_INTENT", "WRONG_ORACLE",
    "PRODUCT_DEFECT", "ENVIRONMENT_FAILURE", "CONFIGURATION_FAILURE",
    "AGENT_FAILURE", "UNKNOWN",
}
STAGE_WORKER = {
    "COLLECT_CONTEXT": "CONTEXT",
    "GENERATE_TEST": "TESTGEN",
    "EXECUTE_TEST": "RUNNER",
    "EVALUATE": "RUNNER",
}
ACTIVE_LIFECYCLES = {"LAUNCHING", "RUNNING", "WAITING_EXTERNAL"}


def _timestamp(value: Any, field: str, errors: list[str]) -> datetime | None:
    if not isinstance(value, str):
        errors.append(f"{field} must be a timezone-aware timestamp")
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        errors.append(f"{field} must be a valid ISO-8601 timestamp")
        return None
    if parsed.tzinfo is None:
        errors.append(f"{field} must be timezone-aware")
        return None
    return parsed


def _validate_failure(value: Any, required: bool, errors: list[str]) -> None:
    if not required:
        if value is not None:
            errors.append("failure must be null unless status is NEEDS_INPUT or FAILED")
        return
    fields = {"classification", "owner", "reason", "next_action"}
    if not isinstance(value, dict) or set(value) != fields:
        errors.append("failure must contain classification, owner, reason, and next_action")
        return
    if value.get("classification") not in FAILURE_CLASSES:
        errors.append("failure.classification is unsupported")
    for field in fields - {"classification"}:
        if not isinstance(value.get(field), str) or not value[field].strip():
            errors.append(f"failure.{field} must be a non-empty string")


def _validate_resume(value: Any, required: bool, stage: Any, errors: list[str]) -> None:
    if not required:
        if value is not None:
            errors.append("resume must be null unless status is NEEDS_INPUT")
        return
    fields = {"stage", "expected_state", "resume_token"}
    if not isinstance(value, dict) or set(value) != fields:
        errors.append("NEEDS_INPUT requires a deterministic resume cursor")
        return
    if value.get("stage") != stage:
        errors.append("resume.stage must equal current_stage")
    for field in ("expected_state", "resume_token"):
        if not isinstance(value.get(field), str) or not value[field].strip():
            errors.append(f"resume.{field} must be a non-empty string")


def _validate_active_session(value: Any, stage: Any, status: Any, attempt: Any, errors: list[str]) -> None:
    if value is None:
        if status == "RUNNING" and stage in STAGE_WORKER:
            errors.append("RUNNING worker stage requires active_session")
        return
    fields = {
        "session_id", "worker", "stage", "attempt", "lifecycle",
        "worker_request_sha256", "started_at", "updated_at", "external_wait",
    }
    if not isinstance(value, dict) or set(value) != fields:
        errors.append("active_session has invalid fields")
        return
    if status != "RUNNING":
        errors.append("non-running states must close the active Session")
    if value.get("stage") != stage:
        errors.append("active_session.stage must equal current_stage")
    expected_worker = STAGE_WORKER.get(stage)
    if expected_worker is None:
        errors.append("CLOSE cannot start a Worker Session")
    elif value.get("worker") != expected_worker:
        errors.append("active_session.worker does not own current_stage")
    if value.get("attempt") != attempt:
        errors.append("active_session.attempt must equal state attempt")
    if not isinstance(value.get("session_id"), str) or not value["session_id"].strip():
        errors.append("active_session.session_id must be non-empty")
    if value.get("lifecycle") not in ACTIVE_LIFECYCLES:
        errors.append("active_session.lifecycle must be active; classify and close a lost or finished Session")
    if not re.fullmatch(r"[a-f0-9]{64}", str(value.get("worker_request_sha256", ""))):
        errors.append("active_session.worker_request_sha256 must be a SHA-256")
    started = _timestamp(value.get("started_at"), "active_session.started_at", errors)
    updated = _timestamp(value.get("updated_at"), "active_session.updated_at", errors)
    if started and updated and updated < started:
        errors.append("active_session.updated_at must not be before started_at")
    external_wait = value.get("external_wait")
    if external_wait is not None and (not isinstance(external_wait, str) or not external_wait.strip()):
        errors.append("active_session.external_wait must be null or a non-empty string")
    if value.get("lifecycle") == "WAITING_EXTERNAL" and external_wait is None:
        errors.append("WAITING_EXTERNAL requires active_session.external_wait")


def validate_state(data: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["state root must be an object"]
    if set(data) != REQUIRED:
        errors.append(f"state fields must be exactly {sorted(REQUIRED)}")
    if data.get("schema_version") != "supervisor-state-v1":
        errors.append("schema_version must be supervisor-state-v1")
    if not re.fullmatch(r"[a-f0-9]{64}", str(data.get("run_key", ""))):
        errors.append("run_key must be a lowercase SHA-256")

    work_item = data.get("work_item")
    if not isinstance(work_item, dict) or set(work_item) != {"url", "id", "revision"}:
        errors.append("work_item must contain url, id, and revision")
    else:
        if not str(work_item.get("url", "")).startswith("https://project.larksuite.com/"):
            errors.append("work_item.url must be a Meegle URL")
        if not str(work_item.get("id", "")).strip():
            errors.append("work_item.id must be non-empty")
        _timestamp(work_item.get("revision"), "work_item.revision", errors)

    target = data.get("target")
    if not isinstance(target, dict) or set(target) != {"repository", "commit", "pr_url"}:
        errors.append("target must contain repository, commit, and optional pr_url")
    else:
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", str(target.get("repository", ""))):
            errors.append("target.repository must be owner/repository")
        if not re.fullmatch(r"[a-f0-9]{40}", str(target.get("commit", ""))):
            errors.append("target.commit must be a full lowercase commit SHA")
        pr_url = target.get("pr_url")
        if pr_url is not None and not str(pr_url).startswith("https://github.com/"):
            errors.append("target.pr_url must be null or a GitHub URL")

    stage = data.get("current_stage")
    status = data.get("status")
    if stage not in STAGES:
        errors.append("current_stage is unsupported")
    if status not in STATUSES:
        errors.append("status is unsupported")
    attempt = data.get("attempt")
    if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
        errors.append("attempt must be a positive integer")
    elif attempt > 3:
        errors.append("formal CI permits at most 3 attempts")

    _validate_active_session(data.get("active_session"), stage, status, attempt, errors)

    started = _timestamp(data.get("started_at"), "started_at", errors)
    updated = _timestamp(data.get("updated_at"), "updated_at", errors)
    if started and updated and updated < started:
        errors.append("updated_at must not be before started_at")

    history = data.get("stage_history")
    expected_stage = "COLLECT_CONTEXT"
    keys: set[str] = set()
    session_ids: set[str] = set()
    if not isinstance(history, list):
        errors.append("stage_history must be an array")
        history = []
    for index, item in enumerate(history):
        prefix = f"stage_history[{index}]"
        fields = {
            "stage", "result", "attempt", "session_id", "worker_request_sha256",
            "started_at", "finished_at", "worker_result_sha256", "evidence_sha256",
            "checkpoint_key",
        }
        if not isinstance(item, dict) or set(item) != fields:
            errors.append(f"{prefix} has invalid fields")
            continue
        item_stage = item.get("stage")
        result = item.get("result")
        key = item.get("checkpoint_key")
        if item_stage != expected_stage:
            errors.append(f"{prefix}.stage expected {expected_stage}, got {item_stage}")
        evidence_sha256 = item.get("evidence_sha256")
        if not re.fullmatch(r"[a-f0-9]{64}", str(evidence_sha256 or "")):
            errors.append(f"{prefix}.evidence_sha256 must be a SHA-256")
        if not isinstance(key, str) or not key.strip():
            errors.append(f"{prefix}.checkpoint_key must be non-empty")
        else:
            if key in keys:
                errors.append("stage_history checkpoint_key values must be unique")
            keys.add(key)
            material = "|".join(
                (str(data.get("run_key")), str(item_stage), str(result), str(item.get("attempt")), str(evidence_sha256))
            )
            expected_key = hashlib.sha256(material.encode("utf-8")).hexdigest()
            if key != expected_key:
                errors.append(f"{prefix}.checkpoint_key must be deterministic")
        if result == "NEEDS_INPUT":
            expected_stage = str(item_stage)
        elif (item_stage, result) in NEXT_STAGE:
            expected_stage = NEXT_STAGE[(item_stage, result)]
        elif item_stage == "CLOSE" and result in TERMINAL_RESULTS:
            expected_stage = "CLOSE"
        else:
            errors.append(f"{prefix} has an unsupported stage/result transition")
        if item_stage == "CLOSE":
            for field in ("session_id", "worker_request_sha256", "worker_result_sha256"):
                if item.get(field) is not None:
                    errors.append(f"{prefix}.{field} must be null for Supervisor-owned CLOSE")
        else:
            if not re.fullmatch(r"[a-f0-9]{64}", str(item.get("worker_result_sha256", ""))):
                errors.append(f"{prefix}.worker_result_sha256 must be a SHA-256")
            if not re.fullmatch(r"[a-f0-9]{64}", str(item.get("worker_request_sha256", ""))):
                errors.append(f"{prefix}.worker_request_sha256 must be a SHA-256")
            if not isinstance(item.get("session_id"), str) or not item["session_id"].strip():
                errors.append(f"{prefix}.session_id must be non-empty")
            elif item["session_id"] in session_ids:
                errors.append("stage_history Worker Session ID values must be unique")
            else:
                session_ids.add(item["session_id"])
        item_attempt = item.get("attempt")
        if not isinstance(item_attempt, int) or isinstance(item_attempt, bool) or not 1 <= item_attempt <= 3:
            errors.append(f"{prefix}.attempt must be an integer from 1 to 3")
        item_started = _timestamp(item.get("started_at"), f"{prefix}.started_at", errors)
        item_finished = _timestamp(item.get("finished_at"), f"{prefix}.finished_at", errors)
        if item_started and item_finished and item_finished < item_started:
            errors.append(f"{prefix}.finished_at must not be before started_at")

    if stage in STAGES and stage != expected_stage:
        errors.append(f"current_stage must be the next stage {expected_stage}")
    active_session = data.get("active_session")
    if isinstance(active_session, dict) and active_session.get("session_id") in session_ids:
        errors.append("active Worker Session ID must not be reused from stage_history")

    terminal_close = [
        (index, item.get("result"))
        for index, item in enumerate(history)
        if isinstance(item, dict) and item.get("stage") == "CLOSE" and item.get("result") in TERMINAL_RESULTS
    ]
    if terminal_close:
        close_index, close_result = terminal_close[-1]
        if len(terminal_close) != 1 or close_index != len(history) - 1:
            errors.append("terminal CLOSE checkpoint must be unique and final")
        if status != close_result:
            errors.append("terminal CLOSE checkpoint result must equal state status")

    needs_input = status == "NEEDS_INPUT"
    awaiting_next_stage = status == "AWAITING_NEXT_STAGE"
    failed = status == "FAILED"
    _validate_failure(data.get("failure"), needs_input or failed, errors)
    _validate_resume(data.get("resume"), needs_input, stage, errors)
    if awaiting_next_stage and not history:
        errors.append("AWAITING_NEXT_STAGE requires a completed checkpoint")
    elif awaiting_next_stage:
        last = history[-1] if isinstance(history[-1], dict) else None
        if not last or (last.get("stage"), last.get("result")) not in NEXT_STAGE:
            errors.append("AWAITING_NEXT_STAGE requires a successful stage checkpoint")
    if status in TERMINAL_RESULTS and stage != "CLOSE":
        errors.append("terminal status requires current_stage CLOSE")
    if status in TERMINAL_RESULTS:
        last = history[-1] if history and isinstance(history[-1], dict) else None
        if not last or last.get("stage") != "CLOSE" or last.get("result") != status:
            errors.append("terminal status requires a matching CLOSE checkpoint")
    if data.get("notification") is not None and not isinstance(data.get("notification"), dict):
        errors.append("notification must be null or an object")
    return errors


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: validate_supervisor_state.py <state.json>", file=sys.stderr)
        return 2
    data = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    errors = validate_state(data)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("Supervisor state is valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
