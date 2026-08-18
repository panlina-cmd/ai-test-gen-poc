#!/usr/bin/env python3
"""Validate the generated Service Test manifest without third-party packages."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
from typing import Any
from urllib.parse import urlparse


CASE_ID = re.compile(r"^TC-\d{3,}$")
PRE_ID = re.compile(r"^PRE-\d{3,}$")


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _url(value: Any) -> bool:
    if not _text(value):
        return False
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _require_text(errors: list[str], owner: str, data: dict[str, Any], field: str) -> None:
    if not _text(data.get(field)):
        errors.append(f"{owner}.{field} must be a non-empty string")


def _reject_unknown(errors: list[str], owner: str, data: dict[str, Any], allowed: set[str]) -> None:
    for field in sorted(set(data) - allowed):
        errors.append(f"{owner} has unknown field: {field}")


def validate_manifest(data: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["manifest must be a JSON object"]
    allowed_top = {"schemaVersion", "implementationPr", "requirementUrl", "generatedBy", "testCases", "prerequisites", "blockedRequirements", "promotion"}
    for field in sorted(set(data) - allowed_top):
        errors.append(f"unknown manifest field: {field}")

    schema_version = data.get("schemaVersion")
    if schema_version not in {"1.0.0", "1.1.0"}:
        errors.append("schemaVersion must be 1.0.0 or 1.1.0")
    if not isinstance(data.get("implementationPr"), int) or data["implementationPr"] < 1:
        errors.append("implementationPr must be a positive integer")
    if not _url(data.get("requirementUrl")):
        errors.append("requirementUrl must be an http(s) URL")

    generated_by = data.get("generatedBy")
    if not isinstance(generated_by, dict):
        errors.append("generatedBy must be an object")
    else:
        _reject_unknown(errors, "generatedBy", generated_by, {"runtime", "skill", "skillVersion"})
        if generated_by.get("runtime") != "LOCAL_CODEX":
            errors.append("generatedBy.runtime must be LOCAL_CODEX for this POC")
        if generated_by.get("skill") != "fpr-generate-service-test":
            errors.append("generatedBy.skill must be fpr-generate-service-test")
        _require_text(errors, "generatedBy", generated_by, "skillVersion")

    prerequisites = data.get("prerequisites")
    if not isinstance(prerequisites, list):
        errors.append("prerequisites must be an array")
        prerequisites = []
    prerequisite_ids: set[str] = set()
    manual_ids: set[str] = set()
    for index, prerequisite in enumerate(prerequisites):
        owner = f"prerequisites[{index}]"
        if not isinstance(prerequisite, dict):
            errors.append(f"{owner} must be an object")
            continue
        _reject_unknown(errors, owner, prerequisite, {"id", "type", "description", "setupMode", "environment", "scope", "requiredState", "automationMechanism", "verifier", "manualAction", "cleanup", "phaseId"})
        pre_id = prerequisite.get("id")
        if not isinstance(pre_id, str) or not PRE_ID.fullmatch(pre_id):
            errors.append(f"{owner}.id must match PRE-nnn")
            continue
        if pre_id in prerequisite_ids:
            errors.append(f"duplicate prerequisite id: {pre_id}")
        prerequisite_ids.add(pre_id)
        for field in ("description", "environment", "scope", "requiredState"):
            _require_text(errors, pre_id, prerequisite, field)
        if prerequisite.get("type") not in {
            "FEATURE_CONTROL", "RULE_CONFIG", "REDIS", "COMPETITOR_DATA",
            "DOWNSTREAM_MOCK", "OTHER",
        }:
            errors.append(f"prerequisite {pre_id} has unsupported type")
        setup_mode = prerequisite.get("setupMode")
        if setup_mode not in {"AUTO", "MANUAL"}:
            errors.append(f"prerequisite {pre_id} setupMode must be AUTO or MANUAL")
        mechanism = prerequisite.get("automationMechanism")
        if mechanism not in {"REPOSITORY_FIXTURE", "IDEMPOTENT_SETUP_API", "ISOLATED_SCOPE", "SHARED_EXISTING_STATE", "NONE"}:
            errors.append(f"prerequisite {pre_id} automationMechanism is invalid")

        verifier = prerequisite.get("verifier")
        verifier_type = verifier.get("type") if isinstance(verifier, dict) else None
        if verifier_type not in {"KARATE_CASE", "HTTP_GET"}:
            errors.append(
                f"manual prerequisite {pre_id} verifier must be KARATE_CASE or HTTP_GET"
                if setup_mode == "MANUAL"
                else f"prerequisite {pre_id} requires an executable verifier"
            )
        elif verifier_type == "KARATE_CASE":
            _reject_unknown(errors, f"prerequisite {pre_id}.verifier", verifier, {"type", "caseId", "feature", "scenario"})
            for field in ("caseId", "feature", "scenario"):
                _require_text(errors, f"prerequisite {pre_id}.verifier", verifier, field)
            if not PRE_ID.fullmatch(str(verifier.get("caseId", ""))):
                errors.append(f"prerequisite {pre_id}.verifier.caseId must match PRE-nnn")
        else:
            _reject_unknown(errors, f"prerequisite {pre_id}.verifier", verifier, {"type", "endpoint", "assertion"})
            for field in ("endpoint", "assertion"):
                _require_text(errors, f"prerequisite {pre_id}.verifier", verifier, field)

        cleanup = prerequisite.get("cleanup")
        if not isinstance(cleanup, dict):
            errors.append(f"prerequisite {pre_id} requires cleanup")
        else:
            _reject_unknown(errors, f"prerequisite {pre_id}.cleanup", cleanup, {"required", "instruction", "verifier"})
            if not isinstance(cleanup.get("required"), bool):
                errors.append(f"prerequisite {pre_id} cleanup.required must be boolean")
            for field in ("instruction", "verifier"):
                _require_text(errors, f"prerequisite {pre_id}.cleanup", cleanup, field)

        if setup_mode == "MANUAL":
            manual_ids.add(pre_id)
            action = prerequisite.get("manualAction")
            if not isinstance(action, dict):
                errors.append(f"manual prerequisite {pre_id} requires manualAction")
            else:
                legacy_fields = {"owner", "url", "instruction", "retryCommand"}
                action_card_fields = {
                    "owner", "url", "originalState", "requiredState", "steps",
                    "readback", "retryCommand", "evidenceDestination",
                }
                _reject_unknown(
                    errors,
                    f"manual prerequisite {pre_id}.manualAction",
                    action,
                    legacy_fields | action_card_fields,
                )
                if action.get("owner") not in {"DEV", "QA", "SERVICE_OWNER"}:
                    errors.append(f"manual prerequisite {pre_id} requires a valid owner")
                if not _url(action.get("url")):
                    errors.append(f"manual prerequisite {pre_id} manualAction.url must be http(s)")
                if schema_version == "1.1.0":
                    for field in ("originalState", "requiredState", "evidenceDestination"):
                        _require_text(errors, f"manual prerequisite {pre_id}.manualAction", action, field)
                    steps = action.get("steps")
                    if not isinstance(steps, list) or not steps or not all(_text(step) for step in steps):
                        errors.append(f"manual prerequisite {pre_id}.manualAction.steps must be a non-empty string array")
                    readback = action.get("readback")
                    if not isinstance(readback, dict):
                        errors.append(f"manual prerequisite {pre_id}.manualAction.readback must be an object")
                    else:
                        _reject_unknown(errors, f"manual prerequisite {pre_id}.manualAction.readback", readback, {"type", "endpoint", "assertion"})
                        if readback.get("type") != "HTTP_GET":
                            errors.append(f"manual prerequisite {pre_id}.manualAction.readback.type must be HTTP_GET")
                        for field in ("endpoint", "assertion"):
                            _require_text(errors, f"manual prerequisite {pre_id}.manualAction.readback", readback, field)
                    _require_text(errors, pre_id, prerequisite, "phaseId")
                else:
                    _require_text(errors, f"manual prerequisite {pre_id}.manualAction", action, "instruction")
                if action.get("retryCommand") != "gatekeeper/test":
                    errors.append(
                        f"manual prerequisite {pre_id} retryCommand must be gatekeeper/test"
                    )
            if not isinstance(cleanup, dict) or cleanup.get("required") is not True:
                errors.append(f"manual prerequisite {pre_id} cleanup.required must be true")

    test_cases = data.get("testCases")
    if not isinstance(test_cases, list) or not test_cases:
        errors.append("testCases must be a non-empty array")
        test_cases = []
    case_ids: set[str] = set()
    for index, case in enumerate(test_cases):
        owner = f"testCases[{index}]"
        if not isinstance(case, dict):
            errors.append(f"{owner} must be an object")
            continue
        _reject_unknown(errors, owner, case, {"id", "title", "feature", "scenario", "requirementIds", "execution", "readiness", "phaseId", "manualContract", "prerequisiteIds"})
        case_id = case.get("id")
        if not isinstance(case_id, str) or not CASE_ID.fullmatch(case_id):
            errors.append(f"{owner}.id must match TC-nnn")
            continue
        if case_id in case_ids:
            errors.append(f"duplicate test case id: {case_id}")
        case_ids.add(case_id)
        _require_text(errors, case_id, case, "title")
        execution = case.get("execution")
        if execution not in {"AUTOMATED", "MANUAL"}:
            errors.append(f"test case {case_id} execution must be AUTOMATED or MANUAL")
        if schema_version == "1.1.0":
            readiness = case.get("readiness")
            valid_pairs = {
                ("AUTOMATED", "READY"),
                ("AUTOMATED", "BLOCKED"),
                ("MANUAL", "PENDING_EVIDENCE"),
            }
            if (execution, readiness) not in valid_pairs:
                errors.append(
                    f"test case {case_id} has invalid execution/readiness pair: {execution}/{readiness}"
                )
            if execution == "AUTOMATED":
                for field in ("feature", "scenario"):
                    _require_text(errors, case_id, case, field)
                if readiness == "BLOCKED" and not _text(case.get("phaseId")):
                    errors.append(f"blocked automated test case {case_id} requires phaseId")
            elif execution == "MANUAL":
                if "feature" in case or "scenario" in case:
                    errors.append(f"manual test case {case_id} must not map feature or scenario")
                contract = case.get("manualContract")
                if not isinstance(contract, dict):
                    errors.append(f"manual test case {case_id} requires manualContract")
                else:
                    allowed_contract = {
                        "owner", "precondition", "actions", "oracle",
                        "requiredEvidence", "evidenceDestination", "cleanup",
                    }
                    if "retryCommand" in contract:
                        errors.append(f"manual test case {case_id} must not contain retryCommand")
                    _reject_unknown(errors, f"manual test case {case_id}.manualContract", contract, allowed_contract)
                    if contract.get("owner") not in {"DEV", "QA", "SERVICE_OWNER"}:
                        errors.append(f"manual test case {case_id} requires a valid owner")
                    for field in ("precondition", "oracle", "evidenceDestination", "cleanup"):
                        _require_text(errors, f"manual test case {case_id}.manualContract", contract, field)
                    for field in ("actions", "requiredEvidence"):
                        values = contract.get(field)
                        if not isinstance(values, list) or not values or not all(_text(value) for value in values):
                            errors.append(f"manual test case {case_id}.manualContract.{field} must be a non-empty string array")
        else:
            for field in ("feature", "scenario"):
                _require_text(errors, case_id, case, field)
        requirement_ids = case.get("requirementIds")
        if not isinstance(requirement_ids, list) or not requirement_ids or not all(
            _text(item) for item in requirement_ids
        ):
            errors.append(f"test case {case_id} requires requirementIds")
        references = case.get("prerequisiteIds")
        if not isinstance(references, list):
            errors.append(f"test case {case_id} prerequisiteIds must be an array")
        else:
            for pre_id in references:
                if pre_id not in prerequisite_ids:
                    errors.append(
                        f"test case {case_id} references unknown prerequisite: {pre_id}"
                    )

    blocked = data.get("blockedRequirements")
    if not isinstance(blocked, list):
        errors.append("blockedRequirements must be an array")
    else:
        for index, item in enumerate(blocked):
            if not isinstance(item, dict):
                errors.append(f"blockedRequirements[{index}] must be an object")
                continue
            for field in sorted(set(item) - {"requirementId", "reason", "owner"}):
                errors.append(f"blockedRequirements[{index}] has unknown field: {field}")
            for field in ("requirementId", "reason"):
                _require_text(errors, f"blockedRequirements[{index}]", item, field)
            if item.get("owner") not in {"DEV", "QA", "SERVICE_OWNER"}:
                errors.append(f"blockedRequirements[{index}].owner is invalid")

    promotion = data.get("promotion")
    if not isinstance(promotion, dict):
        errors.append("promotion must be an object")
    else:
        _reject_unknown(errors, "promotion", promotion, {"target", "eligible", "mechanism", "rationale"})
        if promotion.get("target") not in {"TEMPORARY_VALIDATION", "PERMANENT_REGRESSION"}:
            errors.append("promotion.target is invalid")
        if not isinstance(promotion.get("eligible"), bool):
            errors.append("promotion.eligible must be boolean")
        _require_text(errors, "promotion", promotion, "rationale")
        promotion_mechanism = promotion.get("mechanism")
        if promotion_mechanism not in {"REPOSITORY_FIXTURE", "IDEMPOTENT_SETUP_API", "ISOLATED_SCOPE", "NONE"}:
            errors.append("promotion.mechanism is invalid")
        if manual_ids and promotion.get("eligible") is True:
            errors.append("manual prerequisites make promotion.eligible false")
        if any(case.get("execution") == "MANUAL" for case in test_cases if isinstance(case, dict)) and promotion.get("eligible") is True:
            errors.append("manual test cases make promotion.eligible false")
        if promotion.get("eligible") is True:
            permanent = {"REPOSITORY_FIXTURE", "IDEMPOTENT_SETUP_API", "ISOLATED_SCOPE"}
            if promotion.get("target") != "PERMANENT_REGRESSION" or promotion_mechanism not in permanent:
                errors.append("permanent promotion requires a deterministic automation mechanism")
            unsafe = [pre_id for pre_id, prerequisite in ((p.get("id"), p) for p in prerequisites if isinstance(p, dict)) if prerequisite.get("automationMechanism") not in permanent]
            if unsafe:
                errors.append("permanent promotion has unsafe prerequisites: " + ", ".join(unsafe))

    return errors


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: validate_test_manifest.py <test-manifest.json>", file=sys.stderr)
        return 2
    try:
        data = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        print(f"invalid manifest: {error}", file=sys.stderr)
        return 1
    errors = validate_manifest(data)
    for error in errors:
        print(error, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
