#!/usr/bin/env python3
"""Template: generate shadow replay cases from staging JSON-RPC traffic.

This is a service-agnostic extraction of the fpr-fprtckt generator pattern.
Services should customize:

- Proxy endpoint/mapping shape if the platform response changes
- scenario_key_for_entry()
- sanitize_request_body()
- endpoint filters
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
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_PROXY_BASE_URL = "https://auto-generate-service-test.tqs.staging-traveloka.com"
DATADOG_LOG_SEARCH_PATH = "/api/v2/logs/events/search"
REQUEST_TIMEOUT_SECONDS = 60
META_KEYS = {
    "apiPath",
    "data",
    "domain",
    "endpoint",
    "endpoints",
    "httpMethod",
    "httpMethods",
    "mapping",
    "mappings",
    "method",
    "methods",
    "name",
    "path",
    "request",
    "requests",
    "route",
    "routes",
    "service",
    "serviceCode",
    "serviceName",
    "testCase",
    "testCases",
    "url",
    "urlEndpoint",
}
METHOD_FIELDS = ("methods", "method", "testCases", "requests", "httpMethods", "httpMethod")
ENDPOINT_FIELDS = ("endpoint", "path", "apiPath", "url", "urlEndpoint", "route")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", required=True)
    parser.add_argument("--domain", default="fpr")
    parser.add_argument("--output", default="service-test/src/test/java")
    parser.add_argument("--endpoint", default=None)
    parser.add_argument("--mode", choices=["proxy", "datadog"], default="proxy")
    parser.add_argument("--proxy-base-url", default=os.environ.get("TQS_PROXY_BASE_URL", DEFAULT_PROXY_BASE_URL))
    parser.add_argument("--proxy-token", default=os.environ.get("TQS_PROXY_TOKEN"))
    parser.add_argument("--proxy-mapping-path", default="/getFullMapping")
    parser.add_argument("--proxy-request-path", default="/getDatadogRequest")
    parser.add_argument("--lookback", default="14d")
    parser.add_argument("--max-traces", type=int, default=500)
    parser.add_argument("--cases-per-method", type=int, default=30)
    parser.add_argument("--dd-site", default="datadoghq.com")
    parser.add_argument("--dd-api-key", default=None)
    parser.add_argument("--dd-app-key", default=None)
    return parser.parse_args()


def fetch_json(url: str, method: str = "GET", payload: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> Any:
    request_headers = {"Accept": "application/json"}
    if headers:
        request_headers.update(headers)

    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        request_headers["Content-Type"] = "application/json"

    request = Request(url=url, data=data, headers=request_headers, method=method)
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {url} failed ({exc.code}): {details}") from exc
    except URLError as exc:
        raise RuntimeError(f"{method} {url} failed: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{method} {url} returned invalid JSON") from exc


def proxy_url(base_url: str, path: str) -> str:
    return f"{base_url.rstrip('/')}/{path.lstrip('/')}"


def proxy_headers(token: str | None) -> dict[str, str]:
    if not token:
        return {}
    return {"Authorization": f"Bearer {token}"}


def normalize_endpoint(endpoint: str) -> str:
    endpoint = endpoint.strip()
    if not endpoint:
        return endpoint
    return endpoint if endpoint.startswith("/") else f"/{endpoint}"


def looks_like_method_key(value: str) -> bool:
    return bool(value and value not in META_KEYS and not value.startswith("/"))


def get_endpoint_path(node: dict[str, Any]) -> str | None:
    for field in ENDPOINT_FIELDS:
        value = node.get(field)
        if isinstance(value, str) and "/" in value:
            endpoint = normalize_endpoint(value)
            if endpoint != "/":
                return endpoint
    return None


def extract_method_names(value: Any) -> list[str]:
    methods: list[str] = []

    def add(method_name: str) -> None:
        normalized = method_name.strip()
        if normalized and normalized not in methods:
            methods.append(normalized)

    if value is None:
        return methods
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return methods
        if stripped[0] in "[{":
            try:
                return extract_method_names(json.loads(stripped))
            except json.JSONDecodeError:
                pass
        add(stripped)
        return methods
    if isinstance(value, list):
        for item in value:
            for method_name in extract_method_names(item):
                add(method_name)
        return methods
    if isinstance(value, dict):
        for field in ("name", "method", "testCase"):
            field_value = value.get(field)
            if isinstance(field_value, str):
                add(field_value)
        for field in METHOD_FIELDS:
            if field in value:
                for method_name in extract_method_names(value[field]):
                    add(method_name)
        if not methods:
            for key in value.keys():
                if isinstance(key, str) and looks_like_method_key(key):
                    add(key)
    return methods


def merge_endpoints(target: dict[str, set[str]], node: Any) -> None:
    if isinstance(node, dict):
        endpoint = get_endpoint_path(node)
        if endpoint:
            methods: list[str] = []
            for field in METHOD_FIELDS:
                if field in node:
                    methods.extend(extract_method_names(node[field]))
            if not methods:
                methods.extend(key for key in node.keys() if isinstance(key, str) and looks_like_method_key(key))
            for method_name in methods:
                target[endpoint].add(method_name.strip())

        for key, value in node.items():
            if isinstance(key, str) and key.startswith("/"):
                endpoint = normalize_endpoint(key)
                methods = extract_method_names(value)
                if not methods and isinstance(value, dict):
                    methods = [sub_key for sub_key in value.keys() if isinstance(sub_key, str) and looks_like_method_key(sub_key)]
                for method_name in methods:
                    target[endpoint].add(method_name.strip())
            elif isinstance(value, (dict, list)):
                merge_endpoints(target, value)
        return

    if isinstance(node, list):
        for item in node:
            merge_endpoints(target, item)


def find_service_sections(payload: Any, service: str, domain: str) -> list[Any]:
    sections: list[Any] = []
    visited: set[int] = set()

    def walk(node: Any) -> None:
        node_id = id(node)
        if node_id in visited:
            return
        visited.add(node_id)

        if isinstance(node, dict):
            if service in node and isinstance(node[service], (dict, list)):
                sections.append(node[service])
            if domain in node and isinstance(node[domain], (dict, list)):
                domain_value = node[domain]
                if isinstance(domain_value, dict) and service in domain_value:
                    sections.append(domain_value[service])
                walk(domain_value)

            service_name = node.get("serviceName") or node.get("service") or node.get("name") or node.get("serviceCode")
            domain_name = node.get("domain")
            if service_name == service and domain_name in (None, domain):
                for field in ("mappings", "mapping", "endpoints", "routes", "data"):
                    if field in node and isinstance(node[field], (dict, list)):
                        sections.append(node[field])
                sections.append(node)

            for value in node.values():
                if isinstance(value, (dict, list)):
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    deduped: list[Any] = []
    seen_ids: set[int] = set()
    for section in sections:
        section_id = id(section)
        if section_id not in seen_ids:
            deduped.append(section)
            seen_ids.add(section_id)
    return deduped


def fetch_endpoint_mapping(args: argparse.Namespace) -> dict[str, list[str]]:
    response = fetch_json(
        proxy_url(args.proxy_base_url, args.proxy_mapping_path),
        headers=proxy_headers(args.proxy_token),
    )
    payload = response.get("data", response) if isinstance(response, dict) else response
    sections = find_service_sections(payload, args.service, args.domain) or [payload]

    collected: dict[str, set[str]] = defaultdict(set)
    for section in sections:
        merge_endpoints(collected, section)

    endpoints = {
        endpoint: sorted(method for method in methods if method)
        for endpoint, methods in collected.items()
        if methods and (not args.endpoint or endpoint.rstrip("/").endswith(args.endpoint.rstrip("/")))
    }
    print(f"Discovered {len(endpoints)} endpoints for service '{args.service}'")
    return dict(sorted(endpoints.items()))


def parse_request_data(data: Any) -> Any:
    if isinstance(data, str):
        stripped = data.strip()
        if not stripped:
            return None
        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            return data
    return data


def fetch_proxy_request(args: argparse.Namespace, endpoint: str, method: str) -> dict[str, Any] | None:
    payload = {
        "service_name": args.service,
        "url": endpoint.lstrip("/"),
        "method": method,
    }
    try:
        response = fetch_json(
            proxy_url(args.proxy_base_url, args.proxy_request_path),
            method="POST",
            payload=payload,
            headers=proxy_headers(args.proxy_token),
        )
    except RuntimeError as exc:
        print(f"Skipping {endpoint} / {method}: {exc}", file=sys.stderr)
        return None

    if not isinstance(response, dict) or response.get("error"):
        return None
    request_body = parse_request_data(response.get("data"))
    if request_body is None:
        return None
    if isinstance(request_body, dict) and request_body.get("method"):
        method = str(request_body["method"])
    return {
        "apiPath": endpoint,
        "method": method,
        "requestBody": sanitize_request_body(request_body),
        "traceId": response.get("traceId") or response.get("trace_id"),
    }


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


def fetch_requests_from_proxy(args: argparse.Namespace) -> list[dict[str, Any]]:
    endpoints = fetch_endpoint_mapping(args)
    if not endpoints:
        print(f"No endpoint mapping found for service '{args.service}'", file=sys.stderr)
        return []

    results: list[dict[str, Any]] = []
    seen_payloads: set[str] = set()
    for endpoint, methods in endpoints.items():
        for method in methods:
            entry = fetch_proxy_request(args, endpoint, method)
            if not entry:
                continue
            payload_key = json.dumps(entry["requestBody"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            if payload_key in seen_payloads:
                continue
            seen_payloads.add(payload_key)
            entry["sampleIndex"] = 1
            scenario = scenario_key_for_entry(entry)
            if scenario:
                entry["scenario"] = scenario
            results.append(entry)
    print(f"Recorded request samples from proxy: {len(results)}")
    return results


def fetch_requests_from_datadog(args: argparse.Namespace, api_key: str, app_key: str) -> list[dict[str, Any]]:
    query_parts = [f"service:{args.service}", "env:staging", '"Received JSON-RPC request"']
    if args.endpoint:
        query_parts.append(f'"{args.endpoint.strip()}"')
    query = " ".join(query_parts)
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

    for log in all_logs:
        body = extract_rpc_body(log)
        api_path = extract_url(log)
        if not body or not api_path:
            continue
        if args.endpoint and not api_path.rstrip("/").endswith(args.endpoint.rstrip("/")):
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

    results = [entry for entries in grouped.values() for entry in entries]
    print(f"Recorded request samples: {len(results)}")
    return results


def write_output(output_base: str, service: str, entries: list[dict[str, Any]]) -> None:
    base_dir = Path(output_base) / service / "shadowReplay"
    requests_dir = base_dir / "requests"
    requests_dir.mkdir(parents=True, exist_ok=True)

    index_file = base_dir / "test-cases.json"
    existing_cases: list[dict[str, Any]] = []
    if index_file.exists():
        existing_cases = json.loads(index_file.read_text(encoding="utf-8"))
    existing_keys = {(case["apiPath"], case["testCase"]) for case in existing_cases}

    for entry in sorted(entries, key=lambda item: (item["apiPath"], item["method"], item.get("sampleIndex", 0))):
        endpoint_name = endpoint_name_from_path(entry["apiPath"])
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
            "requestPath": f"classpath:{service}/shadowReplay/requests/{endpoint_name}/{request_filename}",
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
    if args.mode == "datadog":
        api_key = args.dd_api_key or os.environ.get("DD_API_KEY")
        app_key = args.dd_app_key or os.environ.get("DD_APP_KEY")
        if not api_key or not app_key:
            print("DD_API_KEY and DD_APP_KEY are required for --mode datadog", file=sys.stderr)
            return 1
        entries = fetch_requests_from_datadog(args, api_key, app_key)
    else:
        entries = fetch_requests_from_proxy(args)

    write_output(args.output, args.service, entries)
    return 0


if __name__ == "__main__":
    sys.exit(main())
