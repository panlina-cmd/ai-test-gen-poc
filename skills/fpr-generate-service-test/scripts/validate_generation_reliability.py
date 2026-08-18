#!/usr/bin/env python3
"""Validate evidence-backed confidence for generated Service Test artifacts."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
from typing import Any


CASE_ID = re.compile(r"^TC-\d{3,}$")
INTENT_ID = re.compile(r"^TI-\d{3,}$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
DIMENSIONS = (
    "requirementEvidence",
    "codePath",
    "fixtureTrigger",
    "expectedResult",
    "executability",
)
LEVELS = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
RISKS = {"P0", "P1", "P2"}
SCOPES = {"IN_SCOPE", "OUT_OF_SCOPE"}
VERIFICATION_LEVELS = {
    "STATIC_ONLY", "TARGETED_RUNTIME_PASS", "FORMAL_CI_PASS",
}
MAX_EXECUTABILITY = {
    "STATIC_ONLY": "MEDIUM",
    "TARGETED_RUNTIME_PASS": "HIGH",
    "FORMAL_CI_PASS": "HIGH",
}
WITHHELD_REASONS = {
    "MISSING_CONTEXT", "CONTRADICTORY_EVIDENCE", "INSUFFICIENT_EVIDENCE",
    "FIXTURE_NOT_PROVEN", "EXPECTED_RESULT_NOT_PROVEN",
}
WITHHELD_FIELDS = {
    "intentId", "requirementIds", "risk", "scope", "reasonCode", "dimensions",
    "oracleSlices", "withholdAudit",
}
ORACLE_SLICE_FIELDS = {
    "id", "outcome", "observable", "confidence", "evidence", "disposition",
}


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _evidence(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(_text(item) for item in value)


def _strict_fields(value: Any, required: set[str], label: str, errors: list[str]) -> bool:
    if not isinstance(value, dict):
        errors.append(f"{label} must be an object")
        return False
    for field in sorted(required - set(value)):
        errors.append(f"{label}.{field} is required")
    for field in sorted(set(value) - required):
        errors.append(f"unknown {label} field: {field}")
    return set(value) == required


def validate_reliability(data: Any) -> tuple[list[str], dict[str, Any]]:
    errors: list[str] = []
    report: dict[str, Any] = {
        "verdict": "FAIL",
        "confidenceDistribution": {"HIGH": 0, "MEDIUM": 0, "LOW": 0},
        "withheldIntentIds": [],
    }
    if not isinstance(data, dict):
        return ["reliability assessment must be a JSON object"], report

    allowed = {
        "schemaVersion", "workItemId", "targetCommit", "deterministicChecks",
        "verificationLevel", "cases", "withheldIntents", "metrics",
    }
    for field in sorted(set(data) - allowed):
        errors.append(f"unknown reliability field: {field}")
    if data.get("schemaVersion") != "1.1.0":
        errors.append("schemaVersion must be 1.1.0")
    if not _text(data.get("workItemId")):
        errors.append("workItemId must be a non-empty string")
    if not isinstance(data.get("targetCommit"), str) or not COMMIT.fullmatch(data["targetCommit"]):
        errors.append("targetCommit must be a full lowercase 40-hex commit")
    verification_level = data.get("verificationLevel")
    if verification_level not in VERIFICATION_LEVELS:
        errors.append(f"verificationLevel must be one of {', '.join(sorted(VERIFICATION_LEVELS))}")

    checks = data.get("deterministicChecks")
    if not isinstance(checks, list) or not checks:
        errors.append("deterministicChecks must be a non-empty array")
        checks = []
    check_ids: set[str] = set()
    for index, check in enumerate(checks):
        if not isinstance(check, dict):
            errors.append(f"deterministicChecks[{index}] must be an object")
            continue
        check_id = check.get("id")
        if not _text(check_id):
            errors.append(f"deterministicChecks[{index}].id must be a non-empty string")
            continue
        if check_id in check_ids:
            errors.append(f"duplicate deterministic check id: {check_id}")
        check_ids.add(check_id)
        if check.get("status") != "PASS":
            errors.append(f"deterministic check {check_id} did not pass")
        if not _evidence(check.get("evidence")):
            errors.append(f"deterministic check {check_id} requires evidence")

    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        errors.append("cases must be a non-empty array")
        cases = []
    case_ids: set[str] = set()
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            errors.append(f"cases[{index}] must be an object")
            continue
        case_id = case.get("id")
        if not isinstance(case_id, str) or not CASE_ID.fullmatch(case_id):
            errors.append(f"cases[{index}].id must match TC-nnn")
            continue
        if case_id in case_ids:
            errors.append(f"duplicate reliability case id: {case_id}")
        case_ids.add(case_id)
        intent_ids = case.get("intentIds")
        if not isinstance(intent_ids, list) or not intent_ids or not all(
            isinstance(item, str) and INTENT_ID.fullmatch(item) for item in intent_ids
        ):
            errors.append(f"{case_id}.intentIds must contain TI-nnn values")
        dimensions = case.get("dimensions")
        if not isinstance(dimensions, dict):
            errors.append(f"{case_id}.dimensions must be an object")
            continue
        if set(dimensions) != set(DIMENSIONS):
            errors.append(f"{case_id}.dimensions must contain exactly {', '.join(DIMENSIONS)}")
            continue
        case_levels: list[int] = []
        for name in DIMENSIONS:
            dimension = dimensions[name]
            if not isinstance(dimension, dict):
                errors.append(f"{case_id}.{name} must be an object")
                continue
            level = dimension.get("level")
            if level not in LEVELS:
                errors.append(f"{case_id}.{name} has invalid confidence: {level}")
                continue
            case_levels.append(LEVELS[level])
            if not _evidence(dimension.get("evidence")):
                errors.append(f"{case_id}.{name} requires evidence")
            if level == "LOW":
                errors.append(f"{case_id} cannot be emitted with LOW {name} confidence")
            if (
                name == "executability"
                and verification_level in MAX_EXECUTABILITY
                and LEVELS[level] > LEVELS[MAX_EXECUTABILITY[verification_level]]
            ):
                errors.append(
                    f"{verification_level} cannot support {level} executability for {case_id}"
                )
        if case_levels:
            overall = ("LOW", "MEDIUM", "HIGH")[min(case_levels)]
            report["confidenceDistribution"][overall] += 1
        finding_codes = case.get("findingCodes")
        if (
            not isinstance(finding_codes, list)
            or len(finding_codes) != len(set(finding_codes))
            or not all(_text(code) for code in finding_codes)
        ):
            errors.append(f"{case_id}.findingCodes must contain unique non-empty strings")

    withheld = data.get("withheldIntents")
    if not isinstance(withheld, list):
        errors.append("withheldIntents must be an array")
        withheld = []
    withheld_ids: set[str] = set()
    for index, item in enumerate(withheld):
        if not isinstance(item, dict):
            errors.append(f"withheldIntents[{index}] must be an object")
            continue
        intent_id = item.get("intentId")
        if not isinstance(intent_id, str) or not INTENT_ID.fullmatch(intent_id):
            errors.append(f"withheldIntents[{index}].intentId must match TI-nnn")
            continue
        _strict_fields(item, WITHHELD_FIELDS, intent_id, errors)
        if intent_id in withheld_ids:
            errors.append(f"duplicate withheld intent id: {intent_id}")
        withheld_ids.add(intent_id)
        requirement_ids = item.get("requirementIds")
        if not isinstance(requirement_ids, list) or not requirement_ids or not all(
            _text(requirement_id) for requirement_id in requirement_ids
        ):
            errors.append(f"{intent_id}.requirementIds must be a non-empty array of strings")
        elif len(requirement_ids) != len(set(requirement_ids)):
            errors.append(f"{intent_id}.requirementIds must contain unique values")
        risk = item.get("risk")
        if risk not in RISKS:
            errors.append(f"{intent_id}.risk must be one of {', '.join(sorted(RISKS))}")
        scope = item.get("scope")
        if scope not in SCOPES:
            errors.append(f"{intent_id}.scope must be one of {', '.join(sorted(SCOPES))}")
        if item.get("reasonCode") not in WITHHELD_REASONS:
            errors.append(f"{intent_id} has invalid withheld reasonCode: {item.get('reasonCode')}")
        dimensions = item.get("dimensions")
        if not isinstance(dimensions, dict) or set(dimensions) != set(DIMENSIONS):
            errors.append(f"{intent_id}.dimensions must contain exactly {', '.join(DIMENSIONS)}")
        else:
            levels: list[int] = []
            for name in DIMENSIONS:
                dimension = dimensions[name]
                if not isinstance(dimension, dict) or dimension.get("level") not in LEVELS:
                    errors.append(f"{intent_id}.{name} has invalid confidence")
                    continue
                levels.append(LEVELS[dimension["level"]])
                if not _evidence(dimension.get("evidence")):
                    errors.append(f"{intent_id}.{name} requires evidence")
            if levels and min(levels) != LEVELS["LOW"]:
                errors.append(f"{intent_id} may be withheld only with LOW confidence")
        oracle_slices = item.get("oracleSlices")
        if not isinstance(oracle_slices, list) or not oracle_slices:
            errors.append(f"{intent_id}.oracleSlices must be a non-empty array")
        else:
            for slice_index, oracle_slice in enumerate(oracle_slices):
                label = f"{intent_id}.oracleSlices[{slice_index}]"
                if not _strict_fields(
                    oracle_slice,
                    ORACLE_SLICE_FIELDS,
                    label,
                    errors,
                ):
                    continue
                slice_id = oracle_slice["id"]
                if not _text(slice_id):
                    errors.append(f"{label}.id must be a non-empty string")
                for field in ("outcome", "observable"):
                    if not _text(oracle_slice[field]):
                        errors.append(f"{label}.{field} must be a non-empty string")
                if oracle_slice["confidence"] != "LOW":
                    errors.append(f"{label}.confidence must be LOW")
                if not _evidence(oracle_slice["evidence"]):
                    errors.append(f"{label}.evidence must be a non-empty array of strings")
                if oracle_slice["disposition"] != "WITHHELD_LOW_CONFIDENCE":
                    errors.append(f"{label}.disposition must be WITHHELD_LOW_CONFIDENCE")
        audit = item.get("withholdAudit")
        audit_fields = {
            "inspectedFixtures", "attemptedTriggers", "attemptedOracles",
            "automationBlocker", "owner", "unblockCondition",
        }
        if not _strict_fields(audit, audit_fields, f"{intent_id}.withholdAudit", errors):
            pass
        else:
            for field in ("inspectedFixtures", "attemptedTriggers", "attemptedOracles"):
                if not _evidence(audit[field]):
                    errors.append(
                        f"{intent_id}.withholdAudit.{field} must be a non-empty array of strings"
                    )
            for field in ("automationBlocker", "owner", "unblockCondition"):
                if not _text(audit[field]):
                    errors.append(f"{intent_id}.withholdAudit.{field} must be a non-empty string")
        if risk == "P0" and scope == "IN_SCOPE":
            errors.append(f"P0 in-scope intent {intent_id} cannot be withheld")
        report["withheldIntentIds"].append(intent_id)
        report["confidenceDistribution"]["LOW"] += 1

    metrics = data.get("metrics")
    if not isinstance(metrics, dict):
        errors.append("metrics must be an object")
    else:
        for field in ("durationSeconds", "inputTokens", "outputTokens"):
            if not isinstance(metrics.get(field), int) or metrics[field] < 0:
                errors.append(f"metrics.{field} must be a non-negative integer")

    report["withheldIntentIds"].sort()
    if errors:
        report["verdict"] = "FAIL"
    elif report["withheldIntentIds"]:
        report["verdict"] = "PASS_WITH_RISK"
    else:
        report["verdict"] = "PASS"
    return errors, report


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: validate_generation_reliability.py <assessment.json>", file=sys.stderr)
        return 2
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    errors, report = validate_reliability(data)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
