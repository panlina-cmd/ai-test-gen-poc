#!/usr/bin/env python3
"""Evaluate normalized TestGen output against human-approved golden semantics."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any


def _case_key(case: dict[str, Any]) -> tuple[str, str, str, str]:
    return (
        str(case.get("semanticKey", "")),
        str(case.get("businessOutcomeKey", "")),
        str(case.get("fixtureTriggerKey", "")),
        str(case.get("observableKey", "")),
    )


def _ratio(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 1.0


def evaluate_benchmark(golden: dict[str, Any], generated: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    errors: list[str] = []
    golden_intents = {
        str(item["semanticKey"]): bool(item.get("critical"))
        for item in golden.get("intents", [])
    }
    generated_intents = {
        str(item.get("semanticKey")) for item in generated.get("intents", [])
    }
    matched_intents = set(golden_intents) & generated_intents
    for key, critical in golden_intents.items():
        if critical and key not in generated_intents:
            errors.append(f"missing critical golden intent: {key}")

    golden_cases = {_case_key(item) for item in golden.get("cases", [])}
    generated_cases = {_case_key(item) for item in generated.get("cases", [])}
    matched_cases = golden_cases & generated_cases
    for item in golden.get("cases", []):
        if item.get("critical") is True and _case_key(item) not in generated_cases:
            errors.append(f"missing critical golden case: {item.get('semanticKey')}")

    finding_codes = set(generated.get("findingCodes", []))
    known_defects = golden.get("knownDefects", [])
    detected = 0
    for defect in known_defects:
        code = str(defect.get("findingCode"))
        if code in finding_codes:
            detected += 1
        elif defect.get("mandatory") is True:
            errors.append(f"missed mandatory known defect: {defect.get('id')} {code}")

    confidence = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
    for case in generated.get("cases", []):
        level = case.get("confidence")
        if level in confidence:
            confidence[level] += 1

    metrics = {
        "benchmarkId": golden.get("benchmarkId"),
        "intentRecall": _ratio(len(matched_intents), len(golden_intents)),
        "casePrecision": _ratio(len(matched_cases), len(generated_cases)),
        "caseRecall": _ratio(len(matched_cases), len(golden_cases)),
        "knownDefectDetection": _ratio(detected, len(known_defects)),
        "confidenceDistribution": confidence,
        "durationSeconds": generated.get("metrics", {}).get("durationSeconds", 0),
        "inputTokens": generated.get("metrics", {}).get("inputTokens", 0),
        "outputTokens": generated.get("metrics", {}).get("outputTokens", 0),
    }
    return errors, metrics


def main() -> int:
    if len(sys.argv) != 3:
        print("Usage: evaluate_generation_benchmark.py <golden.json> <generated.json>", file=sys.stderr)
        return 2
    golden = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    generated = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    errors, metrics = evaluate_benchmark(golden, generated)
    print(json.dumps(metrics, indent=2, sort_keys=True))
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
