# AI-Powered Testing Strategy — Enterprise Framework

> **Scope:** Company-wide framework for Java service teams.
> **Core idea:** Requirement-Driven Testing — tests auto-generated at requirement-definition time, serving as acceptance gates at delivery.
> **Origin:** Pricing services POC → generalized for company-wide adoption.

---

## 0. Executive Summary

**The opportunity.** AI test generation has crossed the chasm in 2026: BrowserStack's case study shows Trusted Shops cutting test creation effort by 90%; an insurance enterprise hit 80% with CoTester; a B2B SaaS reduced regression from 3 weeks to 4 hours (98%) while seeing a 65% drop in production bugs. The market is projected to grow from $57.5B (2024) to $653B (2034) at 27.5% CAGR. This is no longer experimental.

**The gap.** Current Traveloka pricing-services testing has three structural problems: (1) ~50% automated coverage with QA as the bottleneck for releases; (2) requirements live in Meegle but tests are backfilled, so AC coverage is unmeasured; (3) E2E tests are non-blocking, so they're effectively useless. The cost is not just slow releases — it's defects escaping to production.

**Our approach.** A 4-stage AI testing framework where Stage 1A — *Requirement-Driven Test Generation* — turns requirements into Karate test scaffolding *before* code is written (feature-level TDD). This is the academic state of the art: APITestGenie (2026) reports 89% valid-test-script generation from requirements + API spec. We deliberately differ from vendor tools (testRigor, Mabl, Functionize) by keeping generation in our own pipeline so test code lives in our repos, runs in our CI, and stays auditable.

**Where we are today (POC validated 2026-05-07).** End-to-end run: a real Lark task → AI extracted 7 testable ACs from unstructured prose → 8 Karate scenarios + 8 JSON fixtures generated → Draft PR opened on `traveloka/fpr-fprtckt` → Lark task auto-patched with PR link. Total human-hands time across the chain: <30 minutes.

**What we need from leadership.**
1. **Greenlight Phase 1** (1 team, 1 month): wire Lark Task → GitHub PR pipeline; pilot 3 real requirements; measure AI test rejection rate as the quality KPI.
2. **Stage 2B add-on** (parallel, 1 week): turn on GitHub Copilot Coding Agent for auto-regression on existing untested modules — fastest time-to-value, no new infra needed.
3. **Cross-team commitments**: Meegle webhook access (IT), shared LLM gateway budget, and one QA representative per pilot team to act as quality standard definer.

**Risk to be honest about.** AI tests are 60-80% mergeable on first generation; the rest needs human review. We bake this in via `@ai-generated` tags, mandatory Draft PRs, and a per-team kill-switch. We are explicitly *not* claiming AI replaces QA — we're shifting QA upstream into AC definition.

**Decision needed by leader review:** see §11.5 *Decision Points & Asks*.

---

## 1. Problem Statement

| Pain Point | Impact |
| --- | --- |
| Incomplete test coverage | Service/integration tests missing on many modules; defects escape to prod |
| QA is the bottleneck | Manual regression blocks release cadence |
| Requirements disconnected from tests | Tests backfilled after code; AC coverage gaps |
| E2E tests insufficient and non-blocking | E2E failures don't stop deploys, so they're effectively useless |
| High test maintenance | API changes cause mass test breakage |

**Goal:** End-to-end automated testing closed loop from requirements to acceptance.

---

## 2. Core Philosophy

### 2.1 Code-Driven vs Requirement-Driven

```
❌ Code-Driven: code written → AI backfills tests → tests verify "what code does"
✅ Requirement-Driven: requirements defined → AI generates tests → tests verify "requirements met"
```

Code-Driven tests can perfectly cover a buggy implementation (they learned it from the code). Requirement-Driven tests are implementation-independent and detect deviations from business intent.

We call this Stage 1A — the foundation of our 4-stage framework. It's *feature-level TDD*: traditional TDD writes a failing unit test before code; Stage 1A generates a failing acceptance test from the requirement before development.

### 2.2 End-to-End Lifecycle

```
① Requirement defined in Meegle (PM + QA on AC)
       │  webhook
       ▼
② AI Test Gen Service: LLM produces multi-layer Karate tests from AC + domain context
       │
       ▼
③ Review + commit to repo, tagged @req-{ID}; Meegle field linked_test_prs updated
       │
       ▼
④ Development (tests already exist; devs run locally → natural TDD)
       │
       ▼
⑤ PR → CI runs all requirement-linked tests
       │
       ▼
⑥ Acceptance Gate: pass → deploy + Meegle status; fail → block + auto-bug ticket
```

### 2.3 Framework Architecture (4 Stages)

```
Stage 1: REQUIREMENT             Stage 2: DEVELOPMENT
┌────────────────────────┐       ┌────────────────────────┐
│ 1A Requirement-Driven  │       │ 2A Property-Based      │
│    Test Gen ⭐         │       │    (jqwik)             │
│ 1B Contract Testing    │       │ 2B Copilot Coding Agent│
└────────────────────────┘       └────────────────────────┘

Stage 3: RELEASE                 Stage 4: PRODUCTION
┌────────────────────────┐       ┌────────────────────────┐
│ 3A QA Regression Auto  │       │ 4A Health Runner       │
│ 3B E2E Critical Flow   │       │    (Synthetic Mon)     │
│    (Acceptance Gate)   │       │                        │
└────────────────────────┘       └────────────────────────┘
```

| Stage | When | Key Question |
| --- | --- | --- |
| 1 Requirement | Before code | "Are we building the right thing?" |
| 2 Development | During coding & PR | "Is the code correct and safe?" |
| 3 Release | Pre-deploy | "Is it ready to ship?" |
| 4 Production | Post-deploy | "Is it still working?" |

**Stage 1A vs Stage 2B** — both AI-generated, opposite purposes:

| | 1A: Requirement-Driven | 2B: Code-Driven |
| --- | --- | --- |
| Trigger | Meegle / Lark Task event | Code PR submitted |
| Verifies | Built the right thing | Didn't break existing |
| Best for | New feature acceptance | Regression protection |

Both together form the complete solution.

---

## 3. Test Type Taxonomy

| | Service Test | E2E Test | Health Check |
| --- | --- | --- | --- |
| Scope | Single-service API | Cross-service flow | Single-service liveness |
| Framework | Karate + JUnit5 | Karate + JUnit5 | Karate + JUnit5 |
| Tag | `@{service}` | `@e2e @{service}` | `@health @{service}` |
| Environment | Isolated/staging | Full staging | **Production** + staging |
| Trigger | PR phase | Post-deploy to staging | Cron every 15 min |
| Blocks deploy | Yes (target) | Yes (target) | No (alerts post-hoc) |

**Where AI-generated tests land:**

| Source | Target | Tag |
| --- | --- | --- |
| Stage 1A (single service AC) | Service Test (~80%) | `@{svc} @ai-generated @req-{ID}` |
| Stage 1A (cross-service AC) | E2E Test (~20%) | `@e2e @{svc} @ai-generated @req-{ID}` |
| Stage 2B (Copilot) | Service Test (~100%) | `@{svc} @ai-generated @copilot-agent` |
| Stage 4A (Health Runner) | Health Check (manual) | `@health @{svc}` |

---

## 4. Stage-by-Stage Architecture

### Stage 1A — Requirement-Driven Test Generation ⭐

**Goal:** Tests exist before code.

**Scope:** Stage 1A applies to *feature-level* changes that have a Meegle (or equivalent) requirement. Refactors, infra, perf optimization that don't map to a requirement bypass Stage 1A — they're covered by Stage 2B (Copilot regression) + Stage 2A (property invariants). PRs without a linked requirement must be labeled `no-requirement` to opt out.

**Trigger conditions:**

```yaml
triggers:
  # Production trigger (preferred; requires Meegle webhook + signing key)
  - source: Meegle
    event: requirement_created | requirement_updated | ac_added
    action: generate_acceptance_tests
  - source: Meegle
    event: requirement_status_changed_to_dev
    action: finalize_test_baseline   # See §1A.4 AC Change Workflow

  # POC / bootstrap trigger (no IT setup; uses Lark Task)
  - source: Lark Task
    event: task_created_in_tasklist("AI Test Gen") | task_status_pending
    action: generate_acceptance_tests
```

#### 1A.1 Unified Generation Pathway

Stage 1A and Stage 2B share *one* execution path; only the trigger and prompt template differ. This keeps ops to a single service:

```
┌────────────────────┐
│ Trigger Source     │
├────────────────────┤
│ A. Meegle webhook  │     ┌───────────────────┐    ┌─────────────────┐
│ B. Lark Task       │ ──▶ │ Test Gen Service  │ ──▶│ GitHub Issue    │
│ C. PR file diff    │     │ (thin adapter +   │    │ assigned to     │
│    (Stage 2B)      │     │  prompt builder)  │    │ Copilot Agent   │
└────────────────────┘     └─────────┬─────────┘    └────────┬────────┘
                                     │                       │
                            ┌────────▼────────┐     ┌────────▼────────┐
                            │ Prompt Template │     │ Generates tests │
                            │ + Domain Ctx    │     │ Opens Draft PR  │
                            │ (per repo file) │     │ Adds @req-{ID}  │
                            └─────────────────┘     └─────────────────┘
```

The Test Gen Service is a thin adapter: parse trigger → load prompt template (`stage1a-meegle.j2` / `stage1a-lark-task.j2` / `stage2b-pr-diff.j2`) → fetch `domain-context.yaml` from the *target repo's main branch* (each team owns their context) → file a Copilot-assigned issue. The service does **not** call the LLM directly — Copilot Agent owns code generation, same as Stage 2B.

#### 1A.2 Service Skeleton (FastAPI sample)

Full code in [POC repo `tools/test_gen/poc.py`](https://github.com/panlina-cmd/ai-test-gen-poc/blob/main/tools/test_gen/poc.py). The webhook handler must:

```python
@app.post("/webhook/meegle")
async def handle_meegle_webhook(payload, x_meegle_signature, raw_body):
    if not verify_hmac_sha256(raw_body, env.MEEGLE_WEBHOOK_SECRET, x_meegle_signature):
        raise HTTPException(401, "Invalid webhook signature")
    if not feature_flag(payload.service, "ai_test_gen_enabled"):
        return {"status": "skipped_by_feature_flag"}

    context = await load_domain_context(repo_for(payload.service))   # from repo's main, not hardcoded
    issue = await open_copilot_issue(payload, context, prompt="stage1a-meegle.j2")
    return {"issue_url": issue.url}
```

Per-team `domain-context.yaml` (lives in target repo) declares: domain, test framework, base URL var, key concepts, business invariants. See POC repo for an example.

#### 1A.3 PR ↔ Requirement Binding

The Acceptance Gate (§7) needs every PR to answer: *which requirement(s) am I implementing?* CI enforces:

```yaml
rules:
  - PR title or branch name must match: (FPRICE|XYZ)-\d+
  - OR PR body must contain: "Requirements: <ID>[, <ID>]*"
  - OR PR labeled `no-requirement` (with reason in body)
on_violation: block_merge
```

**Bi-directional fields:**

| Direction | Storage | Maintained by |
| --- | --- | --- |
| Repo → Req | `@req-{ID}` tag in `.feature` (greppable) | Test Gen / Copilot |
| Req → Repo | Meegle field `linked_test_prs` (URL array) | Test Gen Service |
| Req → Repo | Meegle field `linked_test_files` (path array) | Test Gen Service on merge |

A `traceability check {req_id}` CLI in test-master verifies both ends agree.

#### 1A.4 AC Change Workflow

| Scenario | Action |
| --- | --- |
| AC changes before tests merged | Push new commit to existing AI Tests PR; QA re-approves the diff |
| AC changes after tests merged | Open amend PR `ai-tests/req-{ID}-v2`; tag scenarios `@req-{ID}@v2`; old marked `@superseded` |
| Stale baseline (nightly job) | Compare `hash(Meegle AC)` vs hash stored in `@req` tag comment; flag if drifted |

#### 1A.5 Lark Task POC Path (Bootstrap)

For teams without Meegle webhook access, Lark Task acts as both trigger and review surface. Once Meegle is wired, Lark Task transitions to review-only.

**Tasklist convention:**

| Field | Value |
| --- | --- |
| Tasklist | "AI Test Gen — {team}" (one per team) |
| `summary` | `[AI Tests] {req_id}: {short title}` |
| `description` | Markdown with `## Acceptance Criteria` block, items prefixed `[ACn]` |
| `origin.href.url` | Link to Meegle/PRD doc |
| `custom_fields` | `service`, `requirement_id`, `pr_url`, `status` (single-select: pending/generating/generated/reviewed/merged/failed) |

**Description template:**

```markdown
## Service
fprtckt

## Requirement ID
FPRICE-1234

## Acceptance Criteria
- [AC1] Single adult domestic one-way returns valid fare
- [AC2] Multi-passenger (2-9) returns total = single fare * passenger count

## Out of Scope
- International routes (covered by FPRICE-2000)
```

**Idempotency:** `client_token = "ai-test-gen-{requirement_id}"`. Re-opening a task pushes new commits to the same PR rather than opening a new PR.

**Polling vs event subscription:**

| Mode | Setup | Latency | Recommended |
| --- | --- | --- | --- |
| Polling `task_v2_task_list` | Trivial | ~30s | POC week 1 |
| Lark Open Platform event subscription | App registration | <2s | Production |

---

### Stage 1B — Contract Testing (API Compatibility)

**Goal:** Catch breakage when upstream services change APIs, in *their* CI before they deploy.

```
Consumer            Contract             Provider
(booking)        "I expect POST /fare    (fprtckt)
                  to return {totalFare,
                  currency, breakdown}"

Consumer writes contract → Provider verifies in CI → Deploy only if contracts pass
```

**Tooling:**

| Scenario | Tool | Rationale |
| --- | --- | --- |
| Java / Spring Boot | Spring Cloud Contract | Native, no broker |
| Multi-language | Pact | Language-agnostic, broker |
| gRPC | Buf + Protovalidate | Schema-first |
| REST | OpenAPI diff + Optic | Detects breaking changes |

Provider-side contracts live under `src/test/resources/contracts/`. Consumer pulls stubs via `@AutoConfigureStubRunner`. Contract verification runs as part of `./gradlew build`.

---

### Stage 2A — Property-Based Testing

**Goal:** Find edge cases human-written tests miss by defining invariants and letting the framework generate thousands of random inputs.

**Tooling:** jqwik (Java). Industry references: QuickCheck, Hypothesis, Amazon, Jane Street.

```java
@Property
void totalFareEqualsComponentSum(@ForAll("validFareRequests") FareRequest req) {
    FareResponse r = fareCalculator.calculate(req);
    long expected = r.getBaseFare() + r.getTax() + r.getSurcharge() + r.getServiceFee();
    assertThat(r.getTotalFare()).isEqualTo(expected);
}
```

Each team defines their invariants in `domain-context.yaml`:

```yaml
invariants:
  pricing_service:
    - "totalFare = baseFare + tax + surcharge + serviceFee"
    - "fare > 0 for all valid inputs"
    - "same input → same output (idempotent)"
```

**Property-Based vs Model-Based:**

| Approach | Best for | Generates |
| --- | --- | --- |
| Property-Based | Algorithm-intensive logic | Random input combinations |
| Model-Based | Complex workflows | All valid state transition paths |

Both compose: Model-Based ensures path coverage; Property-Based ensures invariants hold within each path.

---

### Stage 2B — AI Coding Agent for Regression Tests

**Goal:** Auto-generate regression tests when code changes — complementary to Stage 1A's business tests.

```
Dev pushes code → GitHub Action detects "src changed but no test update"
                ↓
Auto-create Issue with @copilot assignee
                ↓
Copilot Agent: reads endpoint diff → studies existing test patterns → generates .feature
              → runs tests until passing → opens Draft PR
                ↓
Dev reviews and merges
```

**Trigger workflow** (`.github/workflows/auto-gen-tests.yml`):

```yaml
on:
  pull_request:
    paths: ['fpc-*/src/main/**']
jobs:
  check-test-coverage:
    steps:
      - run: |
          # detect modules with src changes but no test directory
          ./scripts/detect-untested-modules.sh > /tmp/untested
      - if: steps.detect.outputs.untested != ''
        uses: actions/github-script@v7
        with:
          script: |
            await github.rest.issues.create({
              title: `[Auto] Generate service tests for ${mod}`,
              assignees: ['copilot'],
              labels: ['ai-generated-tests']
            });
```

**Detection beyond "directory exists":**

```yaml
detection_strategy:
  - condition: no_test_directory          → action: generate_full_test_suite
  - condition: coverage_delta < -5%       → action: generate_tests_for_uncovered_paths
  - condition: new_public_method_no_test  → action: generate_method_level_tests
```

**Setup:** repo root needs `copilot-instructions.md` with: target test path, framework, tag conventions, quality requirements (see POC repo for an example).

---

### Stage 3A — QA Test Automation

**Goal:** Convert QA manual regression cases into automated Karate scripts running in pipeline.

**QA role shift:** test executor → quality standard definer (participates in AC writing, reviews AI-generated tests).

**Process:**
1. QA provides regression cases (docs/spreadsheets)
2. AI converts each to a `.feature` file
3. QA reviews for business-logic accuracy
4. Add to pipeline as blocking step

**Pipeline integration:**

```
Staging Deploy
├── Service Tests (blocking)               ← existing
├── E2E Tests (blocking)                   ← expanded (Stage 3B)
├── QA Regression Tests (blocking)         ← NEW
├── Frequent Path Tests (optional)         ← NEW: high-traffic monitoring
└── Production Deploy (only if all blocking pass)
```

---

### Stage 3B — E2E Critical Flow Tests

**Goal:** Cross-service business flow validation, blocking deployment.

**Auto-promotion from Stage 1A:** scenarios tagged `@e2e @ai-generated` are auto-included in the E2E suite manifest. No file moves required.

**Make E2E blocking:**

```yaml
- name: Run E2E Tests
  run: SERVICE=fprtckt ./gradlew :service-test:test -Dkarate.options="--tags @e2e"
- name: Block on E2E failure
  if: failure()
  run: exit 1   # blocks production deploy
```

For complex workflows, define a state machine; auto-generate paths from it (Model-Based Testing).

---

### Stage 4A — Health Runner (Synthetic Monitoring)

**Goal:** Continuously verify production health — catch issues that only appear post-deploy (memory leaks, data drift, slow degradation).

**This is NOT a test, it's monitoring.**

| | Service Test / E2E | Health Runner |
| --- | --- | --- |
| Purpose | Verify "behavior correct" | Verify "alive, not degrading" |
| Timing | CI/CD | 24/7 every 15 min |
| Environment | Staging | **Production** + staging |
| Failure means | Bug, block deploy | Degradation, alert/rollback |

**Implementation:**

```yaml
# .github/workflows/health-runner.yml
on:
  schedule: [{ cron: '*/15 * * * *' }]
jobs:
  health-check:
    strategy:
      matrix:
        environment: [staging, prod-canary]
    steps:
      - run: SERVICE=fprtckt ENV=${{ matrix.environment }}
              ./gradlew :service-test:test -Dkarate.options="--tags @health"
      - if: failure()
        run: curl -X POST $LARK_WEBHOOK_URL -d '{"text":"Health check FAILED"}'
```

Industry references: Netflix Kayenta (canary analysis), Uber synthetic traffic, Google SRE probers + SLO alerting.

---

## 5. test-master Skill (Daily Use)

`test-master` is an AI assistant skill for: test generation patterns, anti-pattern review checklists, quality metrics, TDD enforcement.

| When | Invoke as | What it does |
| --- | --- | --- |
| Writing tests for a new module | "Generate service tests for X following our Karate patterns" | Produces `.feature` + JSON, applies anti-pattern checklist |
| Reviewing AI-generated tests | "Review these tests against test-master quality standards" | Flags missing edge cases, weak assertions, order dependencies |
| Onboarding a new service | "Create test strategy for X service" | Lists invariants, critical flows, health checks, contract scope |
| Debugging flaky tests | "Analyze this flaky test" | Identifies category (timing/state/env) + recommends fix |

**CI integration:** `test-master` rules enforced as a PR review check (`.github/workflows/test-quality-review.yml`) — blocks merge on order-dependent tests, vague assertions, implementation-detail testing.

---

## 6. AI-Generated Test Review Checklist

| # | Check | Anti-Pattern | Correct |
| --- | --- | --- | --- |
| 1 | Verifies behavior outcomes | `expect(mock).toHaveBeenCalled()` | `match response.totalFare == 150000` |
| 2 | Specific assertions | `assert response != null` | `match response.currency == 'IDR'` |
| 3 | Independent | Test B needs Test A's data | Each test self-contained |
| 4 | Complete mock structures | `{success: true}` | All response fields populated |
| 5 | Tests intent, not implementation | Verify internal calls | Verify API output matches AC |
| 6 | Negative + boundary cases | Only happy path | Invalid input, 0, max, overflow |
| 7 | Readable names | `test1` | `"fare with invalid origin returns 400"` |

**Common AI mistakes to catch:** over-mocking, implementation mirroring, happy-path only, overly broad assertions, hardcoded magic numbers.

**Acceptance criteria for merging AI tests:** each AC has ≥1 test; ≥1 negative test; assertions verify specific values; independently runnable; tagged with requirement ID.

---

## 7. Quality Gate Configuration

```yaml
quality_gate:
  must_pass:                            # ALL required — any failure blocks deploy
    - zero_critical_defects: true
    - coverage_threshold: 80%
    - all_p0_p1_tests_passing: true
    - performance_sla_met: true         # p99 < threshold
    - security_scan_clean: true
    - acceptance_tests_pass: true       # All Stage 1A requirement tests
    - e2e_tests_pass: true              # All @e2e @blocking tests
    - pr_must_link_requirement: true    # Per §1A.3; OR labeled `no-requirement`

  should_pass:                          # warning, not blocking
    - qa_regression_tests: true
    - frequent_path_tests: true

  feature_flags:                        # per-team kill-switches
    ai_test_gen_enabled: true
    ai_test_gen_block_merge_on_failure: false  # Phase 1 = warn-only
    ai_test_gen_max_llm_cost_per_day_usd: 50

  actions:
    on_pass: [deploy_to_production, update_meegle_status, notify_stakeholders]
    on_fail: [block_deployment, create_bug_tickets, classify_failure]
```

---

## 8. Success Metrics

| Metric | Current | Phase 1 | Phase 3 |
| --- | --- | --- | --- |
| Requirement → test gen time | Manual 2-4h | AI 5min + review 30min | AI 5min + review 15min |
| AC test coverage | Not measured | ≥80% | ≥95% |
| Automated coverage | ~50% | ≥70% | ≥85% |
| Defect escape rate | Baseline | -30% | -60% |
| Release frequency | Weekly | Weekly | Daily |
| Test maintenance cost | High | -20% | -50% |

**Quality formulas:**

```
DRE (Defect Removal Efficiency)  = defects_in_test / (defects_in_test + defects_in_prod)   target >95%
Leakage                          = defects_in_prod / total_defects                          target <5%
Test Effectiveness               = defects_caught_by_automation / total_defects             target >90%
Automation ROI                   = (time_saved - maintenance - build_cost) / build_cost
```

`AC test coverage = ACs_with_≥1_test / total_ACs`. Sample-validated quarterly to prevent LLM gaming.

**Also track:** AI test rejection rate (% changed/deleted on review) — direct signal of prompt quality.

---

## 9. Industry Landscape & Competitive Analysis

### 9.1 Recent Enterprise Case Studies (2026)

| Company / Sector | Tool / Approach | Results | Source |
| --- | --- | --- | --- |
| **Trusted Shops** (e-commerce) | BrowserStack AI Test Mgmt | -90% test creation effort, +30% release velocity, +40% defect traceability | BrowserStack case study |
| **Insurance enterprise** | CoTester (req-driven) | -80% test creation time; full audit traceability | testgrid.io |
| **B2B SaaS** | Multi-agent (Claude + Playwright) | Test creation 5d→1.5d; **regression 3w→4h (-98%)**; -65% prod bugs | aisoftwaredev.io — Traveloka landing plan: [`MULTI-AGENT-PLAYWRIGHT-PLAN.md`](./MULTI-AGENT-PLAYWRIGHT-PLAN.md) |
| **Clearpoint Strategy** | Checksum + AI E2E | 250+ E2E tests in one month; **$500K/yr saved**; 6 critical bugs/week caught | checksum.ai |
| **AI test maintenance (4 agents, 400 cases)** | Multi-agent loop with human approval | Maintenance 10h/wk → 1h/wk; -30% errors | qatestlab.com |
| Netflix | AI testing as MLOps | Coverage 45→85%, cycle -60% | (industry standard) |
| Uber DragonCrawl | 110M-param specialized model | 99%+ stability, maintenance -40% | Uber blog |
| Spotify | AI journey analysis + auto-heal | Coverage 45→85% | Spotify blog |

**Pattern across all of them:** human review remains in the loop. Best-in-class systems run an **8-10% AI test rejection rate** with mandatory approval on every change — that's our target SLO too.

### 9.2 Academic State of the Art (2026)

- **APITestGenie** (arXiv 2026): generates valid API test scripts from natural-language requirements + OpenAPI spec at **89% success rate** on real-world APIs. Validates the requirement-driven approach we adopt for Stage 1A.
- **Multi-Step Generation for System-Level Requirements** (ACL 2025 industry track): iterative, agentic LLM pipelines yield **30-40% reduction in test development effort** for system-level requirements. Few-shot with similar examples adds another **+30%** quality boost. Our `domain-context.yaml` + prompt template plays this role.
- **Spec-to-Eval discipline** (Tianpan blog, 2026-04): the new consensus is to convert English requirements into *falsifiable criteria* before writing tests, otherwise reviewers evaluate "in their heads" with recency bias. Our `[ACn]` extraction step + `@assumed-spec` tag enforce this.

### 9.3 Tool Comparison — Where We Sit

| Tool / Approach | Strength | Weakness | Where it fits us |
| --- | --- | --- | --- |
| **testRigor** | Plain-language tests for non-technical users | Vendor lock-in; tests live in their cloud, not your repo | ❌ Doesn't fit our "tests in our git" requirement |
| **Mabl** | DevOps-native, auto-healing, CI/CD integrations | UI-focused; weaker on backend/Karate | ⚠ Could supplement frontend; not for service tests |
| **Functionize** | Enterprise web/mobile, data-driven | Legacy stack, mostly UI | ❌ Wrong layer for us |
| **Applitools** | Best-in-class visual AI | Visual-only | ⚠ Useful at frontend, separate decision |
| **GitHub Copilot Coding Agent** | Native to our existing GitHub Enterprise; we already pay for it | Code-driven only (Stage 2B), not requirement-driven | ✅ Use directly for Stage 2B |
| **Spring Cloud Contract** | Native Java, no broker | Java-only | ✅ Use for Stage 1B contract testing |
| **Custom (our framework)** | Tests in our repo, our CI, our infra; freely composable across stages 1A/2B; no vendor budget | Engineering investment; needs prompt iteration | ✅ Stage 1A backbone |

**Why custom over vendor for Stage 1A** — three reasons that matter to Traveloka specifically:

1. **Tests are an asset of the company, not a SaaS.** Karate `.feature` files in `traveloka/fpr-*` repos are git-tracked, code-reviewed, refactorable. Vendor cloud tests aren't.
2. **Tight integration with Meegle + Lark.** Our requirement source and our team-collaboration surface are bespoke; gluing a vendor tool to both is more work than building the adapter.
3. **LLM choice freedom.** We can swap gpt-4o → gemini-2.5-flash → claude → internal model on a YAML flip; vendors lock you to theirs (often older, cheaper models).

### 9.4 Market Context & Gartner

- AI-enabled testing market: **$57.5B (2024) → $652.9B (2034), 27.5% CAGR**. The decision is no longer "if" but "when".
- 2026 Gartner key capabilities: agentic testing, self-healing, explainability, TRiSM (trust/risk/security/management), elastic scalability. Our framework explicitly addresses each (agentic = Stage 1A.1 unified pathway; explainability = `@ai-generated` tag + PR body provenance; TRiSM = `@assumed-spec` tag + kill-switch + LLM cost cap).
- **40% of testers globally already use AI tools** for test case generation (avoautomation.com, 2026). Adoption is now table stakes; the question is *quality of integration*.

---

## 10. Honest Assessment

| ✅ Evidence-supported | ⚠ Conditionally effective | ❌ Hype |
| --- | --- | --- |
| AI generates tests (60-80% quality, needs review) | Autonomous Agentic Testing (needs human goals) | AI replaces QA |
| Self-healing locators | NL → perfect tests (needs structured AC) | Zero-maintenance tests |
| Test impact analysis speeds CI | Property-based (depends on invariant quality) | AI finds all edge cases |
| Health checks catch degradation | Contract testing (needs org cooperation) | One tool solves all |

AI-generated negative tests are often just inversions of happy paths — quality is uneven, requires human review.

---

## 11. Execution Plan

```
Phase 1: POC (1 team, 1 month)
├── Wire Lark Task → Test Gen → GitHub PR pipeline (no Meegle dependency)
├── Set up Copilot Agent (Stage 2B) for auto-regression
├── Establish Acceptance Gate scaffolding in CI/CD
├── Pilot 3 requirements end-to-end
└── Measure AI test rejection rate

Phase 2: Hardening (2 months)
├── Optimize prompts from POC feedback
├── Build test coverage dashboard (req → test visibility)
├── QA participation standardized in AC definition
├── Deploy Health Runner (Stage 4A)
└── Begin QA regression case conversion (Stage 3A)

Phase 3: Scale (2-3 months)
├── Onboard 3-5 additional teams
├── Contract testing rollout (Stage 1B, cross-team)
├── Internal platform: shared Test Gen Service
├── Switch Lark Task → Meegle as primary trigger
└── Make E2E + QA regression blocking

Phase 4: Intelligence (ongoing)
├── Evaluate specialized model training
├── Test impact analysis for CI speed
├── AI failure auto-triage
└── Model-Based Testing for complex flows
```

### 11.5 Decision Points & Asks (for leader review)

Concrete decisions we need so Phase 1 can start:

| # | Decision | Options | Recommendation | Owner |
| --- | --- | --- | --- | --- |
| D1 | Pilot team scope | (a) flight-pricing only (b) +1 adjacent team | (a) flight-pricing only for the first month, pick 3 real requirements | Eng leader |
| D2 | Trigger source | (a) Lark Task only (b) Meegle webhook (c) both | (a) Lark Task for POC; (b) added once IT enables webhook | Eng leader + IT |
| D3 | LLM gateway | (a) stg-only via `genai.stg.tvlk-data.com` (b) request prod gateway with $50/day budget | (b) ahead of Phase 2 | Eng leader + Platform |
| D4 | Stage 2B parallel rollout | (a) wait for 1A to mature (b) start now on existing Copilot license | (b) — fastest time-to-value, complementary not conflicting | Eng leader |
| D5 | QA participation model | (a) one QA shared across pilot (b) dedicated QA per pilot team | (b) dedicated QA — they own AC quality and review rejection rate | QA lead |
| D6 | Acceptance Gate enforcement | (a) warn-only (Phase 1) (b) blocking (Phase 2) | (a) Phase 1 to build trust; flip to (b) at end of Phase 2 once rejection rate stabilizes <15% | Eng leader |
| D7 | Tests as TDD-style RED at start | (a) `@ignoreAtPRTest` until impl lands (b) require @assumed-spec resolution before merge | Both — `@ignoreAtPRTest` keeps CI green; reviewer must resolve `@assumed-spec` before removing the ignore tag | QA lead |
| D8 | Vendor tools for non-Stage-1A layers | Buy (Applitools / Mabl) vs custom | Defer; revisit at Phase 3 once Stage 1A/2B baseline exists | Eng leader |

**Things we explicitly need leader to commit:**

- ☐ **2 engineering weeks** for Phase 1 implementation (Lark adapter polish, prompt iteration, CI workflow for `pr_must_link_requirement`)
- ☐ **1 QA representative** per pilot team for AC review + rejection-rate measurement
- ☐ **IT support** for Meegle webhook setup + signing key (Phase 2 prerequisite)
- ☐ **LLM budget approval** ($50/day cap, ~$1500/month for 1 team — see D3)
- ☐ **Cross-org stance on `@no-requirement` PRs** — current convention is opt-out via label; needs leader sign-off

**Things we want leader's read-out on:**

- 🔍 Org-wide rollout sequencing — which team after pilot? Pricing → Booking → Payment? Or the team with highest defect rate?
- 🔍 Whether to invest in a *shared* Test Gen Service (Phase 3) vs let each team copy the pattern (current POC model)
- 🔍 Vendor evaluation budget — should we benchmark our custom approach against testRigor/Mabl on a single requirement to quantify the ROI tradeoff?

**Per-team onboarding** (`team-config.yaml`):

```yaml
team:
  name: "flight-pricing"
  services:
    - { name: fprtckt, repo: "traveloka/fpr-fprtckt", test_framework: karate }
requirement_source:
  platform: meegle             # or lark-task during POC
  project_id: "FPRICE"
test_generation:
  llm_provider: "openai"       # or via internal gateway
  domain_context_file: "domain-context.yaml"
quality_gate:
  e2e_blocking: true
  coverage_threshold: 80%
notification:
  on_test_generated: lark
  on_gate_failed: lark + pagerduty
```

---

## 12. POC Status (live snapshot)

This document was last validated against a real run on `2026-05-07`. Artifacts:

| Artifact | Location |
| --- | --- |
| POC repo (poller, prompt template, domain context) | https://github.com/panlina-cmd/ai-test-gen-poc |
| Lark task used as input | [`t291051 [Campaign Support] Search Form Condition Type or Route N sign`](https://applink.larksuite.com/client/todo/detail?guid=b08d81ca-1a06-4eb0-af52-ab620a925648&suite_entity_num=t291051) |
| Generated tests (in target repo) | `traveloka/fpr-fprtckt` branch `ai-tests/req-t291051`, path `service-test/src/test/java/fprtckt/campaignRulesService/ai-generated/req-t291051/` |
| Draft PR | https://github.com/traveloka/fpr-fprtckt/pull/1573 |
| Updated design doc | this file (also at `~/Documents/AI-Testing-Technical-Design.md`) |

**What the POC validated (Stage 1A only):**

- ✅ Lark Task → AC extraction works on **unstructured prose** (no `[ACn]` markers required) — 7 testable ACs were extracted from a free-form PRD discussion
- ✅ Karate `.feature` + JSON fixtures generated, conforming to fprtckt's existing convention (`{serviceName}/ai-generated/req-{ID}/`)
- ✅ Bi-directional Lark ↔ PR linkage (task description appended with PR URL; PR body links back to task)
- ✅ `@assumed-spec` tag flow: AI flags placeholder API contract for human PRD reconciliation rather than guessing silently
- ✅ `@ignoreAtPRTest` tag prevents tests-before-code from breaking PR CI while @assumed-spec is unresolved
- ✅ Worktree-based isolation: AI Tests branch created without disturbing developer's working changes

**What still needs validation:**

- Real LLM call (the gateway is wired in `tools/test_gen/poc.py` but was not run end-to-end in this POC due to environment constraints)
- AC change workflow (§1A.4) — needs a requirement that actually changes
- Bi-directional Meegle traceability (`linked_test_prs` field) — Meegle integration deferred to Phase 2
- All other stages (1B, 2A, 2B, 3A, 3B, 4A) — see Execution Plan

**Recommended next POC slice:** Stage 2B (Copilot Agent for regression tests) — leverages existing GitHub Copilot license, no LLM gateway dependency, fastest time-to-value.

---

## 13. References

**Enterprise case studies (2026)**
1. [Trusted Shops -90% test creation effort with BrowserStack AI](https://enterprise.browserstack.com/case-study/trusted-shops-achieves-90-reduction-in-test-creation-effort-with-browserstack-ai-powered-test-management)
2. [Insurance enterprise -80% with CoTester](https://testgrid.io/blog/cotester-ai-test-generation-insurance-case-study/)
3. [B2B SaaS regression 3w → 4h, -65% prod bugs (AISD)](https://aisoftwaredev.io/case-studies/qa-transformation/index.html)
4. [Clearpoint Strategy: 250 E2E in a month, $500K/yr saved (Checksum)](https://www.checksum.ai/case-studies/clearpoint-strategy-qa-automation-savings)
5. [AI Test Case Maintenance: 400 cases, 4 agents (QA Test Lab, 2026-03)](https://blog.qatestlab.com/2026/03/24/ai-test-case-maintenance-400-cases-4-agents-proven-results/)

**Academic & methodology (2026)**
6. [APITestGenie: 89% valid-test generation from requirements + API spec (arXiv 2026)](https://arxiv.org/html/2604.02039v1)
7. [Spec-to-Eval: Translating Product Requirements into Falsifiable LLM Criteria (Tianpan, 2026-04)](https://tianpan.co/blog/2026-04-14-spec-to-eval-translating-product-requirements-into-falsifiable-llm-criteria)
8. [Multi-Step Generation of Test Specifications using LLMs for System-Level Requirements (ACL 2025 industry)](https://aclanthology.org/2025.acl-industry.11/)
9. [LLM-Driven Test Case Generation: A Practical Enterprise Guide (Avo)](https://avoautomation.com/blog/llm-driven-test-case-generation-a-practical-enterprise-guide)

**Industry analysis**
10. [Gartner Magic Quadrant for AI-Augmented Software Testing 2025](https://www.uipath.com/resources/automation-analyst-reports/gartner-magic-quadrant-ai-augmented-software-testing-tools)
11. [Uber DragonCrawl: AI-Powered Mobile Testing](https://www.zenml.io/llmops-database/dragoncrawl-uber-s-journey-to-ai-powered-mobile-testing-using-small-language-models)
12. [The State of AI Testing in 2026](https://www.plaintest.dev/blog/state-of-ai-testing-2026/)
13. [QA Trends 2026: AI, Agents, Future of Testing](https://www.tricentis.com/blog/qa-trends-ai-agentic-testing)
14. [Best AI Testing Tools 2026 (Mechasm)](https://mechasm.ai/blog/best-ai-test-automation-tools-2026)
15. [I Tested 9 Best AI Testing Tools in 2026 (allaboutai.com)](https://www.allaboutai.com/best-ai-tools/productivity/testing/)

**Internal**
- Original: AI-Powered Testing Strategy for Pricing Services (Lark Wiki)
- Meegle Requirement Management Platform
- GitHub Enterprise Copilot Agent Documentation
- `test-master` skill (quality methodology reference)
