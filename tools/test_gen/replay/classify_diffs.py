"""AI Diff Classifier — uses LLM to classify replay diffs as expected/regression/noise.

Usage:
    python -m tools.test_gen.replay.classify_diffs
"""
from __future__ import annotations

import json
import os
from typing import Any

from ..agents.llm_client import call_agent_llm


# Simulated PR context (in real usage, comes from GitHub PR description + diff)
MOCK_PR_CONTEXT = """
## PR: feat(pricing): Add service fee and adjust promo discount

### Changes:
1. Added `serviceFee` field to price breakdown (new revenue stream)
2. Increased promo discount from 20% to 25% for SUMMER25 campaign
3. Refactored rule engine condition parsing for performance

### Files changed:
- src/main/java/pricing/BreakdownCalculator.java
- src/main/java/pricing/PromoEngine.java  
- src/main/java/pricing/RuleConditionParser.java
"""


def classify_diffs(replay_results: list[dict], pr_context: str = None) -> list[dict]:
    """Use AI to classify each diff as expected_change / regression / noise.
    
    Returns enriched results with classification.
    """
    pr_context = pr_context or MOCK_PR_CONTEXT

    # Only classify results that have diffs
    results_with_diffs = [r for r in replay_results if r["has_diff"]]

    if not results_with_diffs:
        return replay_results

    system = """You are a Regression Classifier for the fprtckt (Flight Pricing) service.

Given:
1. A PR description explaining what was intentionally changed
2. Response diffs from seed replay (old version vs new version)

Classify EACH diff into one of:
- "expected_change": The diff is directly caused by the PR's intentional changes
- "regression": The diff is NOT explained by the PR — likely a bug
- "new_behavior": New field/feature that wasn't present before (benign)
- "noise": Timestamps, request IDs, process times (irrelevant)

IMPORTANT:
- If the PR says "add serviceFee" and a new field `serviceFee` appears → expected_change
- If the PR says "change promo from 20% to 25%" and discount values change → expected_change  
- If a field becomes null/broken that the PR didn't intend to change → regression
- Be conservative: if unsure, classify as "regression" (false positive > false negative)

Output JSON array: [{seed_id, path, classification, confidence, reason}]"""

    # Build user prompt with all diffs
    diffs_summary = []
    for result in results_with_diffs:
        for diff in result["diffs"]:
            diffs_summary.append({
                "seed_id": result["seed_id"],
                "endpoint": result["endpoint"],
                "diff_path": diff["path"],
                "diff_type": diff["type"],
                "old_value": diff.get("old_value"),
                "new_value": diff.get("new_value"),
            })

    user = f"""## PR Context:
{pr_context}

## Diffs from Seed Replay ({len(diffs_summary)} total):
{json.dumps(diffs_summary, indent=2)}

Classify each diff. Return strict JSON array."""

    response = call_agent_llm(system, user, temperature=0.1)

    # Parse classifications
    try:
        classifications = json.loads(response)
    except json.JSONDecodeError:
        try:
            start = response.index("[")
            end = response.rindex("]") + 1
            classifications = json.loads(response[start:end])
        except (ValueError, json.JSONDecodeError):
            classifications = []

    # Enrich replay results with classifications
    class_map = {}
    for c in classifications:
        key = (c.get("seed_id", ""), c.get("path", ""))
        class_map[key] = c

    for result in replay_results:
        for diff in result.get("diffs", []):
            key = (result["seed_id"], diff["path"])
            if key in class_map:
                diff["classification"] = class_map[key].get("classification", "unknown")
                diff["confidence"] = class_map[key].get("confidence", 0)
                diff["reason"] = class_map[key].get("reason", "")

    return replay_results


def format_classification_report(results: list[dict]) -> str:
    """Format classified results as a PR-comment-style report."""
    lines = []
    lines.append("## 🧪 Seed Replay Regression Report\n")

    # Categorize
    expected = []
    regressions = []
    noise = []
    new_behavior = []

    for result in results:
        for diff in result.get("diffs", []):
            entry = {
                "endpoint": result["endpoint"],
                "seed_id": result["seed_id"],
                "path": diff["path"],
                "type": diff["type"],
                "old": diff.get("old_value"),
                "new": diff.get("new_value"),
                "reason": diff.get("reason", ""),
                "confidence": diff.get("confidence", 0),
            }
            classification = diff.get("classification", "unknown")
            if classification == "expected_change":
                expected.append(entry)
            elif classification == "regression":
                regressions.append(entry)
            elif classification == "noise":
                noise.append(entry)
            elif classification == "new_behavior":
                new_behavior.append(entry)
            else:
                regressions.append(entry)  # Default to regression if unknown

    # Summary
    total_diffs = len(expected) + len(regressions) + len(noise) + len(new_behavior)
    lines.append(f"**Seeds replayed:** {len(results)} | **Diffs found:** {total_diffs}\n")

    # Regressions (blocking)
    if regressions:
        lines.append(f"### ❌ Regressions ({len(regressions)}) ⚠️ BLOCKING\n")
        lines.append("| Endpoint | Path | Old → New | Reason |")
        lines.append("|----------|------|-----------|--------|")
        for r in regressions:
            lines.append(
                f"| `{r['endpoint']}` | `{r['path']}` | "
                f"`{json.dumps(r['old'])}` → `{json.dumps(r['new'])}` | "
                f"{r['reason']} |"
            )
        lines.append("")

    # Expected changes
    if expected:
        lines.append(f"### ✅ Expected Changes ({len(expected)})\n")
        lines.append("| Endpoint | Path | Change | Reason |")
        lines.append("|----------|------|--------|--------|")
        for e in expected:
            lines.append(
                f"| `{e['endpoint']}` | `{e['path']}` | "
                f"`{json.dumps(e.get('new', e.get('old')))}` | "
                f"{e['reason']} |"
            )
        lines.append("")

    # New behavior
    if new_behavior:
        lines.append(f"### 🆕 New Behavior ({len(new_behavior)})\n")
        for n in new_behavior:
            lines.append(f"- `{n['endpoint']}` `{n['path']}` = `{json.dumps(n['new'])}`")
        lines.append("")

    # Noise
    if noise:
        lines.append(f"### 🔇 Noise ({len(noise)})\n")
        lines.append("Ignored: " + ", ".join(set(n["path"] for n in noise)))

    # Verdict
    lines.append("\n---")
    if regressions:
        lines.append(f"**🚫 VERDICT: FAIL** — {len(regressions)} regression(s) detected")
    else:
        lines.append("**✅ VERDICT: PASS** — All diffs are expected or benign")

    return "\n".join(lines)


if __name__ == "__main__":
    from .run_replay import replay_seeds

    print("Step 1: Running seed replay...")
    results = replay_seeds()

    print("Step 2: AI classifying diffs...")
    classified = classify_diffs(results)

    print("\n" + format_classification_report(classified))
