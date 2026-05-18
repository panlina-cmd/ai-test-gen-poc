"""YAML Spec Generator — produces test specs aligned with the 05-15 design doc.

Two modes:
  1. Feature spec (genspec): PRD + optional PR diff + seed traffic → YAML spec
     with verify_requirement, regression, boundary scenarios.
  2. Regression spec (regression): seed traffic + domain knowledge → YAML spec
     with replay + snapshot assertion scenarios.

The YAML format matches Section 5.2 of the design doc:
  meta → seeds → scenarios (with intent, steps, mutations, assertions)
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Optional

import yaml

log = logging.getLogger(__name__)

# ──────────────────────────── YAML Spec Schema ────────────────────────────────

SPEC_SCHEMA_EXAMPLE = """
meta:
  trigger: pr | manual | scheduled
  mode: feature | regression
  service: fprtckt
  generated_at: "2026-05-18T10:00:00Z"
  code_change:
    summary: "description of what changed"
    files_changed: []
    key_logic: "core logic description"
  business_requirement:
    prd_url: "https://..."
    requirement: "summary"
    acceptance_criteria: []

seeds:
  - id: seed_<name>
    source: wiremock://<mapping_id>
    method: POST
    endpoint: /api/pricing/...
    description: "what this seed represents"

scenarios:
  - name: "Human-readable scenario name"
    intent: verify_requirement | regression | boundary | error_handling
    setup: []  # optional
    steps:
      - action: call | replay
        method: POST
        endpoint: /api/...
        seed: seed_<name>
        mutations: []  # optional, for call action
    assertions:
      - type: status | jsonpath | snapshot | schema
        path: "$.field.path"  # for jsonpath
        expected: <value>
    teardown: []  # optional
"""

INTENT_DESCRIPTIONS = {
    "verify_requirement": "Validates a specific business requirement from the PRD",
    "regression": "Ensures existing behavior is unchanged (replay without mutation)",
    "boundary": "Tests boundary values discovered from code/rules",
    "error_handling": "Tests error paths and exception handling",
}

# ──────────────────────────── Seed Normalization ──────────────────────────────


def normalize_seeds(
    samples: list[dict[str, Any]],
    *,
    endpoint_filter: str = "",
    max_seeds: int = 5,
    max_body_chars: int = 800,
) -> list[dict[str, Any]]:
    """Normalize WireMock samples into seed entries for the spec.

    Filters by endpoint, truncates bodies, redacts sensitive fields.
    """
    filtered = samples
    if endpoint_filter:
        filtered = [
            s for s in samples
            if endpoint_filter.lower() in (s.get("url") or "").lower()
        ]

    # Deduplicate by (method, url) — keep first occurrence
    seen: set[tuple[str, str]] = set()
    unique: list[dict[str, Any]] = []
    for s in filtered:
        key = (s.get("method", ""), s.get("url", ""))
        if key not in seen:
            seen.add(key)
            unique.append(s)

    selected = unique[:max_seeds]

    seeds = []
    for i, s in enumerate(selected):
        source_id = s.get("source", f"mapping_{i}")
        # Strip path prefix for clean ID
        clean_name = re.sub(r"[^a-zA-Z0-9]", "_", s.get("url", "unknown"))
        seed_id = f"seed_{clean_name.strip('_').lower()}"

        # Truncate request/response bodies
        req_body = s.get("request")
        resp_body = s.get("response")
        if isinstance(req_body, str) and len(req_body) > max_body_chars:
            req_body = req_body[:max_body_chars] + "...(truncated)"
        if isinstance(resp_body, str) and len(resp_body) > max_body_chars:
            resp_body = resp_body[:max_body_chars] + "...(truncated)"

        seeds.append({
            "id": seed_id,
            "source": f"wiremock://{source_id}",
            "method": s.get("method", "POST"),
            "endpoint": s.get("url", ""),
            "description": f"Recorded traffic: {s.get('method', 'POST')} {s.get('url', '')}",
            "request_body": req_body,
            "response_body": resp_body,
            "response_status": s.get("response_status"),
        })

    return seeds


# ──────────────────────────── Feature Spec Generation ─────────────────────────


def build_feature_spec_prompt(
    prd_text: str,
    seeds: list[dict[str, Any]],
    *,
    pr_diff: str = "",
    domain_context: Optional[dict[str, Any]] = None,
) -> tuple[str, str]:
    """Build system + user prompts for feature spec generation.

    Returns (system_prompt, user_prompt).
    """
    from .knowledge import build_service_knowledge_prompt, get_relevant_endpoints_for_prd

    # Get endpoint-specific context based on PRD content
    relevant_eps = get_relevant_endpoints_for_prd(prd_text)
    ep_names = [ep["path"] for ep in relevant_eps]
    endpoint_filter = ep_names[0] if ep_names else ""

    service_knowledge = build_service_knowledge_prompt(
        endpoint_filter=endpoint_filter,
        include_architecture=True,
        max_chars=5000,
    )

    system_prompt = (
        "You are a test architecture AI for the **fprtckt** service "
        "(Flight Pricing Ticket Calculation) at Traveloka. "
        "You generate YAML test specs for integration testing.\n\n"
        f"{service_knowledge}\n\n"
        "## Output Format\n"
        "Produce ONLY valid YAML (no markdown fences, no prose before/after).\n"
        "Follow this exact schema:\n"
        f"{SPEC_SCHEMA_EXAMPLE}\n\n"
        "## Rules\n"
        "1. Generate ONLY YAML — no code, no markdown fences\n"
        "2. Mutations only change fields relevant to the requirement/change\n"
        "3. Assertions must be based on requirements or code logic, never guessed\n"
        "4. Include at least 1 regression scenario (replay seed unchanged)\n"
        "5. Target 3-8 scenarios, quality over quantity\n"
        "6. Every scenario has an intent: verify_requirement | regression | boundary | error_handling\n"
        "7. Use real endpoint paths and field paths from the seed data\n"
        "8. Reference the correct computation steps and internal modules from the architecture\n"
    )

    # Build user prompt with all context
    parts = ["Generate a YAML test spec for the following feature.\n"]

    parts.append("## Business Requirement (PRD)\n")
    parts.append(prd_text[:4000] if len(prd_text) > 4000 else prd_text)
    parts.append("\n")

    if pr_diff:
        parts.append("## Code Change (PR Diff)\n")
        parts.append(pr_diff[:3000] if len(pr_diff) > 3000 else pr_diff)
        parts.append("\n")

    if seeds:
        parts.append("## Seed Traffic (real recorded requests)\n")
        for seed in seeds:
            parts.append(f"### Seed: {seed['id']}\n")
            parts.append(f"- Method: {seed['method']}\n")
            parts.append(f"- Endpoint: {seed['endpoint']}\n")
            if seed.get("request_body"):
                parts.append(f"- Request body:\n```json\n{seed['request_body']}\n```\n")
            if seed.get("response_body"):
                parts.append(f"- Response ({seed.get('response_status', 200)}):\n```json\n{seed['response_body']}\n```\n")
        parts.append("\n")

    if domain_context:
        invariants = domain_context.get("invariants", [])
        if invariants:
            parts.append("## Domain Invariants\n")
            for inv in invariants:
                parts.append(f"- {inv}\n")

        api_paths = domain_context.get("api_base_paths", [])
        if api_paths:
            parts.append(f"\nAPI base paths: {', '.join(api_paths)}\n")

    parts.append("\n## Instructions\n")
    parts.append(
        "Generate a YAML spec with:\n"
        "- meta.trigger: manual\n"
        "- meta.mode: feature\n"
        "- meta.service: fprtckt\n"
        "- seeds referencing the recorded traffic above\n"
        "- scenarios covering:\n"
        "  * verify_requirement: one per acceptance criterion\n"
        "  * regression: at least 1 pure replay\n"
        "  * boundary: if thresholds/limits are evident\n"
        "  * error_handling: if error paths are relevant\n"
    )

    return system_prompt, "\n".join(parts)


def build_regression_spec_prompt(
    seeds: list[dict[str, Any]],
    *,
    endpoint_filter: str = "",
    domain_context: Optional[dict[str, Any]] = None,
) -> tuple[str, str]:
    """Build prompts for regression spec generation.

    Returns (system_prompt, user_prompt).
    """
    from .knowledge import build_service_knowledge_prompt

    service_knowledge = build_service_knowledge_prompt(
        endpoint_filter=endpoint_filter,
        include_architecture=True,
        max_chars=4000,
    )

    system_prompt = (
        "You are a test architecture AI for **fprtckt** (Flight Pricing Ticket Calculation) "
        "specializing in regression testing.\n\n"
        f"{service_knowledge}\n\n"
        "## Output Format\n"
        "Produce ONLY valid YAML (no markdown fences, no prose).\n"
        "Follow this schema:\n"
        f"{SPEC_SCHEMA_EXAMPLE}\n\n"
        "## Rules\n"
        "1. Generate ONLY YAML\n"
        "2. Regression scenarios replay seeds WITHOUT mutations\n"
        "3. Use snapshot assertions (compare response to baseline)\n"
        "4. Add boundary scenarios for numeric fields at distribution edges\n"
        "5. Include ignore_paths for non-deterministic fields (timestamp, traceId, encrypted)\n"
        "6. Target 3-6 scenarios per endpoint\n"
        "7. Every scenario must have intent: regression or boundary\n"
    )

    parts = ["Generate a regression YAML test spec.\n"]

    if endpoint_filter:
        parts.append(f"Focus on endpoint: {endpoint_filter}\n")

    parts.append("## Seed Traffic (high-frequency recorded requests)\n")
    for seed in seeds:
        parts.append(f"### Seed: {seed['id']}\n")
        parts.append(f"- Method: {seed['method']}\n")
        parts.append(f"- Endpoint: {seed['endpoint']}\n")
        if seed.get("request_body"):
            parts.append(f"- Request:\n```json\n{seed['request_body']}\n```\n")
        if seed.get("response_body"):
            parts.append(f"- Response ({seed.get('response_status', 200)}):\n```json\n{seed['response_body']}\n```\n")

    if domain_context:
        invariants = domain_context.get("invariants", [])
        if invariants:
            parts.append("\n## Domain Invariants\n")
            for inv in invariants:
                parts.append(f"- {inv}\n")

    parts.append("\n## Instructions\n")
    parts.append(
        "Generate a YAML spec with:\n"
        "- meta.trigger: scheduled\n"
        "- meta.mode: regression\n"
        "- meta.service: fprtckt\n"
        f"- meta.schedule: daily\n"
        "- seeds from the recorded traffic above\n"
        "- scenarios:\n"
        "  * One regression (pure replay) per seed\n"
        "  * One boundary scenario per numeric field with edge values\n"
        "- assertions:\n"
        "  * type: snapshot with baseline and ignore_paths\n"
        "  * type: status expected 200\n"
        "  * type: jsonpath for critical fields\n"
    )

    return system_prompt, "\n".join(parts)


# ──────────────────────────── YAML Validation ─────────────────────────────────


def parse_and_validate_yaml(raw: str) -> dict[str, Any]:
    """Parse LLM output as YAML, stripping markdown fences if present.

    Raises ValueError if the output is not valid YAML or missing required fields.
    """
    # Strip markdown code fences
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        # Remove first line (```yaml or ```) and last line (```)
        lines = cleaned.split("\n")
        start = 1
        end = len(lines)
        if lines[-1].strip() == "```":
            end = -1
        cleaned = "\n".join(lines[start:end])

    try:
        spec = yaml.safe_load(cleaned)
    except yaml.YAMLError as e:
        raise ValueError(f"Invalid YAML output from LLM: {e}") from e

    if not isinstance(spec, dict):
        raise ValueError(f"Expected YAML dict, got {type(spec).__name__}")

    # Validate required top-level keys
    if "meta" not in spec:
        raise ValueError("Missing required 'meta' section in spec")
    if "scenarios" not in spec:
        raise ValueError("Missing required 'scenarios' section in spec")
    if not isinstance(spec["scenarios"], list) or len(spec["scenarios"]) == 0:
        raise ValueError("'scenarios' must be a non-empty list")

    # Validate each scenario has required fields
    for i, scenario in enumerate(spec["scenarios"]):
        if not isinstance(scenario, dict):
            raise ValueError(f"Scenario {i} is not a dict")
        if "name" not in scenario:
            raise ValueError(f"Scenario {i} missing 'name'")
        if "intent" not in scenario:
            raise ValueError(f"Scenario {i} missing 'intent'")
        if scenario["intent"] not in INTENT_DESCRIPTIONS:
            raise ValueError(
                f"Scenario {i} has invalid intent '{scenario['intent']}'. "
                f"Valid: {list(INTENT_DESCRIPTIONS.keys())}"
            )

    return spec


# ──────────────────────────── High-Level API ──────────────────────────────────


def generate_feature_spec(
    prd_text: str,
    seeds: list[dict[str, Any]],
    *,
    pr_diff: str = "",
    domain_context: Optional[dict[str, Any]] = None,
    prd_url: str = "",
) -> dict[str, Any]:
    """Generate a feature test YAML spec.

    Returns {"yaml_str": str, "spec": dict, "summary": str}.
    """
    from . import llm

    system_prompt, user_prompt = build_feature_spec_prompt(
        prd_text, seeds, pr_diff=pr_diff, domain_context=domain_context,
    )

    log.info(
        "generate_feature_spec: prd_len=%d seeds=%d pr_diff_len=%d",
        len(prd_text), len(seeds), len(pr_diff),
    )

    result_raw = llm.call_llm(user_prompt, step="generate", system=system_prompt, raw=True)

    # Validate and parse
    spec = parse_and_validate_yaml(result_raw)

    # Enrich meta with generation info
    spec.setdefault("meta", {})
    spec["meta"]["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if prd_url:
        spec["meta"].setdefault("business_requirement", {})
        spec["meta"]["business_requirement"]["prd_url"] = prd_url

    yaml_str = yaml.dump(spec, default_flow_style=False, allow_unicode=True, sort_keys=False)

    # Build summary
    scenarios = spec.get("scenarios", [])
    intent_counts = {}
    for s in scenarios:
        intent = s.get("intent", "unknown")
        intent_counts[intent] = intent_counts.get(intent, 0) + 1

    summary_parts = [f"{len(scenarios)} scenarios"]
    for intent, count in sorted(intent_counts.items()):
        summary_parts.append(f"{count} {intent}")

    return {
        "yaml_str": yaml_str,
        "spec": spec,
        "summary": ", ".join(summary_parts),
        "intent_counts": intent_counts,
    }


def generate_regression_spec(
    seeds: list[dict[str, Any]],
    *,
    endpoint_filter: str = "",
    domain_context: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Generate a regression test YAML spec.

    Returns {"yaml_str": str, "spec": dict, "summary": str}.
    """
    from . import llm

    system_prompt, user_prompt = build_regression_spec_prompt(
        seeds, endpoint_filter=endpoint_filter, domain_context=domain_context,
    )

    log.info(
        "generate_regression_spec: seeds=%d endpoint_filter=%r",
        len(seeds), endpoint_filter,
    )

    result_raw = llm.call_llm(user_prompt, step="generate", system=system_prompt, raw=True)

    spec = parse_and_validate_yaml(result_raw)

    # Enrich meta
    spec.setdefault("meta", {})
    spec["meta"]["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    spec["meta"]["mode"] = "regression"
    if endpoint_filter:
        spec["meta"]["endpoint_filter"] = endpoint_filter

    yaml_str = yaml.dump(spec, default_flow_style=False, allow_unicode=True, sort_keys=False)

    scenarios = spec.get("scenarios", [])
    intent_counts = {}
    for s in scenarios:
        intent = s.get("intent", "unknown")
        intent_counts[intent] = intent_counts.get(intent, 0) + 1

    return {
        "yaml_str": yaml_str,
        "spec": spec,
        "summary": f"{len(scenarios)} scenarios ({', '.join(f'{v} {k}' for k, v in intent_counts.items())})",
        "intent_counts": intent_counts,
    }
