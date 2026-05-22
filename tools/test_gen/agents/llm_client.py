"""Shared LLM utility for agents — thin wrapper around existing llm.py."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Add project root to path so we can import from tools.test_gen
_PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def call_agent_llm(
    system_prompt: str,
    user_prompt: str,
    *,
    raw: bool = False,
    temperature: float = 0.2,
    max_retries: int = 3,
) -> str:
    """Call LLM with explicit system/user prompts. Returns raw text.
    
    Uses the same GenAI Gateway as the existing llm.py but without
    the fixture/mock logic — agents always call real LLM (or mock
    via environment variable for testing).
    
    Retries on 503/5xx with exponential backoff.
    """
    if os.environ.get("POC_FAKE_LLM") == "1":
        return _mock_response(system_prompt, user_prompt)

    import logging
    import time
    import httpx

    log = logging.getLogger(__name__)

    api_key = os.environ.get("LLM_API_KEY")
    if not api_key:
        raise RuntimeError("LLM_API_KEY not set")

    base_url = os.environ.get("LLM_API_URL", "https://genai.stg.tvlk-data.com/chat/completions")
    model = os.environ.get("LLM_MODEL", "gemini-2.5-flash")

    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
    }

    last_error = None
    for attempt in range(max_retries + 1):
        try:
            r = httpx.post(
                base_url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=body,
                timeout=180.0,
            )
            
            if r.status_code >= 500:
                last_error = f"LLM service error: HTTP {r.status_code}"
                if attempt < max_retries:
                    wait = (2 ** attempt) * 2  # 2s, 4s, 8s
                    log.warning("LLM %d error (attempt %d/%d), retrying in %ds...",
                                r.status_code, attempt + 1, max_retries + 1, wait)
                    time.sleep(wait)
                    continue
                r.raise_for_status()
            
            if r.status_code == 429:
                last_error = "LLM rate limited (429)"
                if attempt < max_retries:
                    wait = (2 ** attempt) * 5  # 5s, 10s, 20s for rate limits
                    log.warning("LLM rate limited (attempt %d/%d), retrying in %ds...",
                                attempt + 1, max_retries + 1, wait)
                    time.sleep(wait)
                    continue
                r.raise_for_status()
            
            r.raise_for_status()
            data = r.json()
            return data["choices"][0]["message"]["content"]
            
        except httpx.TimeoutException:
            last_error = "LLM request timed out (180s)"
            if attempt < max_retries:
                wait = (2 ** attempt) * 3  # 3s, 6s, 12s
                log.warning("LLM timeout (attempt %d/%d), retrying in %ds...",
                            attempt + 1, max_retries + 1, wait)
                time.sleep(wait)
                continue
        except httpx.HTTPStatusError:
            raise  # Non-retryable HTTP errors (4xx except 429)
        except httpx.HTTPError as exc:
            last_error = f"LLM transport error: {exc}"
            if attempt < max_retries:
                wait = (2 ** attempt) * 2
                log.warning("LLM transport error (attempt %d/%d), retrying in %ds: %s",
                            attempt + 1, max_retries + 1, wait, exc)
                time.sleep(wait)
                continue
    
    raise RuntimeError(f"LLM call failed after {max_retries + 1} attempts: {last_error}")


def _mock_response(system_prompt: str, user_prompt: str) -> str:
    """Return a minimal mock response for testing without LLM."""
    if "api impact analyzer" in system_prompt.lower():
        return '["/v2/calculate", "/v1/rules"]'
    elif "planner" in system_prompt.lower():
        return '{"mode": "feature", "target_endpoints": ["/v2/calculate"], "context_needs": ["code", "seeds", "feature_controls"]}'
    elif "regression classifier" in system_prompt.lower():
        return json.dumps([
            {"seed_id": "seed-001", "path": "$.breakdown.serviceFee", "classification": "expected_change", "confidence": 95, "reason": "PR adds serviceFee field"},
            {"seed_id": "seed-002", "path": "$.breakdown.serviceFee", "classification": "expected_change", "confidence": 95, "reason": "PR adds serviceFee field"},
            {"seed_id": "seed-003", "path": "$.rules[2].condition", "classification": "regression", "confidence": 90, "reason": "Rule condition became null — not mentioned in PR"},
            {"seed_id": "seed-004", "path": "$.breakdown.discount", "classification": "expected_change", "confidence": 92, "reason": "PR changes promo from 20% to 25%"},
            {"seed_id": "seed-004", "path": "$.breakdown.serviceFee", "classification": "expected_change", "confidence": 95, "reason": "PR adds serviceFee"},
            {"seed_id": "seed-004", "path": "$.totalPrice", "classification": "expected_change", "confidence": 88, "reason": "Total changed due to serviceFee + new discount"},
        ])
    elif "regression test generator" in system_prompt.lower() or "supplementary" in system_prompt.lower():
        return MOCK_REGRESSION_SPEC
    elif "failure analysis" in system_prompt.lower() or "classify" in system_prompt.lower():
        # Extract scenario names from user prompt for realistic mock
        import re
        scenarios = re.findall(r'Scenario: (.*?)$', user_prompt, re.MULTILINE)
        results = []
        for name in scenarios[:10]:
            results.append({
                "scenario_name": name.strip(),
                "classification": "test_bug",
                "confidence": 92,
                "reason": "Expected value appears to be hallucinated by AI — actual value is consistently different across all scenarios",
                "suggestion": "Remove hardcoded expected values; use range assertions or capture actual baseline first",
            })
        if not results:
            results = [{"scenario_name": "unknown", "classification": "test_bug", "confidence": 90, "reason": "Mock analysis", "suggestion": "Check expected values"}]
        return json.dumps(results)
    elif "context" in system_prompt.lower():
        return '{"code_snippets": "// mock code", "seeds": [{"id": "seed_1", "endpoint": "POST /v2/calculate"}], "feature_controls": ["pricing.newAlgo.enabled"], "testable_requirements": ["calculate price", "apply promo"], "boundary_values": [], "error_scenarios": [], "call_chains": []}'
    elif "generator" in system_prompt.lower():
        return MOCK_SPEC_YAML
    elif "reviewer" in system_prompt.lower():
        return '{"verdict": "pass", "score": 82, "feedback": []}'
    elif "quality" in system_prompt.lower():
        return '{"verdict": "GO", "coverage_score": 85, "confidence_score": 78, "gaps": []}'
    return '{"result": "mock"}'


MOCK_SPEC_YAML = """\
meta:
  trigger: manual
  mode: feature
  service: fprtckt

scenarios:
  - name: "Normal calculation"
    intent: happy_path
    priority: P0
    environment_prep:
      ensure_config:
        - key: "pricing.newAlgo.enabled"
          value: true
          verify: "GET /internal/config/pricing.newAlgo → 200"
    steps:
      - action: call
        method: POST
        endpoint: /v2/calculate
        payload: '{"routeId": "CGK-DPS", "passengers": 1}'
    assertions:
      - layer: L1
        type: status_code
        expected: 200
      - layer: L1
        type: schema
        schema_ref: calculate_response_v2
      - layer: L2
        type: jsonpath
        path: $.result[0].finalPrice
        operator: greater_than
        expected: 0

  - name: "Boundary - zero passengers"
    intent: edge_case
    priority: P1
    steps:
      - action: call
        method: POST
        endpoint: /v2/calculate
        payload: '{"routeId": "CGK-DPS", "passengers": 0}'
    assertions:
      - layer: L1
        type: status_code
        expected: 400
      - layer: L2
        type: jsonpath
        path: $.error.code
        operator: equals
        expected: INVALID_PASSENGER_COUNT
"""


MOCK_REGRESSION_SPEC = """\
meta:
  trigger: regression
  mode: regression
  source: seed_replay

scenarios:
  - name: "Guard: Rule condition must not be null"
    intent: regression_guard
    priority: P0
    seed_ref: "seed-003"
    steps:
      - action: call
        method: GET
        endpoint: /v1/rules?routeId=CGK-DPS
    assertions:
      - layer: L1
        type: status_code
        expected: 200
      - layer: L2
        type: jsonpath
        path: $.rules[2].condition
        operator: not_null
      - layer: L2
        type: jsonpath
        path: $.rules[2].condition.promoCode
        operator: equals
        expected: "*"
    regression_note: "Seed replay found rules[2].condition became null after PR. Guards against re-introduction."

  - name: "Guard: serviceFee field present in breakdown"
    intent: regression_guard
    priority: P0
    seed_ref: "seed-001"
    steps:
      - action: call
        method: POST
        endpoint: /v2/calculate
        payload: '{"routeId": "CGK-DPS", "fareClass": "Y", "passengers": [{"type": "ADULT", "count": 1}], "currency": "IDR"}'
    assertions:
      - layer: L1
        type: status_code
        expected: 200
      - layer: L2
        type: jsonpath
        path: $.breakdown.serviceFee
        operator: not_null
      - layer: L2
        type: jsonpath
        path: $.breakdown.serviceFee
        operator: greater_than
        expected: 0
    regression_note: "New serviceFee field added in this PR. Guard it stays present."

  - name: "Guard: promo discount is 25% of base"
    intent: regression_guard
    priority: P1
    seed_ref: "seed-004"
    steps:
      - action: call
        method: POST
        endpoint: /v2/calculate
        payload: '{"routeId": "CGK-DPS", "fareClass": "Y", "passengers": [{"type": "ADULT", "count": 1}], "currency": "IDR", "promoCode": "SUMMER25"}'
    assertions:
      - layer: L1
        type: status_code
        expected: 200
      - layer: L2
        type: jsonpath
        path: $.breakdown.discount
        operator: less_than
        expected: 0
      - layer: L2
        type: jsonpath
        path: $.promoApplied
        operator: equals
        expected: "SUMMER25"
    regression_note: "Promo discount changed from 20% to 25%. Lock down new behavior."

  - name: "Boundary: empty promoCode should not crash rules"
    intent: edge_case
    priority: P1
    seed_ref: "seed-003"
    steps:
      - action: call
        method: POST
        endpoint: /v2/calculate
        payload: '{"routeId": "CGK-DPS", "fareClass": "Y", "passengers": [{"type": "ADULT", "count": 1}], "promoCode": ""}'
    assertions:
      - layer: L1
        type: status_code
        expected: 200
      - layer: L2
        type: jsonpath
        path: $.rules
        operator: not_empty
    regression_note: "Edge case around rule condition parsing refactored in this PR."
"""
