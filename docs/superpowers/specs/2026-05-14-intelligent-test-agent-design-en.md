# Intelligent Test Agent — Architecture Design

**Date:** 2026-05-09  
**Status:** Draft  
**Scope:** fprtckt service (Flight Pricing), extensible architecture

## 1. Problem Statement

### Current Pain Points

1. **Dev lacks deployment confidence**: Dev is only responsible for UT and part of the service tests (they update tests only when APIs change, and fix them only after failures), while overall test coverage is unknown.
2. **Low QA efficiency**: QA manually performs E2E testing in the UI (clicking, entering data, checking responses), only covering function-related paths, with limited coverage.
3. **The Bot is too naive**: The current POC can only extract ACs from PRD text, does not understand code context, and generates tests that do not align with the actual code.
4. **Only service tests exist**: E2E scenarios have no automated coverage at all.
5. **Test coverage gaps are invisible**: No one knows which APIs or logic branches have not been tested.

### Current State

- **fprtckt**: Java/Spring Boot, 146 modules, ~50% coverage
- **Test framework**: Karate 1.5.1 + JUnit 5
- **CI**: GitHub Actions → CodeBuild, with services started via docker-compose to run tests
- **Staging**: `fprtckt.fpr.stg-tvlk.cloud:443`, with full service deployment
- **Current POC**: Lark Bot → AC extraction → Karate generation → 3-layer quality filtering → Draft PR

### Goals

1. **Accelerate QA test efficiency** without blocking development release progress.
2. **Ensure quality** so every release goes out with confidence.
3. **Maximize service test coverage**, then expand to cross-service integration tests.
4. **Make the Bot "smart"**: able to read code, analyze gaps, and automatically add tests.
5. **E2E test automation**: Generate cross-service E2E tests (not just service tests) and submit PRs to `be-e2e-automation`.
6. **Traffic-driven testing**: Replace full API scans with Datadog APM/Logs-driven test generation based on real production traffic patterns.
7. **Chaos testing**: Generate fault-injection tests for corner cases and resilience validation.

---

## 2. Architecture Overview

> 📊 **Diagrams** — Open with draw.io:
> - [architecture-overview-en.drawio](diagrams/architecture-overview-en.drawio) — Four-Layer Architecture Overview
> - [workflow-1-pm-requirement-en.drawio](diagrams/workflow-1-pm-requirement-en.drawio) — Requirement-Driven Workflow
> - [workflow-2-dev-pr-en.drawio](diagrams/workflow-2-dev-pr-en.drawio) — PR-Driven Workflow
> - [workflow-3-traffic-driven-en.drawio](diagrams/workflow-3-traffic-driven-en.drawio) — Traffic-Driven Testing Workflow
> - [workflow-4-e2e-generation-en.drawio](diagrams/workflow-4-e2e-generation-en.drawio) — E2E Test Generation Workflow
> - [workflow-5-chaos-testing-en.drawio](diagrams/workflow-5-chaos-testing-en.drawio) — Chaos Testing Workflow
> - [evolution-path-en.drawio](diagrams/evolution-path-en.drawio) — Phase A → B Evolution Path

**Four-Layer Architecture:**

| Layer | Responsibility | Components |
|----|------|------|
| **Trigger Layer** | Receives external events and routes them to the orchestration layer | Lark Bot (PM requirements), GitHub Webhook (Dev PR), Datadog APM+Logs (traffic-driven) |
| **Orchestration Layer** | State machine + flow routing | Run Manager: Requirement-Driven / PR-Driven / Traffic-Driven / E2E / Chaos flows |
| **Agent Layer** | Independent and reusable AI capability units | Code Analyzer, AC Extractor, Test Generator, Quality Filter |
| **Storage Layer** | Persists state, caches, and artifacts | Run State DB, Code Index Cache, Test Artifact Store, Coverage Report Store |

### Detailed Storage Layer Design

| Storage | Type | Stored Content | Lifecycle |
|------|------|----------|----------|
| **Run State DB** | SQLite (EFS-backed) | Run state-machine data: `run_id`, `status`, `trigger_type`, AC version history (`acs_versions`), PR metadata, refine history, filter reports, AC-to-scenario mappings | Retained permanently, indexed by `run_id` |
| **Code Index Cache** | SQLite / JSON files | Outputs from Code Analyzer: API endpoint list, Controller→Service call chain, existing `.feature` scenario mappings, coverage data (JaCoCo) | Refreshed on each analysis; keep the most recent N snapshots for diff |
| **Test Artifact Store** | File system (Git repo) | Generated Karate `.feature` files, karate-config changes, test data fixtures | Managed through Git PRs; permanent after merge |
| **Coverage Report Store** | SQLite / JSON files | Scheduled scan coverage reports: API coverage %, branch coverage %, gap list, trend data (weekly) | Keep the latest 52 weeks for trend analysis |
| **PRD-Code Mapping** | SQLite table | Lark document URL ↔ code module mapping, AC ↔ API endpoint association, PR ↔ PRD association | Updated with each run; supports bidirectional queries |
| **LLM Prompt Cache** | Redis / memory | Cached LLM responses for repeated prompts (by content hash), token usage statistics | TTL 24h, reducing repeated-call cost |
| **Datadog Traffic Cache** | SQLite / JSON files | APM span aggregations, traffic profiles, anomaly signals, access patterns | Refreshed per analysis run; keep latest 7 days |

**Storage evolution path:**
- **Phase A**: Single-file SQLite + EFS mount (current approach), suitable for single-instance deployment
- **Phase B**: Migrate to PostgreSQL + S3, supporting concurrent multi-Agent read/write and persistent large files

### Design Principles

1. **Agent independence**: Each agent has clear input/output interfaces and can be tested and replaced independently.
2. **Replaceable orchestration**: Phase A uses code-based orchestration; Phase B can migrate to Dify, while the agents themselves remain unchanged.
3. **Decoupled trigger layer**: Lark Bot and GitHub Webhook are independent entry points that share the same set of agents.
4. **Progressive enhancement**: Starting from fprtckt, the architecture supports expansion to other services.

---

## 3. Agent Specifications

### 3.1 Code Analyzer Agent (New Core Capability)

**Responsibility**: Understand the fprtckt code structure, analyze test coverage gaps, and validate PRD-Code consistency.

**Three core capabilities:**

#### ① API Discovery

Scan fprtckt Spring Boot Controllers and extract all API endpoints.

```
Input: fprtckt source path (fpc-fprtckt-springboot/)
Output: [
  {
    "path": "/api/pricing/calculate",
    "method": "POST",
    "controller": "PricingController.java",
    "handler_method": "calculatePrice",
    "params": ["PricingRequest"],
    "response": "PricingResponse",
    "business_logic_summary": "Calculates flight pricing by considering base fare + tax + surcharge + campaign discount"
  }
]
```

**Implementation approach:**
- Static analysis: regex/AST scan of annotations such as `@RestController`, `@PostMapping`, `@GetMapping`
- LLM enhancement: for each handler method, use the LLM to summarize business logic (read method body + call chain)

#### ② Coverage Mapping

Scan existing `.feature` files and map them to API endpoints.

```
Input: service-test/src/test/java/fprtckt/**/*.feature
Output: [
  {
    "api": "/api/pricing/calculate",
    "existing_scenarios": [
      {"file": "calculate.feature", "name": "happy path - OW domestic", "tags": ["@fprtckt"]},
      {"file": "calculate.feature", "name": "invalid currency", "tags": ["@fprtckt", "@negative"]}
    ],
    "covered_dimensions": ["happy_path", "invalid_input_format"],
    "missing_dimensions": ["boundary_value", "campaign_partial_match", "currency_mismatch"],
    "estimated_coverage": 0.45
  }
]
```

**Implementation approach:**
- Parse `url` / `path` variables in `.feature` files → map to APIs
- LLM-assisted classification: identify which test dimensions each scenario covers (refer to the negative test dimensions in `domain-context.yaml`)

#### ③ Gap Report

Combine API Discovery + Coverage Mapping to generate an actionable gap report.

```
Output: {
  "total_apis": 15,
  "tested_apis": 8,
  "overall_coverage": "53%",
  "gaps": [
    {
      "api": "/api/campaign/apply",
      "coverage": "0%",
      "priority": "high",
      "reason": "No test coverage, and it is a core business API",
      "suggested_scenarios": 6
    },
    {
      "api": "/api/pricing/calculate",
      "coverage": "45%",
      "priority": "medium",
      "missing": ["boundary values for discount=0", "campaign partial match"],
      "suggested_scenarios": 3
    }
  ]
}
```

#### ④ PRD-Code Consistency Check

Compare PRD requirements with the code implementation to detect deviations.

```
Input: PRD document + PR diff (or specified code files)
Output: {
  "consistent": ["AC1", "AC3"],
  "inconsistent": [
    {
      "ac_id": "AC2",
      "prd_says": "discount=0 returns the original price",
      "code_does": "discount=0 throws IllegalArgumentException",
      "severity": "high",
      "file": "CampaignService.java:145"
    }
  ],
  "not_implemented": ["AC5 - Multi-currency support not found in code"]
}
```

**Implementation approach**: ReAct loop
1. Read the AC list from the PRD
2. For each AC, search for related code (by keywords/API path)
3. The LLM compares the AC description vs. code logic and determines whether they are consistent

---

### 3.2 AC Extractor Agent (Enhanced)

**Existing capability retained**: Extract structured ACs from PRD text.

**New enhancements:**
- Accept API information from Code Analyzer as context
- Automatically supplement technical ACs (scenarios required by code logic but not described in the PRD)
- Tag AC source: `source: "prd"` vs `source: "code_analysis"`
- **Output in Gherkin format**: ACs are written as `Feature / Scenario / Given / When / Then` — readable by both PM and test automation
- **Granularity rule**: Small PRD → 1 Feature with multiple Scenarios; Large PRD → auto-split into multiple Features by module

**Gherkin AC example:**
```gherkin
Feature: Campaign Apply API Enhancements

  Scenario: Successfully apply for a flight campaign
    Given the user is logged in with a valid session
    When the user submits a campaign application with type "flight"
    Then the response status is 200
    And the response contains a valid campaignId

  Scenario: Duplicate campaign application rejected
    Given the user already has an active campaign of type "flight"
    When the user submits another campaign application with the same type
    Then the response status is 409
    And the error message indicates a duplicate application
```

**AC display and archival flow:**
1. **Lark Card (summary)**: After extraction, Bot sends a compact Card showing Feature title + Scenario count + key scenario names. PM reviews and `@bot edit` / `@bot confirm`.
2. **Lark Wiki Doc (full Gherkin)**: After PM confirms, Bot creates a **sub-page** under the original PRD page in Lark Wiki (via Lark Open API), containing the complete Gherkin AC document with Markdown rendering.
3. **Link back**: The confirmation Card reply includes the sub-page URL for easy access.

```
Enhanced input:
  prd_text: "..." 
  prd_wiki_token: "ItAQw2hjpidA7skevCjlDPWwgub"  ← PRD page token for sub-page creation
  code_context: {  ← New, from Code Analyzer
    "apis": [...],
    "existing_tests": [...],
    "business_invariants": [...]
  }

Enhanced output:
  extracted_acs: [
    {"id": "AC1", "gherkin": "Scenario: ...", "source": "prd"},
    {"id": "AC-T1", "gherkin": "Scenario: ...", "source": "code_analysis",
     "reason": "PricingController.calculate() has a discount=0 boundary case but no corresponding PRD description"}
  ]
  gherkin_doc: "Feature: ...\n  Scenario: ..."  ← Full Gherkin document for Wiki archival
```

---

### 3.3 Test Generator Agent (Enhanced)

**Existing capability retained**: Generate Karate `.feature` files based on ACs.

**New enhancements:**
- Accept existing tests as few-shot references (provided by Code Analyzer) to generate tests in a consistent style
- **E2E test generation**: Generate cross-service E2E tests for `be-e2e-automation` repo, including test scenarios, steps, and data files
- **AC classification**: Automatically classify each AC as `service`, `e2e`, or `both` based on whether it involves single-service or cross-service behavior
- **Steps catalog**: Scan `be-e2e-automation` repo's `{domain}/steps/` directories to build a catalog of reusable steps with parameter signatures
- **Traffic-driven generation**: Generate tests based on Datadog traffic patterns (high-frequency path coverage + anomaly replay)
- **Chaos test generation**: Generate fault-injection scenarios based on Datadog service dependency graph
- Use API schema information to generate more precise request/response assertions

---

### 3.4 Quality Filter Agent (Repair-First Strategy)

The 3-layer filtering is upgraded from "drop on error" to **"repair before drop"**. Every layer follows the same pattern:

1. Validate → find issues
2. If issues found → send to LLM with error context for repair (up to **2 retries**)
3. Only drop after 2 failed repair attempts

**Layer 1 — Syntax validation + repair:**
- Auto-fix (no LLM): BOM, CRLF→LF, trailing newline
- LLM repair (NEW): For structural errors (missing `Feature:` header, missing `Scenario:`, no Given/When/Then), send the broken file + error messages to LLM for repair
- JSON repair: if `json.loads()` fails, LLM repairs malformed JSON

**Layer 2 — Logic validation + repair:**
- Checks: specific value assertions, no tautological/mock-pattern tests, no Background mutation
- Extended for E2E: validate `call` targets exist in steps catalog, parameter names match, `@service`/`@e2etest`/`@ignore` tags correct
- LLM repair: 2 retries (up from 1) with steps catalog context in the repair prompt

**Layer 3 — Dedup + execution validation:**
- TF-IDF dedup (existing): cosine similarity ≥ 0.85 threshold
- LLM dedup repair (NEW): if flagged as duplicate, LLM attempts to differentiate; if truly redundant, drop
- Execution validation (NEW for E2E): run generated test on staging, capture failures, LLM repairs and re-runs (up to 2 attempts)

**Filter report tracks repair history:**
```python
{
  "syntax": {"passed": [...], "auto_fixed": [...], "llm_repaired": [...], "dropped": [...]},
  "logic": {"passed": [...], "llm_repaired": [...], "dropped": [...]},
  "dedup": {"passed": [...], "differentiated": [...], "dropped": [...]},
  "summary": {"input_count": N, "output_count": M, "repair_count": R, "pass_rate": M/N}
}
```

---

## 4. Workflow Specifications

### 4.1 Workflow 1: PM Requirement-Driven

> 📊 See [workflow-1-pm-requirement-en.drawio](diagrams/workflow-1-pm-requirement-en.drawio)

| # | Action | Agent | Output |
|---|------|-------|------|
| 1 | PM `@bot extract <URL>` or Task auto-trigger | — | Trigger workflow |
| 2 | Extract ACs from the PRD + analyze related code to supplement technical ACs | AC Extractor + Code Analyzer | Merged AC list (📋 PRD + 🔍 Technical) |
| 3 | Bot displays AC summary (Lark Card): Feature title + Scenario count + key scenarios | — | PM `@bot edit` / `@bot confirm` |
| 3.5 | After PM confirms: create Lark Wiki sub-page under PRD with full Gherkin AC doc | Lark Wiki Client | Sub-page URL returned in Card reply |
| 4 | Generate Karate `.feature` files, matching existing test style | Test Generator | `.feature` + JSON fixtures |
| 5 | 3-layer quality filtering | Quality Filter | Filter report |
| 6 | Create Draft PR → Dev review → refine → finalize | GitHub Client | Draft PR → Ready PR |

**Differences vs. the current POC:**
- ACs no longer come only from the PRD; they also include technical test scenarios supplemented by code analysis
- Test Generator already knows what existing tests look like before generation, avoiding duplication

### 4.2 Workflow 2: Dev PR-Driven

> 📊 See [workflow-2-dev-pr-en.drawio](diagrams/workflow-2-dev-pr-en.drawio)

| # | Action | Agent | Output |
|---|------|-------|------|
| 1 | Dev submits a PR (modifying fprtckt code) | — | GitHub Webhook triggered |
| 2 | Analyze the PR diff: which APIs changed and which logic branches are affected | Code Analyzer | Change impact analysis |
| 3 | Find the linked PRD and validate whether implementation matches requirements | Code Analyzer + AC Extractor | PRD consistency report |
| 4 | Analyze whether the changes are covered by existing tests | Code Analyzer | Test coverage gaps |
| 5 | Bot comments on the PR: PRD validation + gaps + suggestions | — | GitHub PR Comment |
| 6 | Dev `@bot generate` → generate tests and push them to the same PR | Test Gen + Quality Filter | New commit |

**Example of PRD-Code consistency validation:**
- ✅ AC1, AC3: implementation matches requirements
- ⚠️ AC2: the PRD requires `discount=0` to return the original price, but the code throws `IllegalArgumentException`
- ❌ AC5: multi-currency support is not found in the implementation

### 4.3 Workflow 3: Traffic-Driven Testing (Replaces Full Scan)

> 📊 See [workflow-3-traffic-driven-en.drawio](diagrams/workflow-3-traffic-driven-en.drawio)

> **Replaces:** The original "Scheduled Full Scan" workflow.
> **Rationale:** Full API scan treats all endpoints equally — many low-traffic APIs get tests nobody needs. Traffic-driven testing focuses effort on what production actually uses.

| # | Action | Agent | Output |
|---|------|-------|------|
| 1 | Trigger: `@bot traffic-report` or scheduled | Datadog Client | Pull APM traces + logs (7-day window) |
| 2 | Analyze traffic: aggregate by endpoint, extract access patterns, detect anomalies | Traffic Analyzer | Traffic profile + anomaly signals |
| 3 | Score and rank: `score = request_count×0.4 + error_rate×0.3 + business_criticality×0.3` | Traffic Analyzer | Top N endpoints prioritized |
| 4 | Bot sends traffic analysis report to Lark | — | Lark Card (top endpoints, anomalies, untested paths) |
| 5 | PM/Dev `@bot traffic-gen` | Test Gen + Quality Filter | Three parallel paths |

**Three test generation paths:**

**Path 1: High-Frequency Path Tests (`@traffic-driven @high-freq`)**
- For top N endpoints: analyze parameter distributions from traces → generate tests covering the most common parameter combinations (>80% of real traffic)
- Includes gap analysis: which high-traffic combinations are not covered by existing tests

**Path 2: Anomaly Replay (`@anomaly-replay @from-prod`)**
- Extract 5xx/timeout/anomaly traces from Datadog → PII redaction → replay to staging
- If reproduces → generate permanent regression test
- If doesn't reproduce → log as "transient / already fixed"

**Path 3: Chaos Tests (`@chaos @fault-injection`)**
- Based on APM service dependency graph → generate fault-injection scenarios
- See Workflow 5 for details

**Datadog integration:**
- APM: `GET /api/v2/spans/events/aggregate` — per-endpoint request count, error rate, latency
- Logs: `POST /api/v2/logs/events/search` — ERROR/WARN logs with stack traces
- Service Map: `GET /api/v1/service_dependencies` — upstream dependency graph
- PII redaction: personal fields replaced with faker data before use in tests

### 4.4 Workflow 4: E2E Test Generation

> 📊 See [workflow-4-e2e-generation-en.drawio](diagrams/workflow-4-e2e-generation-en.drawio)

E2E test generation is triggered automatically as part of the PM requirement-driven flow (Workflow 1) when ACs are classified as `e2e` or `both`.

| # | Action | Agent | Output |
|---|------|-------|------|
| 1 | AC classification: AI analyzes each AC → `service` / `e2e` / `both` | AC Extractor + Code Analyzer | Classified AC list |
| 2 | Scan `be-e2e-automation` repo: index available steps, data templates, existing patterns | Code Analyzer | Steps catalog + few-shot examples |
| 3 | Generate E2E test files (test + steps + data) | Test Generator | `.feature` + `.json` files |
| 4 | Repair-first 3-layer quality filtering | Quality Filter | Filtered + repaired files |
| 5 | Create PR to `be-e2e-automation` | GitHub Client | Draft PR with `@e2etest @service={name} @ai-generated` |

**Key design decisions:**
- Steps reuse priority: use existing steps first, generate new ones only if needed
- New steps follow `be-e2e-automation` conventions (`@ignore` tag, parameter documentation)
- One `@testgen confirm` may produce PRs to TWO repos (service test repo + be-e2e-automation)
- PR reviewers auto-assigned from `be-e2e-automation` CODEOWNERS

### 4.5 Workflow 5: Chaos Testing

> 📊 See [workflow-5-chaos-testing-en.drawio](diagrams/workflow-5-chaos-testing-en.drawio)

| # | Action | Agent | Output |
|---|------|-------|------|
| 1 | Trigger: `@bot chaos-report` | Datadog Client | Pull service dependency graph |
| 2 | Analyze dependencies: rank by call frequency | Traffic Analyzer | Prioritized dependency list |
| 3 | Analyze resilience code: check for circuit breakers, retry logic, fallbacks | Code Analyzer | Resilience gap report |
| 4 | Generate chaos scenarios per level | Test Generator | `.feature` files with `@chaos` tag |
| 5 | Quality filter | Quality Filter | Filtered files |
| 6 | Create PR | GitHub Client | Draft PR with `@chaos @fault-injection` |

**Three chaos levels (ordered by prevalence in production):**

1. **Network faults** — upstream 503/504, timeout, connection refused → validates circuit breaker, retry, fallback
2. **Data anomalies** — empty response, oversized payload, missing fields, type mismatches → validates null-safe handling, input validation
3. **Concurrency** — duplicate requests, concurrent writes → validates idempotency, locking

**Implementation:** Karate mock server (`karate-netty`) to simulate faulty upstream responses, or service feature flags for more realistic testing.

---

## 5. Technical Implementation

### 5.1 Code Analyzer — Technical Approach

**Source code analysis approach:**

```python
class CodeAnalyzer:
    def __init__(self, repo_path: str, domain_context: dict):
        self.repo_path = repo_path
        self.domain_context = domain_context
    
    def discover_apis(self) -> list[APIEndpoint]:
        """Scan Spring Boot Controller annotations and extract the API list"""
        # 1. glob for *Controller.java
        # 2. regex extract @RequestMapping/@PostMapping/@GetMapping
        # 3. LLM reads the handler method body and summarizes business logic
        
    def map_test_coverage(self) -> list[CoverageEntry]:
        """Scan .feature files and map them to APIs"""
        # 1. Parse url/path variables in .feature files
        # 2. Match them to the results of discover_apis()
        # 3. LLM classifies the test dimensions of each scenario
    
    def generate_gap_report(self) -> GapReport:
        """API list vs test coverage → gap report"""
        
    def check_prd_consistency(self, acs: list, diff: str) -> ConsistencyReport:
        """Compare ACs with the code implementation"""
```

**Code path configuration** (extend `domain-context.yaml`):

```yaml
code_paths:
  controllers: "fpc-fprtckt-springboot/src/main/java/**/controller/"
  services: "fpc-fprtckt-springboot/src/main/java/**/service/"
  tests: "service-test/src/test/java/fprtckt/"

analysis:
  framework: spring-boot
  annotations:
    controller: ["@RestController", "@Controller"]
    mapping: ["@RequestMapping", "@PostMapping", "@GetMapping", "@PutMapping", "@DeleteMapping"]

# E2E test config
e2e_config:
  repo: traveloka/be-e2e-automation
  domain_path: src/test/java/fpr
  service_tag: fprops
  shared_domains: [usr, pay, trp, common]

# Traffic-driven testing config
traffic_analysis:
  datadog:
    api_key_env: DATADOG_API_KEY
    app_key_env: DATADOG_APP_KEY
    site: datadoghq.com
    service_name: fprtckt
    time_window_days: 7
  top_n_endpoints: 20
  pii_fields: [email, phone, name, address, creditCard]
  business_criticality:
    payment: 1.0
    booking: 0.9
    pricing: 0.8
    search: 0.7
    config: 0.2

# Chaos testing config
chaos_config:
  enabled: true
  levels: [network_fault, data_anomaly, concurrency]
  mock_approach: karate-netty
  max_scenarios_per_dependency: 5
```

### 5.2 GitHub Integration

**Webhook handling:**

```python
@app.post("/github/webhook")
async def github_webhook(request: Request):
    event = request.headers.get("X-GitHub-Event")
    if event == "pull_request":
        action = payload["action"]
        if action in ("opened", "synchronize"):
            # Trigger Code Analyzer → analyze diff → comment on PR
            await analyze_pr(payload["pull_request"])
    
    if event == "issue_comment":
        body = payload["comment"]["body"]
        if "@bot generate" in body:
            # Trigger Test Generator → generate tests → push commit
            await generate_tests_for_pr(payload)
```

**PR analysis flow:**

```python
async def analyze_pr(pr: dict):
    diff = github_client.get_pr_diff(pr["number"])
    
    # 1. Code Analyzer: analyze diff impact
    changed_apis = code_analyzer.analyze_diff(diff)
    
    # 2. Find the linked PRD (via a Lark link in the PR description, or a related Lark Task)
    prd_url = extract_lark_url(pr["body"])
    if prd_url:
        prd = lark_docs.fetch(prd_url)
        acs = ac_extractor.extract_acs(prd)
        consistency = code_analyzer.check_prd_consistency(acs, diff)
    
    # 3. Test coverage gaps
    gaps = code_analyzer.analyze_coverage_for_changes(changed_apis)
    
    # 4. Generate comment
    comment = format_pr_review_comment(consistency, gaps)
    github_client.create_pr_comment(pr["number"], comment)
```

### 5.3 ReAct Loop Implementation

Upgrade from a single LLM call to multi-step reasoning:

```python
class ReActAgent:
    """Agent with tool-use loop for code analysis tasks."""
    
    def __init__(self, tools: list[Tool], max_steps: int = 10):
        self.tools = {t.name: t for t in tools}
        self.max_steps = max_steps
    
    async def run(self, task: str, context: dict) -> AgentResult:
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages.append({"role": "user", "content": task})
        
        for step in range(self.max_steps):
            response = await llm.call(messages, tools=self.tool_schemas)
            
            if response.is_final_answer:
                return AgentResult(answer=response.content, steps=step+1)
            
            # Execute tool call
            tool_name = response.tool_call.name
            tool_result = await self.tools[tool_name].execute(response.tool_call.args)
            
            messages.append({"role": "assistant", "content": response.raw})
            messages.append({"role": "tool", "content": tool_result})
        
        return AgentResult(answer="Max steps reached", steps=self.max_steps)
```

**Code Analyzer toolset:**

| Tool | Function | Usage |
|------|------|------|
| `read_file` | Read the content of a specified file | Read Controller/Service code |
| `search_code` | Grep search the codebase | Find annotations and method references |
| `list_files` | List files in a directory | Discover Controller/test files |
| `parse_feature` | Parse the structure of `.feature` files | Extract existing test scenarios |
| `get_pr_diff` | Get the PR diff | Analyze code changes |

---

## 6. Data Flow

### 6.1 Data Transfer Between Agents

| Step | From | To | Data |
|------|------|----|------|
| 1 | Code Analyzer | AC Extractor | `api_list`, `coverage_map`, `gap_report` |
| 2 | AC Extractor | Merge | `prd_acs` |
| 3 | Code Analyzer | Merge | `technical_acs` |
| 4 | Merge | Test Generator | `confirmed_acs` + `coverage_context` |
| 5 | Test Generator | Quality Filter | `generated_files` |
| 6 | Quality Filter | GitHub Client | `filtered_files` + `filter_report` |

### 6.2 State Machine Enhancements

Existing states: `extracted → confirmed → refining → refined → finalized`

New PR-driven states:

```
pr_received → analyzing → reviewed → generating → filtered → committed
```

Both state lines share the same `RunState` structure, differentiated by the `trigger_type` field:

```python
@dataclass
class RunState:
    trigger_type: str  # "requirement" | "pr_change" | "scheduled_scan"
    # ... existing fields retained
    pr_number: Optional[int] = None          # Set for PR-driven runs
    code_analysis: Optional[dict] = None     # Code Analyzer result
    prd_consistency: Optional[dict] = None   # PRD consistency validation result
```

---

## 7. Evolution Path

> 📊 See [evolution-path-en.drawio](diagrams/evolution-path-en.drawio)

### Phase A: Enhance Existing Bot

**A-1: Code Analyzer MVP**
- Implement API Discovery (scan Controller annotations)
- Implement Coverage Mapping (parse `.feature` files)
- Implement Gap Report (API vs test comparison)
- Add the `@bot analyze` command to Lark Bot → display the gap report

**A-2: Enhance Requirement-Driven Workflow**
- AC Extractor supplements technical ACs together with Code Analyzer
- Test Generator references existing test style (few-shot from repo)
- Integrate with real GitHub and actually create PRs
- Optimize Lark Bot card format

**A-3: GitHub PR-Driven Workflow**
- Add the `/github/webhook` endpoint
- Automatically analyze the diff when a PR is opened → comment on coverage gaps
- PRD-Code consistency validation
- `@bot generate` command → generate tests and push to the PR

**A-4: Traffic-Driven Testing + Chaos**
- Integrate Datadog APM + Logs API
- Build traffic analyzer (profile, access patterns, anomaly detection)
- Replace weekly full scan with traffic-driven test generation
- Implement chaos test generation based on service dependency graph
- PII redaction for trace replay

**A-5: E2E Test Generation**
- Scan `be-e2e-automation` repo, build steps catalog
- AC classification (service / e2e / both)
- Generate E2E tests with steps + data → PR to `be-e2e-automation`
- Repair-first quality filter for E2E context

### Phase B: Multi-Agent Evolution

**B-1: Agent Decomposition**
- Make each agent an independent microservice (independent process/container)
- Agents communicate through a message queue

**B-2: Dify Orchestration Layer**
- Workflow visualization
- PM/leader can view the status of each step
- Keep Lark Bot as the interaction layer

**B-3: Extend to Other Services**
- Template `domain-context.yaml`
- Generalize Code Analyzer (not limited to Spring Boot)

---

## 8. Success Criteria

### Phase A Acceptance Criteria

1. **Code Analyzer**: Can discover more than 80% of fprtckt API endpoints
2. **Gap Report**: Accurately identifies APIs with no test coverage
3. **Requirement-Driven**: PM initiates from Lark → generated tests are ≥60% directly usable (without substantial manual edits)
4. **PR-Driven**: Dev opens a PR → bot automatically comments with coverage analysis → Dev can generate tests with one command
5. **Test Quality**: Generated Karate tests pass the 3-layer Quality Filter
6. **E2E Test Generation**: Can generate valid E2E `.feature` files that pass quality filter for `be-e2e-automation` repo
7. **Traffic-Driven**: Traffic analysis accurately identifies top N endpoints; generated tests cover >80% of high-traffic parameter combinations
8. **Chaos Testing**: Generated chaos scenarios correctly test circuit breaker and fallback behavior
9. **Quality Filter Repair Rate**: ≥50% of initially failing tests are successfully repaired by LLM (vs current 0% for syntax, ~30% for logic)

### Quantitative Targets

| Metric | Current | Phase A Target |
|------|------|------------|
| fprtckt service test coverage | ~50% | ≥80% |
| Test generation time per requirement | Manual 2-3 days | Automated <30 minutes |
| Generated test usability | Unknown | ≥60% |
| Pre-release regression testing | Manual | Automatically triggered |
| Quality filter pass rate | ~30% (drop most) | ≥70% (repair-first) |
| E2E test coverage | 0% automated | ≥3 critical flows covered |
| Traffic analysis accuracy | N/A | Top 20 endpoints identified |

---

## 9. Constraints & Dependencies

### Technical Constraints

1. **LLM**: Use Traveloka GenAI Gateway (`genai.stg.tvlk-data.com`), model `gemini-2.5-flash`
2. **Code access**: Code Analyzer needs access to the fprtckt repo (local clone or GitHub API)
3. **CI integration**: Requires GitHub Actions permissions (webhook + PR comment + push commit)
4. **Lark permissions**: Existing Bot permissions are already configured

### Out of Scope (Phase A)

1. UI-layer E2E testing (browser automation) — does not replace QA's manual testing yet
2. Cross-service integration testing — Phase A only covers the single fprtckt service
3. Dify deployment — introduced in Phase B
4. Rollout to other services — first make fprtckt work end-to-end
