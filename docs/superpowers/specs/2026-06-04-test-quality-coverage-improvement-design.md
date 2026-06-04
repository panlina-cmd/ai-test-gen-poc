# Design: Improving AI Test Generation Quality & Coverage

**Date:** 2026-06-04  
**Status:** Draft  
**Problem:** AI-generated service tests have coverage gaps — missing cross-repo context, incomplete multipax scenarios, no BP scenarios, no experiment tests. Additionally, the bot requires structured commands, making it cumbersome for developers.

---

## Root Cause Analysis

The current `generate_spec` flow receives a **single PR from a single repo** as input. The pipeline (`_build_pipeline_input`) assembles:
- PR diff (single repo)
- PRD from Lark wiki link
- Seed traffic (wiremock recordings)
- Domain invariants (from `domain-context.yaml`)

**What's missing:**
1. Cross-repo PR diffs (Tool repo changes that affect Tckt behavior)
2. Domain-specific test dimension checklist (AP/BP/experiment/multipax/cabin)
3. Existing test patterns as structural reference
4. Explicit scenario enumeration guidance in prompts

---

## Design

### 1. Multi-PR Input (Cross-Repo Context)

**Change:** CLI accepts multiple `--pr` args with optional repo prefix.

```bash
# Current (single PR, single repo)
python3 scripts/flow_a_cli.py generate --pr 1610

# New (multiple PRs, cross-repo)
python3 scripts/flow_a_cli.py generate \
  --pr 1610 \
  --pr traveloka/fpr-tool:4521 \
  --pr traveloka/fpr-inventory:789
```

**Format:** `--pr [REPO:]NUMBER`  
- Without prefix: uses default repo (`POC_GITHUB_REPO` env / `traveloka/fpr-fprtckt`)
- With prefix: fetches from specified repo

**Implementation in orchestrator:**
- `generate_spec` receives `pr_numbers: list[dict]` instead of single `pr_number: int`
- Each entry: `{"repo": "traveloka/fpr-fprtckt", "number": 1610}`
- Fetch diff from each PR, concatenate with repo labels
- PRD is fetched from the **first** PR's body (primary PR)
- Spec committed to the **first** PR's branch

**Pipeline input change:**
```
## Code Changes

### traveloka/fpr-fprtckt PR #1610
[diff summary for Tckt changes]

### traveloka/fpr-tool PR #4521
[diff summary for Tool changes]
```

### 2. Domain Test Checklist (Coverage Dimensions)

**Change:** Add `test_coverage_checklist` to `domain-context.yaml` and inject into the generator agent's prompt.

```yaml
# domain-context.yaml additions
test_coverage_checklist:
  pricing_modes:
    - "AP (Autopilot) — automated pricing with rules/experiments"
    - "BP (Baseline Pricing) — manual/fixed pricing as fallback"
  passenger_types:
    - "Single pax (adult only)"
    - "Multipax: adult + child"
    - "Multipax: adult + child + infant"
    - "Multipax: multiple adults"
  experiment_coverage:
    - "Experiment enabled (feature flag ON)"
    - "Experiment disabled (feature flag OFF / control group)"
    - "Experiment rollout percentage boundary"
  ticket_option_types:
    - "Original (NONE/base fare)"
    - "Upsell (higher cabin/flex)"
    - "Cross-sell (ancillary)"
  cabin_classes:
    - "Economy"
    - "Business"
    - "Premium Economy (if applicable)"
  trip_types:
    - "One-way (OW)"
    - "Round-trip (RT)"
    - "Multi-city"
  currency_scenarios:
    - "IDR (domestic)"
    - "USD/SGD (international)"
    - "Currency mismatch"
  inventory_types:
    - "Standard inventory"
    - "MI (Modified Inventory)"
    - "Subclass variants"
```

**Injection point:** Added to `_build_pipeline_input()` as a new section:

```
## Test Coverage Checklist (MUST consider all applicable dimensions)
For each feature change, ensure tests cover these dimensions where applicable:
- Pricing modes: AP, BP
- Passenger types: single, adult+child, adult+child+infant
- Experiments: enabled, disabled, control group
- Ticket options: Original, Upsell
...
```

**Generator agent prompt addition:**
```
IMPORTANT: Before finalizing your test spec, cross-check against the Coverage Checklist.
For each dimension, either:
  (a) include a test scenario, OR
  (b) explicitly note "N/A — [reason]" in the spec metadata

This ensures no dimension is silently missed.
```

### 3. Existing Test Pattern Injection

**Change:** Before generating, load existing `.feature` files from the same endpoint area and pass them as reference context.

**How it works:**
1. From the PR diff, identify which endpoints are affected (planner agent already does this)
2. Load existing test features from `service-test/src/test/java/fprtckt/{endpoint}/` 
3. Extract test scenario NAMES only (not full content — too large) + the Background section
4. Inject as "Existing Test Coverage" section in pipeline input

**Example injection:**
```
## Existing Test Coverage (reference — do NOT duplicate these)

### connectingREST/ (261 existing scenarios)
Background: url = fprtckt.host, endpoint = /calculate/connecting/agentfare
Scenarios:
- connectingRest_basicOneWay_singleAdult
- connectingRest_roundTrip_multipax_adultChild
- connectingRest_autopilot_experimentEnabled
- connectingRest_baselinePricing_fallback
- connectingRest_upsell_economyToBusinessDirect
...

### Observations for AI:
- Existing tests cover: OW, RT, multipax, autopilot, baseline, upsell
- Pattern: each scenario has request.json + expect.json in subdirectory
```

**Implementation:**
- New function `_load_existing_test_patterns(target_endpoints, project_root)` in orchestrator
- Reads feature files, extracts `Scenario:` / `Scenario Outline:` names
- Truncates to max 2000 chars (just names, not bodies)
- Injected between "Code Changes" and "Seed Traffic" sections

### 4. Prompt Improvements

**Generator agent system prompt additions:**

```
## Coverage Completeness Rules

1. CROSS-REPO AWARENESS: If diffs come from multiple repos, ensure tests cover the
   INTEGRATION points between them (e.g., if Tool changes pricing config format and
   Tckt consumes it, test that Tckt handles both old and new format).

2. DIMENSION EXHAUSTIVENESS: For EACH identified feature, generate scenarios covering:
   - Happy path (AP mode + BP mode if applicable)
   - All passenger type combinations (single pax, multipax with child, multipax with infant)
   - Experiment on/off states
   - Original vs Upsell ticket options

3. GAP IDENTIFICATION: Compare your generated scenarios against the Existing Test Coverage
   list. If existing tests already cover a dimension, you can skip it.
   Focus on NEW dimensions introduced by this change.

4. MULTIPAX COMPLETENESS: When a feature affects pricing calculation, always generate:
   - Adult-only case (baseline)
   - Adult + Child case (verify child ratio applied correctly)
   - Adult + Child + Infant case (verify infant has zero/minimal fare)
```

---

## Data Flow (Updated)

```
CLI (--pr 1610 --pr tool:4521)
  │
  ├─ Fetch PR #1610 diff (fprtckt)
  ├─ Fetch PR #4521 diff (fpr-tool)
  ├─ Fetch PRD from Lark wiki (PR #1610 body)
  ├─ Load domain-context.yaml (with test_coverage_checklist)
  ├─ Load existing test patterns (from target endpoint dirs)
  ├─ Load seed traffic (wiremock)
  │
  ▼
_build_pipeline_input() assembles:
  ┌─────────────────────────────────────────┐
  │ # PR #1610: TOPO Feature                │
  │ ## PR Description                       │
  │ ## PRD Content                          │
  │ ## Code Changes (multi-repo)            │
  │   ### traveloka/fpr-fprtckt PR #1610    │
  │   ### traveloka/fpr-tool PR #4521       │
  │ ## Existing Test Coverage               │  ← NEW
  │ ## Test Coverage Checklist              │  ← NEW
  │ ## Seed Traffic                         │
  │ ## Domain Invariants                    │
  │ ## Negative Test Dimensions             │
  └─────────────────────────────────────────┘
  │
  ▼
LangGraph Pipeline (planner → context → generator → reviewer → executor → quality_gate)
  │
  ▼
spec.yaml with comprehensive coverage
```

---

## Files to Modify

| File | Change |
|------|--------|
| `scripts/flow_a_cli.py` | Accept multiple `--pr` args with repo prefix parsing |
| `tools/test_gen/flow_a/orchestrator.py` | `generate_spec()` accepts list of PRs, `_build_pipeline_input()` adds checklist + existing patterns sections |
| `domain-context.yaml` | Add `test_coverage_checklist` section |
| `tools/test_gen/agents/pipeline.py` | Update generator agent prompt with coverage completeness rules |
| `tools/test_gen/github_client.py` | Add `get_pr_diff_from_repo(repo, pr_number)` for cross-repo fetching |

---

## Success Criteria

For the same TOPO PR input (with Tool repo PR added), the generated spec should:
1. ✅ Include BP scenarios (not just AP)
2. ✅ Include multipax: adult+child, adult+child+infant (not just single adult)
3. ✅ Include experiment on/off scenarios
4. ✅ Reference cross-repo changes in test rationale
5. ✅ Explicitly note coverage dimensions in spec metadata

---

## Out of Scope

- Automatic PR discovery from Jira/Lark story (user provides PRs manually)
- Generating tests for repos other than fprtckt (test output is always fprtckt service-test)
- Changes to the Karate test runner or CI pipeline

---

## 5. Natural Language Agent Layer

**Problem:** Developers must remember structured commands (`genspec --prd <url> --design <url> --pr <url>`). This is friction — they want to just describe what they need in plain language.

**Goal:** Transform the bot from a command-based tool into a conversational test agent. Developers type natural language; the agent understands intent, asks clarifying questions if needed, and executes the appropriate pipeline.

### Examples of Natural Language Input

```
User: "帮我给TOPO这个feature生成测试，PRD在这里 https://lark.../wiki/xxx，
      tech design在这里 https://lark.../wiki/yyy，PR是 #1610 和 tool repo 的 #4521"

Agent: 🧠 理解了，我来为 TOPO 生成测试：
       - PRD: https://lark.../wiki/xxx
       - Tech Design: https://lark.../wiki/yyy  
       - PRs: fpr-fprtckt#1610 + fpr-tool#4521
       正在启动 pipeline...

User: "上次生成的测试缺少BP场景，能补一下吗"

Agent: 📝 收到反馈。我来在现有spec基础上补充 Baseline Pricing 场景。
       [triggers refine with coverage feedback]

User: "这个PR改了connecting pricing的experiment配置，帮我看看需要加什么测试"

Agent: 🔍 我来分析 PR diff...检测到 experiment 配置变更。
       需要提供 PR 链接，或者我直接用最近的 PR？
```

### Architecture

```
User message (natural language)
       │
       ▼
┌─────────────────────────┐
│  Intent Classifier (LLM) │ ← lightweight, fast
│  Extracts:               │
│  - intent: generate|refine|status|help|clarify
│  - entities: urls, pr_numbers, repos, feedback
│  - missing_info: what to ask
└─────────────────────────┘
       │
       ├─ intent=generate + all info present → call genspec pipeline
       ├─ intent=refine + feedback present → call refine pipeline  
       ├─ intent=clarify / missing_info → ask follow-up question
       └─ intent=unknown → friendly help message
```

### Implementation

**Change to `parse_command()` in `lark_bot.py`:**

Currently, unrecognized commands return `UNKNOWN`. Instead:

```python
# In parse_command():
if head not in COMMAND_NAMES:
    # Not a structured command → treat as natural language
    return Command(name="natural", args=[cleaned], raw_text=raw)
```

**New dispatch handler for `"natural"` command:**

```python
if command.name == "natural":
    # Use LLM to classify intent and extract entities
    intent_result = _classify_natural_language(
        text=command.raw_text,
        thread_id=thread_id,
        store=store,
    )
    
    if intent_result["intent"] == "generate":
        # Rewrite as genspec command and re-dispatch
        ...
    elif intent_result["intent"] == "refine":
        # Rewrite as refine command
        ...
    elif intent_result["intent"] == "clarify":
        # Ask follow-up question
        return Reply(text=intent_result["question"])
```

**Intent classifier function:**

```python
def _classify_natural_language(text: str, thread_id: str, store: Any) -> dict:
    """Use LLM to understand user intent and extract structured parameters.
    
    Returns:
        {
            "intent": "generate" | "refine" | "status" | "help" | "clarify",
            "entities": {
                "prd_url": "https://...",
                "design_url": "https://...",
                "pr_refs": [{"repo": "traveloka/fpr-fprtckt", "number": 1610}, ...],
                "feedback": "add BP scenarios",
                "engine": "gemini",
            },
            "missing_info": ["pr_url"],  # what to ask about
            "question": "需要提供PR链接吗？",  # if intent=clarify
            "confidence": 0.95,
        }
    """
```

**LLM prompt for intent classification:**

```
You are the intent classifier for a test generation bot. Given a developer's message,
extract:

1. intent: What does the user want?
   - "generate": Create new test cases
   - "refine": Improve/modify existing generated tests
   - "status": Check progress of a running pipeline
   - "help": Asking how to use the bot
   - "clarify": You need more info before proceeding

2. entities: Extract any URLs, PR numbers, repo references, feedback text.
   - URLs containing "lark" or "larksuite" → prd_url or design_url
   - GitHub PR URLs or "#1234" → pr_refs
   - Repo names like "fpr-tool", "fpr-fprtckt" → repo prefix
   - Phrases like "add X", "missing Y", "缺少Z" → feedback (implies refine)

3. missing_info: What critical info is missing?
   - For generate: need at least ONE of (prd_url, pr_ref, description)
   - For refine: need feedback text

4. question: If clarification needed, what to ask (in Chinese, casual tone)

Previous context in this thread: {thread_context}
User message: {text}

Respond as JSON.
```

### Conversation Memory

The agent should remember context within a Lark thread:
- If user first sends PRD URL, then later says "加上这个PR #1610" → agent combines both
- Use `thread_id` to maintain conversation state in `_active_runs`

### Backward Compatibility

- Structured commands (`genspec`, `refine`, `status`, `help`) still work exactly as before
- Only messages that DON'T match a known command go through the NL layer
- No breaking changes to existing usage

### Files to Modify (for NL layer)

| File | Change |
|------|--------|
| `tools/test_gen/lark_bot.py` | Add `"natural"` command type, `_classify_natural_language()`, thread context tracking |
| `tools/test_gen/agents/llm_client.py` | Ensure lightweight fast LLM call available for classification |
| `domain-context.yaml` | (optional) Add NL classification examples for few-shot |

---

## Implementation Priority

1. **Domain test checklist** (quickest win, highest impact on coverage)
2. **Natural language agent layer** (best UX improvement)
3. **Multi-PR input** (enables cross-repo context)
4. **Existing test pattern injection** (reduces duplication, fills gaps)
5. **Generator prompt improvements** (works in concert with 1-4)
