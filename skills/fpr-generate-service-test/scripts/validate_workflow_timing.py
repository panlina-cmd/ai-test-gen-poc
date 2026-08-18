#!/usr/bin/env python3
"""Validate one machine-readable Service Test workflow timing cycle."""

from datetime import datetime
import json
import math
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse


TOP_LEVEL_FIELDS = {
    "schema_version",
    "run_key",
    "cycle_id",
    "cycle_type",
    "parent_cycle_id",
    "parent_published_at",
    "parent_cycle_evidence",
    "failure_classification",
    "restart_stage",
    "triggered_at",
    "terminal_at",
    "terminal_result",
    "trigger_to_terminal_seconds",
    "collection_orchestration",
    "stages",
    "workers",
    "ci",
    "publication",
    "sources",
    "model_classes_used",
    "model_escalations",
}
STAGES = [
    "COLLECT_CONTEXT",
    "DESIGN_TEST",
    "GENERATE_TEST",
    "EXECUTE_TEST",
    "EVALUATE",
]
WORKER_TYPES = {"CONTEXT", "CODE", "RISK"}
MODEL_CLASSES = {"FAST", "REASONING", "NONE"}
ORCHESTRATION_MODES = {"PARALLEL", "SERIAL_FALLBACK", "NOT_APPLICABLE"}
FALLBACK_CODES = {"SPAWN_UNAVAILABLE", "SPAWN_FAILED", "CONCURRENCY_LIMIT"}


def _timestamp(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed
    except ValueError:
        return None


def _non_negative_number(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
        and value >= 0
    )


def _positive_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _http_link(value: Any) -> bool:
    if not _positive_text(value):
        return False
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _duration_error(errors: List[str], path: str, value: Any) -> None:
    if not _non_negative_number(value):
        errors.append(f"{path} must be finite and non-negative")


def validate_payload(payload: object) -> List[str]:
    errors: List[str] = []
    if not isinstance(payload, dict):
        return ["workflow timing payload must be an object"]

    unknown = sorted(set(payload) - TOP_LEVEL_FIELDS)
    for field in unknown:
        errors.append(f"unknown top-level field: {field}")
    for field in sorted(TOP_LEVEL_FIELDS - set(payload)):
        errors.append(f"missing top-level field: {field}")

    if payload.get("schema_version") != "1.2":
        errors.append("schema_version must be 1.2")
    for field in ("run_key", "cycle_id"):
        if not _positive_text(payload.get(field)):
            errors.append(f"{field} must be a non-empty string")
    cycle_type = payload.get("cycle_type")
    if cycle_type not in {"NORMAL", "REPAIR"}:
        errors.append("cycle_type must be NORMAL or REPAIR")
    parent_cycle_id = payload.get("parent_cycle_id")
    parent_published_at = _timestamp(payload.get("parent_published_at"))
    parent_cycle_evidence = payload.get("parent_cycle_evidence")
    failure_classification = payload.get("failure_classification")
    restart_stage = payload.get("restart_stage")
    if cycle_type == "NORMAL" and parent_cycle_id is not None:
        errors.append("a NORMAL cycle must use parent_cycle_id null")
    if cycle_type == "NORMAL" and any(
        value is not None
        for value in (
            payload.get("parent_published_at"),
            parent_cycle_evidence,
            failure_classification,
            restart_stage,
        )
    ):
        errors.append(
            "a NORMAL cycle must use null parent_published_at, parent_cycle_evidence, failure_classification, and restart_stage"
        )
    if cycle_type == "REPAIR" and not _positive_text(parent_cycle_id):
        errors.append("a REPAIR cycle requires parent_cycle_id")
    if cycle_type == "REPAIR":
        if parent_published_at is None:
            errors.append("a REPAIR cycle requires timezone-aware parent_published_at")
        if not _http_link(parent_cycle_evidence):
            errors.append(
                "a REPAIR cycle requires an HTTP(S) parent_cycle_evidence link"
            )
        if failure_classification not in {"TEST_DEFECT", "ENVIRONMENT_FAILURE", "UNKNOWN"}:
            errors.append(
                "a REPAIR cycle requires failure_classification TEST_DEFECT, ENVIRONMENT_FAILURE, or UNKNOWN"
            )
        expected_restart = {
            "TEST_DEFECT": "EXECUTE_TEST",
            "ENVIRONMENT_FAILURE": "EXECUTE_TEST",
            "UNKNOWN": "EXECUTE_TEST",
        }.get(failure_classification)
        if expected_restart is not None and restart_stage != expected_restart:
            errors.append(
                f"{failure_classification} repair requires restart_stage {expected_restart}"
            )
    if payload.get("terminal_result") not in {
        "COMPLETED", "FAILED", "NEEDS_INPUT", "NEEDS_REGENERATION"
    }:
        errors.append(
            "terminal_result must be COMPLETED, FAILED, NEEDS_INPUT, or NEEDS_REGENERATION"
        )
    triggered_at = _timestamp(payload.get("triggered_at"))
    terminal_at = _timestamp(payload.get("terminal_at"))
    if triggered_at is None:
        errors.append("triggered_at must be a timezone-aware ISO-8601 timestamp")
    if terminal_at is None:
        errors.append("terminal_at must be a timezone-aware ISO-8601 timestamp")
    if (
        cycle_type == "REPAIR"
        and parent_published_at is not None
        and triggered_at is not None
        and parent_published_at > triggered_at
    ):
        errors.append("parent_published_at must not be after triggered_at")
    total = payload.get("trigger_to_terminal_seconds")
    _duration_error(errors, "trigger_to_terminal_seconds", total)
    if triggered_at is not None and terminal_at is not None:
        expected = (terminal_at - triggered_at).total_seconds()
        if not _non_negative_number(expected):
            errors.append("terminal_at must not be before triggered_at")
        if _non_negative_number(total) and abs(float(total) - expected) > 0.001:
            errors.append(
                "trigger_to_terminal_seconds must equal terminal_at - triggered_at"
            )

    stages = payload.get("stages")
    if not isinstance(stages, list):
        errors.append("stages must be an array")
        stages = []
    if [item.get("stage") for item in stages if isinstance(item, dict)] != STAGES:
        errors.append("stages must contain the five ordered workflow stages")
    previous_end: Optional[datetime] = None
    stage_statuses: List[Any] = []
    stage_durations: Dict[str, float] = {}
    stage_ends: Dict[str, datetime] = {}
    for index, item in enumerate(stages):
        path = f"stages[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{path} must be an object")
            continue
        required = {
            "stage", "started_at", "ended_at", "duration_seconds", "status",
        }
        if set(item) != required:
            errors.append(f"{path} must contain exactly: {', '.join(sorted(required))}")
        stage_name = item.get("stage")
        if not isinstance(stage_name, str) or stage_name not in STAGES:
            errors.append(f"{path}.stage must be a workflow stage name")
        status = item.get("status")
        stage_statuses.append(status)
        if status not in {"COMPLETED", "TERMINAL", "NOT_STARTED", "REUSED"}:
            errors.append(
                f"{path}.status must be COMPLETED, TERMINAL, NOT_STARTED, or REUSED"
            )
        start = _timestamp(item.get("started_at"))
        end = _timestamp(item.get("ended_at"))
        if status in {"NOT_STARTED", "REUSED"}:
            if item.get("started_at") is not None or item.get("ended_at") is not None:
                errors.append(f"{path} {status} requires null timestamps")
            if item.get("duration_seconds") != 0:
                errors.append(f"{path} {status} requires duration_seconds 0")
        elif start is None or end is None:
            errors.append(
                f"{path} started_at and ended_at must be timezone-aware ISO-8601 timestamps"
            )
        else:
            expected = (end - start).total_seconds()
            if expected < 0:
                errors.append(f"{path}.ended_at must not be before started_at")
            duration = item.get("duration_seconds")
            if _non_negative_number(duration) and abs(float(duration) - expected) > 0.001:
                errors.append(f"{path}.duration_seconds must equal ended_at - started_at")
            if previous_end is not None and start < previous_end:
                errors.append(f"{path}.started_at must not be before the prior stage ended_at")
            if triggered_at is not None and start < triggered_at:
                errors.append(f"{path}.started_at must not be before triggered_at")
            previous_end = end
            if isinstance(stage_name, str):
                stage_ends[stage_name] = end
                if _non_negative_number(item.get("duration_seconds")):
                    stage_durations[stage_name] = float(item["duration_seconds"])
        _duration_error(errors, f"{path}.duration_seconds", item.get("duration_seconds"))
    if stage_statuses:
        terminal_indexes = [
            index for index, status in enumerate(stage_statuses) if status == "TERMINAL"
        ]
        if len(terminal_indexes) != 1:
            errors.append("stages require exactly one TERMINAL status")
        else:
            terminal_index = terminal_indexes[0]
            terminal_stage = STAGES[terminal_index]
            allowed_before = {"COMPLETED"}
            if cycle_type == "REPAIR":
                allowed_before.add("REUSED")
            if any(status not in allowed_before for status in stage_statuses[:terminal_index]):
                errors.append("stages before TERMINAL must be COMPLETED or repair-cycle REUSED")
            if any(status != "NOT_STARTED" for status in stage_statuses[terminal_index + 1:]):
                errors.append("stages after TERMINAL must be NOT_STARTED")
            if payload.get("terminal_result") == "COMPLETED" and terminal_stage != "EVALUATE":
                errors.append(
                    "terminal_result COMPLETED requires EVALUATE as the terminal stage"
                )
            terminal_end = stage_ends.get(terminal_stage)
            if terminal_at is not None and terminal_end is not None and terminal_at != terminal_end:
                errors.append("terminal_at must equal the terminal stage ended_at")
            if cycle_type == "REPAIR" and restart_stage in STAGES:
                restart_index = STAGES.index(restart_stage)
                expected_prefix = ["REUSED"] * restart_index
                if stage_statuses[:restart_index] != expected_prefix:
                    errors.append(
                        f"repair stages before {restart_stage} must be REUSED"
                    )
                if stage_statuses[restart_index] == "REUSED":
                    errors.append(f"repair restart_stage {restart_stage} must run")
                if any(
                    status != "COMPLETED"
                    for status in stage_statuses[restart_index:terminal_index]
                ):
                    errors.append(
                        "repair stages from restart through before terminal must be COMPLETED"
                    )
    if cycle_type == "NORMAL" and "REUSED" in stage_statuses:
        errors.append("a NORMAL cycle must not contain REUSED stages")
    orchestration = payload.get("collection_orchestration")
    source_groups: List[Any] = []
    orchestration_mode = None
    if not isinstance(orchestration, dict):
        errors.append("collection_orchestration must be an object")
    else:
        required = {
            "source_groups", "mode", "fallback_code", "fallback_reason",
            "external_writer",
        }
        if set(orchestration) != required:
            errors.append(
                "collection_orchestration must contain exactly: "
                + ", ".join(sorted(required))
            )
        source_groups = orchestration.get("source_groups")
        if not isinstance(source_groups, list):
            errors.append("collection_orchestration.source_groups must be an array")
            source_groups = []
        else:
            if any(group not in WORKER_TYPES for group in source_groups):
                errors.append(
                    "collection_orchestration.source_groups must contain only CONTEXT, CODE, RISK"
                )
            if len(source_groups) != len(set(source_groups)):
                errors.append("collection_orchestration.source_groups must be unique")
        orchestration_mode = orchestration.get("mode")
        if orchestration_mode not in ORCHESTRATION_MODES:
            errors.append(
                "collection_orchestration.mode must be PARALLEL, SERIAL_FALLBACK, or NOT_APPLICABLE"
            )
        fallback_reason = orchestration.get("fallback_reason")
        fallback_code = orchestration.get("fallback_code")
        if orchestration_mode == "SERIAL_FALLBACK":
            if fallback_code not in FALLBACK_CODES:
                errors.append(
                    "SERIAL_FALLBACK fallback_code must be SPAWN_UNAVAILABLE, SPAWN_FAILED, or CONCURRENCY_LIMIT"
                )
            if not _positive_text(fallback_reason):
                errors.append("SERIAL_FALLBACK requires a concrete fallback_reason")
        else:
            if fallback_code is not None:
                errors.append(
                    "fallback_code must be null unless mode is SERIAL_FALLBACK"
                )
            if fallback_reason is not None:
                errors.append(
                    "fallback_reason must be null unless mode is SERIAL_FALLBACK"
                )
        if orchestration.get("external_writer") != "SUPERVISOR":
            errors.append("collection_orchestration.external_writer must be SUPERVISOR")

    workers = payload.get("workers")
    if not isinstance(workers, list):
        errors.append("workers must be an array")
        workers = []
    if len(workers) > 3:
        errors.append("workers permits at most 3 entries")
    worker_types: List[Any] = []
    for index, item in enumerate(workers):
        path = f"workers[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{path} must be an object")
            continue
        required = {
            "worker_type", "model_class", "queue_seconds", "tool_seconds",
            "model_seconds", "duration_seconds", "started_at", "ended_at",
            "outcome",
        }
        if set(item) != required:
            errors.append(f"{path} must contain exactly: {', '.join(sorted(required))}")
        worker_types.append(item.get("worker_type"))
        if item.get("worker_type") not in WORKER_TYPES:
            errors.append(f"{path}.worker_type must be one of CONTEXT, CODE, RISK")
        if item.get("model_class") not in MODEL_CLASSES:
            errors.append(f"{path}.model_class must be one of FAST, REASONING, NONE")
        if item.get("outcome") not in {"COMPLETED", "FAILED", "TIMED_OUT"}:
            errors.append(f"{path}.outcome must be COMPLETED, FAILED, or TIMED_OUT")
        worker_start = _timestamp(item.get("started_at"))
        worker_end = _timestamp(item.get("ended_at"))
        if worker_start is None or worker_end is None:
            errors.append(
                f"{path} started_at and ended_at must be timezone-aware ISO-8601 timestamps"
            )
        elif worker_end < worker_start:
            errors.append(f"{path}.ended_at must not be before started_at")
        for field in ("queue_seconds", "tool_seconds", "model_seconds", "duration_seconds"):
            _duration_error(errors, f"{path}.{field}", item.get(field))
        components = [item.get(name) for name in ("queue_seconds", "tool_seconds", "model_seconds")]
        if all(_non_negative_number(value) for value in components) and _non_negative_number(item.get("duration_seconds")):
            if abs(float(item["duration_seconds"]) - sum(float(value) for value in components)) > 0.001:
                errors.append(f"{path}.duration_seconds must equal queue + tool + model seconds")
            if worker_start is not None and worker_end is not None:
                elapsed = (worker_end - worker_start).total_seconds()
                if abs(float(item["duration_seconds"]) - elapsed) > 0.001:
                    errors.append(
                        f"{path}.duration_seconds must equal ended_at - started_at"
                    )
        if (
            item.get("worker_type") == "RISK"
            and _non_negative_number(item.get("duration_seconds"))
            and float(item["duration_seconds"]) > 90
        ):
            if item.get("outcome") == "TIMED_OUT":
                errors.append(
                    "TIMED_OUT RISK worker duration must not exceed 90 seconds"
                )
            else:
                errors.append("RISK worker duration must not exceed 90 seconds")
    if len(worker_types) != len(set(worker_types)):
        errors.append("workers must use unique worker_type values")
    context_reused = any(
        isinstance(item, dict)
        and item.get("stage") == "COLLECT_CONTEXT"
        and item.get("status") == "REUSED"
        for item in stages
    )
    if context_reused and workers:
        errors.append("workers must be empty when COLLECT_CONTEXT is REUSED")
    if context_reused:
        if orchestration_mode != "NOT_APPLICABLE" or source_groups:
            errors.append(
                "reused COLLECT_CONTEXT requires NOT_APPLICABLE orchestration and no source_groups"
            )
    elif {"CONTEXT", "CODE"}.issubset(set(source_groups)):
        if orchestration_mode not in {"PARALLEL", "SERIAL_FALLBACK"}:
            errors.append(
                "CONTEXT and CODE source groups require PARALLEL or SERIAL_FALLBACK"
            )
    elif orchestration_mode != "NOT_APPLICABLE":
        errors.append(
            "fewer than two independent CONTEXT/CODE source groups require NOT_APPLICABLE"
        )

    workers_by_type = {
        item.get("worker_type"): item
        for item in workers
        if isinstance(item, dict) and item.get("worker_type") in WORKER_TYPES
    }
    if orchestration_mode == "PARALLEL":
        if not {"CONTEXT", "CODE"}.issubset(workers_by_type):
            errors.append("PARALLEL collection requires CONTEXT and CODE worker records")
        else:
            context_start = _timestamp(workers_by_type["CONTEXT"].get("started_at"))
            context_end = _timestamp(workers_by_type["CONTEXT"].get("ended_at"))
            code_start = _timestamp(workers_by_type["CODE"].get("started_at"))
            code_end = _timestamp(workers_by_type["CODE"].get("ended_at"))
            if all(
                value is not None
                for value in (context_start, context_end, code_start, code_end)
            ) and max(context_start, code_start) >= min(context_end, code_end):
                errors.append(
                    "PARALLEL CONTEXT and CODE worker intervals must overlap"
                )
        missing_records = sorted(set(source_groups) - set(workers_by_type))
        if missing_records:
            errors.append(
                "PARALLEL collection is missing worker records for: "
                + ", ".join(missing_records)
            )
    context_duration = stage_durations.get("COLLECT_CONTEXT")
    if context_duration is not None and any(
        _non_negative_number(item.get("duration_seconds"))
        and float(item["duration_seconds"]) > context_duration
        for item in workers
        if isinstance(item, dict)
    ):
        errors.append("worker duration must not exceed COLLECT_CONTEXT duration")
    context_stage = next(
        (
            item for item in stages
            if isinstance(item, dict) and item.get("stage") == "COLLECT_CONTEXT"
        ),
        None,
    )
    context_start = _timestamp(context_stage.get("started_at")) if context_stage else None
    context_end = _timestamp(context_stage.get("ended_at")) if context_stage else None
    for index, item in enumerate(workers):
        if not isinstance(item, dict):
            continue
        worker_start = _timestamp(item.get("started_at"))
        worker_end = _timestamp(item.get("ended_at"))
        if (
            context_start is not None
            and context_end is not None
            and worker_start is not None
            and worker_end is not None
            and (worker_start < context_start or worker_end > context_end)
        ):
            errors.append(
                f"workers[{index}] interval must be inside COLLECT_CONTEXT"
            )

    ci = payload.get("ci")
    if not isinstance(ci, dict):
        errors.append("ci must be an object")
    else:
        required = {"formal_attempts", "queue_seconds", "execution_seconds"}
        if set(ci) != required:
            errors.append(f"ci must contain exactly: {', '.join(sorted(required))}")
        attempts = ci.get("formal_attempts")
        if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts not in {0, 1}:
            errors.append("ci.formal_attempts must be 0 or 1")
        for field in ("queue_seconds", "execution_seconds"):
            _duration_error(errors, f"ci.{field}", ci.get(field))
        execute_ran = any(
            isinstance(item, dict)
            and item.get("stage") == "EXECUTE_TEST"
            and item.get("status") in {"COMPLETED", "TERMINAL"}
            for item in stages
        )
        if attempts == 1 and not execute_ran:
            errors.append("ci.formal_attempts 1 requires EXECUTE_TEST to have run")
        execute_completed = any(
            isinstance(item, dict)
            and item.get("stage") == "EXECUTE_TEST"
            and item.get("status") == "COMPLETED"
            for item in stages
        )
        if execute_completed and attempts != 1:
            errors.append(
                "completed EXECUTE_TEST requires exactly one formal CI attempt"
            )
        if attempts == 0 and any(
            _non_negative_number(ci.get(field)) and float(ci[field]) != 0
            for field in ("queue_seconds", "execution_seconds")
        ):
            errors.append("ci.formal_attempts 0 requires zero CI durations")
        ci_components = [ci.get("queue_seconds"), ci.get("execution_seconds")]
        execute_duration = stage_durations.get("EXECUTE_TEST")
        if (
            execute_duration is not None
            and all(_non_negative_number(value) for value in ci_components)
            and sum(float(value) for value in ci_components) > execute_duration
        ):
            errors.append("CI duration must not exceed EXECUTE_TEST duration")

    publication = payload.get("publication")
    if not isinstance(publication, dict):
        errors.append("publication must be an object")
    else:
        required = {"writeback_seconds", "notification_seconds"}
        if set(publication) != required:
            errors.append(
                f"publication must contain exactly: {', '.join(sorted(required))}"
            )
        for field in required:
            _duration_error(errors, f"publication.{field}", publication.get(field))
        terminal_duration = None
        terminal_items = [
            item for item in stages
            if isinstance(item, dict) and item.get("status") == "TERMINAL"
        ]
        if len(terminal_items) == 1 and _non_negative_number(
            terminal_items[0].get("duration_seconds")
        ):
            terminal_duration = float(terminal_items[0]["duration_seconds"])
        publication_components = [
            publication.get("writeback_seconds"),
            publication.get("notification_seconds"),
        ]
        if (
            terminal_duration is not None
            and all(_non_negative_number(value) for value in publication_components)
            and sum(float(value) for value in publication_components) > terminal_duration
        ):
            errors.append("publication duration must not exceed terminal stage duration")

    sources = payload.get("sources")
    if not isinstance(sources, dict):
        errors.append("sources must be an object")
    else:
        required = {"fetched", "reused"}
        if set(sources) != required:
            errors.append(f"sources must contain exactly: {', '.join(sorted(required))}")
        for field in required:
            value = sources.get(field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                errors.append(f"sources.{field} must be a non-negative integer")
    model_classes = payload.get("model_classes_used")
    if (
        not isinstance(model_classes, list)
        or not model_classes
        or any(value not in MODEL_CLASSES for value in model_classes)
    ):
        errors.append("model_classes_used must contain only FAST, REASONING, NONE")
    elif len(model_classes) != len(set(model_classes)):
        errors.append("model_classes_used must not contain duplicates")
    escalations = payload.get("model_escalations")
    if isinstance(escalations, bool) or not isinstance(escalations, int) or escalations < 0:
        errors.append("model_escalations must be a non-negative integer")

    return errors


def main(argv: List[str]) -> int:
    if len(argv) != 2:
        print("usage: validate_workflow_timing.py <workflow-timing.json>", file=sys.stderr)
        return 2
    try:
        payload: Dict[str, Any] = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"cannot read workflow timing: {exc}", file=sys.stderr)
        return 1
    errors = validate_payload(payload)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print("workflow timing is valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
