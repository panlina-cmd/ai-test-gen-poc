#!/usr/bin/env python3
"""Validate one deterministic canonical Test Document revision transition."""

from pathlib import Path
import sys
from typing import Dict, List, Optional, Sequence

from validate_test_document import (
    REQUIRED_HEADINGS,
    TABLE_HEADERS,
    _frontmatter,
    _section,
    _table,
    validate_text,
)


FORWARD_TRANSITIONS = {
    "CONTEXT_READY": {"PLANNED"},
    "PLANNED": {"GENERATED"},
    "GENERATED": {"EXECUTED"},
    "EXECUTED": {"COMPLETED", "FAILED"},
    "COMPLETED": set(),
    "FAILED": set(),
}

WORKFLOW_OWNER = {
    "DESIGN_TEST": "Test Plan",
    "GENERATE_TEST": "Generated Artifacts",
    "EXECUTE_TEST": "Execution Results",
    "EVALUATE": "Evaluation and Gate",
}
WORKFLOW_INPUT_STATE = {
    "DESIGN_TEST": "CONTEXT_READY",
    "GENERATE_TEST": "PLANNED",
    "EXECUTE_TEST": "GENERATED",
    "EVALUATE": "EXECUTED",
}

IMMUTABLE_METADATA = {
    "schema_version",
    "template_version",
    "workflow_version",
    "run_key",
    "target_repository",
    "document_id",
    "context_bundle_id",
    "context_bundle_url",
    "context_bundle_hash",
    "test_document_url",
}

MUTABLE_METADATA = {
    "current_stage",
    "last_workflow_stage",
    "last_result",
    "document_revision",
    "updated_at",
    "reset_from_revision",
    "invalidation_reason",
    "test_intent_ids",
}

PENDING_BODIES = {
    "Generated Artifacts": "_Pending: GENERATE_TEST._",
    "Execution Results": "_Pending: EXECUTE_TEST in Internal PR CI._",
    "Evaluation and Gate": "_Pending: EVALUATE._",
}


def _sections(text: str) -> Dict[str, str]:
    names = [heading.removeprefix("## ") for heading in REQUIRED_HEADINGS]
    return {
        name: _section(
            text,
            name,
            REQUIRED_HEADINGS[index + 1] if index + 1 < len(names) else "",
        )
        for index, name in enumerate(names)
    }


def _document_preamble(text: str) -> str:
    """Return all body content before the first owned H2 section."""

    first_section = text.find(REQUIRED_HEADINGS[0])
    if first_section < 0:
        return text
    frontmatter_end = text.find("\n---\n", 4)
    body_start = frontmatter_end + len("\n---\n") if frontmatter_end >= 0 else 0
    return text[body_start:first_section]


def _frontmatter_skeleton(text: str) -> str:
    """Mask permitted values while retaining all other frontmatter bytes."""

    if not text.startswith("---\n"):
        return ""
    end = text.find("\n---\n", 4)
    if end < 0:
        return ""
    lines = []
    for line in text[4:end].splitlines():
        key = line.split(":", 1)[0].strip() if ":" in line else ""
        if key in {"reset_from_revision", "invalidation_reason"}:
            continue
        if key in {
            "current_stage",
            "last_workflow_stage",
            "last_result",
            "document_revision",
            "updated_at",
            "test_intent_ids",
        }:
            lines.append(f"{key}: <mutable>")
        else:
            lines.append(line)
    return "\n".join(lines)


def _body(section: str) -> str:
    parts = section.split("\n", 1)
    return parts[1].strip() if len(parts) == 2 else ""


def _history_rows(text: str) -> List[List[str]]:
    section = _sections(text)["Stage History"]
    _, rows = _table(section, TABLE_HEADERS["Stage History"])
    return rows


def _positive_int(value: str) -> Optional[int]:
    if not value.isdigit() or int(value) < 1:
        return None
    return int(value)


def _explicit_reset(
    metadata: Dict[str, str], previous_revision: Optional[int]
) -> bool:
    reset_revision = _positive_int(metadata.get("reset_from_revision", ""))
    reason = metadata.get("invalidation_reason", "").strip()
    return (
        previous_revision is not None
        and reset_revision == previous_revision
        and bool(reason)
        and reason.upper() not in {"TBD", "TODO", "N/A", "NA", "-"}
    )


def _is_reset_transition(previous_stage: str, next_stage: str) -> bool:
    if next_stage == "PLANNED":
        return previous_stage in {"GENERATED", "EXECUTED", "COMPLETED", "FAILED"}
    if next_stage == "GENERATED":
        return previous_stage in {"EXECUTED", "COMPLETED", "FAILED"}
    return False


def _validate_reset_sections(
    errors: List[str], next_stage: str, next_sections: Dict[str, str]
) -> None:
    required_pending = (
        ("Generated Artifacts", "Execution Results", "Evaluation and Gate")
        if next_stage == "PLANNED"
        else ("Execution Results", "Evaluation and Gate")
    )
    for section_name in required_pending:
        expected = PENDING_BODIES[section_name]
        if _body(next_sections[section_name]) != expected:
            errors.append(
                f"Invalidation reset to {next_stage} must reset {section_name} "
                f"to `{expected}`"
            )


def validate_transition(previous_text: str, next_text: str) -> List[str]:
    """Return actionable errors for a previous -> next document revision."""

    errors: List[str] = []
    previous_metadata = _frontmatter(previous_text)
    next_metadata = _frontmatter(next_text)
    previous_stage = previous_metadata.get("current_stage", "")
    next_stage = next_metadata.get("current_stage", "")
    workflow_stage = next_metadata.get("last_workflow_stage", "")
    result = next_metadata.get("last_result", "")

    # NEEDS_INPUT is intentionally a Meegle control-plane result. It does not
    # mutate the canonical Test Document or consume a document revision.
    if next_stage == "NEEDS_INPUT":
        errors.append(
            "NEEDS_INPUT is a Meegle stage result, not a canonical Test Document stage"
        )

    for error in validate_text(previous_text):
        errors.append(f"Previous document is invalid: {error}")
    for error in validate_text(next_text):
        errors.append(f"Next document is invalid: {error}")

    previous_revision = _positive_int(
        previous_metadata.get("document_revision", "")
    )
    next_revision = _positive_int(next_metadata.get("document_revision", ""))

    for field in sorted(IMMUTABLE_METADATA):
        if previous_metadata.get(field) != next_metadata.get(field):
            errors.append(f"Immutable frontmatter field changed: {field}")

    if (
        previous_metadata.get("test_intent_ids")
        != next_metadata.get("test_intent_ids")
        and (previous_stage, next_stage) != ("CONTEXT_READY", "PLANNED")
    ):
        errors.append(
            "test_intent_ids may change only on CONTEXT_READY -> PLANNED"
        )

    all_metadata = set(previous_metadata) | set(next_metadata)
    for field in sorted(all_metadata - IMMUTABLE_METADATA - MUTABLE_METADATA):
        if previous_metadata.get(field) != next_metadata.get(field):
            errors.append(f"Unowned frontmatter field changed: {field}")
    if _frontmatter_skeleton(previous_text) != _frontmatter_skeleton(next_text):
        errors.append("Frontmatter changed outside permitted fields")

    if previous_revision is not None and next_revision is not None:
        if next_revision != previous_revision + 1:
            errors.append(
                "document_revision must increment by exactly 1: "
                f"{previous_revision} -> {next_revision}"
            )

    explicit_reset = _explicit_reset(next_metadata, previous_revision)
    reset_transition = _is_reset_transition(previous_stage, next_stage)
    failure_transition = result in {"FAILED", "NEEDS_REGENERATION"}
    evaluation_failure = failure_transition and workflow_stage == "EVALUATE"
    execution_failure = failure_transition and workflow_stage == "EXECUTE_TEST"
    history_only_failure = failure_transition and workflow_stage not in {
        "EXECUTE_TEST",
        "EVALUATE",
    }
    legal_forward = next_stage in FORWARD_TRANSITIONS.get(previous_stage, set())
    expected_input_state = WORKFLOW_INPUT_STATE.get(workflow_stage)
    if (
        expected_input_state
        and previous_stage != expected_input_state
        and not (reset_transition and explicit_reset)
    ):
        errors.append(
            f"{workflow_stage} requires document state {expected_input_state}, "
            f"got {previous_stage}"
        )
    if history_only_failure:
        legal_forward = next_stage == previous_stage
    elif execution_failure:
        legal_forward = previous_stage == "GENERATED" and next_stage == "FAILED"
    elif evaluation_failure:
        legal_forward = previous_stage == "EXECUTED" and next_stage == "FAILED"
    reset_metadata_changed = any(
        previous_metadata.get(field) != next_metadata.get(field)
        for field in ("reset_from_revision", "invalidation_reason")
    )

    if reset_metadata_changed and not (reset_transition and explicit_reset):
        errors.append(
            "Reset metadata may change only during an explicit invalidation reset"
        )

    if reset_transition and not explicit_reset:
        if next_stage == "PLANNED":
            errors.append(
                "Changing Test Plan after artifacts exist requires an explicit "
                "invalidation reset"
            )
        else:
            errors.append(
                "Changing generated artifact identity after execution requires an "
                "explicit invalidation reset"
            )
    if not legal_forward and not (reset_transition and explicit_reset):
        errors.append(f"Illegal stage transition: {previous_stage} -> {next_stage}")

    previous_history = _history_rows(previous_text)
    next_history = _history_rows(next_text)
    if len(next_history) != len(previous_history) + 1:
        errors.append("Stage History must append exactly one row")
    if next_history[: len(previous_history)] != previous_history:
        errors.append("Existing Stage History rows must not change")

    previous_sections = _sections(previous_text)
    next_sections = _sections(next_text)
    if next_history:
        canonical_row = "| " + " | ".join(next_history[-1]) + " |"
        previous_history_body = previous_sections["Stage History"]
        separator = "" if previous_history_body.endswith("\n") else "\n"
        expected_history = previous_history_body + separator + canonical_row + "\n"
        if next_sections["Stage History"] != expected_history:
            errors.append(
                "Stage History must preserve its existing body exactly and append "
                "one canonical row"
            )

    if _document_preamble(previous_text) != _document_preamble(next_text):
        errors.append("Document preamble and H1 must not change")
    if previous_sections["Context Reference"] != next_sections["Context Reference"]:
        errors.append("Context Reference is frozen after CONTEXT_READY")

    if reset_transition and explicit_reset:
        owner_name = workflow_stage
        owned_section = WORKFLOW_OWNER.get(workflow_stage, "")
        _validate_reset_sections(errors, next_stage, next_sections)
        reset_sections = (
            {"Generated Artifacts", "Execution Results", "Evaluation and Gate"}
            if next_stage == "PLANNED"
            else {"Execution Results", "Evaluation and Gate"}
        )
        allowed_changes = {owned_section} | reset_sections
    elif history_only_failure:
        owner_name, owned_section = workflow_stage, ""
        allowed_changes = set()
    elif execution_failure:
        owner_name = workflow_stage
        owned_section = WORKFLOW_OWNER[workflow_stage]
        allowed_changes = {owned_section, "Evaluation and Gate"}
    else:
        owner_name = workflow_stage or "UNKNOWN"
        owned_section = WORKFLOW_OWNER.get(workflow_stage, "")
        allowed_changes = {owned_section}

    for section_name in (
        "Test Plan",
        "Generated Artifacts",
        "Execution Results",
        "Evaluation and Gate",
    ):
        if (
            previous_sections[section_name] != next_sections[section_name]
            and section_name not in allowed_changes
        ):
            errors.append(f"{owner_name} cannot change section: {section_name}")

    return errors


def main(argv: Sequence[str]) -> int:
    if len(argv) != 3:
        print(
            "Usage: validate_test_document_transition.py <previous.md> <next.md>",
            file=sys.stderr,
        )
        return 2
    previous_path, next_path = (Path(argument) for argument in argv[1:])
    missing = [path for path in (previous_path, next_path) if not path.is_file()]
    if missing:
        print(f"FAIL: file does not exist: {missing[0]}", file=sys.stderr)
        return 2
    errors = validate_transition(
        previous_path.read_text(encoding="utf-8"),
        next_path.read_text(encoding="utf-8"),
    )
    if errors:
        print(f"FAIL: {previous_path} -> {next_path}")
        for error in errors:
            print(f"- {error}")
        return 1
    print(f"PASS: {previous_path} -> {next_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
