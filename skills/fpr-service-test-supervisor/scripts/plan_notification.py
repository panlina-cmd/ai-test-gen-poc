#!/usr/bin/env python3
"""Build one idempotent private-message plan; never send a message."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any


NOTIFY_RESULTS = {"TEST_GENERATED", "NEEDS_INPUT", "COMPLETED", "FAILED", "NEEDS_REGENERATION"}
REQUIRED = {"run_key", "work_item_url", "stage", "result", "owner", "summary", "next_action", "links"}
RESULT_STAGE = {
    "TEST_GENERATED": "GENERATE_TEST",
    "NEEDS_REGENERATION": "EVALUATE",
    "COMPLETED": "CLOSE",
    "FAILED": "CLOSE",
}
WORKFLOW_STAGES = {"COLLECT_CONTEXT", "GENERATE_TEST", "EXECUTE_TEST", "EVALUATE", "CLOSE"}


def plan_notification(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or set(data) != REQUIRED:
        raise ValueError(f"milestone fields must be exactly {sorted(REQUIRED)}")
    if not re.fullmatch(r"[a-f0-9]{64}", str(data["run_key"])):
        raise ValueError("run_key must be a lowercase SHA-256")
    if not str(data["work_item_url"]).startswith("https://project.larksuite.com/"):
        raise ValueError("work_item_url must be a Meegle URL")
    if data["stage"] not in WORKFLOW_STAGES:
        raise ValueError("stage is unsupported")
    result = data["result"]
    if result not in NOTIFY_RESULTS:
        return {"decision": "SKIP", "reason": "internal non-actionable milestone"}
    expected_stage = RESULT_STAGE.get(result)
    if expected_stage is not None and data["stage"] != expected_stage:
        raise ValueError(f"result {result} must be emitted at stage {expected_stage}")
    owner = data["owner"]
    if not isinstance(owner, dict) or set(owner) != {"source", "open_id"}:
        raise ValueError("owner must contain source and open_id")
    if not str(owner["open_id"]).startswith("ou_"):
        raise ValueError("owner.open_id must be a Lark open_id")
    if not isinstance(data["summary"], str) or not data["summary"].strip():
        raise ValueError("summary must be a non-empty string")
    if not isinstance(data["next_action"], str) or not data["next_action"].strip():
        raise ValueError("next_action must be a non-empty string")
    if not isinstance(data["links"], list) or any(
        not isinstance(link, str) or not link.startswith("https://") for link in data["links"]
    ):
        raise ValueError("links must contain only durable HTTPS URLs")
    material = "|".join((data["run_key"], data["stage"], result, owner["open_id"]))
    key = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return {
        "decision": "SEND",
        "channel": "PRIVATE",
        "recipient": owner,
        "result": result,
        "summary": data["summary"],
        "next_action": data["next_action"],
        "links": data["links"],
        "idempotency_key": key,
        "max_attempts": 2,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: plan_notification.py <milestone.json>", file=sys.stderr)
        return 2
    try:
        plan = plan_notification(json.loads(Path(argv[1]).read_text(encoding="utf-8")))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
