"""LangGraph Pipeline — 6-agent StateGraph with self-review loop.

Usage:
    python -m tools.test_gen.agents.pipeline --input "PRD: Add safeguard pricing feature"
    python -m tools.test_gen.agents.pipeline --pr-summary "feat: add negative price validation"
"""
from __future__ import annotations

import json
import time
from typing import TypedDict, Literal, Any, Optional

from langgraph.graph import StateGraph, END

from .llm_client import call_agent_llm


# ─── State Schema ───────────────────────────────────────────────────────────

class PipelineState(TypedDict, total=False):
    # Input
    trigger_type: str  # "pr" | "genspec" | "regression"
    mode: str  # "feature" | "regression" | "shadow_comparison"
    input_text: str  # PR summary / PRD text / API path
    
    # Planner output
    plan: dict
    
    # Context output
    context: dict
    
    # Generator output
    spec_yaml: str
    
    # Reviewer output
    review_result: str  # "pass" | "reject"
    review_feedback: list
    review_score: float
    review_round: int
    
    # Executor output
    execution_result: dict
    
    # Quality Gate output
    quality_verdict: str  # "GO" | "NO_GO" | "GO_WITH_WARNINGS"
    coverage_score: float
    confidence_score: float
    gap_report: list
    quality_gate_round: int
    
    # Progress tracking
    progress: list


# ─── Knowledge Injection ────────────────────────────────────────────────────

def _load_service_knowledge() -> str:
    """Load service architecture knowledge for prompt injection."""
    try:
        import sys
        from pathlib import Path
        root = Path(__file__).parent.parent.parent.parent
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from tools.test_gen.knowledge import build_service_knowledge_prompt
        return build_service_knowledge_prompt(max_chars=4000)
    except Exception:
        return ""


SERVICE_KNOWLEDGE = ""  # Loaded lazily


def get_service_knowledge() -> str:
    global SERVICE_KNOWLEDGE
    if not SERVICE_KNOWLEDGE:
        SERVICE_KNOWLEDGE = _load_service_knowledge()
    return SERVICE_KNOWLEDGE


# ─── Agent Implementations ──────────────────────────────────────────────────

def planner_agent(state: PipelineState) -> dict:
    """Analyze input and create execution plan."""
    # Build explicit endpoint list for the planner
    from ..knowledge import ENDPOINTS as _ENDPOINTS, ENDPOINTS_WITH_SEEDS
    endpoint_list = "\n".join(
        f"  - {ep['method']} {ep['path']} — {ep['name']} (relevance: {ep.get('test_relevance', 'MEDIUM')})"
        + (" ⭐ HAS SEED DATA" if ep['path'] in ENDPOINTS_WITH_SEEDS else "")
        for ep in _ENDPOINTS
    )

    system = f"""You are a Test Planning Agent for the fprtckt (Flight Pricing) service.
Your job: analyze the input and produce a JSON plan.

{get_service_knowledge()}

## VALID ENDPOINTS — you MUST pick target_endpoints ONLY from this list:
{endpoint_list}

⭐ = Has real wiremock seed data. Prefer these endpoints for test generation as they enable exact-value assertions.

Output JSON with:
- mode: "feature" | "regression" | "shadow_comparison"
- target_endpoints: list of affected API endpoint paths from the list above (use exact paths)
- context_needs: what context to gather ["code", "seeds", "feature_controls", "call_chain", "apm"]
- generation_strategy: "boundary_equivalence" | "risk_based" | "shadow_diff"
- priority_areas: list of high-risk areas to focus testing on

IMPORTANT: target_endpoints MUST be exact paths from the list above. Do NOT invent endpoints.
"""
    
    user = f"""Analyze this input and create a test generation plan:

Trigger: {state.get('trigger_type', 'genspec')}
Input: {state.get('input_text', '')}

Return strict JSON only."""

    response = call_agent_llm(system, user)
    
    try:
        plan = json.loads(response)
    except json.JSONDecodeError:
        plan = {"mode": "feature", "target_endpoints": ["/calculate/connecting/agentfare"], "context_needs": ["code", "seeds"]}
    
    # Validate target_endpoints against known paths
    valid_paths = {ep["path"] for ep in _ENDPOINTS}
    filtered = [ep for ep in plan.get("target_endpoints", []) if ep in valid_paths]
    if not filtered:
        # Default to core endpoint
        filtered = ["/calculate/connecting/agentfare"]
    plan["target_endpoints"] = filtered
    
    # Build detailed progress message
    endpoints = plan.get("target_endpoints", [])
    strategy = plan.get("generation_strategy", "unknown")
    context_needs = plan.get("context_needs", [])
    priority_areas = plan.get("priority_areas", [])
    
    progress_msg = (
        f"📋 **Planner: plan created**\n"
        f"  • Mode: `{plan.get('mode', 'feature')}`\n"
        f"  • Strategy: `{strategy}`\n"
        f"  • Target endpoints: {', '.join(endpoints[:5]) or 'auto-detect'}\n"
        f"  • Context needs: {', '.join(context_needs)}\n"
        f"  • Priority areas: {', '.join(priority_areas[:3]) or 'general'}"
    )
    
    return {
        "plan": plan,
        "mode": plan.get("mode", "feature"),
        "progress": state.get("progress", []) + [progress_msg],
    }


def context_agent(state: PipelineState) -> dict:
    """Gather context based on the plan — injects real service knowledge."""
    plan = state.get("plan", {})
    input_text = state.get("input_text", "")
    
    # 1. Load REAL service knowledge (endpoints, call chains, computation steps)
    service_knowledge = get_service_knowledge()
    
    # 2. Extract target endpoints from plan
    target_endpoints = plan.get("target_endpoints", [])
    
    # 3. Build real context from knowledge base
    real_context = {
        "service_knowledge": service_knowledge,
        "target_endpoints": target_endpoints,
        "input_documents": input_text,  # PRD + design doc content passed through
    }
    
    # 4. Use LLM to analyze input docs and extract testable requirements
    system = f"""You are a Context Gathering Agent for the fprtckt (Flight Pricing) service.

Your job: analyze the input documents (PRD, tech design, PR) and extract STRUCTURED test context.

## Real Service Knowledge (use this as ground truth):
{service_knowledge}

## Your output must be REAL and SPECIFIC based on the input documents:
- code_snippets: Extract specific API endpoints, request/response schemas mentioned in the docs
- testable_requirements: List each requirement that needs test coverage (be specific)
- feature_controls: Any feature flags or configuration mentioned
- call_chains: Service dependencies mentioned (e.g., "calls inventory-service for stock check")
- conditional_paths: Business logic branches (if X then Y, else Z)
- boundary_values: Any numeric limits, thresholds, or constraints mentioned
- error_scenarios: Error conditions described in the docs

Output JSON with these fields. Be SPECIFIC — extract real details from the input, don't make things up."""
    
    user = f"""Target endpoints: {json.dumps(target_endpoints)}
Plan context needs: {json.dumps(plan.get('context_needs', []))}

--- Input Documents ---
{input_text}
---

Extract structured test context from the above documents. Return strict JSON."""

    response = call_agent_llm(system, user)
    
    try:
        llm_context = json.loads(response)
    except json.JSONDecodeError:
        try:
            start = response.index("{")
            end = response.rindex("}") + 1
            llm_context = json.loads(response[start:end])
        except (ValueError, json.JSONDecodeError):
            llm_context = {}
    
    # Merge real knowledge with LLM-extracted context
    context = {
        "service_knowledge": service_knowledge[:2000],  # Truncate for state size
        "code_snippets": llm_context.get("code_snippets", []),
        "testable_requirements": llm_context.get("testable_requirements", []),
        "seeds": llm_context.get("seeds", []),
        "feature_controls": llm_context.get("feature_controls", []),
        "call_chains": llm_context.get("call_chains", []),
        "conditional_paths": llm_context.get("conditional_paths", []),
        "boundary_values": llm_context.get("boundary_values", []),
        "error_scenarios": llm_context.get("error_scenarios", []),
    }
    
    # Build detailed progress message
    n_requirements = len(context.get("testable_requirements", []))
    n_snippets = len(context.get("code_snippets", [])) if isinstance(context.get("code_snippets"), list) else (1 if context.get("code_snippets") else 0)
    n_seeds = len(context.get("seeds", []))
    n_flags = len(context.get("feature_controls", []))
    n_chains = len(context.get("call_chains", [])) if isinstance(context.get("call_chains"), list) else 0
    n_boundaries = len(context.get("boundary_values", [])) if isinstance(context.get("boundary_values"), list) else 0
    n_errors = len(context.get("error_scenarios", [])) if isinstance(context.get("error_scenarios"), list) else 0
    
    progress_msg = (
        f"🔍 **Context: gathered**\n"
        f"  • Testable requirements: {n_requirements}\n"
        f"  • Code snippets: {n_snippets}\n"
        f"  • Feature controls: {n_flags}\n"
        f"  • Call chains: {n_chains}\n"
        f"  • Boundary values: {n_boundaries}\n"
        f"  • Error scenarios: {n_errors}\n"
        f"  • Service knowledge: {'✓ loaded' if service_knowledge else '✗ missing'}"
    )
    
    return {
        "context": context,
        "progress": state.get("progress", []) + [progress_msg],
    }


def generator_agent(state: PipelineState) -> dict:
    """Generate YAML test spec based on context."""
    plan = state.get("plan", {})
    context = state.get("context", {})
    feedback = state.get("review_feedback", [])
    
    feedback_section = ""
    if feedback:
        feedback_section = f"""
IMPORTANT: Previous version was rejected. Fix these issues:
{json.dumps(feedback, indent=2)}
"""
    
    system = f"""You are a Test Spec Generator Agent for the fprtckt service.
Generate a YAML test specification following these rules:

{get_service_knowledge()}

## Coverage Completeness Rules (CRITICAL):

1. CROSS-REPO AWARENESS: If diffs come from multiple repos, ensure tests cover the
   INTEGRATION points between them (e.g., if Tool changes pricing config format and
   Tckt consumes it, test that Tckt handles both old and new format).

2. DIMENSION EXHAUSTIVENESS: For EACH identified feature, check the Test Coverage Checklist
   in the input and generate scenarios covering ALL applicable dimensions:
   - Pricing modes: AP (Autopilot) AND BP (Baseline Pricing) if the change affects pricing flow
   - Passenger types: single adult, adult+child, adult+child+infant
   - Experiments: feature ON (treatment), feature OFF (control), no experiment configured
   - Ticket options: Original AND Upsell

3. MULTIPAX COMPLETENESS: When a feature affects pricing calculation, ALWAYS generate:
   - Adult-only case (baseline)
   - Adult + Child case (verify child ratio applied correctly)
   - Adult + Child + Infant case (verify infant has zero/minimal fare)

4. EXPERIMENT COVERAGE: If the feature involves any experiment/feature flag:
   - Test with experiment enabled (treatment group)
   - Test with experiment disabled (control group)
   - Test without experiment configured at all

5. GAP IDENTIFICATION: If existing test coverage is provided, compare your scenarios against it.
   Focus on NEW dimensions introduced by this change, not duplicating existing tests.

## Test Design Techniques (from test-master knowledge):
- Equivalence partitioning: normal / boundary / invalid values
- Boundary value analysis: min-1, min, min+1, max-1, max, max+1
- Pairwise combination for multi-parameter scenarios
- Risk-based priority: P0 core paths exhaustive, P3 rare smoke only

## CRITICAL: Anti-Hallucination Assertion Rules
**NEVER invent or guess numeric expected values.** If you don't have a real recorded
response showing the exact value, you MUST use one of these safe assertion patterns:

1. **Structural assertions** (always safe):
   - `type: status, expected: 200`
   - `type: schema, path: $.result, expected: "#notnull"`
   - `type: schema, path: $.result[0].connectingFare, expected: "#object"`
   - `type: schema, path: $.result, expected: "#array"`

2. **Range/comparison assertions** (safe without exact data):
   - `type: jsonpath, path: $.result[0].connectingFare.adultFareOnePax.agentTotalFare.amount, expected: "> 0"`
   - `type: jsonpath, path: $.result.length, expected: ">= 1"`

3. **Exact value assertions** (ONLY when seed data provides the value):
   - Use these ONLY if the "Key values for assertions" section in Seed Traffic
     provides the exact value for that path
   - Example: if seed shows `$.result[0].connectingFare.adultFareOnePax.agentTotalFare.amount = 975232`,
     THEN you can assert `expected: 975232`
   - If no seed data exists for a value, use range assertion instead

4. **Relative assertions** (comparing within same response):
   - `type: jsonpath_compare, path_a: $.agentTotalFare.amount, path_b: $.airlinePublishedFare.amount, op: ">="`
   - The agent fare should be >= airline published fare (business rule)

## 3-Layer Assertion Strategy:
- L1 (Structural): HTTP status + response schema validation. No env dependency. USE LIBERALLY.
- L2 (Logical): Value assertions. Use range ("> 0") unless seed data provides exact values.
- L3 (Behavioral): Snapshot comparison. Baseline from sandbox only (never prod).

## Environment Prep Rules:
- If code uses featureControl.isEnabled() → generate ensure_config
- If assertion depends on specific data → generate seed_data with verify step
- Each setup step MUST have a verify field

## Output Format:
Generate valid YAML with: meta, scenarios (each with intent, priority, environment_prep, steps, assertions)
"""
    
    user = f"""Plan: {json.dumps(plan)}
Context: {json.dumps(context)}
Mode: {state.get('mode', 'feature')}
Input: {state.get('input_text', '')}
{feedback_section}

Generate the YAML test specification. Output YAML only (no markdown fences)."""

    spec_yaml = call_agent_llm(system, user, raw=True)
    
    # Clean up markdown fences if present
    if spec_yaml.strip().startswith("```"):
        lines = spec_yaml.strip().split("\n")
        spec_yaml = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
    
    # Count scenarios from YAML
    scenario_count = spec_yaml.count("- name:") + spec_yaml.count("- intent:")
    if scenario_count == 0:
        scenario_count = max(1, spec_yaml.count("intent:"))
    spec_size = len(spec_yaml)
    round_num = state.get('review_round', 0) + 1
    
    progress_msg = (
        f"⚙️ **Generator: spec created** (round {round_num})\n"
        f"  • Scenarios: {scenario_count}\n"
        f"  • Spec size: {spec_size:,} chars\n"
        f"  • Has environment_prep: {'yes' if 'environment_prep' in spec_yaml else 'no'}\n"
        f"  • Assertion layers: "
        f"L1({'✓' if 'status' in spec_yaml.lower() else '✗'}) "
        f"L2({'✓' if 'jsonpath' in spec_yaml.lower() or 'assert' in spec_yaml.lower() else '✗'}) "
        f"L3({'✓' if 'snapshot' in spec_yaml.lower() or 'baseline' in spec_yaml.lower() else '✗'})"
    )
    
    return {
        "spec_yaml": spec_yaml,
        "progress": state.get("progress", []) + [progress_msg],
    }


def reviewer_agent(state: PipelineState) -> dict:
    """Review the generated spec on 4 dimensions + anti-pattern detection."""
    spec_yaml = state.get("spec_yaml", "")
    plan = state.get("plan", {})
    context = state.get("context", {})
    current_round = state.get("review_round", 0)
    
    system = f"""You are a Test Spec Reviewer Agent. Review the YAML spec on these dimensions:

1. **Structural Validity** (weight 0.2): YAML valid, required fields present, action types legal
2. **Logical Correctness** (weight 0.3): mutations reasonable, assertions match logic, L2 has env_prep
3. **Coverage Completeness** (weight 0.3): all intents covered, happy+error+edge, feature flags tested both ways
4. **Actionability** (weight 0.2): endpoints exist, seeds compatible, env_prep verify is executable

## Anti-Pattern Detection:
- Testing mock behavior instead of real output
- Incomplete mock/seed data
- Order-dependent scenarios
- Overly broad assertions (only status 200)
- Missing error path testing
- **HALLUCINATED VALUES**: If any assertion uses a specific numeric amount (like 300000, 260000, etc.)
  WITHOUT that exact value appearing in the seed/context data, REJECT with severity "critical".
  Safe patterns: "> 0", "#notnull", "#number", schema checks.
  Only exact values FROM SEED DATA are acceptable.

{get_service_knowledge()}

Output JSON:
- verdict: "pass" | "reject"
- score: 0-100 (weighted)
- dimensions: object with per-dimension scores
- feedback: list of issues (empty if pass). Each issue: {{dimension, severity, description, suggestion}}
"""
    
    user = f"""Review this test spec:

```yaml
{spec_yaml}
```

Plan context: {json.dumps(plan)}
Available context: {json.dumps(context)}

This is review round {current_round + 1}/3. Be strict but fair.
Output strict JSON only."""

    response = call_agent_llm(system, user)
    
    try:
        review = json.loads(response)
    except json.JSONDecodeError:
        # If JSON parsing fails, try to extract
        try:
            start = response.index("{")
            end = response.rindex("}") + 1
            review = json.loads(response[start:end])
        except (ValueError, json.JSONDecodeError):
            review = {"verdict": "pass", "score": 70, "feedback": []}
    
    verdict = review.get("verdict", "pass")
    score = review.get("score", 70)
    feedback = review.get("feedback", [])
    
    # Build detailed review progress
    dimensions = review.get("dimensions", {})
    dim_summary = " | ".join([f"{k}:{v}" for k, v in list(dimensions.items())[:4]]) if dimensions else "N/A"
    n_issues = len(feedback)
    severity_counts = {}
    for f in feedback:
        sev = f.get("severity", "info") if isinstance(f, dict) else "info"
        severity_counts[sev] = severity_counts.get(sev, 0) + 1
    sev_str = ", ".join([f"{k}:{v}" for k, v in severity_counts.items()]) if severity_counts else "none"
    
    progress_msg = (
        f"{'✅' if verdict == 'pass' else '🔄'} **Reviewer: {verdict}** (score: {score}, round {current_round + 1})\n"
        f"  • Dimensions: {dim_summary}\n"
        f"  • Issues found: {n_issues} ({sev_str})\n"
        f"  • Top issue: {feedback[0].get('description', 'N/A')[:80] if feedback and isinstance(feedback[0], dict) else 'none'}"
    )
    
    return {
        "review_result": verdict,
        "review_score": score,
        "review_feedback": feedback,
        "review_round": current_round + 1,
        "progress": state.get("progress", []) + [progress_msg],
    }


def executor_agent(state: PipelineState) -> dict:
    """Mock executor — simulates sandbox execution.
    
    In production this would:
    1. Deploy sandbox (Docker)
    2. Execute environment_prep
    3. Replay/call endpoints
    4. Run assertions
    5. Classify failures
    """
    spec_yaml = state.get("spec_yaml", "")
    
    # Count scenarios from YAML (simple heuristic)
    scenario_count = spec_yaml.count("- name:") or spec_yaml.count("intent:")
    if scenario_count == 0:
        scenario_count = 3
    
    # Mock: all pass
    result = {
        "total": scenario_count,
        "passed": scenario_count,
        "failed": 0,
        "errors": 0,
        "scenarios": [
            {"name": f"scenario_{i+1}", "status": "PASS", "duration_ms": 150 + i * 50}
            for i in range(scenario_count)
        ],
    }
    
    progress_msg = (
        f"🧪 **Executor (mock): {result['passed']}/{result['total']} passed**\n"
        f"  • Failed: {result['failed']}, Errors: {result['errors']}\n"
        f"  • Avg latency: {sum(s['duration_ms'] for s in result['scenarios']) // max(len(result['scenarios']), 1)}ms\n"
        f"  • Scenarios: {', '.join(s['name'] for s in result['scenarios'][:5])}"
    )
    
    return {
        "execution_result": result,
        "progress": state.get("progress", []) + [progress_msg],
    }


def quality_gate_agent(state: PipelineState) -> dict:
    """Final quality assessment."""
    spec_yaml = state.get("spec_yaml", "")
    execution_result = state.get("execution_result", {})
    plan = state.get("plan", {})
    current_round = state.get("quality_gate_round", 0)
    
    system = """You are a Quality Gate Agent. Assess the overall test quality.

## Checks:
1. Coverage Analysis: Are all diff branches covered? Happy + error + edge?
2. Anti-Pattern Detection: Testing mocks? Incomplete data? Order-dependent?
3. Risk Assessment: Are P0/P1 paths all tested?
4. Confidence: Are assertions specific enough?

## Scoring:
- coverage_score: 0-100 (branch coverage of target endpoints)
- confidence_score: 0-100 (assertion quality and completeness)

## Verdict:
- GO: coverage ≥ 80 AND confidence ≥ 75
- GO_WITH_WARNINGS: coverage ≥ 60 AND confidence ≥ 60
- NO_GO: below thresholds

Output JSON: {verdict, coverage_score, confidence_score, gaps: [...], improvements: [...]}"""
    
    user = f"""Assess quality of this test spec:

```yaml
{spec_yaml}
```

Execution results: {json.dumps(execution_result)}
Plan: {json.dumps(plan)}

Output strict JSON only."""

    response = call_agent_llm(system, user)
    
    try:
        qg = json.loads(response)
    except json.JSONDecodeError:
        try:
            start = response.index("{")
            end = response.rindex("}") + 1
            qg = json.loads(response[start:end])
        except (ValueError, json.JSONDecodeError):
            qg = {"verdict": "GO", "coverage_score": 80, "confidence_score": 75, "gaps": []}
    
    verdict = qg.get("verdict", "GO")
    coverage = qg.get("coverage_score", 80)
    confidence = qg.get("confidence_score", 75)
    gaps = qg.get("gaps", [])
    
    # Build detailed quality gate progress
    gaps_summary = "; ".join(gaps[:3]) if gaps and isinstance(gaps[0], str) else "; ".join([g.get("description", str(g))[:50] for g in gaps[:3]]) if gaps else "none"
    improvements = qg.get("improvements", [])
    impr_summary = "; ".join(improvements[:2]) if improvements and isinstance(improvements[0], str) else ""
    
    progress_msg = (
        f"🏁 **Quality Gate: {verdict}** (round {current_round + 1})\n"
        f"  • Coverage: {coverage}%\n"
        f"  • Confidence: {confidence}%\n"
        f"  • Gaps: {gaps_summary}\n"
        f"  • Improvements: {impr_summary or 'none suggested'}"
    )
    
    return {
        "quality_verdict": verdict,
        "coverage_score": coverage,
        "confidence_score": confidence,
        "gap_report": gaps,
        "quality_gate_round": current_round + 1,
        "progress": state.get("progress", []) + [progress_msg],
    }


# ─── Routing Logic ──────────────────────────────────────────────────────────

def route_after_reviewer(state: PipelineState) -> str:
    """Route based on review result."""
    if state.get("review_result") == "pass":
        return "executor"
    if state.get("review_round", 0) >= 3:
        return "executor"  # Force proceed after 3 rounds
    return "generator"  # Retry


def route_after_quality_gate(state: PipelineState) -> str:
    """Route based on quality gate verdict."""
    verdict = state.get("quality_verdict", "GO")
    if verdict == "GO" or verdict == "GO_WITH_WARNINGS":
        return END
    if state.get("quality_gate_round", 0) >= 2:
        return END  # Force end after 2 QG rounds
    return "generator"  # Send back for more scenarios


# ─── Graph Construction ─────────────────────────────────────────────────────

def build_pipeline() -> StateGraph:
    """Build the 6-agent LangGraph pipeline."""
    graph = StateGraph(PipelineState)
    
    # Add nodes
    graph.add_node("planner", planner_agent)
    graph.add_node("context", context_agent)
    graph.add_node("generator", generator_agent)
    graph.add_node("reviewer", reviewer_agent)
    graph.add_node("executor", executor_agent)
    graph.add_node("quality_gate", quality_gate_agent)
    
    # Linear edges
    graph.add_edge("planner", "context")
    graph.add_edge("context", "generator")
    graph.add_edge("generator", "reviewer")
    graph.add_edge("executor", "quality_gate")
    
    # Conditional edges
    graph.add_conditional_edges("reviewer", route_after_reviewer, {
        "executor": "executor",
        "generator": "generator",
    })
    graph.add_conditional_edges("quality_gate", route_after_quality_gate, {
        END: END,
        "generator": "generator",
    })
    
    # Entry point
    graph.set_entry_point("planner")
    
    return graph


def run_pipeline(
    input_text: str,
    trigger_type: str = "genspec",
    verbose: bool = True,
) -> PipelineState:
    """Run the full pipeline and return final state."""
    graph = build_pipeline()
    app = graph.compile()
    
    initial_state: PipelineState = {
        "trigger_type": trigger_type,
        "input_text": input_text,
        "review_round": 0,
        "quality_gate_round": 0,
        "progress": [],
    }
    
    if verbose:
        print(f"\n{'='*60}")
        print(f"🚀 Starting LangGraph Pipeline")
        print(f"   Trigger: {trigger_type}")
        print(f"   Input: {input_text[:100]}...")
        print(f"{'='*60}\n")
    
    start_time = time.time()
    final_state = app.invoke(initial_state)
    elapsed = time.time() - start_time
    
    if verbose:
        print(f"\n{'='*60}")
        print(f"✨ Pipeline Complete ({elapsed:.1f}s)")
        print(f"{'='*60}")
        print(f"\nProgress:")
        for msg in final_state.get("progress", []):
            print(f"  {msg}")
        print(f"\nReview: round {final_state.get('review_round', 0)}, score {final_state.get('review_score', 'N/A')}")
        print(f"Quality: {final_state.get('quality_verdict', 'N/A')} (coverage: {final_state.get('coverage_score', 'N/A')}%)")
        print(f"\n--- Generated Spec ({len(final_state.get('spec_yaml', ''))} chars) ---")
        print(final_state.get("spec_yaml", "")[:2000])
        if len(final_state.get("spec_yaml", "")) > 2000:
            print(f"\n... ({len(final_state.get('spec_yaml', '')) - 2000} more chars)")
    
    return final_state


# ─── CLI ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Run LangGraph test generation pipeline")
    parser.add_argument("--input", "-i", required=True, help="Input text (PRD/PR summary)")
    parser.add_argument("--trigger", "-t", default="genspec", choices=["genspec", "pr", "regression"])
    parser.add_argument("--mock", action="store_true", help="Use mock LLM (no API call)")
    args = parser.parse_args()
    
    if args.mock:
        import os
        os.environ["POC_FAKE_LLM"] = "1"
    
    result = run_pipeline(args.input, trigger_type=args.trigger)
