# AI-Driven Traffic Replay & Mutation Integration Testing Platform

**Date:** 2026-05-15  
**Status:** Draft  
**Scope:** fprtckt service (Flight Pricing), extensible to other services

---

## 1. Problem Statement

### Current Pain Points

1. **No automated validation of change impact scope**: Devs are only responsible for UT and some service tests (they update tests only when APIs change, and fix them only when they fail). Actual test coverage is unknown, and there is no systematic validation of impact scope before release.
2. **QA depends heavily on manual regression**: QA performs regression manually in the UI (clicking, entering data, checking responses). Coverage is limited by human capacity and can only focus on function-related paths.
3. **The existing POC lacks code context and real-data constraints**: It extracts AC only from PRD text, does not understand code logic, and therefore produces test cases with limited relevance.
4. **Integration test coverage is missing**: Cross-module and cross-service integration scenarios have no automated coverage.
5. **Test coverage gaps are invisible**: No one knows which APIs / logic branches remain untested, or whether high-frequency paths have regression protection.

### Why Not Continue Building AI-Generated Test Code

| Issue | Description |
|------|------|
| Positioning overlap | The quality of AI-generated unit tests/service tests is worse than IDEs (Copilot/Cursor), so developers see it as "unnecessary" |
| AI hallucination | Test cases generated only from PRDs lack system-topology and real-data constraints, so the tests look obviously fake |
| Data fabrication difficulty | E2E tests lack real "seed data"; manually creating data is expensive and quickly becomes stale |
| Environment conflicts | Cross-service integration tests easily create data conflicts (Flaky Tests), with no isolation mechanism |
| Maintenance burden | Generated test code requires human maintenance; a single API change can break all related tests |

### Strategic Shift

Avoid overlapping with IDE-level test generation capabilities (Copilot / Cursor), and shift toward **integration validation and quality feedback** scenarios.

| Old Approach | New Approach |
|--------|--------|
| AI generates test code from scratch | AI performs **targeted mutation** based on real traffic |
| Overlaps with IDE capabilities (unit tests) | Differentiated value: integration validation + traffic replay |
| Outputs code (`.feature` files) | Outputs declarative YAML Specs (lower test maintenance cost) |
| Primarily PM-triggered | PR-triggered + scheduled regression |
| Single-service service tests | PR-level integration validation |
| No one sees test coverage gaps | Automatically discovers uncovered high-frequency paths from real traffic |

### Goals

1. **Feedback for Dev changes**: Automatically run traffic validation for every PR, with results shown directly on the PR.
2. **Accelerate QA regression**: AI automatically generates test scenarios, and QA only reviews the report instead of testing manually.
3. **Driven by real traffic**: Use production traffic as test seeds to improve test data quality and reduce data fabrication cost.
4. **Protect critical paths**: Continuously regress high-frequency paths to prevent hidden degradation.
5. **Sandbox isolation**: Each test runs in an independent environment that is destroyed afterward, reducing Flaky risk caused by shared environments.
6. **Visible test gaps**: Automatically discover uncovered high-frequency paths through traffic analysis.

---

## 2. Current Tech Stack

### fprtckt Service

| Technical Item | Current State |
|--------|------|
| Language/Framework | Java 21 + Spring Boot |
| Service communication | HTTP/REST via OpenFeign + OkHttp (**not gRPC**) |
| Deployment | AWS ECS Fargate SPOT + CodeDeploy |
| Containerization | Gradle JIB → ECR |
| CI/CD | GitHub Actions |
| Observability | Datadog APM (dd-java-agent 1.56.3) + Micrometer StatsD |
| Module count | 146 Gradle modules |

### Existing Testing Infrastructure (Reusable)

| Component | Purpose | Current State |
|------|------|------|
| **HAProxy** | Traffic recording/replay | ✅ docker-compose already configured in recording mode |
| **Mountebank** | HTTP Mock/Stub service | ✅ 357KB of existing imposter data |
| **Docker-compose sandbox** | Complete test environment | ✅ 13 containers (Postgres + MongoDB + Redis + LocalStack + services) |
| **Karate framework** | BDD test execution | ✅ 396 service tests |
| **Sqitch** | DB migration | ✅ Test data initialization scripts |
| **CoreDNS** | DNS resolution | ✅ Service discovery between containers |
| **be-e2e-automation** | E2E test repository | ✅ Organized by @domain/@service |

---

## 3. Architecture Overview

> 📊 **Architecture diagrams** — open with draw.io:
> - [architecture-traffic-platform.drawio](diagrams/architecture-traffic-platform.drawio) — Overview of the four-phase platform architecture
> - [workflow-traffic-capture.drawio](diagrams/workflow-traffic-capture.drawio) — Phase 1: Traffic capture flow
> - [workflow-ai-planner.drawio](diagrams/workflow-ai-planner.drawio) — Phase 2: AI mutation and orchestration
> - [workflow-executor.drawio](diagrams/workflow-executor.drawio) — Phase 3: Sandbox execution
> - [workflow-self-heal.drawio](diagrams/workflow-self-heal.drawio) — Phase 4: Reflective healing

**Four-phase flow:**

| Phase | Name | Core Responsibility | Input | Output |
|-------|------|----------|------|------|
| **Phase 1** | Traffic seeding and context assembly | Collect real data + contract + requirements | Production traffic, PR diff, PRD | Context Bundle |
| **Phase 2** | AI mutation and orchestration | AI generates candidate test orchestration | Context Bundle | YAML Spec |
| **Phase 3** | Deterministic execution and sandbox isolation | Stateless executor + isolated environment | YAML Spec | Assertion Results |
| **Phase 4** | Failure diagnosis and feedback | Failure classification + diagnostic suggestions | Failed Results | Final Report |

### Design Principles

1. **Real traffic as high-confidence seeds**: Production data improves the validity and coverage of test parameters, but assertions must still come from requirements, contracts, and business rules.
2. **Declarative > imperative**: YAML specs are auditable, versionable, and manually editable.
3. **Ephemeral isolated sandbox**: Destroy all local state after each run to reduce environment interference.
4. **Failure diagnosis first**: Automatically diagnose failure causes and provide repair suggestions, but never auto-modify assertions.
5. **PR-native**: Trigger from PRs and return results to PRs, so developers never need to switch context.

---

## 4. Phase 1：Traffic Seeding and Context Assembly

> 📊 See [workflow-traffic-capture.drawio](diagrams/workflow-traffic-capture.drawio) for details

### 4.1 Traffic Capture (Phased Rollout)

Traffic is divided into two categories, with different capture methods and purposes:

| Type | Capture Point | Purpose |
|------|----------|------|
| **Inbound request** | Spring MVC Filter / HandlerInterceptor / API Gateway access log | Used as test-entry seeds (to test fprtckt's own logic) |
| **Outbound dependency calls** | Feign RequestInterceptor / HAProxy / Mountebank recording | Used as mock/stub seeds (to simulate downstream responses) |

#### Phase 1A — HAProxy + Mountebank Recording (Outbound downstream traffic, zero code changes)

| Item | Description |
|------|------|
| **Mechanism** | fprtckt → HAProxy (recording mode) → downstream services, automatically stored as Mountebank imposters |
| **Existing foundation** | The HAProxy + Mountebank recording chain in docker-compose is already working |
| **Data location** | `data/mountebank-mbdb/25252/imposter.json` (357KB of existing data) |
| **Operation** | Run one round of real traffic in staging → record and store → use as downstream mock seeds |
| **Change size** | **Zero code changes** |

#### Phase 1B — Spring Filter (Inbound entry traffic, lightweight code changes)

```java
@Component
@ConditionalOnProperty("traffic-capture.enabled")
public class TrafficCaptureFilter extends OncePerRequestFilter {

    @Override
    protected void doFilterInternal(HttpServletRequest request,
                                     HttpServletResponse response,
                                     FilterChain chain) throws Exception {
        // Cache request body so it can still be passed along the filter chain
        CachedBodyHttpServletRequest cached = new CachedBodyHttpServletRequest(request);
        captureService.recordAsync(
            traceId  = MDC.get("dd.trace_id"),
            method   = cached.getMethod(),
            url      = cached.getRequestURI(),
            body     = cached.getBody(),
            headers  = extractHeaders(cached)
        );
        chain.doFilter(cached, response);
    }
}
```

| Item | Description |
|------|------|
| **Storage** | Async write to S3 `s3://fpr-test-seeds/{service}/{endpoint}/{date}.jsonl` |
| **Sampling** | Sample by configurable rate (default 1%); higher in staging if needed |
| **Masking** | Filter PII fields (configurable allowlist/blocklist); see Section 14 for security design |
| **Switch** | `traffic-capture.enabled=true` enabled only in staging |
| **Reference** | Existing `GzipFeignRequestInterceptor` can serve as the interceptor pattern |

### 4.2 Context Assembly (Three-Dimensional Inputs + Contract)

The AI Planner has four input sources:

| Input | Source | Purpose |
|------|------|------|
| **PR Diff** | GitHub API `GET /repos/{repo}/pulls/{pr}/files` | What changed in the code |
| **PRD requirement** | Lark URL / JIRA link in PR description | Why the change was made (PM intent) |
| **Seed traffic** | Mountebank imposters / S3 captures | What real data looks like |
| **API contract** | Feign interface scan / OpenAPI spec | Interface signature constraints |
| **Call chain graph** | Static analysis (Feign client references + Spring annotation scan) | Upstream/downstream call topology of changed code |

### 4.3 Call Chain Analysis

Before generating specs, the AI Planner first builds **call chain context for the changed code**, helping devs understand the blast radius of their changes:

**Construction methods:**

| Method | Data Source | Output |
|--------|------------|--------|
| **Static analysis** | Classes in PR diff → trace upward to Controller entry, downward to Feign/Repository calls | Call tree |
| **Datadog APM** (V2) | `dd.trace_id` → span chain → actual runtime call path | Runtime call chain + latency |
| **Feign Interface scan** | Scan `@FeignClient` annotations → build service dependency graph | Inter-service dependency graph |

**Static analysis logic (V1):**

```
PR diff modified BundlingPricingSafeguardServiceImpl.validate()
        ↓
Trace upward (callers):
  BundlingPricingCalcService.calculate()
    → BundlingPricingController.calculateBulk()
      → POST /api/pricing/calculateBundlingPricingBulk  ← API entry point
        ↓
Trace downward (callees):
  SafeguardServiceImpl.validate()
    → featureControlClient.getThreshold()  ← downstream dep 1
    → pricingEngineClient.getFare()        ← downstream dep 2
```

**Output format (injected into YAML spec meta):**

```yaml
meta:
  call_chain:
    entry_point: "POST /api/pricing/calculateBundlingPricingBulk"
    modified_method: "BundlingPricingSafeguardServiceImpl.validate()"
    upstream_path:
      - "BundlingPricingController.calculateBulk()"
      - "BundlingPricingCalcService.calculate()"
      - "BundlingPricingSafeguardServiceImpl.validate()"
    downstream_dependencies:
      - service: "feature-control"
        method: "FeatureControlClient.getThreshold()"
        mock_source: "mountebank://25252/feature-control"
      - service: "pricing-engine"
        method: "PricingEngineClient.getFare()"
        mock_source: "mountebank://25252/pricing-engine"
    impact_summary: "This method is invoked by all bundling pricing requests. 1 upstream entry, 2 downstream dependencies."
```

**Value:**

1. **Dev sees the big picture**: PR report directly shows "where my changed code sits in the full call chain"
2. **AI is more precise**: Knowing upstream/downstream, AI can more accurately select seeds and generate mutations
3. **Mock coverage check**: Automatically detects whether all downstream dependencies have corresponding Mountebank mocks; flags `MISSING_STUB` if missing

---

## 5. Phase 2：AI Mutation and Orchestration

> 📊 See [workflow-ai-planner.drawio](diagrams/workflow-ai-planner.drawio) for details

### 5.1 Core Responsibilities of the AI Planner

The AI Planner generates candidate test orchestration, **not test code from scratch**:

1. **Analyze the business semantics of code changes** (PR diff → what logic changed)
2. **Understand the PM's business requirement** (PRD → why the change is needed)
3. **Match relevant seed traffic** (which real requests flow through the changed code path)
4. **Generate targeted mutations** (mutate only fields related to the requirement/change; keep everything else real)
5. **Generate assertions** (based on requirements + contracts; assertion sources must be tiered, see 5.5)
6. **Generate setup/teardown** (preconditions + cleanup of dirty data)

### 5.2 YAML Spec Format

```yaml
meta:
  trigger: pr
  pr_number: 1596
  service: fprtckt
  module: fpc-bundling-pricing-calc-impl
  
  code_change:
    summary: "Added safeguard pricing validation with threshold-based fallback"
    files_changed:
      - BundlingPricingSafeguardServiceImpl.java
    key_logic: "percentage = markUpDown / totalAgentFare; if > threshold → fallback"
    
  business_requirement:
    prd_url: "https://traveloka.sg.larksuite.com/wiki/xxx"
    requirement: "Bundling pricing adds safeguard mechanism"
    acceptance_criteria:
      - "markup within ±5% passes normally"
      - "markup exceeding ±10% triggers fallback to zero"
      - "different currencies can have different thresholds"

seeds:
  - id: seed_calculate_bundling
    source: mountebank://25252/calculateBundlingPricingBulk
    description: "Real bundling pricing bulk calculation request"

scenarios:
  - name: "Safeguard NORMAL — markup within threshold"
    intent: verify_requirement
    
    setup:
      - action: ensure_config
        endpoint: /api/config/feature-control
        payload:
          key: "bundling.safeguard.threshold"
          value: { IDR: { markup: 5, discount: -5 } }

    steps:
      - action: call
        method: POST
        endpoint: /api/pricing/calculateBundlingPricingBulk
        seed: seed_calculate_bundling
        mutations:
          - path: $.params[0].totalAgentFare.adultFare.value
            value: 1000000
          - path: $.params[0].currency
            value: "IDR"

    assertions:
      - type: status
        expected: 200
      - type: jsonpath
        path: $.result[0].safeguardStatus
        expected: "NORMAL"

  - name: "Safeguard FALLBACK — exceeds threshold"
    intent: verify_requirement
    
    steps:
      - action: call
        method: POST
        endpoint: /api/pricing/calculateBundlingPricingBulk
        seed: seed_calculate_bundling
        mutations:
          - path: $.params[0].totalAgentFare.adultFare.value
            value: 100    # Very small fare → very large percentage → triggers fallback

    assertions:
      - type: status
        expected: 200
      - type: jsonpath
        path: $.result[0].safeguardStatus
        expected: "FALLBACK"
      - type: jsonpath
        path: $.result[0].bundlingMarkUpDown.adult.value
        expected: 0

  - name: "Regression — existing behavior unchanged"
    intent: regression
    
    steps:
      - action: replay
        seed: seed_calculate_bundling
        
    assertions:
      - type: snapshot
        baseline: s3://fpr-test-baselines/calculateBundlingPricingBulk/latest.json
        ignore_paths: [$.result[*].encrypted, $.result[*].timestamp]
```

### 5.3 Scenario Intent Classification

| Intent | Meaning | Trigger Condition |
|--------|------|----------|
| `verify_requirement` | Validate PM requirements | When corresponding PRD requirements exist |
| `regression` | Ensure old behavior remains unchanged | Must include at least 1 |
| `boundary` | Boundary-value testing | AI detects thresholds/boundaries from code |
| `error_handling` | Exception path | AI detects try-catch / exception branches from code |

### 5.4 AI Planner Prompt Strategy

```
You are a test architect. Based on the following multi-dimensional inputs, generate a YAML test orchestration plan.

## Input 1: Code Changes
{pr_diff}

## Input 2: Business Requirements (PM Intent)
{prd_text}

## Input 3: Seed Traffic (Real Production Data Samples)
{seed_traffic_json}

## Input 4: API Contract
{feign_interface_or_openapi}

## Rules
1. Do NOT generate code — only generate YAML spec
2. Mutations should only modify fields related to the requirement/change; keep all other fields at their real values
3. Assertions must be based on requirement descriptions or code logic — never fabricate assertions without evidence
4. Must include at least 1 regression scenario (replay original seed without mutation)
5. Target 3–8 scenarios; prioritize quality over quantity
6. Generate setup only when preconditions are needed (e.g., modifying feature control config)
7. Annotate each scenario with intent (verify_requirement / regression / boundary / error_handling)
```

### 5.5 Assertion Sources and Confidence Levels

AI-generated assertions cannot be treated as authoritative by default; they must be handled according to source tiers:

| Assertion Source | Confidence | Purpose | Can Block Automatically? |
|----------|--------|------|---------------------|
| PRD / AC | High | Requirement validation | ✅ |
| API contract / schema | Medium-high | Structural validation | ✅ |
| Historical baseline (snapshot) | Medium | Regression detection | ✅ (only report when diff exceeds threshold) |
| Inferred from code diff | Low | Candidate suggestion | ❌ Reference only; manual confirmation required |
| AI guess (no explicit basis) | Unacceptable | — | ❌ Prohibited |

---

## 6. Phase 3：Deterministic Execution and Sandbox Isolation

> 📊 See [workflow-executor.drawio](diagrams/workflow-executor.drawio) for details

### 6.1 Sandbox Environment (Reuse Existing docker-compose)

**Existing 13-container topology:**

| Container | Purpose | Port |
|------|------|------|
| `tested-service` | PR branch image | 60021 (internal) / 80 (mapped) |
| `postgres` | Primary database | 5432 |
| `mongodb` | Document store | 27117 |
| `redis-single` / `redis-cluster` | Cache | 6379 / 6380-6385 |
| `memcached` | Cache | 11211 |
| `localstack` | AWS emulation (DynamoDB, S3, SQS, SNS, KMS, SSM, STS) | 4566 |
| `mountebank` | HTTP Mock/Stub | 25252 |
| `haproxy` | Traffic recording/replay | — |
| `coredns` | DNS resolution | 53 |

**Key configuration:**

```yaml
tested-service:
  image: 015110552125.dkr.ecr.ap-southeast-1.amazonaws.com/fprtckt-app:${PR_SHA}
  environment:
    SPRING_PROFILES_ACTIVE: stg,mockextclient,mocktrackingauth,disablexptracking
  healthcheck:
    test: curl --fail http://localhost:80/healthcheck
    interval: 3s
    retries: 10
  networks:
    test-network:
      ipv4_address: 192.168.201.x
```

**DB initialization:** Sqitch migrations + test data SQL → seed data populated automatically

### 6.2 GitHub Actions CI Integration

```yaml
name: AI E2E Test
on:
  pull_request:
    types: [opened, synchronize]
    paths: ['fpc-*/src/main/java/**']

jobs:
  ai-e2e:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      
      - name: Build PR image
        run: ./gradlew :fpc-fprtckt-springboot:jibDockerBuild \
             -Djib.to.image=fprtckt-app:pr-${{ github.sha }}
      
      - name: Start sandbox
        working-directory: service-test/service/fprtckt/test-infrastructure
        run: docker-compose up -d --wait
      
      - name: AI Planner
        run: |
          python ai_executor/planner.py \
            --pr ${{ github.event.pull_request.number }} \
            --repo ${{ github.repository }} \
            --seed-dir data/mountebank-mbdb/
      
      - name: Execute YAML spec
        run: python ai_executor/runner.py --spec output/test-plan.yaml
      
      - name: Post results to PR
        if: always()
        run: python ai_executor/reporter.py \
             --pr ${{ github.event.pull_request.number }}
      
      - name: Teardown (ephemeral — destroy after use)
        if: always()
        run: docker-compose down -v
```

### 6.3 Python Executor Core Logic

```python
def execute_spec(spec: dict) -> list[ScenarioResult]:
    results = []
    seeds = load_seeds(spec["seeds"])
    
    for scenario in spec["scenarios"]:
        # 1. Setup
        for step in scenario.get("setup", []):
            execute_setup(step)
        
        # 2. Execute steps with mutations
        for step in scenario["steps"]:
            if step["action"] == "call":
                seed_data = seeds[step["seed"]]
                mutated = apply_jsonpath_mutations(seed_data, step["mutations"])
                response = httpx.request(
                    method=step["method"],
                    url=f"http://tested-service:80{step['endpoint']}",
                    json=mutated
                )
            elif step["action"] == "replay":
                response = httpx.post(
                    f"http://tested-service:80{step['endpoint']}",
                    json=seeds[step["seed"]]
                )
        
        # 3. Evaluate assertions
        results.append(evaluate_assertions(scenario, response))
        
        # 4. Teardown
        for step in scenario.get("teardown", []):
            execute_teardown(step)
    
    return results
```

---

## 7. Phase 4：Failure Diagnosis and Feedback

> 📊 See [workflow-self-heal.drawio](diagrams/workflow-self-heal.drawio) for details

### 7.1 Failure Analysis Flow

| Step | Action | Description |
|------|------|------|
| 1 | Capture error | Failed scenario + actual request/response + error stack |
| 2 | Package context | Error Context = failed scenario + response + original spec |
| 3 | AI reflection | Determine the reason for failure |
| 4 | Classified handling | Take different actions based on the reason |

### 7.2 Failure Classification and Handling

| Classification | Decision Basis | Handling |
|------|----------|------|
| **A) Spec error** | Unreasonable mutation / incorrect expected assertion value | AI proposes a correction and marks `HEALED_PASS` (not equivalent to PASS) |
| **B) Real bug** | Code behavior clearly does not match PRD requirements | Mark FAIL → detailed report |
| **C) Environment issue** | timeout / dependency not started / connection refused | Mark INFRA_ISSUE → skip |

**Self-heal constraints:**

1. Scenarios healed by Self-heal are marked as `HEALED_PASS`, and must be displayed differently from normal `PASS` in the PR report.
2. The original failure information **must be preserved** in the report and cannot be overwritten.
3. AI may only modify mutations (input parameters); it **cannot automatically loosen or modify assertions** (expected results).
4. Assertion changes must be manually confirmed.
5. When used as a merge gate, `HEALED_PASS` is not equal to `PASS`; manual review is required before deciding whether to allow merge.
6. Self-heal may retry at most 2 times.

### 7.3 Self-Heal Prompt

```
The executor ran the following scenario, but the assertion failed:

## Failed Scenario
{scenario_yaml}

## Actual Request (after mutation)
{actual_request_json}

## Actual Response
{actual_response_json}

## Error Message
{error_message}

## Original PR Code Changes
{pr_diff_snippet}

Please classify:
A) Spec error (mutation/assertion unreasonable) → provide corrected scenario YAML
B) Real bug (behavior contradicts requirements) → explain why it is a bug
C) Infrastructure issue → explain the cause
```

---

## 8. Two Execution Modes

### 8.1 PR Mode — New Feature Validation

| Item | Description |
|------|------|
| **Trigger** | PR opened / synchronize |
| **Goal** | Validate whether new code satisfies PRD requirements and does not break old behavior |
| **Input** | PR diff + PRD + seed traffic |
| **Scenario types** | verify_requirement + regression |
| **Output** | PR comment report |
| **Spec lifecycle** | Ephemeral, not persisted (regenerated for each PR) |

### 8.2 Regression Mode — Continuous Protection for High-Frequency Paths

| Item | Description |
|------|------|
| **Trigger** | Scheduled (daily/weekly) or manual `@bot traffic-regression` |
| **Goal** | Validate that core high-frequency paths have not degraded |
| **Input** | Datadog APM Top N high-frequency traffic + latest staging service |
| **Scenario types** | regression (pure replay) + boundary (distribution edges) |
| **Output** | Lark group chat report / Dashboard |
| **Spec lifecycle** | Persisted to repo and version-managed (see 8.3) |

**Regression mode workflow:**

```
1. Datadog APM Analysis (7-day window)
   → Aggregate by endpoint: request volume, error rate, latency
   → Extract Top N high-frequency endpoints (e.g., /pricing/calculate 12.4K/day)
       ↓
2. Traffic Profiling
   → Analyze parameter distributions (which parameter combinations account for 80% of traffic)
   → Identify boundary values (frequency of extreme parameters)
   → Compare with existing test coverage → discover uncovered high-frequency paths
       ↓
3. AI Generates Regression Spec
   → Select representative seeds from real high-frequency combinations (no mutation needed)
   → Add boundary scenarios (parameters at distribution edges)
   → Assertions use snapshot baseline comparison
       ↓
4. Sandbox Execution
   → Deploy latest staging image (not PR branch)
   → Replay seeds → compare against baseline
       ↓
5. Diff Detection
   → Does the response differ from baseline?
   → Is the difference within ignore_paths (timestamp, encrypted, etc.)?
   → Real difference → report potential degradation
```

**Regression YAML Spec example:**

```yaml
meta:
  trigger: scheduled
  mode: regression
  service: fprtckt
  schedule: daily

seeds:
  - id: seed_calculate_top1
    source: datadog://traces/pricing-calculate?top=1
    description: "Top 1 high-frequency request pattern: OW domestic IDR adult"
  - id: seed_calculate_top2
    source: datadog://traces/pricing-calculate?top=2
    description: "Top 2: RT international USD family"

scenarios:
  - name: "Core path regression — OW domestic IDR"
    intent: regression
    steps:
      - action: replay
        seed: seed_calculate_top1
    assertions:
      - type: status
        expected: 200
      - type: snapshot
        baseline: s3://fpr-test-baselines/pricing-calculate/ow-dom-idr.json
        ignore_paths: [$.timestamp, $.traceId, $.encrypted]

  - name: "Core path regression — RT international USD"
    intent: regression
    steps:
      - action: replay
        seed: seed_calculate_top2
    assertions:
      - type: snapshot
        baseline: s3://fpr-test-baselines/pricing-calculate/rt-intl-usd.json
        ignore_paths: [$.timestamp, $.traceId]

  - name: "Boundary — minimum fare edge case"
    intent: boundary
    steps:
      - action: call
        seed: seed_calculate_top1
        mutations:
          - path: $.params[0].totalAgentFare.adultFare.value
            value: 1    # Lowest boundary of distribution
    assertions:
      - type: status
        expected: 200
      - type: jsonpath
        path: $.result[0].status
        not_expected: "ERROR"
```

**Baseline management:**

| Action | Timing | Storage |
|------|------|------|
| Create baseline | First successful run or manual approval | S3 `fpr-test-baselines/{endpoint}/{pattern}.json` |
| Update baseline | After Dev confirms the new response is correct | Overwrite old baseline |
| Diff tolerance | `ignore_paths` configuration | Timestamps, encrypted fields, traceId, etc. |

### 8.3 Spec Persistence Strategy

**Core idea**: Specs that pass in PR mode automatically become regression candidates, and after confirmation are promoted into persistent regression cases.

| | PR Mode (Generation) | Regression Mode (Execution) |
|---|---|---|
| **Spec source** | AI regenerates on every PR | Promoted from PR mode + periodically supplemented by AI |
| **Execution timing** | Executed immediately in PR CI | Every PR CI + scheduled jobs |
| **Storage location** | `output/test-plan.yaml` (temporary in CI) | `specs/regression/{service}/` directory (repo) |

**Spec promotion workflow:**

```
PR mode generates spec → execution passes
       ↓
Auto-create PR to append passing scenarios to specs/regression/
       ↓
Manual review (dedup, confirm business value) → merge
       ↓
All subsequent CI runs / scheduled jobs execute all regression specs
```

**Regression spec directory structure:**

```
specs/regression/
  ├── fprtckt/
  │   ├── pricing-calculate-core-paths.yaml     # High-frequency path replay
  │   ├── bundling-pricing-safeguard.yaml       # Promoted from PR #1596
  │   └── multi-currency-boundary.yaml          # Boundary values
  └── ...
```

**Spec update triggers:**

| Trigger | Action |
|----------|------|
| All PR specs pass | Automatically open a PR to promote them to regression (manual approval required) |
| Periodic (monthly) | AI analyzes Datadog Top N, discovers new high-frequency paths → adds candidate specs |
| API change | AI detects that endpoints covered by existing specs changed → suggests update |
| Continuous spec failure | Mark as stale and trigger AI reevaluation or manual handling |
| Manual | `@bot refresh-regression` on demand |

**Core principle**: Every scenario that passes PR validation is valuable regression protection and should accumulate over time. AI is responsible for generation and proposals, humans approve repository promotion, and CI continuously executes them.

---

## 9. PR Report Format

> The following shows the actual rendered effect in a PR comment:

---

### 🤖 AI E2E Test Report

**PR**: #1596 — Bundling Pricing Safeguard  
**Trigger**: PR code change + PRD requirement  
**Duration**: 45s (sandbox: 28s, execution: 12s, teardown: 5s)

#### Results: ✅ 4/5 passed, 🔄 1 healed

| # | Scenario | Intent | Result | Self-Heal |
|---|----------|--------|--------|-----------|
| 1 | Safeguard NORMAL — within threshold | verify_requirement | ✅ PASS | — |
| 2 | Safeguard WARNING — near threshold | verify_requirement | ✅ PASS | — |
| 3 | Safeguard FALLBACK — exceeds threshold | verify_requirement | 🔄 HEALED_PASS | 1 fix |
| 4 | Multi-currency config | verify_requirement | ✅ PASS | — |
| 5 | Regression — existing behavior | regression | ✅ PASS | — |

#### 🔄 Self-Heal Detail: Scenario 3
**Initial failure**: Expected `FALLBACK`, got `WARNING`  
**AI analysis**: `totalAgentFare=100` produced an 8.5% markup, which falls in the WARNING range  
**Fix**: Adjust fare to `50` → `percentage=17%` → trigger `FALLBACK` ✅

#### 📋 Requirement Traceability
| PRD AC | Scenario | Result |
|--------|----------|--------|
| markup normal within ±5% | Scenario 1 | ✅ |
| markup >10% fallback | Scenario 3 | ✅ (self-healed) |
| Multi-currency configuration | Scenario 4 | ✅ |

#### 🌱 Seed Traffic
- `calculateBundlingPricingBulk` — Mountebank imposter (captured on 2026-05-14)

#### 🔗 Call Chain Visualization

> Scenario 1: Safeguard NORMAL — within threshold

```
POST /api/pricing/calculateBundlingPricingBulk
  → BundlingPricingController.calculateBulk()
    → BundlingPricingCalcService.calculate()
      → BundlingPricingSafeguardServiceImpl.validate()  ← Modified in this PR
        → FeatureControlClient.getThreshold("bundling.safeguard.threshold")  [mock]
      → PricingEngineClient.getFare()  [mock]
    → ResponseBuilder.build()
```

> **Impact analysis**: The modified method `SafeguardServiceImpl.validate()` is called by all bundling pricing requests. 1 upstream entry point, 2 downstream dependencies (FeatureControl + PricingEngine).

---

---

## 10. Relationship with the Old POC

| Dimension | Old POC (`ai-test-gen-poc`) | New Platform |
|------|---|---|
| Trigger method | PM via Lark Bot | PR via GitHub Actions |
| AI output | Karate test code (`.feature`) | YAML Spec (declarative) |
| Data source | AI constructs from scratch | Real traffic seeds + targeted mutation |
| Execution method | Dev runs it manually after generation | Platform executes automatically + reports |
| Validation level | Single-service service test | API-level integration validation (traffic replay + mutation) |
| Relationship with IDE | Overlapping and competitive | Differentiated and complementary |

**Conclusion**: The Lark Bot interaction layer from the old POC can be retained as a manual trigger entry point (V2), but the core engine should be rewritten as traffic mutation + declarative orchestration.

---

## 11. Evolution Roadmap

### V1 — MVP (Single-Endpoint Technical Validation)

> **V1 Goal**: In PR CI, execute replay based on real seeds + a small number of deterministic mutations for one core endpoint, and generate a readable report to validate the feasibility of the solution.

| Task | Description | Dependency |
|------|------|------|
| Seed extraction | Extract seeds for `calculateBundlingPricingBulk` from the existing Mountebank `imposter.json` | None |
| Minimal YAML schema | Define the structure for `meta / seeds / scenarios / assertions` | None |
| Executor | Python HTTP executor: parse YAML → send requests → assert (support `status / jsonpath / schema`) | None |
| CI integration | GitHub Actions workflow, PR-triggered, sandbox start/destroy | docker-compose |
| PR Reporter | Leave a comment on the PR to show results | GitHub API |
| Initial Spec | Manually write 3–5 initial specs, or let AI generate and manually confirm | LLM API |

**V1 out of scope**: Self-heal, PRD parsing, Feign/Filter traffic capture, ECS ephemeral, multiple endpoints, automatic baseline update, blocking merge

**V1 success criteria:**

| Metric | Target |
|------|------|
| CI success rate over 20 consecutive runs | > 95% |
| Total PR CI duration | < 10 minutes |
| Effective regression detection | At least 1 found (real or manually injected) |
| False positive rate | < 20% |
| Sensitive data | No PII enters the LLM |
| Adoption willingness | QA/Dev are willing to continue using it |

### V2 — Intelligent Enhancements

| Task | Description |
|------|------|
| AI Planner automation | PR diff + seed → AI generates candidate YAML specs (executed after manual confirmation) |
| PRD parsing | Extract Lark URL from PR description → read requirement → inject into AI context |
| Failure diagnosis | After failure, AI analyzes the cause → classifies it (spec error / real bug / environment issue) → provides repair suggestions |
| Snapshot baseline | Automatically store successful responses as regression baselines |
| Feign Interceptor | Capture outbound downstream traffic from staging to S3, enriching mock seeds |
| **Regression mode** | Datadog APM analyzes Top N high-frequency paths → automatically generates regression specs → executes on schedule |
| Lark Bot trigger | Retain the old POC entry point for manually triggering a specific PR/requirement |

### V3 — At Scale

| Task | Description |
|------|------|
| Multi-service support | Configurable support for `fprbudgt` / `fpr-fprtool-backend`, etc. |
| ECS Ephemeral | Cloud sandbox supporting isolated concurrent PR execution |
| Automatic seed refresh | Periodically record new seeds from staging and eliminate stale data |
| Quality gate | Optional PR merge check (`HEALED_PASS` requires manual review) |
| Traffic diff | Automatically compare responses between new and old versions |
| **Regression coverage dashboard** | Show high-frequency path coverage, degradation trends, and uncovered gaps |

---

## 11.5 Review Feedback & Solutions (2026-05-15 Review Meeting)

### Issue 1: Assertion Uncertainty — Prod Rules/Data ≠ Test Environment

**Root cause**: Production traffic responses are based on prod's rule config / feature control / data state. Sandbox has different config, so the same input produces different output, causing mass assertion failures.

**Solution: Three-Layer Assertion Strategy**

| Layer | Type | Certainty | Example | Requires env alignment? |
|-------|------|-----------|---------|------------------------|
| **L1 Structural** | Status code + response schema | High | `status=200`, `has field safeguardStatus` | ❌ No |
| **L2 Logical** | Assert based on rules configured in setup phase | Medium-high | `safeguardStatus=FALLBACK` (because setup set threshold=5%) | ✅ Depends on setup |
| **L3 Behavioral consistency** | Compare against same-environment historical baseline | Medium | Snapshot diff (baseline from sandbox itself, NOT prod) | ❌ No |

**Key principle**: Baseline comes from the sandbox's own previous successful run, NOT from prod responses.

```yaml
assertions:
  # L1: Structural (high certainty, env-independent)
  - type: status
    expected: 200
  - type: schema
    path: $.result[0]
    required_fields: [safeguardStatus, bundlingMarkUpDown]
  
  # L2: Logical (depends on setup having aligned config)
  - type: jsonpath
    path: $.result[0].safeguardStatus
    expected: "FALLBACK"
    confidence: high
  
  # L3: Behavioral consistency (sandbox self-comparison)
  - type: snapshot
    baseline: sandbox-local
    ignore_paths: [$.timestamp, $.traceId]
```

### Issue 2: Environment Preparation — Ensuring Setup is Complete

**Root cause**: To route requests through specific logic branches, feature control switches, rule configs, and dependent data must all be in place.

**Solution: Add Environment Preparation Phase**

AI analyzes code branch conditions to automatically identify required setup:

| AI Capability | Analysis Method | Output |
|--------------|-----------------|--------|
| Identify feature control | Scan `if featureControl.isEnabled("xxx")` | setup step: enable feature |
| Identify rule dependencies | Scan `@ConditionalOnProperty` / rule engine refs | setup step: set rule config |
| Identify data dependencies | Scan DB queries / repository calls | setup step: seed data SQL |
| Verify setup success | Add verify step after each setup | health-check assertion |

**YAML Schema Extension (`environment_prep` field):**

```yaml
scenarios:
  - name: "Safeguard FALLBACK"
    
    environment_prep:
      # Step 1: Ensure feature control is enabled
      - action: ensure_config
        endpoint: /api/config/feature-control
        method: PUT
        payload:
          key: "bundling.safeguard.enabled"
          value: true
        verify:
          endpoint: /api/config/feature-control/bundling.safeguard.enabled
          expected: true
      
      # Step 2: Set threshold rule
      - action: ensure_config
        endpoint: /api/config/feature-control
        payload:
          key: "bundling.safeguard.threshold"
          value: { IDR: { markup: 5, discount: -5 } }
      
      # Step 3: Ensure dependent data exists
      - action: seed_data
        target: postgres
        sql: "INSERT INTO pricing_rule (...) VALUES (...) ON CONFLICT DO NOTHING"

    steps:
      - action: call
        ...
```

**What AI cannot solve automatically (requires human / semi-auto):**
- Complex chained data dependencies (e.g., must create booking before testing pricing)
- Third-party system state → use Mountebank mock

### Issue 3: Regression with New/Old Version Comparison — Shadow Testing

**Root cause**: Prod traffic replayed to staging differs due to config differences; new/old version comparison also shows diffs from new features.

**Solution: Shadow Comparison Mode**

Not prod vs staging, but **old-version vs new-version in the same sandbox**:

```
PR branch image (new)  ─┐
                        ├─→ Same sandbox, same config, same seed
Base branch image (old) ─┘
                        
Compare response diff → only diffs caused by code changes
```

**Implementation:**

```yaml
meta:
  mode: shadow_comparison
  images:
    new: fprtckt-app:pr-${PR_SHA}
    old: fprtckt-app:base-${BASE_SHA}

scenarios:
  - name: "Regression — core path unchanged"
    intent: regression
    steps:
      - action: replay_both
        seed: seed_calculate_top1
    assertions:
      - type: diff
        strategy: structural
        allowed_new_fields: true
        ignore_paths: [$.timestamp, $.version]
      - type: diff_threshold
        max_changed_fields: 3
        
      # Expected diffs (caused by new feature, not degradation)
      expected_diffs:
        - path: $.result[0].safeguardStatus
          reason: "New safeguard feature in this PR"
```

**Shadow Testing Workflow:**

```
1. Build two images: PR branch + base branch
2. Start sandbox, deploy old image → run seeds → record response (baseline)
3. Switch to new image → run same seeds → record response (candidate)
4. Diff comparison:
   - Identical → PASS (no degradation)
   - Diff within expected_diffs → PASS (expected change)
   - Diff outside expected → WARN / FAIL (potential degradation)
```

**Advantages:**
- No dependency on prod config alignment
- Old and new run in identical environment — diffs are 100% from code changes
- New feature diffs can be whitelisted

---

## 12. Technical Risks and Mitigations

| Risk | Severity | Mitigation |
|------|--------|----------|
| Unstable AI mutation quality | High | Failure diagnosis mechanism + YAML can be manually reviewed/edited + tiered assertion management |
| Seed traffic becomes stale | Medium | Periodic re-recording + versioning + expiration alerts + bind seeds to service versions |
| Slow sandbox startup | Low | Docker layer cache + parallel pull; V3 ECS pre-warming |
| Incomplete downstream mocks | Medium | CI defaults to strict mock mode (missing mocks report `MISSING_STUB`); manual trigger can enable proxy recording |
| Sensitive data leakage | High | Mask during capture + ephemeral sandbox destruction + S3 encryption + LLM input audit; see Section 14 |
| LLM invocation cost | Medium | Trigger per PR (not continuous), prompt caching, diff size limits, seed count limits |
| Self-heal hides real bugs | High | AI cannot modify assertions + `HEALED_PASS` is not equal to `PASS` + original failure retained |
| Sandbox resource contention under concurrency | Medium | V1 executes serially; V3 uses ECS ephemeral tasks for PR-level isolation |

---

## 13. Summary of Differentiated Capabilities

| Pain Point | Limitation of Traditional Solutions | Improvement in This Solution |
|------|-------------|-----------|
| Test data fabrication | Developers handwrite SQL/Mocks, which is time-consuming and error-prone | **Traffic mutation**: reuse real production traffic and only mutate requirement-related fields |
| HTTP body as a black box | Datadog does not capture bodies; forcing full packet capture has poor performance | **Application-layer Filter**: precisely intercept inbound requests with on-demand sampling |
| Test data conflicts | Multiple PRs stepping on each other in a shared environment → Flaky | **Ephemeral sandbox**: PR-level isolation, destroyed after execution |
| AI hallucination | Reads only the PRD and lacks real-data constraints | **Three-dimensional inputs**: PR diff + PRD + real seed traffic = strong constraints |
| Test code maintenance | Generated code requires ongoing maintenance | **Declarative YAML**: lowers maintenance cost, though seeds, baselines, and spec schema still require upkeep |

---

## 14. Security and Compliance Design

### 14.1 Data Masking

| Layer | Measures |
|------|------|
| **During capture** | PII field allowlist/blocklist filtering (name, phone number, email, ID number, credit card number) |
| **Header filtering** | Automatically remove sensitive headers such as Authorization, Cookie, and X-Auth-Token |
| **Storage encryption** | S3 server-side encryption (SSE-S3), with bucket policy restricting access |

### 14.2 LLM Data Security

| Risk Point | Control Measures |
|--------|----------|
| Whether request/response bodies enter the LLM | ✅ Seed data is masked before being passed to the LLM; large bodies send only schema + key fields |
| LLM vendor data retention | Use the company's internal GenAI Gateway (`genai.stg.tvlk-data.com`), following company data retention policy |
| Cross-border transfer | GenAI Gateway is in the SGP region; data does not leave the region |

### 14.3 Access Control and Audit

| Resource | Control |
|------|------|
| S3 test seeds | IAM Role limits read/write to CI runner + platform service accounts |
| S3 baselines | Writing requires PR approval (baseline updates follow the PR flow) |
| LLM prompt/response | Record audit logs (`trace_id` + timestamp + token usage) |
| Seed deletion | Expired seeds are automatically archived (90-day lifecycle policy); PII-related seeds support immediate manual deletion |

---

## 15. Integration with the Existing QA/CI Process

### 15.1 Execution Order

```
PR opened / synchronize
  │
  ├── 1. Existing Karate service tests (blocking, already in place)
  │
  ├── 2. AI traffic mutation integration tests (non-blocking, new)
  │       ├── PASS → Show results in PR comment
  │       ├── FAIL → PR comment report + notify stakeholders
  │       └── HEALED_PASS → PR comment with annotation, requires manual review
  │
  └── 3. Manual code review (already in place)
```

### 15.2 Failure Handling Workflow

| Result | Handling | Owner |
|------|------|--------|
| PASS | Auto-display, no action needed | — |
| FAIL (real bug) | PR author fixes the code | PR Author |
| FAIL (false positive) | Mark as false positive → feed back to the platform to improve prompts | PR Author + Platform |
| HEALED_PASS | PR author reviews the original failure and healing details, then judges whether it is reasonable | PR Author |
| INFRA_ISSUE | Platform team investigates sandbox stability | Platform |
| MISSING_STUB | Supplement Mountebank imposter data | PR Author / Platform |

### 15.3 Valuable Scenario Promotion

When AI-generated scenarios are confirmed to be valuable, they can be promoted into formal regression cases in the following ways:

1. Commit the YAML spec to the `specs/` directory for version management
2. Mark it as `pinned: true`, so regression mode includes it automatically later
3. Periodically review pinned specs and retire outdated scenarios

---

## 16. Seed and Baseline Lifecycle Management

### 16.1 Seed Management

| Action | Rule |
|------|------|
| Create | Automatically recorded in Phase 1A or manually collected from staging |
| Version binding | Seed filenames include capture date: `{endpoint}/{date}.jsonl` |
| Expiration policy | Seeds not updated for 90 days trigger alerts, prompting re-recording |
| Automatic refresh (V3) | Periodically record new seeds from staging and retire stale data |

### 16.2 Baseline Management

| Action | Rule |
|------|------|
| Create | Automatically stored after the first successful run, or manually approved |
| Update | Dev confirms the new response is correct → opens PR to update baseline → merged after code review |
| Rollback | Baselines are stored in S3 with historical versions retained (S3 versioning), and can be rolled back at any time |
| `ignore_paths` governance | Periodically review the ignore list to avoid gradually masking real diffs |
| Version binding | Baseline keys include the service version tag; re-establish baselines on major-version upgrades |

---

## 17. Ownership and Responsibilities

| Responsibility | Owner | Collaborators |
|------|-------|--------|
| Core platform development (Planner / Executor / Reporter) | Platform Team | — |
| Seed capture strategy & masking rules | Platform Team | Security |
| Sandbox maintenance (docker-compose / CI) | Platform Team | DevOps |
| Manual review of YAML Specs | PR Author | QA |
| Baseline approval | PR Author | QA |
| Flaky / INFRA_ISSUE triage | Platform Team | DevOps |
| False positive feedback & prompt tuning | Platform Team | PR Author |
| Security and compliance audit | Security Team | Platform Team |
| New service onboarding configuration | Service Owner | Platform Team |
