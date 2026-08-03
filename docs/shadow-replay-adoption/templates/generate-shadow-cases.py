#!/usr/bin/env python3
"""Template: generate shadow replay cases from Datadog JSON-RPC logs.

This is a service-agnostic extraction of the fpr-fprtckt generator pattern.
Services should customize `sanitize_request_body()` and, only when needed,
`scenario_key_for_entry()`. Endpoint eligibility is controlled by the local
`endpoint-mapping.json` file; never use a log-query allowlist as a substitute.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen


DATADOG_LOG_SEARCH_PATH = "/api/v2/logs/events/search"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", required=True, help="Datadog service name")
    parser.add_argument(
        "--resource-package",
        default=None,
        help="Classpath resource package; defaults to --service",
    )
    parser.add_argument("--output", default="service-test/src/test/java")
    parser.add_argument("--lookback", default="14d")
    parser.add_argument("--max-traces", type=int, default=500)
    parser.add_argument("--cases-per-method", type=int, default=30)
    parser.add_argument("--dd-site", default="datadoghq.com")
    parser.add_argument("--dd-api-key", default=None)
    parser.add_argument("--dd-app-key", default=None)
    return parser.parse_args()


def dd_headers(api_key: str, app_key: str) -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "DD-API-KEY": api_key,
        "DD-APPLICATION-KEY": app_key,
    }


def search_logs(site: str, api_key: str, app_key: str, query: str, lookback: str, limit: int = 100, cursor: str | None = None) -> dict[str, Any]:
    url = f"https://api.{site}{DATADOG_LOG_SEARCH_PATH}"
    body: dict[str, Any] = {
        "filter": {
            "query": query,
            "from": f"now-{lookback}",
            "to": "now",
        },
        "sort": "-timestamp",
        "page": {"limit": limit},
    }
    if cursor:
        body["page"]["cursor"] = cursor

    request = Request(
        url=url,
        data=json.dumps(body).encode("utf-8"),
        headers=dd_headers(api_key, app_key),
        method="POST",
    )
    try:
        with urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Datadog Log Search failed ({exc.code}): {details}") from exc


def extract_rpc_body(log_entry: dict[str, Any]) -> dict[str, Any] | None:
    attrs = log_entry.get("attributes", {})
    log_attrs = attrs.get("attributes", {})
    body = log_attrs.get("body", {})
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except json.JSONDecodeError:
            return None
    if not isinstance(body, dict):
        return None
    return body if "method" in body else None


def extract_url(log_entry: dict[str, Any]) -> str | None:
    attrs = log_entry.get("attributes", {})
    log_attrs = attrs.get("attributes", {})
    url = log_attrs.get("url") or log_attrs.get("http", {}).get("url_details", {}).get("path") or log_attrs.get("uri")
    if not url:
        return None
    if "://" in str(url):
        from urllib.parse import urlparse
        return urlparse(str(url)).path
    return str(url)


def extract_trace_id(log_entry: dict[str, Any]) -> str | None:
    attrs = log_entry.get("attributes", {})
    log_attrs = attrs.get("attributes", {})
    trace_id = log_attrs.get("dd", {}).get("trace_id") or log_attrs.get("trace_id")
    if trace_id:
        return str(trace_id)
    for tag in attrs.get("tags", []):
        if isinstance(tag, str) and tag.startswith("trace_id:"):
            return tag.split(":", 1)[1]
    return None


def sanitize_request_body(body: Any) -> Any:
    """Customize this for service-specific secret removal."""
    return body


def scenario_key_for_entry(entry: dict[str, Any]) -> str | None:
    """Customize this when endpoint/method grouping is too coarse."""
    return None


def stable_suffix(entry: dict[str, Any]) -> str:
    if entry.get("traceId"):
        return str(entry["traceId"])[-8:]
    payload = json.dumps(entry["requestBody"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:8]


def endpoint_name_from_path(api_path: str) -> str:
    parts = [part for part in api_path.split("/") if part]
    return parts[-1] if parts else "root"


def load_endpoint_mapping(output_base: str, resource_package: str) -> dict[str, str]:
    mapping_file = Path(output_base) / resource_package / "shadowReplay" / "endpoint-mapping.json"
    if not mapping_file.exists():
        raise ValueError(f"Replay endpoint mapping not found: {mapping_file}")

    mapping = json.loads(mapping_file.read_text(encoding="utf-8"))
    if not isinstance(mapping, dict) or not all(
        isinstance(name, str) and isinstance(path, str) for name, path in mapping.items()
    ):
        raise ValueError(f"Replay endpoint mapping must be a JSON object: {mapping_file}")
    return {
        name: path.rstrip("/") or "/"
        for name, path in mapping.items()
    }


def fetch_requests(
    args: argparse.Namespace, api_key: str, app_key: str, mapped_paths: set[str],
) -> list[dict[str, Any]]:
    query = " ".join([f"service:{args.service}", "env:staging", '"Received JSON-RPC request"'])
    print(f"Searching Datadog logs: {query}")

    all_logs: list[dict[str, Any]] = []
    cursor: str | None = None
    for page in range(10):
        result = search_logs(args.dd_site, api_key, app_key, query, args.lookback, cursor=cursor)
        logs = result.get("data", [])
        if not logs:
            break
        all_logs.extend(logs)
        print(f"Page {page + 1}: fetched {len(logs)} logs")
        trace_ids = {extract_trace_id(log) for log in all_logs if extract_trace_id(log)}
        if len(trace_ids) >= args.max_traces:
            break
        cursor = result.get("meta", {}).get("page", {}).get("after")
        if not cursor:
            break
        time.sleep(0.3)

    grouped: dict[tuple[str, str, str | None], list[dict[str, Any]]] = defaultdict(list)
    seen_payloads: dict[tuple[str, str, str | None], set[str]] = defaultdict(set)
    unmapped_paths: set[str] = set()

    for log in all_logs:
        body = extract_rpc_body(log)
        api_path = extract_url(log)
        if not body or not api_path:
            continue
        api_path = api_path.rstrip("/") or "/"
        if api_path not in mapped_paths:
            unmapped_paths.add(api_path)
            continue

        entry = {
            "apiPath": api_path,
            "method": body.get("method", "unknown"),
            "requestBody": sanitize_request_body(body),
            "traceId": extract_trace_id(log),
        }
        scenario = scenario_key_for_entry(entry)
        key = (entry["apiPath"], entry["method"], scenario)
        payload_key = json.dumps(entry["requestBody"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        if payload_key in seen_payloads[key]:
            continue
        if len(grouped[key]) >= args.cases_per_method:
            continue
        seen_payloads[key].add(payload_key)
        entry["sampleIndex"] = len(grouped[key]) + 1
        if scenario:
            entry["scenario"] = scenario
        grouped[key].append(entry)

    if unmapped_paths:
        paths = ", ".join(sorted(unmapped_paths))
        raise ValueError(
            "No replay endpoint mapping for Datadog traffic: "
            f"{paths}. Add the endpoint to endpoint-mapping.json."
        )

    results = [entry for entries in grouped.values() for entry in entries]
    print(f"Recorded request samples: {len(results)}")
    return results


def write_output(
    output_base: str, resource_package: str, entries: list[dict[str, Any]], endpoint_mapping: dict[str, str],
) -> None:
    base_dir = Path(output_base) / resource_package / "shadowReplay"
    requests_dir = base_dir / "requests"
    requests_dir.mkdir(parents=True, exist_ok=True)

    index_file = base_dir / "test-cases.json"
    existing_cases: list[dict[str, Any]] = []
    if index_file.exists():
        existing_cases = json.loads(index_file.read_text(encoding="utf-8"))
    existing_keys = {(case["apiPath"], case["testCase"]) for case in existing_cases}

    for entry in sorted(entries, key=lambda item: (item["apiPath"], item["method"], item.get("sampleIndex", 0))):
        endpoint_name = next(
            name for name, api_path in endpoint_mapping.items() if api_path == entry["apiPath"]
        )
        suffix = stable_suffix(entry)
        case_name = f"{entry['method']}_{entry.get('sampleIndex', 1)}_{suffix}"
        request_filename = f"{case_name}-request.json"
        endpoint_dir = requests_dir / endpoint_name
        endpoint_dir.mkdir(parents=True, exist_ok=True)
        (endpoint_dir / request_filename).write_text(
            json.dumps(entry["requestBody"], indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        if (entry["apiPath"], case_name) in existing_keys:
            continue

        case_entry: dict[str, Any] = {
            "endpoint": endpoint_name,
            "testCase": case_name,
            "apiPath": entry["apiPath"],
            "requestPath": f"classpath:{resource_package}/shadowReplay/requests/{endpoint_name}/{request_filename}",
        }
        if entry.get("scenario"):
            case_entry["scenario"] = entry["scenario"]
        existing_cases.append(case_entry)
        existing_keys.add((entry["apiPath"], case_name))

    existing_cases.sort(key=lambda item: (item["endpoint"], item["testCase"]))
    index_file.write_text(json.dumps(existing_cases, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Total test cases: {len(existing_cases)}")


def main() -> int:
    args = parse_args()
    resource_package = args.resource_package or args.service
    api_key = args.dd_api_key or os.environ.get("DD_API_KEY")
    app_key = args.dd_app_key or os.environ.get("DD_APP_KEY")
    if not api_key or not app_key:
        print("DD_API_KEY and DD_APP_KEY are required", file=sys.stderr)
        return 1
    endpoint_mapping = load_endpoint_mapping(args.output, resource_package)
    entries = fetch_requests(args, api_key, app_key, set(endpoint_mapping.values()))
    write_output(args.output, resource_package, entries, endpoint_mapping)
    return 0


if __name__ == "__main__":
    sys.exit(main())
