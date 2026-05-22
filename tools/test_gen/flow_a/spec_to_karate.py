"""Convert a validated YAML spec dict into Karate .feature file + JSON data files.

Output structure:
  {
    "feature_file": {"path": "service-test/src/.../name.feature", "content": "..."},
    "data_files": [{"path": "service-test/src/.../data/name.json", "content": "..."}],
  }

Path convention:
  service-test/src/test/java/fprtckt/ai-generated/pr-{number}/{endpoint_name}.feature
  service-test/src/test/java/fprtckt/ai-generated/pr-{number}/data/request_{scenario}.json
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from typing import Any


def convert_spec_to_karate(spec: dict[str, Any], *, pr_number: int) -> dict[str, Any]:
    """Main entry point: YAML spec dict → Karate file bundle."""
    meta = spec.get("meta", {})
    seeds = spec.get("seeds", [])
    scenarios = spec.get("scenarios", [])
    service = meta.get("service", "fprtckt")

    endpoint_name = _extract_endpoint_name(seeds, scenarios)
    base_dir = f"service-test/src/test/java/{service}/ai-generated/pr-{pr_number}"

    seed_map = {s["id"]: s for s in seeds}

    # Generate data files (one per scenario step that has a seed)
    data_files: list[dict[str, str]] = []
    scenario_data_refs: list[list[str]] = []

    for i, scenario in enumerate(scenarios):
        refs: list[str] = []
        for j, step in enumerate(scenario.get("steps", [])):
            # Support both formats: seed-based and api_call-based
            api_call = step.get("api_call", {})
            seed_id = step.get("seed")
            inline_body = api_call.get("body")

            if seed_id and seed_id in seed_map:
                seed = seed_map[seed_id]
                request_body = seed.get("request_body")
                if not request_body:
                    refs.append("")
                    continue

                try:
                    body_dict = json.loads(request_body) if isinstance(request_body, str) else deepcopy(request_body)
                except (json.JSONDecodeError, TypeError):
                    body_dict = {"raw": request_body}

                mutations = step.get("mutations", [])
                for mutation in mutations:
                    _apply_mutation(body_dict, mutation)
            elif inline_body:
                # api_call format with inline body
                try:
                    body_dict = json.loads(inline_body) if isinstance(inline_body, str) else deepcopy(inline_body)
                except (json.JSONDecodeError, TypeError):
                    body_dict = {"raw": inline_body}
            else:
                refs.append("")
                continue

            scenario_name = scenario.get("name", scenario.get("intent", f"scenario_{i}"))
            scenario_slug = _slugify(scenario_name)
            filename = f"request_{scenario_slug}.json"
            rel_path = f"{base_dir}/data/{filename}"

            data_files.append({
                "path": rel_path,
                "content": json.dumps(body_dict, indent=2, ensure_ascii=False),
            })
            refs.append(f"data/{filename}")
        scenario_data_refs.append(refs)

    # Also write the base seed as a reference file
    for seed in seeds:
        if seed.get("request_body"):
            try:
                body = json.loads(seed["request_body"]) if isinstance(seed["request_body"], str) else seed["request_body"]
            except (json.JSONDecodeError, TypeError):
                body = {"raw": seed["request_body"]}
            data_files.append({
                "path": f"{base_dir}/data/seed_{_slugify(seed['id'])}.json",
                "content": json.dumps(body, indent=2, ensure_ascii=False),
            })

    # Generate .feature content
    feature_content = _render_feature(
        meta=meta,
        scenarios=scenarios,
        scenario_data_refs=scenario_data_refs,
        pr_number=pr_number,
        endpoint_name=endpoint_name,
        service=service,
    )

    feature_path = f"{base_dir}/{endpoint_name}.feature"

    return {
        "feature_file": {"path": feature_path, "content": feature_content},
        "data_files": data_files,
    }


def _render_feature(
    *,
    meta: dict[str, Any],
    scenarios: list[dict[str, Any]],
    scenario_data_refs: list[list[str]],
    pr_number: int,
    endpoint_name: str,
    service: str,
) -> str:
    """Render the Karate .feature file content."""
    lines: list[str] = []

    # Tags
    tags = [f"@{service}", "@ai-generated", f"@pr-{pr_number}"]
    req = meta.get("business_requirement", {})
    lines.append(" ".join(tags))

    # Feature line
    requirement = req.get("requirement", f"AI-generated tests for PR #{pr_number}")
    lines.append(f"Feature: {requirement}")
    lines.append("")

    # Comment block with AC
    acs = req.get("acceptance_criteria", [])
    if acs:
        lines.append("  # Acceptance Criteria:")
        for ac in acs:
            lines.append(f"  # - {ac}")
        lines.append("")

    # Background
    endpoint = _find_primary_endpoint(scenarios)
    if endpoint:
        lines.append("  Background:")
        lines.append(f"    * url fprtckt.host")
        lines.append(f"    * path '{endpoint}'")
        lines.append("")

    # Scenarios
    for i, scenario in enumerate(scenarios):
        intent = scenario.get("intent", "verify_requirement")
        name = scenario.get("name", scenario.get("intent", f"Scenario {i+1}"))
        intent_tag = f"@{intent.replace('_', '-').replace(' ', '-').lower()}" if not intent.startswith("@") else intent
        lines.append(f"  {intent_tag}")
        lines.append(f"  Scenario: {name}")

        steps = scenario.get("steps", [])
        data_refs = scenario_data_refs[i] if i < len(scenario_data_refs) else []

        for j, step in enumerate(steps):
            ref = data_refs[j] if j < len(data_refs) else ""

            # Support both formats: {seed, mutations} and {api_call: {endpoint, method, body}}
            api_call = step.get("api_call", {})
            method = step.get("method", api_call.get("method", "POST"))
            step_endpoint = step.get("endpoint", api_call.get("endpoint", ""))
            inline_body = api_call.get("body")

            if ref:
                lines.append(f"    * def reqBody = read('{ref}')")
                lines.append(f"    Given request reqBody")
            else:
                lines.append(f"    Given request {{}}")

            # Override path if different from background
            if step_endpoint and step_endpoint != endpoint:
                lines.append(f"    * path '{step_endpoint}'")

            lines.append(f"    When method {method}")

        # Assertions
        for assertion in scenario.get("assertions", []):
            # Support both flat format {type, path, expected} and layered {L1: {...}, L2: {...}}
            if isinstance(assertion, dict):
                atype = assertion.get("type", "")
                if atype:
                    # Flat format
                    _render_flat_assertion(lines, assertion)
                else:
                    # Layered format: {L1: {status_code: 200}, L2: {jsonpath: ...}}
                    for level, spec_val in assertion.items():
                        if not isinstance(spec_val, dict):
                            continue
                        if "status_code" in spec_val:
                            lines.append(f"    Then status {spec_val['status_code']}")
                        elif "jsonpath" in spec_val:
                            jp = spec_val["jsonpath"]
                            comparator = spec_val.get("comparator", "equals")
                            expected = spec_val.get("expected_value")
                            karate_path = re.sub(r"^\$\.?", "", jp)
                            if comparator == "equals":
                                lines.append(f"    And match response.{karate_path} == {_format_expected(expected)}")
                            elif comparator == "not_equals":
                                lines.append(f"    And match response.{karate_path} != {_format_expected(expected)}")
                            elif comparator in ("greater_than", "gt"):
                                lines.append(f"    And assert response.{karate_path} > {expected}")
                            elif comparator in ("less_than", "lt"):
                                lines.append(f"    And assert response.{karate_path} < {expected}")
                            elif comparator == "contains":
                                lines.append(f"    And match response.{karate_path} contains {_format_expected(expected)}")
                        elif "log_match" in spec_val:
                            for log_entry in spec_val["log_match"]:
                                pattern = log_entry.get("pattern", "")
                                should_exist = log_entry.get("should_exist", True)
                                comment = "should appear" if should_exist else "should NOT appear"
                                lines.append(f"    # Log assertion: '{pattern}' {comment} in logs")

        lines.append("")

    return "\n".join(lines)


def _render_flat_assertion(lines: list[str], assertion: dict) -> None:
    """Render a flat-format assertion {type, path/expected}."""
    atype = assertion.get("type", "")
    if atype == "status":
        lines.append(f"    Then status {assertion.get('expected', 200)}")
    elif atype == "jsonpath":
        path = assertion.get("path", "$.unknown")
        expected = assertion.get("expected", "")
        karate_path = re.sub(r"^\$\.?", "", path)
        if isinstance(expected, str) and re.match(r"^[><=!]+\s*\d", expected):
            # Range assertion: "> 0", ">= 1", "!= 0" → use karate assert
            lines.append(f"    And assert response.{karate_path} {expected}")
        elif isinstance(expected, str) and expected.startswith("#"):
            # Schema marker: "#notnull", "#number", "#array", "#object"
            lines.append(f"    And match response.{karate_path} == '{expected}'")
        else:
            lines.append(f"    And match response.{karate_path} == {_format_expected(expected)}")
    elif atype == "jsonpath_compare":
        # Relative assertion: compare two paths in the same response
        path_a = assertion.get("path_a", "")
        path_b = assertion.get("path_b", "")
        op = assertion.get("op", ">=")
        karate_a = re.sub(r"^\$\.?", "", path_a)
        karate_b = re.sub(r"^\$\.?", "", path_b)
        lines.append(f"    And assert response.{karate_a} {op} response.{karate_b}")
    elif atype == "schema":
        path = assertion.get("path", "")
        expected_schema = assertion.get("expected", "#object")
        if path:
            karate_path = re.sub(r"^\$\.?", "", path)
            lines.append(f"    And match response.{karate_path} == '{expected_schema}'")
        else:
            lines.append(f"    And match response == '{expected_schema}'")
    elif atype == "snapshot":
        lines.append(f"    # Snapshot assertion (manual baseline needed)")


def _extract_endpoint_name(seeds: list[dict], scenarios: list[dict]) -> str:
    """Extract a short endpoint name for file naming."""
    for seed in seeds:
        ep = seed.get("endpoint", "")
        if ep:
            parts = ep.rstrip("/").split("/")
            return parts[-1] if parts else "test"
    for scenario in scenarios:
        for step in scenario.get("steps", []):
            ep = step.get("endpoint", "") or step.get("api_call", {}).get("endpoint", "")
            if ep:
                parts = ep.rstrip("/").split("/")
                return parts[-1] if parts else "test"
    return "test"


def _find_primary_endpoint(scenarios: list[dict]) -> str:
    """Find the most common endpoint across scenarios for Background."""
    endpoints: dict[str, int] = {}
    for s in scenarios:
        for step in s.get("steps", []):
            ep = step.get("endpoint", "") or step.get("api_call", {}).get("endpoint", "")
            if ep:
                endpoints[ep] = endpoints.get(ep, 0) + 1
    if not endpoints:
        return ""
    return max(endpoints, key=endpoints.get)


def _apply_mutation(body: dict, mutation: dict) -> None:
    """Apply a JSONPath-like mutation to a dict. Simple implementation."""
    path = mutation.get("path", "")
    value = mutation.get("value")
    if not path:
        return

    path = re.sub(r"^\$\.?", "", path)
    keys = re.split(r"\.(?![^\[]*\])", path)

    current = body
    for key in keys[:-1]:
        match = re.match(r"(\w+)\[(\d+)\]", key)
        if match:
            name, idx = match.group(1), int(match.group(2))
            if name in current and isinstance(current[name], list) and idx < len(current[name]):
                current = current[name][idx]
            else:
                return
        else:
            if key in current and isinstance(current[key], dict):
                current = current[key]
            else:
                return

    last_key = keys[-1]
    match = re.match(r"(\w+)\[(\d+)\]", last_key)
    if match:
        name, idx = match.group(1), int(match.group(2))
        if name in current and isinstance(current[name], list) and idx < len(current[name]):
            current[name][idx] = value
    else:
        current[last_key] = value


def _jsonpath_to_karate(path: str) -> str:
    """Convert $.result.totalFare.amount → result.totalFare.amount"""
    return re.sub(r"^\$\.?", "", path)


def _format_expected(value: Any) -> str:
    """Format an expected value for Karate match syntax."""
    if isinstance(value, str):
        return f"'{value}'"
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    return str(value)


def _slugify(text: str) -> str:
    """Convert text to filesystem-safe slug."""
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", text.lower())
    return slug.strip("_")[:50]
