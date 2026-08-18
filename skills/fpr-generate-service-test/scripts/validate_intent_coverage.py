#!/usr/bin/env python3
"""Reconcile Context acceptance criteria through TestGen output artifacts."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
from typing import Any, Sequence


CONTEXT_ACCEPTANCE_CRITERIA_HEADER = [
    "ID",
    "Current Behaviour",
    "Desired Behaviour",
    "Acceptance Criteria",
    "Scope",
    "Status",
    "Evidence",
]
TEST_INTENT_DEFINITION_HEADER = [
    "Test Intent",
    "Requirement ID",
    "Fault Hypothesis",
    "Evidence",
]
INTENT_DISPOSITION_LEDGER_HEADER = [
    "Intent ID",
    "Requirement IDs",
    "Risk",
    "Scope",
    "Disposition",
    "Mapping",
    "Coverage Layer",
    "Equivalence",
    "Evidence",
    "Owner",
    "Unblock Condition",
]

INTENT_ID = re.compile(r"^TI-[0-9]{3}$")
AC_ID = re.compile(r"^AC-[0-9]{3}$")
CASE_ID = re.compile(r"^TC-[0-9]{3,}$")


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _separator(cells: Sequence[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)


def _tables(text: str, expected_header: Sequence[str]) -> list[list[list[str]]]:
    lines = text.splitlines()
    tables: list[list[list[str]]] = []
    for index, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            continue
        if _cells(line) != list(expected_header):
            continue
        rows: list[list[str]] = []
        for row_line in lines[index + 1 :]:
            if not row_line.lstrip().startswith("|"):
                break
            row = _cells(row_line)
            if not _separator(row):
                rows.append(row)
        tables.append(rows)
    return tables


def _canonical_ids(value: str, pattern: re.Pattern[str]) -> list[str]:
    ids = value.split(", ") if value else []
    if not ids or value != ", ".join(ids) or not all(pattern.fullmatch(item) for item in ids):
        return []
    return ids


def _object_members(
    value: Any, label: str, errors: list[str]
) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    objects: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            errors.append(f"{label}[{index}] must be an object")
        else:
            objects.append(item)
    return objects


def validate_intent_coverage(
    context: str,
    document: str,
    manifest: Any,
    reliability: Any,
) -> list[str]:
    """Return deterministic cross-artifact coverage errors."""

    errors: list[str] = []
    context_tables = _tables(context, CONTEXT_ACCEPTANCE_CRITERIA_HEADER)
    if len(context_tables) != 1 or not context_tables[0]:
        errors.append(
            "ContextBundle requires exactly one non-empty Acceptance Criteria table"
        )
        context_rows: list[list[str]] = []
    else:
        context_rows = context_tables[0]
    context_acs = [
        row[0]
        for row in context_rows
        if len(row) == len(CONTEXT_ACCEPTANCE_CRITERIA_HEADER)
        and AC_ID.fullmatch(row[0])
    ]
    for ac_id in sorted(set(context_acs)):
        if context_acs.count(ac_id) > 1:
            errors.append(f"Duplicate Context acceptance criterion: {ac_id}")

    definition_tables = _tables(document, TEST_INTENT_DEFINITION_HEADER)
    if len(definition_tables) != 1 or not definition_tables[0]:
        errors.append(
            "Test Document requires exactly one non-empty Test Intent Definitions table"
        )
        definition_rows: list[list[str]] = []
    else:
        definition_rows = definition_tables[0]
    declared_intents = [
        row[0]
        for row in definition_rows
        if len(row) == len(TEST_INTENT_DEFINITION_HEADER)
        and INTENT_ID.fullmatch(row[0])
    ]
    for intent_id in sorted(set(declared_intents)):
        if declared_intents.count(intent_id) > 1:
            errors.append(f"Duplicate declared Intent: {intent_id}")

    ledger_tables = _tables(document, INTENT_DISPOSITION_LEDGER_HEADER)
    if len(ledger_tables) != 1 or not ledger_tables[0]:
        errors.append(
            "Test Document v1.2 regeneration upgrade required: missing canonical "
            "Intent Disposition Ledger"
        )
        ledger_rows: list[list[str]] = []
    else:
        ledger_rows = ledger_tables[0]
    ledger: dict[str, dict[str, str]] = {}
    ledger_intent_ids: list[str] = []
    ledger_requirements: dict[str, list[str]] = {}
    ledger_cases: dict[str, list[str]] = {}
    for number, row in enumerate(ledger_rows, start=1):
        if len(row) != len(INTENT_DISPOSITION_LEDGER_HEADER):
            errors.append(
                f"Intent Disposition Ledger row {number} must contain exactly "
                f"{len(INTENT_DISPOSITION_LEDGER_HEADER)} cells"
            )
            continue
        values = dict(zip(INTENT_DISPOSITION_LEDGER_HEADER, row))
        intent_id = values["Intent ID"]
        ledger_intent_ids.append(intent_id)
        ledger.setdefault(intent_id, values)
        requirement_ids = _canonical_ids(values["Requirement IDs"], AC_ID)
        ledger_requirements[intent_id] = requirement_ids
        ledger_cases[intent_id] = _canonical_ids(values["Mapping"], CASE_ID)
        for requirement_id in requirement_ids:
            if requirement_id not in context_acs:
                errors.append(
                    f"Intent {intent_id} references unknown Context acceptance "
                    f"criterion {requirement_id}"
                )
    for intent_id in sorted(set(ledger_intent_ids)):
        if ledger_intent_ids.count(intent_id) > 1:
            errors.append(f"Duplicate Intent disposition: {intent_id}")
    for intent_id in sorted(set(declared_intents) - set(ledger_intent_ids)):
        errors.append(f"Declared Intent {intent_id} has no disposition")
    for intent_id in sorted(set(ledger_intent_ids) - set(declared_intents)):
        errors.append(f"Intent disposition {intent_id} is not declared")
    for ac_id in sorted(set(context_acs)):
        if not any(ac_id in requirement_ids for requirement_ids in ledger_requirements.values()):
            errors.append(
                f"Context acceptance criterion {ac_id} has no Intent disposition"
            )

    if not isinstance(manifest, dict):
        errors.append("manifest must be a JSON object")
        manifest_cases: list[dict[str, Any]] = []
    else:
        raw_manifest_cases = manifest.get("testCases")
        if not isinstance(raw_manifest_cases, list):
            errors.append("manifest.testCases must be an array")
        manifest_cases = _object_members(
            raw_manifest_cases, "manifest.testCases", errors
        )
    manifest_by_case: dict[str, dict[str, Any]] = {}
    manifest_case_ids: list[str] = []
    for case in manifest_cases:
        case_id = case.get("id")
        if not isinstance(case_id, str) or not CASE_ID.fullmatch(case_id):
            errors.append("Manifest Test Case ID must match TC-nnn")
            continue
        manifest_case_ids.append(case_id)
        manifest_by_case.setdefault(case_id, case)
    for case_id in sorted(set(manifest_case_ids)):
        if manifest_case_ids.count(case_id) > 1:
            errors.append(f"Duplicate manifest Test Case: {case_id}")

    if not isinstance(reliability, dict):
        errors.append("reliability must be a JSON object")
        emitted_cases: list[dict[str, Any]] = []
        withheld_items: list[dict[str, Any]] = []
    else:
        raw_emitted_cases = reliability.get("cases")
        raw_withheld = reliability.get("withheldIntents")
        if not isinstance(raw_emitted_cases, list):
            errors.append("reliability.cases must be an array")
        if not isinstance(raw_withheld, list):
            errors.append("reliability.withheldIntents must be an array")
        emitted_cases = _object_members(
            raw_emitted_cases, "reliability.cases", errors
        )
        withheld_items = _object_members(
            raw_withheld, "reliability.withheldIntents", errors
        )

    emitted_by_case: dict[str, list[str]] = {}
    emitted_intents: list[str] = []
    reliability_case_ids: list[str] = []
    for case in emitted_cases:
        case_id = case.get("id")
        if not isinstance(case_id, str) or not CASE_ID.fullmatch(case_id):
            errors.append("Reliability Test Case ID must match TC-nnn")
            continue
        reliability_case_ids.append(case_id)
        intent_ids = case.get("intentIds")
        if not isinstance(intent_ids, list):
            errors.append(f"Reliability case {case_id} intentIds must be an array")
            continue
        valid_intents: list[str] = []
        for index, intent_id in enumerate(intent_ids):
            if not isinstance(intent_id, str) or not INTENT_ID.fullmatch(intent_id):
                errors.append(
                    f"Reliability Case {case_id} has invalid intentId at index "
                    f"{index}: {intent_id}"
                )
            else:
                valid_intents.append(intent_id)
        for intent_id in sorted(set(valid_intents)):
            if valid_intents.count(intent_id) > 1:
                errors.append(
                    f"Reliability Case {case_id} maps duplicate Intent: {intent_id}"
                )
        emitted_by_case.setdefault(case_id, []).extend(valid_intents)
        emitted_intents.extend(valid_intents)
    for case_id in sorted(set(reliability_case_ids)):
        if reliability_case_ids.count(case_id) > 1:
            errors.append(f"Duplicate Reliability Test Case: {case_id}")

    withheld_intents: list[str] = []
    withheld_requirements: dict[str, list[str]] = {}
    withheld_risks: dict[str, Any] = {}
    withheld_scopes: dict[str, Any] = {}
    for item in withheld_items:
        intent_id = item.get("intentId")
        if not isinstance(intent_id, str) or not INTENT_ID.fullmatch(intent_id):
            errors.append("Reliability withheld Intent ID must match TI-nnn")
            continue
        withheld_intents.append(intent_id)
        requirement_ids = item.get("requirementIds")
        valid_requirements: list[str] = []
        if not isinstance(requirement_ids, list):
            errors.append(
                f"Reliability withheld Intent {intent_id} requirementIds must be an array"
            )
        else:
            for index, requirement_id in enumerate(requirement_ids):
                if not isinstance(requirement_id, str) or not AC_ID.fullmatch(
                    requirement_id
                ):
                    errors.append(
                        f"Reliability withheld Intent {intent_id} has invalid "
                        f"requirementId at index {index}: {requirement_id}"
                    )
                else:
                    valid_requirements.append(requirement_id)
        withheld_requirements[intent_id] = valid_requirements
        withheld_risks[intent_id] = item.get("risk")
        withheld_scopes[intent_id] = item.get("scope")
    for intent_id in sorted(set(withheld_intents)):
        if withheld_intents.count(intent_id) > 1:
            errors.append(f"Duplicate Reliability withheld Intent: {intent_id}")
    for intent_id in sorted(set(emitted_intents).intersection(withheld_intents)):
        errors.append(f"Reliability intent {intent_id} is both emitted and withheld")

    case_to_ledger_intents: dict[str, list[str]] = {}
    for intent_id, case_ids in ledger_cases.items():
        for case_id in case_ids:
            case_to_ledger_intents.setdefault(case_id, []).append(intent_id)

    for intent_id, values in ledger.items():
        disposition = values["Disposition"]
        case_ids = ledger_cases.get(intent_id, [])
        if intent_id in withheld_intents and disposition != "WITHHELD_LOW_CONFIDENCE":
            errors.append(
                f"Reliability withheld Intent {intent_id} contradicts disposition "
                f"{disposition}"
            )
        if intent_id in emitted_intents and disposition != "GENERATED_CASE":
            errors.append(
                f"Reliability emitted Intent {intent_id} contradicts disposition "
                f"{disposition}"
            )
        if disposition == "GENERATED_CASE":
            for case_id in case_ids:
                if case_id not in manifest_by_case:
                    errors.append(
                        f"Generated Intent {intent_id} references missing manifest Case {case_id}"
                    )
                if intent_id not in emitted_by_case.get(case_id, []):
                    errors.append(
                        f"Generated Intent {intent_id} is missing from Reliability Case {case_id}"
                    )
        elif disposition == "BLOCKED_CASE":
            for case_id in case_ids:
                if case_id not in manifest_by_case:
                    errors.append(
                        f"Blocked Intent {intent_id} references missing manifest Case {case_id}"
                    )
        elif disposition == "WITHHELD_LOW_CONFIDENCE":
            if intent_id not in withheld_intents:
                errors.append(
                    f"Withheld Intent {intent_id} is missing from Reliability withheldIntents"
                )

    for intent_id in sorted(set(emitted_intents) - set(ledger)):
        errors.append(f"Reliability emitted unknown Intent: {intent_id}")
    for intent_id in sorted(set(withheld_intents) - set(ledger)):
        errors.append(f"Reliability withheld unknown Intent: {intent_id}")
    for case_id in sorted(set(reliability_case_ids) - set(manifest_case_ids)):
        errors.append(f"Reliability references missing manifest Case: {case_id}")
    for case_id in sorted(set(manifest_case_ids) - set(case_to_ledger_intents)):
        errors.append(f"Manifest Case {case_id} has no Intent disposition mapping")

    for case_id, case in manifest_by_case.items():
        mapped_intents = case_to_ledger_intents.get(case_id, [])
        expected_requirements = sorted(
            {
                requirement_id
                for intent_id in mapped_intents
                for requirement_id in ledger_requirements.get(intent_id, [])
            }
        )
        actual_requirements = case.get("requirementIds")
        valid_actual_requirements: list[str] = []
        if not isinstance(actual_requirements, list):
            errors.append(f"Manifest case {case_id} requirementIds must be an array")
        else:
            for index, requirement_id in enumerate(actual_requirements):
                if not isinstance(requirement_id, str) or not AC_ID.fullmatch(
                    requirement_id
                ):
                    errors.append(
                        f"Manifest case {case_id} has invalid requirementId at index "
                        f"{index}: {requirement_id}"
                    )
                else:
                    valid_actual_requirements.append(requirement_id)
        if sorted(valid_actual_requirements) != expected_requirements:
            errors.append(
                f"Manifest case {case_id} requirementIds contradict Intent dispositions"
            )
        for intent_id in emitted_by_case.get(case_id, []):
            if intent_id not in mapped_intents:
                errors.append(
                    f"Reliability Case {case_id} maps Intent {intent_id} contrary to "
                    "the disposition ledger"
                )

    for intent_id, requirement_ids in withheld_requirements.items():
        ledger_row = ledger.get(intent_id)
        if sorted(requirement_ids) != sorted(ledger_requirements.get(intent_id, [])):
            errors.append(
                f"Reliability withheld Intent {intent_id} requirementIds contradict "
                "Intent dispositions"
            )
        if ledger_row and withheld_risks.get(intent_id) != ledger_row["Risk"]:
            errors.append(
                f"Reliability withheld Intent {intent_id} risk "
                f"{withheld_risks.get(intent_id)} contradicts ledger {ledger_row['Risk']}"
            )
        if ledger_row and withheld_scopes.get(intent_id) != ledger_row["Scope"]:
            errors.append(
                f"Reliability withheld Intent {intent_id} scope "
                f"{withheld_scopes.get(intent_id)} contradicts ledger {ledger_row['Scope']}"
            )
    return errors


def main(argv: Sequence[str]) -> int:
    if len(argv) != 5:
        print(
            "Usage: validate_intent_coverage.py <context.md> <document.md> "
            "<manifest.json> <reliability.json>",
            file=sys.stderr,
        )
        return 2
    context = Path(argv[1]).read_text(encoding="utf-8")
    document = Path(argv[2]).read_text(encoding="utf-8")
    manifest = json.loads(Path(argv[3]).read_text(encoding="utf-8"))
    reliability = json.loads(Path(argv[4]).read_text(encoding="utf-8"))
    errors = validate_intent_coverage(context, document, manifest, reliability)
    for error in errors:
        print(error, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
