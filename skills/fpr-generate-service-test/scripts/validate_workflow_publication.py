#!/usr/bin/env python3
"""Validate one canonical Test Document and its Meegle milestone as a publication."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any, Iterable
from urllib.parse import urlparse

from validate_stage_update import compute_evidence_hash, validate_payload
from validate_test_document import (
    TABLE_HEADERS,
    TEST_INTENT_DEFINITION_HEADER,
    _frontmatter,
    _section,
    _subsection,
    _table,
    validate_text,
)
from validate_test_document_transition import validate_transition


def _latest_history(text: str) -> list[str] | None:
    section = _section(text, "Stage History")
    _, rows = _table(section, TABLE_HEADERS["Stage History"])
    return rows[-1] if rows else None


def _link_target(value: str) -> str:
    if value.startswith("[") and "](" in value and value.endswith(")"):
        return value.rsplit("](", 1)[1][:-1]
    return value


def _document_ci_run_ids(text: str, target_repository: str) -> set[int]:
    section = _section(text, "Execution Results", "## Evaluation and Gate")
    header, rows = _table(section, TABLE_HEADERS["Execution Results"])
    if "CI Evidence" not in header:
        return set()
    index = header.index("CI Evidence")
    run_ids: set[int] = set()
    for row in rows:
        if len(row) <= index:
            continue
        parsed = urlparse(_link_target(row[index]))
        parts = parsed.path.strip("/").split("/")
        if len(parts) == 5 and parts[2:4] == ["actions", "runs"]:
            if f"{parts[0]}/{parts[1]}" == target_repository and parts[4].isdigit():
                run_ids.add(int(parts[4]))
    return run_ids


def _validate_repository_commit_links(
    text: str, target_repository: str, target_commit: str | None, errors: list[str]
) -> None:
    section = _section(text, "Generated Artifacts", "## Execution Results")
    header, rows = _table(section, TABLE_HEADERS["Generated Artifacts"])
    for field in ("Repository Artifact", "Test PR", "Commit"):
        if field not in header:
            continue
        index = header.index(field)
        for number, row in enumerate(rows, start=1):
            if len(row) <= index:
                continue
            parsed = urlparse(_link_target(row[index]))
            parts = parsed.path.strip("/").split("/")
            if len(parts) < 2 or f"{parts[0]}/{parts[1]}" != target_repository:
                errors.append(
                    f"Generated Artifacts row {number} {field} must use "
                    f"target_repository {target_repository!r}"
                )
                continue
            if target_commit and field == "Commit":
                if len(parts) != 4 or parts[2:] != ["commit", target_commit]:
                    errors.append(
                        f"Generated Artifacts row {number} Commit must identify "
                        f"target_commit {target_commit!r}"
                    )
            if target_commit and field == "Repository Artifact":
                if len(parts) < 4 or parts[2:4] != ["blob", target_commit]:
                    errors.append(
                        f"Generated Artifacts row {number} Repository Artifact must "
                        f"identify target_commit {target_commit!r}"
                    )


def validate_publication(
    document_text: str | None,
    payload: Any,
    *,
    previous_text: str | None = None,
    context_bundle_text: str | None = None,
    allowed_hosts: Iterable[str] | None = None,
) -> list[str]:
    """Return cross-artifact errors before publishing a document or milestone."""

    errors = [
        f"Milestone: {error}"
        for error in validate_payload(payload, allowed_hosts=allowed_hosts)
    ]
    if not isinstance(payload, dict):
        return errors

    pre_document_context = (
        payload.get("stage") == "COLLECT_CONTEXT"
        and payload.get("test_document") is None
    )
    if document_text is None:
        if not pre_document_context:
            errors.append("A canonical Test Document is required for this publication")
        if previous_text is not None:
            errors.append("previous document cannot be supplied without a current document")
        return errors

    if context_bundle_text is None:
        errors.append("ContextBundle bytes are required for document publication")

    for error in validate_text(document_text):
        errors.append(f"Test Document: {error}")
    if previous_text is not None and payload.get("result") != "NEEDS_INPUT":
        for error in validate_transition(previous_text, document_text):
            errors.append(f"Transition: {error}")

    metadata = _frontmatter(document_text)
    if context_bundle_text is not None:
        bundle_metadata = _frontmatter(context_bundle_text)
        actual_bundle_hash = hashlib.sha256(context_bundle_text.encode("utf-8")).hexdigest()
        if metadata.get("context_bundle_hash") != f"sha256:{actual_bundle_hash}":
            errors.append("ContextBundle SHA-256 must match exact supplied Bundle bytes")
        if metadata.get("context_bundle_id") != bundle_metadata.get("bundle_id"):
            errors.append("ContextBundle ID must match supplied Bundle frontmatter")
        requirement_section = context_bundle_text[
            context_bundle_text.find("## 2. Requirements and Scope") :
            context_bundle_text.find("## 3. Domain Model and Business Flow")
        ]
        requirement_header, requirement_rows = _table(
            requirement_section,
            [
                "ID", "Current Behaviour", "Desired Behaviour",
                "Acceptance Criteria", "Scope", "Status", "Evidence",
            ],
        )
        bundle_requirements = {
            row[requirement_header.index("ID")]
            for row in requirement_rows
            if "ID" in requirement_header and len(row) > requirement_header.index("ID")
        }
        intent_section = _subsection(
            _section(document_text, "Test Plan", "## Generated Artifacts"),
            "Test Intent Definitions",
        )
        intent_header, intent_rows = _table(
            intent_section, TEST_INTENT_DEFINITION_HEADER
        )
        if all(field in intent_header for field in ("Test Intent", "Requirement ID")):
            intent_index = intent_header.index("Test Intent")
            requirement_index = intent_header.index("Requirement ID")
            for row in intent_rows:
                if len(row) <= max(intent_index, requirement_index):
                    continue
                if row[requirement_index] not in bundle_requirements:
                    errors.append(
                        f"Test Intent {row[intent_index]} references unknown "
                        f"ContextBundle requirement: {row[requirement_index]}"
                    )
    document = payload.get("test_document")
    if not isinstance(document, dict):
        errors.append("Milestone test_document must identify the canonical document")
        return errors

    initial_context_creation = (
        payload.get("stage") == "COLLECT_CONTEXT"
        and payload.get("result") == "CONTEXT_READY"
        and metadata.get("current_stage") == "CONTEXT_READY"
        and metadata.get("document_revision") == "1"
        and document.get("revision") == 1
    )
    if previous_text is None and not initial_context_creation:
        errors.append(
            "previous document is required for every post-creation publication"
        )

    identity_pairs = {
        "workflow_version": (metadata.get("workflow_version"), payload.get("workflow_version")),
        "run_key": (metadata.get("run_key"), payload.get("run_key")),
        "target_repository": (
            metadata.get("target_repository"),
            payload.get("target_repository"),
        ),
        "test_document_url": (metadata.get("test_document_url"), document.get("url")),
        "document_revision": (metadata.get("document_revision"), str(document.get("revision", ""))),
    }
    for field, (document_value, milestone_value) in identity_pairs.items():
        if document_value != milestone_value:
            errors.append(
                f"Cross-artifact {field} mismatch: document={document_value!r}, "
                f"milestone={milestone_value!r}"
            )

    actual_hash = hashlib.sha256(document_text.encode("utf-8")).hexdigest()
    if document.get("sha256") != actual_hash:
        errors.append(
            "Milestone test_document.sha256 must hash the exact canonical document bytes"
        )

    target_repository = payload.get("target_repository")
    target_commit = payload.get("target_commit")
    if isinstance(target_repository, str):
        _validate_repository_commit_links(
            document_text, target_repository, target_commit, errors
        )
        execution_run_ids = _document_ci_run_ids(document_text, target_repository)
        milestone_run_ids = {
            item.get("run_id")
            for item in payload.get("artifacts", [])
            if isinstance(item, dict)
            and item.get("type") in {"github_ci_run", "ci_report", "evaluation_evidence"}
            and isinstance(item.get("run_id"), int)
        }
        if execution_run_ids and milestone_run_ids and execution_run_ids != milestone_run_ids:
            errors.append(
                "Milestone GitHub CI run_id must equal the canonical document execution run_id"
            )

    # NEEDS_INPUT is a Meegle-only result and consumes no document revision.
    if payload.get("result") == "NEEDS_INPUT":
        if previous_text is not None and document_text != previous_text:
            errors.append("NEEDS_INPUT must not mutate the canonical Test Document")
        return errors

    latest = _latest_history(document_text)
    if latest and len(latest) == len(TABLE_HEADERS["Stage History"]):
        expected = {
            "Stage": payload.get("stage"),
            "Result": payload.get("result"),
            "Evidence Hash": compute_evidence_hash(payload),
        }
        for field, value in expected.items():
            index = TABLE_HEADERS["Stage History"].index(field)
            if latest[index] != value:
                errors.append(
                    f"latest Stage History {field} must equal milestone {field}: {value!r}"
                )
    else:
        errors.append("Test Document requires a latest Stage History row")

    return errors


def _hosts(path: Path | None) -> set[str] | None:
    if path is None:
        return None
    value = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(value, dict):
        value = value.get("allowed_hosts")
    if not isinstance(value, list):
        raise ValueError("allowed-hosts must be a JSON array or allowed_hosts object")
    return set(value)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("milestone", type=Path)
    parser.add_argument("--document", type=Path)
    parser.add_argument("--previous-document", type=Path)
    parser.add_argument("--context-bundle", type=Path)
    parser.add_argument("--allowed-hosts", type=Path)
    args = parser.parse_args()
    payload = json.loads(args.milestone.read_text(encoding="utf-8"))
    document = args.document.read_text(encoding="utf-8") if args.document else None
    previous = (
        args.previous_document.read_text(encoding="utf-8")
        if args.previous_document
        else None
    )
    context_bundle = (
        args.context_bundle.read_text(encoding="utf-8")
        if args.context_bundle
        else None
    )
    errors = validate_publication(
        document,
        payload,
        previous_text=previous,
        context_bundle_text=context_bundle,
        allowed_hosts=_hosts(args.allowed_hosts),
    )
    if errors:
        print("FAIL")
        for error in errors:
            print(f"- {error}")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
