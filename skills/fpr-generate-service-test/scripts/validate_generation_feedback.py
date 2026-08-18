#!/usr/bin/env python3
"""Validate optional, evidence-linked human feedback for TestGen."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
from typing import Any


REVIEW_ID = re.compile(r"^R-\d{3,}$")
INTENT_ID = re.compile(r"^TI-\d{3,}$")
CASE_ID = re.compile(r"^TC-\d{3,}$")
REASONS = {
    "MISSING_INTENT", "WRONG_ORACLE", "FIXTURE_NOT_TRIGGERING",
    "REDUNDANT_CASE", "NOT_AUTOMATABLE", "INSUFFICIENT_EVIDENCE",
}
DECISIONS = {"ACCEPT", "REJECT", "CORRECT", "NEED_EVIDENCE"}


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _ids(value: Any, pattern: re.Pattern[str]) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and pattern.fullmatch(item) for item in value)


def validate_feedback(data: Any) -> list[str]:
    if data is None:
        return []
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["feedback must be a JSON object"]
    if set(data) - {"schemaVersion", "items"}:
        for field in sorted(set(data) - {"schemaVersion", "items"}):
            errors.append(f"unknown feedback field: {field}")
    if data.get("schemaVersion") != "1.0.0":
        errors.append("schemaVersion must be 1.0.0")
    items = data.get("items")
    if not isinstance(items, list):
        errors.append("items must be an array")
        return errors
    review_ids: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"items[{index}] must be an object")
            continue
        review_id = item.get("reviewId")
        if not isinstance(review_id, str) or not REVIEW_ID.fullmatch(review_id):
            errors.append(f"items[{index}].reviewId must match R-nnn")
            continue
        if review_id in review_ids:
            errors.append(f"duplicate reviewId: {review_id}")
        review_ids.add(review_id)
        if not _ids(item.get("intentIds"), INTENT_ID):
            errors.append(f"{review_id}.intentIds must contain TI-nnn values")
        if not _ids(item.get("caseIds"), CASE_ID):
            errors.append(f"{review_id}.caseIds must contain TC-nnn values")
        if item.get("reasonCode") not in REASONS:
            errors.append(f"{review_id} has invalid reasonCode: {item.get('reasonCode')}")
        if item.get("decision") not in DECISIONS:
            errors.append(f"{review_id} has invalid decision: {item.get('decision')}")
        if not _text(item.get("comment")):
            errors.append(f"{review_id} requires comment")
        evidence = item.get("evidence")
        if not isinstance(evidence, list) or not evidence or not all(_text(value) for value in evidence):
            errors.append(f"{review_id} requires evidence")
    return errors


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: validate_generation_feedback.py <feedback.json>", file=sys.stderr)
        return 2
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    errors = validate_feedback(data)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print("Generation feedback is valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
