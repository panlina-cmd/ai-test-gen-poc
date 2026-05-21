"""Seed Replay Runner — replays seeds against old/new images and collects diffs.

Usage:
    python -m tools.test_gen.replay.run_replay
"""
from __future__ import annotations

import json
import time
from typing import Any

from .mock_seeds import MOCK_SEEDS
from .mock_services import mock_old_service, mock_new_service


def replay_seeds(seeds: list[dict] = None, api_filter: str | list[str] = None) -> list[dict]:
    """Replay all seeds against old and new images, return structured diffs."""
    seeds = seeds or MOCK_SEEDS
    
    # Filter seeds by API endpoint if specified
    if api_filter:
        if isinstance(api_filter, str):
            api_filter = [api_filter]
        seeds = [
            s for s in seeds
            if any(f.lower() in s["endpoint"].lower() for f in api_filter)
        ]
    
    results = []

    for seed in seeds:
        req = seed["request"]
        method = req["method"]
        path = req["path"]
        body = req.get("body", "")

        # Replay against both images
        old_resp = mock_old_service(method, path, body)
        new_resp = mock_new_service(method, path, body)

        # Compute diff
        diffs = compute_diff(old_resp["body"], new_resp["body"])

        results.append({
            "seed_id": seed["id"],
            "endpoint": seed["endpoint"],
            "request_summary": f"{method} {path}",
            "old_status": old_resp["status"],
            "new_status": new_resp["status"],
            "status_changed": old_resp["status"] != new_resp["status"],
            "diffs": diffs,
            "has_diff": len(diffs) > 0,
        })

    return results


def compute_diff(
    old_body: Any,
    new_body: Any,
    path: str = "$",
    ignore_fields: set = None,
) -> list[dict]:
    """Deep diff two JSON objects, returning structured diff entries."""
    ignore_fields = ignore_fields or {
        "$.metadata.timestamp",
        "$.metadata.requestId",
        "$.metadata.processTime",
        "$.debug",
    }

    diffs = []

    if path in ignore_fields:
        return diffs

    if type(old_body) != type(new_body):
        diffs.append({
            "path": path,
            "type": "type_change",
            "old_type": type(old_body).__name__,
            "new_type": type(new_body).__name__,
            "old_value": old_body,
            "new_value": new_body,
        })
        return diffs

    if isinstance(old_body, dict):
        all_keys = set(list(old_body.keys()) + list(new_body.keys()))
        for key in sorted(all_keys):
            child_path = f"{path}.{key}"
            if child_path in ignore_fields:
                continue
            if key not in old_body:
                diffs.append({
                    "path": child_path,
                    "type": "added_field",
                    "new_value": new_body[key],
                })
            elif key not in new_body:
                diffs.append({
                    "path": child_path,
                    "type": "removed_field",
                    "old_value": old_body[key],
                })
            else:
                diffs.extend(compute_diff(old_body[key], new_body[key], child_path, ignore_fields))

    elif isinstance(old_body, list):
        for i in range(max(len(old_body), len(new_body))):
            child_path = f"{path}[{i}]"
            if i >= len(old_body):
                diffs.append({"path": child_path, "type": "added_item", "new_value": new_body[i]})
            elif i >= len(new_body):
                diffs.append({"path": child_path, "type": "removed_item", "old_value": old_body[i]})
            else:
                diffs.extend(compute_diff(old_body[i], new_body[i], child_path, ignore_fields))

    else:
        if old_body != new_body:
            diffs.append({
                "path": path,
                "type": "value_change",
                "old_value": old_body,
                "new_value": new_body,
            })

    return diffs


def format_replay_report(results: list[dict]) -> str:
    """Format replay results as a human-readable report."""
    lines = []
    lines.append("=" * 70)
    lines.append("🧪 SEED REPLAY REGRESSION REPORT")
    lines.append("=" * 70)

    total = len(results)
    with_diffs = sum(1 for r in results if r["has_diff"])
    lines.append(f"\nSeeds replayed: {total}")
    lines.append(f"With diffs: {with_diffs}")
    lines.append(f"No change: {total - with_diffs}")

    for result in results:
        if not result["has_diff"]:
            continue

        lines.append(f"\n{'─' * 50}")
        lines.append(f"📌 {result['endpoint']} (seed: {result['seed_id']})")
        lines.append(f"   Request: {result['request_summary']}")

        if result["status_changed"]:
            lines.append(f"   ⚠️ Status: {result['old_status']} → {result['new_status']}")

        for diff in result["diffs"]:
            dtype = diff["type"]
            path = diff["path"]

            if dtype == "added_field":
                lines.append(f"   ➕ {path} = {json.dumps(diff['new_value'])}")
            elif dtype == "removed_field":
                lines.append(f"   ➖ {path} (was: {json.dumps(diff['old_value'])})")
            elif dtype == "value_change":
                lines.append(f"   🔄 {path}: {json.dumps(diff['old_value'])} → {json.dumps(diff['new_value'])}")
            elif dtype == "type_change":
                lines.append(f"   ⚠️ {path}: type {diff['old_type']} → {diff['new_type']}")
                lines.append(f"      was: {json.dumps(diff['old_value'])}")
                lines.append(f"      now: {json.dumps(diff['new_value'])}")

    lines.append(f"\n{'=' * 70}")
    return "\n".join(lines)


if __name__ == "__main__":
    print("Running seed replay...")
    results = replay_seeds()
    print(format_replay_report(results))
