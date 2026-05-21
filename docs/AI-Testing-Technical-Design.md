# AI-Powered Testing Strategy — Enterprise Framework

> **Scope:** Company-wide framework for Java service teams.
> **Core idea:** Requirement-Driven Testing — tests auto-generated at requirement-definition time, serving as acceptance gates at delivery.
> **Origin:** Pricing services POC → generalized for company-wide adoption.

---

## 0. Executive Summary

**The opportunity.** AI testing has reached **maturity in 2026** — adoption grew **340% in 2025**, and AI now writes **41% of all production code** (QASkills, 2026). Companies with AI testing report **40-60% faster release cycles** and measurable production-incident reduction (Plaintest, *State of AI Testing 2026*). Java + LLM market: $57.5B (2024) → $653B (2034), 27.5% CAGR.

**The risk we must engineer around.** Raw AI output is *not* trustworthy: AI-generated PRs contain **1.7× more issues** than human-written (10.83 vs 6.45 issues/PR, CodeRabbit), introduce **OWASP Top 10 vulnerabilities in 45% of cases** (Veracode), and **Java has the highest failure rate at >70%** — directly relevant to our shop. Therefore our framework is built around **Generate-and-Filter + verification** (Meta's pattern), not raw AI output.

**The gap.** Pricing services today: ~50% automated coverage, QA bottlenecks releases, requirements live in Meegle but tests are backfilled, E2E is non-blocking and effectively useless.

**Our approach.** A 4-stage × 2-path framework with **AI applied across all 8 sub-stages**, grounded in the open-source `test-master` quality skill plus our Karate/Java extensions. **Stage 1A — Requirement-Driven Test Generation** turns requirements into Karate scaffolding *before* code (feature-level TDD). Architecture follows Meta's TestGen-LLM pattern (FSE 2024): **Generate-and-Filter + mutation-guided iteration + prompt regression suite**. Meta's deployment hit **73% engineer acceptance** and improved 11.5% of all classes attempted — that's our north-star number.

**Build vs buy (Stage 1A only).** No vendor product solves req-driven acceptance-test gen for Karate. We use Diffblue/Copilot in their proper layers (3A/2B). Three reasons custom for 1A: tests as a git-tracked company asset (not vendor cloud), tight Meegle/Lark integration, LLM-provider flexibility.

**Operating model.** A single internal **Test Gen Service** (FastAPI) is the only thing we deploy. Each team adds 2 small files (`domain-context.yaml`, `copilot-instructions.md`) + 1 GitHub Actions workflow + a registry PR. Onboarding ≈ 4 hours per team. Tests, configs, CI all live in each team's repo.

**POC status (validated 2026-05-07).** Real Lark task → 7 testable ACs extracted from prose → 8 Karate scenarios + 8 JSON fixtures → Draft PR on `traveloka/fpr-fprtckt` → Lark task auto-patched. Total human-hands time: <30 minutes.

**Honest risk.** Raw AI tests are 60-80% mergeable; the rest needs human review. We bake this in via `@ai-generated` tags, mandatory Draft PRs, per-team kill-switch. We do **not** claim AI replaces QA — we shift QA upstream into AC definition.

**Asks of leadership** (full detail in §6.2): (1) greenlight Phase 1 (1 team, 1 month); (2) parallel Stage 2B turn-on (existing Copilot license); (3) cross-team commitments — Meegle webhook, LLM gateway budget, 1 QA per pilot.

---

## 1. Problem & Why Now

| Pain point | Impact today |
| --- | --- |
| Incomplete test coverage | Service/integration tests missing on many modules; defects escape to prod |
| QA is the bottleneck | Manual regression blocks release cadence |
| Requirements disconnected from tests | Tests backfilled after code; AC coverage unmeasured |
| E2E tests non-blocking | E2E failures don't stop deploys, so they're effectively useless |
| High test maintenance | API changes cause mass test breakage |

**Why now:** 2026 is the first year AI test gen has industrial-scale evidence — full case studies in §2 below; academic SOTA, tool comparison, and market context in Appendix C.

**Goal:** End-to-end automated testing closed loop from requirement → acceptance → production-discovered regression.

### 1.1 Industry maturity context (2024-2026)

The industry has moved through three distinct eras: **2024 was hype** (everyone demoing, few shipping); **2025 was adoption** — AI testing usage grew **+340%** as mid-size eng teams (20-100 devs) led the rollout; **2026 is maturity** — measurable outcomes (40-60% faster release cycles, lower production-incident rates) and a settled vocabulary of what works versus what was sales-deck fiction (Plaintest, *State of AI Testing 2026*).

**What didn't pan out.** "Self-healing" turned out to be mostly fallback selectors, not real intelligence; "zero-effort testing" still requires human judgment on coverage and AC quality; **AI did not replace QA** — the role shifted from "person who clicks" to "person ensuring AI tests the right things," which is exactly the upstream-into-AC-definition shift we are designing for.

**Where it's heading (Plaintest 2026 four trends ↔ our framework):**

| Industry trend (2026) | Where we address it |
| --- | --- |
| Agentic Testing (PR diff → targeted tests → results posted back) | Stage 2B Copilot Agent (already shipping in this design) |
| AI understands business context | `domain-context.yaml` per service (invariants, conventions, domain language) |
| Testing AI-generated applications | Stage 2B regression generation + differential thresholds for `@ai-generated` files (§5.2) |
| Shift-Left with AI | Stage 1A — tests generated at AC time, *before* code |

We are **already on the maturity-curve track**, not playing catch-up.

---

## 2. Industry Validation (2024-2026)

Before walking through our approach, here's what industry has actually shipped — we benchmark against these.

The two Meta deployments are the most-cited industrial-scale references for LLM test generation, both Java/Kotlin native — directly comparable to our Karate/Java context.

| Company / Sector | Tool / Approach | Results | Source |
| --- | --- | --- | --- |
| **Meta — TestGen-LLM** (Instagram, Facebook) | LLM + assured filtering | **73% engineer acceptance**; 25% increased coverage; 11.5% of all classes improved | [FSE 2024 / arXiv 2402.09171](https://arxiv.org/abs/2402.09171) |
| **Meta — ACH** (Android Kotlin) | Mutation-guided LLM gen | **10,795 Kotlin classes** processed; 73% acceptance | [arXiv 2501.12862](https://arxiv.org/html/2501.12862v1) |
| **Meta — TestGen-obs** | Observation-based gen (production) | 518 tests landed, 9.6M CI executions, **5,702 faults found** | [arXiv 2402.06111](https://arxiv.org/html/2402.06111v1) |
| **Trusted Shops** (e-commerce) | BrowserStack AI Test Mgmt | -90% test creation effort, +30% release velocity | [BrowserStack case study](https://enterprise.browserstack.com/case-study/trusted-shops-achieves-90-reduction-in-test-creation-effort-with-browserstack-ai-powered-test-management) |
| **Insurance enterprise** | CoTester | -80% test creation time; full audit traceability | [TestGrid case study](https://testgrid.io/blog/cotester-ai-test-generation-insurance-case-study/) |
| **B2B SaaS** | Multi-agent (Claude + Playwright) | Test creation 5d→1.5d; **regression 3w→4h (-98%)**; -65% prod bugs | [QA-transformation report](https://aisoftwaredev.io/case-studies/qa-transformation/index.html) |
| **Clearpoint Strategy** | Checksum + AI E2E | 250+ E2E in one month; **$500K/yr saved** | [Checksum case study](https://www.checksum.ai/case-studies/clearpoint-strategy-qa-automation-savings) |
| **Netflix / Spotify** | AI journey analysis + auto-heal | Coverage 45→85%; cycle -60% | [State of AI Testing 2026](https://www.plaintest.dev/blog/state-of-ai-testing-2026/) |
| **Uber DragonCrawl** | 110M-param specialized model | 99%+ stability; maintenance -40% | [ZenML LLMOps DB](https://www.zenml.io/llmops-database/dragoncrawl-uber-s-journey-to-ai-powered-mobile-testing-using-small-language-models) |
| **Industry-wide (2026)** | GitClear + Veracode + CodeRabbit aggregate | AI = 41% of prod code; 1.7× more issues per PR; 45% OWASP vuln introduction; **Java >70% security failure rate**; +340% adoption in 2025 | [QASkills 2026 Playbook](https://qaskills.sh/blog/testing-ai-generated-code-sdet-playbook) · [Plaintest State of AI Testing](https://www.plaintest.dev/blog/state-of-ai-testing-2026/) |

**Three universal patterns** across all enterprise deployments — plus one industry-wide signal — these are what our framework is architected to satisfy:

1. **Human-in-the-loop is mandatory.** No deployment runs autonomously. Best-in-class achieve 8-10% rejection rate; we target ≤15% in Phase 1.
2. **Generate-and-filter beats one-shot generation.** Meta filters down to ~25% of raw candidates. Our §1A.6 adopts this.
3. **Acceptance rate is *the* north-star metric.** Meta's 73% (both TestGen-LLM 2024 and ACH 2024-Q4) appears to be a stable best-in-class number; that's our Phase 2 target.
4. **Java needs hardening more than other stacks.** Veracode 2026: AI-generated Java fails security tests >70% of the time vs 38-45% for Python/JS/C#. Our SAST + dependency audit gates (§4.4 2B.x security hardening) are non-negotiable for our shop.

---

## 3. Approach

### 3.1 Code-Driven vs Requirement-Driven

```
❌ Code-Driven: code written → AI backfills tests → tests verify "what code does"
✅ Requirement-Driven: requirements defined → AI generates tests → tests verify "requirements met"
```

Code-Driven tests can perfectly cover a buggy implementation. Requirement-Driven tests are implementation-independent and detect deviations from business intent. Stage 1A is *feature-level TDD*: traditional TDD writes a failing unit test before code; Stage 1A generates failing acceptance tests from the requirement.

### 3.2 End-to-End Lifecycle (closed loop)

```
① Requirement defined in Meegle (PM + QA on AC)
       │  webhook
       ▼
② Test Gen Service (Stage 1A): LLM produces multi-layer Karate tests
       │
       ▼
③ Review + commit to repo, tagged @req-{ID}; Meegle linked_test_prs updated
       │
       ▼
④ Development (tests already exist; devs run locally → natural TDD)
       │  parallel: Stage 2A (property) + 2B (Copilot regression on PR)
       ▼
⑤ PR → CI runs requirement-linked tests + Stage 1B (contract verification)
       │
       ▼
⑥ Acceptance Gate (Stage 3): pass → deploy + Meegle status; fail → block + auto-bug
       │
       ▼
⑦ Production: Stage 4A health runner + Stage 4B AI scans logs/traces/SLO burns
       │
       └──▶ ⑧ Auto-bug + Draft PR with @prod-discovered Karate scenario
            └──▶ Loops back to ① (becomes a new requirement / regression)
```

The lifecycle is **closed-loop**: Stage 4B feeds prod failures back into the requirement layer, so the framework keeps learning.

### 3.3 Framework Architecture (4 stages × 2 paths = 8 sub-stages)

```
Stage 1: REQUIREMENT             Stage 2: DEVELOPMENT
┌────────────────────────┐       ┌────────────────────────┐
│ 1A Req-Driven Test Gen │       │ 2A Property-Based      │
│    ⭐ ★★★★             │       │    (jqwik)         ★★  │
│ 1B Contract Testing ★★ │       │ 2B Copilot Agent ★★★★  │
└────────────────────────┘       └────────────────────────┘

Stage 3: RELEASE                 Stage 4: PRODUCTION
┌────────────────────────┐       ┌────────────────────────┐
│ 3A QA Conversion ★★★★  │       │ 4A Health Runner       │
│ 3B E2E + AI healing    │       │    + classifier  ★★★   │
│    ★★★ (Accept Gate)   │       │ 4B Prod Obs → test ★★★ │
└────────────────────────┘       └────────────────────────┘

★★ = AI assists | ★★★ = AI decides + human approves | ★★★★ = AI primary actor
Full mechanism + automation-target matrix in Appendix A.
```

| Sub-stage | Role |
| --- | --- |
| **1A** | LLM produces Karate scenarios from AC + domain context |
| **1B** | LLM drafts SCC/Pact contracts from PR diff + breaking-change risk |
| **2A** | LLM translates `domain-context.yaml` invariants → jqwik `@Property` |
| **2B** | Copilot Coding Agent generates regression tests from PR diff |
| **3A** | LLM bulk-converts QA spreadsheets → Karate at corpus scale (largest legacy ROI) |
| **3B** | LLM stitches journey graphs, self-heals locators, classifies flakiness |
| **4A** | Cron canaries + LLM failure classifier + alert dedup + anomaly detection |
| **4B** | LLM scans prod logs/traces/customer reports → opens Draft PR with `@prod-discovered` |

**Three AI-generation roles, complementary not redundant** (1A + 2B + 4B):

| | 1A: Requirement-driven | 2B: Code-driven | 4B: Production-driven |
| --- | --- | --- | --- |
| Trigger | Meegle / Lark Task | PR submitted | Prod logs / SLO burns / customer reports |
| Verifies | Built the right thing | Didn't break existing | Reproduces real failures we missed |

### 3.4 Test Placement Summary

AI-generated tests land in three target buckets, all in the team's existing repo:

| Source | Lands in | Tags |
| --- | --- | --- |
| Stage 1A single-service AC | Service Test (~80%) | `@{svc} @ai-generated @req-{ID}` |
| Stage 1A cross-service AC | E2E Test (~20%) | `@e2e @{svc} @ai-generated @req-{ID}` |
| Stage 2B Copilot regression | Service Test (~100%) | `@{svc} @ai-generated @copilot-agent` |
| Stage 4A canary cron | Health Check | `@health @{svc}` |
| Stage 4B prod-discovered | Service Test (quarantined) | `@ai-generated @prod-discovered @from-incident-{ID}` |

All run on Karate + JUnit5. Service Tests block at PR phase; E2E blocks at deploy phase; Health Check is post-deploy alerting (non-blocking).

---

## 4. Stage-by-Stage Detail

> AI's role intensity (★ rating) and concrete AI mechanisms per sub-stage are tabulated in Appendix A. Each section below focuses on *how the stage actually runs*.

### 4.1 Stage 1A — Requirement-Driven Test Generation ⭐

**Goal:** Tests exist before code.

**Scope:** Feature-level changes that have a Meegle/PRD requirement. Refactors and infra changes bypass 1A and rely on 2A/2B; PRs without a linked requirement must carry `no-requirement` label.

**Triggers:** Meegle webhook (production) or Lark Task (POC bootstrap, no IT setup needed).

**1A.1 Unified pathway (shared with 2B).** Same Test Gen Service handles both — only trigger and prompt template differ. The service is a thin adapter: parse trigger → load `stage1a-*.j2` → fetch `domain-context.yaml` from target repo → file Copilot-assigned issue. The service does *not* call the LLM directly; Copilot Agent owns code generation.

**1A.2 Service skeleton (FastAPI sample).** Webhook handler verifies signature, checks the per-team feature flag, fetches `domain-context.yaml` from the target repo's `main`, and files a Copilot-assigned issue. Full source in [POC repo `tools/test_gen/poc.py`](https://github.com/panlina-cmd/ai-test-gen-poc/blob/main/tools/test_gen/poc.py).

```python
@app.post("/webhooks/meegle")
async def on_meegle_event(req: Request):
    body = await req.body()
    verify_hmac(body, req.headers["X-Meegle-Signature"])              # signature check
    event = json.loads(body)
    if not feature_flags.get(event["repo"], {}).get("ai_test_gen_enabled"):
        return {"skipped": "feature_flag_off"}
    ctx = github.fetch_file(event["repo"], "domain-context.yaml", ref="main")
    prompt = render("stage1a-acceptance-gen.j2", event=event, ctx=ctx)
    issue = github.create_issue(event["repo"],
                                title=f"[AI Tests] {event['req_id']}: {event['title']}",
                                body=prompt, assignees=["copilot"])
    return {"issue": issue.url}
# Full source: https://github.com/panlina-cmd/ai-test-gen-poc/blob/main/tools/test_gen/poc.py
```

**1A.3 PR ↔ Requirement binding.** CI enforces every PR answer "which requirement(s)?" via PR title (`(FPRICE|XYZ)-\d+`), PR body `Requirements: <ID>`, or `no-requirement` label. Bi-directional fields:

| Direction | Storage |
| --- | --- |
| Repo → Req | `@req-{ID}` tag in `.feature` (greppable) |
| Req → Repo | Meegle field `linked_test_prs` (URL array), `linked_test_files` (path array) |

**1A.4 AC change workflow.** AC changes before merge → push to existing PR. AC changes after merge → open `ai-tests/req-{ID}-v2`, tag scenarios `@req-{ID}@v2`, mark old `@superseded`. Nightly job hashes Meegle AC vs `@req` tag comment; flags drift.

**1A.5 Lark Task POC path.** For teams without Meegle webhook access. Tasklist `"AI Test Gen — {team}"`; task summary `[AI Tests] {req_id}: {title}`; description has `## Acceptance Criteria` block with `[ACn]` items. Idempotency via `client_token = ai-test-gen-{requirement_id}`. Once Meegle is wired, Lark transitions to review-only.

**1A.6 Generate-and-Filter + mutation-guided quality.** Adopted from Meta TestGen-LLM/ACH (the de facto industry pattern; see §2). Don't trust any single generation; generate many, filter strictly:

```
┌──────────────────────────────────────────────────────────┐
│ LLM (n=5 candidates, temp=0.7)                            │
└──────────────────────────┬───────────────────────────────┘
                           ▼
┌──────────────────────────────────────────────────────────┐
│ Filter 1 — structural validity                            │
│   Karate syntax · JSON paths · tags · AC mapping          │
└──────────────────────────┬───────────────────────────────┘
                           ▼  ~70% survive
┌──────────────────────────────────────────────────────────┐
│ Filter 2 — uniqueness + LLM-as-judge                      │
│   test-master anti-pattern rubric                         │
└──────────────────────────┬───────────────────────────────┘
                           ▼  ~50% survive
┌──────────────────────────────────────────────────────────┐
│ Filter 3 — coverage delta                                 │
│   FAILS pre-impl  OR  ADDS branch coverage post-impl      │
└──────────────────────────┬───────────────────────────────┘
                           ▼  ~25% survive (Meta's rate)
                       Draft PR
```

**Mutation-guided iteration (Phase 2).** Once impl lands and AI tests pass, run [PIT](https://pitest.org/) on `@ai-generated` scenarios. Surviving mutants feed back to LLM ("these mutations were not caught — generate scenarios that kill them"). Mutation-score targets: senior humans 78%, AI+human 74%, AI alone 58-62% — **our Phase 2 target ≥70%**. Mutation score replaces line coverage as primary KPI: 98% line coverage can still miss 25% of injected bugs.

**Prompt regression suite (Promptfoo/LangSmith pattern).** Every prompt edit gates through goldens at `tools/test_gen/prompts/eval/`. Checks: scenario count ±1 of expected, exact tag set, ≥1 negative per AC, tautological-assertion ratio <5%, cosine similarity to golden ≥0.85. Below threshold → prompt PR blocked.

**`@assumed-spec` tag.** When AI must guess unspecified API behavior (e.g. error code on missing field), it tags the assumption with `@assumed-spec` rather than guessing silently. Reviewer must resolve before removing the tag. This is our explicit honesty mechanism for unknown specs.

> Service skeleton + prompt templates: see [POC repo `tools/test_gen/`](https://github.com/panlina-cmd/ai-test-gen-poc/tree/main/tools/test_gen).

### 4.2 Stage 1B — Contract Testing

**Goal:** Catch upstream API breakage in *their* CI before they deploy.

**Tooling:** Spring Cloud Contract (Java native, no broker), Pact (multi-language), Buf+Protovalidate (gRPC), OpenAPI diff (REST). Provider-side contracts in `src/test/resources/contracts/`; verification runs in `./gradlew build`.

**1B.1 AI augmentation.** Contract testing historically fails at adoption because writing contracts is friction-heavy. AI removes the friction:

| Trigger | AI mechanism | Output |
| --- | --- | --- |
| Provider PR touches `@RestController` | LLM diffs response shape → drafts SCC `Contract` Groovy DSL | PR comment with proposed contract |
| Consumer PR touches `@FeignClient` | LLM extracts assumed shape → checks against published contracts | Draft consumer contract + Lark to provider team |
| Nightly | LLM compares prod traffic samples to declared contracts | Drift report |
| Per-PR | LLM scores diff: 0 (additive) / 1 (deprecating) / 2 (breaking) | CI status check, auto-label `breaking-change` |

AI surfaces; humans approve cross-team contracts. Plug points: `stage1b-contract-draft.j2`, `stage1b-risk-classify.j2`. Internal estimate: contract authorship 2h → 10min.

### 4.3 Stage 2A — Property-Based Testing

**Goal:** Find edge cases human-written tests miss by defining invariants and generating thousands of random inputs.

**Tooling:** jqwik (Java). Each team's `domain-context.yaml` declares invariants like `"totalFare = baseFare + tax + surcharge + serviceFee"`.

**2A.1 AI augmentation.** Hard part of property testing is *defining the right invariants and generators* — most teams write 3 trivial properties and stop. AI fixes both ends:

| Step | AI mechanism |
| --- | --- |
| **Invariant translation** | LLM reads `domain-context.yaml` invariants (English) → emits jqwik `@Property` Java code with `@ForAll` parameters |
| **Implicit invariant mining** | LLM reads existing service tests + prod traffic → suggests *new* invariants holding across all observed traffic |
| **Generator distribution synthesis** | LLM derives realistic value distributions from JSON fixtures (lognormal fares, weighted routes) → `@Provide` methods |
| **Edge-case attack list** | LLM produces numbered edge-case list per invariant → `@From("attackInputs")` parameter sets |

`domain-context.yaml` declares the invariants in plain English:

```yaml
invariants:
  pricing_service:
    - "totalFare = baseFare + tax + surcharge + serviceFee"
    - "fare > 0 for all valid inputs"
    - "same input → same output (idempotent)"
```

The LLM emits a corresponding jqwik `@Property` test, tagged for traceability:

```java
@Property
@Tag("@fprtckt") @Tag("@ai-generated") @Tag("@stage-2a")
void totalFareEqualsComponentSum(@ForAll("realisticFares") FareRequest req) {
    FareResponse r = fareCalculator.calculate(req);
    assertThat(r.getTotalFare())
        .isEqualTo(r.getBaseFare() + r.getTax() + r.getSurcharge() + r.getServiceFee());
}
```

Invariants are now **versioned source of truth** in `domain-context.yaml`, not buried in test code. Same Generate-and-Filter pipeline (§1A.6). Plug point: `stage2a-property-gen.j2`.

### 4.4 Stage 2B — Copilot Coding Agent for Regression

**Goal:** Auto-generate regression tests when code changes — complementary to 1A's business tests.

**Flow:** Dev pushes code → Action detects "src changed but no test update" → auto-creates Issue with `@copilot` assignee → Copilot reads diff + existing test patterns → generates `.feature` → opens Draft PR.

**Detection beyond "directory exists":**

| Condition | Action |
| --- | --- |
| `no_test_directory` | generate full test suite |
| `coverage_delta < -5%` | generate tests for uncovered paths |
| `new_public_method_no_test` | generate method-level tests |

```yaml
# .github/workflows/auto-gen-tests.yml
on:
  pull_request:
    paths: ['src/main/**']
jobs:
  detect-and-gen:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - id: detect
        run: ./scripts/detect-untested-modules.sh > untested.json
      - if: steps.detect.outputs.has_untested == 'true'
        uses: actions/github-script@v7
        with:
          script: |
            github.rest.issues.create({ ...context.repo,
              title: `[Copilot] Regression tests for PR #${context.payload.pull_request.number}`,
              body: require('fs').readFileSync('untested.json','utf8'),
              assignees: ['copilot'], labels: ['ai-generated','stage-2b'] });
```

**Setup:** repo root needs `copilot-instructions.md` enumerating tag conventions + the 7-mode anti-pattern rubric (see §5.1). Stage 2B uses existing GitHub Copilot license — fastest time-to-value, no new infra.

**2B.x Security hardening for AI-generated code.** Java has the worst AI-security failure rate of any major language (>70%, Veracode 2026). For our shop this layer is mandatory, not optional. Every PR that touches `@ai-generated` files runs through SAST + dependency audit + secret scanning before merge:

```yaml
# .github/workflows/ai-security-gate.yml (excerpt)
jobs:
  sast:
    steps:
      - uses: returntocorp/semgrep-action@v1
        with:
          config: >-
            p/owasp-top-ten
            p/java
            p/secrets
  dep-audit:
    steps:
      - run: ./gradlew dependencyCheckAnalyze
            -Dorg.owasp.dependencycheck.failBuildOnCVSS=7
  secret-scan:
    steps:
      - uses: gitleaks/gitleaks-action@v2
```

Failure on any of `sast`, `dep-audit`, or `secret-scan` blocks the merge. Aligns with the **"Harden" step** of the Vibe-then-Verify pattern (Generate → Validate → Test → Harden) from the QASkills 2026 Playbook.

### 4.5 Stage 3A — QA Test Automation (largest AI ROI layer)

**Goal:** Convert the *legacy* QA corpus (Confluence/spreadsheets/Lark Docs accumulated over years) into automated Karate scripts.

**Why this is the biggest AI opportunity:** Stage 1A handles new requirements going forward. Stage 3A handles the backlog — typically 500-2000 manual cases per service. This is exactly the workload Meta TestGen-LLM proved at scale.

**3A.1 Conversion pipeline (4-stage AI assembly line):**

```
QA corpus (Confluence / Spreadsheet / Lark Docs)
        │
        ▼
┌──────────────────────────────────────────────────────────┐
│ Stage A — INGEST                                          │
│   Crawler reads source docs → JSON case spec              │
│   AI: structure-aware parser (handles tables, screenshots)│
└────────────────────────┬─────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────────────┐
│ Stage B — CLASSIFY                                        │
│   LLM tags each case as:                                  │
│     • convertible    → Stage C                            │
│     • duplicate      → links to existing scenario         │
│     • obsolete       → marks for QA archive               │
│     • needs-rewrite  → blocks on AC clarification         │
└────────────────────────┬─────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────────────┐
│ Stage C — CONVERT  (Generate-and-Filter, §4.1.6)          │
│   N candidate Karate scenarios per case                   │
│   Filter: validity + uniqueness vs corpus                 │
└────────────────────────┬─────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────────────┐
│ Stage D — REVIEW (batch UI for QA)                        │
│   One PR per N cases (e.g. 50/PR)                         │
│   Side-by-side: original case ↔ Karate scenario           │
│   QA approves / rewrites / rejects                        │
│   `test-master` rubric scores each conversion             │
└──────────────────────────────────────────────────────────┘
```

**3A.2 Tagging:**

| Source | Tag | Path |
| --- | --- | --- |
| Confluence regression | `@qa-regression @ai-converted @qa-{caseId}` | `service-test/.../qa-converted/{module}/` |
| Spreadsheet smoke | `@smoke @ai-converted` | `service-test/.../qa-converted/smoke/` |
| High-traffic prod path | `@frequent-path @ai-mined` | `service-test/.../qa-converted/frequent/` |

**3A.3 Capacity (real numbers).** ~300 cases/day LLM throughput, ~70% acceptance target, ~2 weeks per service corpus, ~$200 LLM + 80h QA review per service. **Largest single defensible ROI claim**: multi-month manual conversion → 2-week AI-assisted conversion.

**QA role shift:** test executor → quality standard definer. Plug points: `stage3a-classify.j2`, `stage3a-convert.j2`.

### 4.6 Stage 3B — E2E Critical Flow

**Goal:** Cross-service business flow validation, blocking deployment.

**Auto-promotion from 1A:** scenarios tagged `@e2e @ai-generated` are auto-included in the E2E suite manifest — no file moves required.

**Make E2E blocking:** in CI, `--tags @e2e` failures → `exit 1` → blocks production deploy.

**3B.1 AI augmentation** — three pain points, three AI fixes:

| Pain | AI mechanism |
| --- | --- |
| **Coverage gaps** | LLM walks `@e2e` scenarios → builds journey graph → identifies under-covered transitions |
| **Brittleness from schema drift** | LLM correlates Stage 1B contract changes + recent E2E failures → opens self-heal PR with `@ai-healed` |
| **Flakiness classification** | LLM classifies failure as `flaky-timing / flaky-data / real-regression / infra` from logs + 7-day trend |
| **Journey from Stage 4B prod traffic** | LLM analyzes (sanitized) prod traces → top 20 actual user journeys → corresponding E2E suite |

Industry validation: Spotify, Netflix, Mabl, testRigor all do journey-graph + self-healing. We replicate at the service-test layer rather than buying a UI tool. Plug points: `stage3b-journey-stitch.j2`, `stage3b-self-heal.j2`, `stage3b-flake-classify.j2`.

### 4.7 Stage 4A — Health Runner (Synthetic Monitoring)

**Goal:** Continuous prod health verification — catch what only appears post-deploy (memory leaks, data drift, slow degradation). **This is monitoring, not testing.**

| | Service/E2E Test | Health Runner |
| --- | --- | --- |
| Timing | CI/CD | 24/7 every 15 min |
| Environment | Staging | **Production** + staging |
| Failure means | Bug → block deploy | Degradation → alert/rollback |

**Implementation:** GitHub Actions cron (`*/15 * * * *`) running `--tags @health` against canaries. References: Netflix Kayenta, Uber synthetic, Google SRE probers.

```yaml
# .github/workflows/health-runner.yml
on:
  schedule: [{ cron: '*/15 * * * *' }]
jobs:
  health-check:
    strategy:
      matrix:
        environment: [staging, prod-canary]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: SERVICE=fprtckt ENV=${{ matrix.environment }}
              ./gradlew :service-test:test -Dkarate.options="--tags @health"
      - if: failure()
        run: curl -X POST $LARK_WEBHOOK_URL -H 'Content-Type: application/json'
                  -d '{"text":"Health check FAILED on ${{ matrix.environment }} — run ${{ github.run_id }}"}'
```

**4A.1 AI augmentation** — the cron is 30 lines; the *intelligence* makes 4A useful instead of alert-fatigue:

| Mechanism | What AI does |
| --- | --- |
| **Failure classifier** | Categorizes per `qa-methodology.md` 5-Whys: `flaky-* / real-regression / infra / unknown` + confidence |
| **Alert deduplicator** | Groups simultaneous failures by root-cause hypothesis (one alert instead of 17) |
| **Anomaly detection** | Today's pass/fail vs 7-day baseline; flags p99 +30% before threshold breach |
| **Hypothesis drafting** | Correlates failure timing with deploys/config/traffic → 5-Whys starter for on-call |
| **Auto-quarantine** | After 3 flaky classifications in 24h, opens `@quarantined-flaky` Issue; un-quarantine requires evidence |

What stays human: root-cause confirmation, rollback decision, P0/P1 prioritization. Plug points: `stage4a-classify.j2`, `stage4a-anomaly.j2`.

### 4.8 Stage 4B — Production Observability → Test Feedback Loop

**Goal:** Close the loop. 1A generates from *requirements*; 4B generates from *what production actually does* — turning real bugs and real traffic into permanent regression suites.

**Why separate from 4A:** 4A monitors known health probes on a schedule. 4B mines unknown unknowns — production logs, error budget burns, traces, customer-reported bugs.

**Pipeline:** AI scanner runs hourly over Datadog clusters / Sentry releases / SLO burns / Lark `@{service}` complaints → reproduces request shape from trace (PII redacted) → classifies `regression-of-known-AC / new-edge-case / infra` → opens auto-bug ticket + Draft PR with `@ai-generated @prod-discovered @from-incident-{ID}` Karate scenario.

**Anti-pollution guardrail:** `@prod-discovered` tests are **quarantined for human review** before joining the main suite — they don't auto-run as blocking. The `test-master` anti-pattern rubric (§5.1) gates merge.

**Critical:** this is the only stage where AI generation runs **autonomously without an upstream human trigger** — making the kill-switch (`feature_flags.stage_4b_enabled`) especially important. Per-team opt-in; explicit Phase 4 rollout.

Industry validation: GitHub Copilot Cloud Agent's "auto-fix from production error" (2026-Q1 GA), Sentry AI Issue Prioritization, Datadog Watchdog. We replicate at the test-suite layer instead of the alert layer.

---

## 5. Quality Discipline

### 5.1 Review Checklist

We use a unified anti-pattern rubric: `test-master`'s canonical 5 (open-source, validated since 2024) + 2 newer modes from 2026 LLM-test studies. Both must be screened.

> **`test-master`** is an open-source [Claude Skill](https://jeffallan.github.io/claude-skills/skills/quality/test-master/) (Jeff Allan, MIT, installed at `~/.github/skills/test-master/`) — markdown reference (not a service) shipping TDD Iron Laws, anti-patterns, QA methodology, and quality-metric formulas. We load sections of it into LLM prompts at every sub-stage scoring ★★+ (Appendix A details where).

| # | Failure mode | Source | Frequency in raw AI |
| --- | --- | --- | --- |
| TM1 | Testing mock behavior (`expect(mock).toHaveBeenCalled()` without verifying output) | test-master | — |
| TM2 | Test-only methods in production (`_resetForTesting()`) | test-master | — |
| TM3 | Mocking without understanding (over-mocking) | test-master | — |
| TM4 | Incomplete mocks (`{success: true}` only; prod crashes on missing fields) | test-master | — |
| TM5 | Tests as afterthought ("we'll add tests later") | test-master | — |
| F1 | **Test describes code instead of requirement** (refactor breaks it) | 2026 LLM-test studies | ~55% |
| F2 | **Happy-path only — no negatives or boundaries** | 2026 LLM-test studies | ~41% |

**Review checklist (8 mandatory checks for merging AI tests):**

| # | Check | Anti-pattern | Correct |
| --- | --- | --- | --- |
| 1 | Verifies behavior outcomes | `expect(mock).toHaveBeenCalled()` | `match response.totalFare == 150000` |
| 2 | Specific assertions (no truthy-only) | `assert response != null` | `match response.currency == 'IDR'` |
| 3 | Independent (no test-order coupling) | Test B needs Test A's data | Each test self-contained |
| 4 | Complete mock structures | `{success: true}` | All response fields populated |
| 5 | Tests intent, not implementation | Verify internal calls | Verify API output matches AC |
| 6 | Negative + boundary cases | Only happy path | Invalid input, 0, max, overflow |
| 7 | Readable names | `test1` | `"fare with invalid origin returns 400"` |
| 8 | No test-only prod methods | `_resetForTesting()` in prod class | Use fresh test instances |

**Acceptance criteria for merging AI tests:** each AC has ≥1 test; ≥1 negative test; assertions verify specific values; independently runnable; tagged with requirement ID; passes the TM1-TM5 + F1-F2 screen.

### 5.2 Quality Gate

The Quality Gate is **how we operationalize merge/deploy/alert decisions across the lifecycle**. It runs at three distinct phases — each with different rules, owners, and consequences.

#### 5.2.1 When does each rule run

| Phase | Trigger | What's checked | Latency budget |
| --- | --- | --- | --- |
| **PR phase** (per push) | GitHub PR open/update | `pr_must_link_requirement`, all `@req-{ID}` Stage 1A tests, Stage 2B Copilot regression, Stage 1B contract verification, anti-pattern lint, prompt-regression similarity | <15 min (Karate unit/service); CI must stay fast for dev velocity |
| **Deploy phase** (pre-prod) | merge to main / release branch | All blocking tags: `@e2e`, `@blocking`, Stage 3A QA-converted regression, security scan, performance SLA, mutation score (Phase 2+) | <30 min |
| **Health-runner phase** (post-deploy) | cron `*/15 * * * *` | `@health` canaries against prod + staging; AI failure classifier + dedup + anomaly detection (Stage 4A) | non-blocking; alert-only |

Stage 4B runs continuously on prod telemetry (hourly) and produces *quarantined* `@prod-discovered` PRs — these enter the **PR phase** of the next cycle once a human approves them out of quarantine.

#### 5.2.2 Who configures what

| Setting | Owner | Where it lives |
| --- | --- | --- |
| Coverage / mutation thresholds | **QA lead** | `team-config.yaml` `quality_gate:` block |
| Acceptance Gate enforcement (warn vs block) | **QA lead** | `team-config.yaml` `quality_gate.e2e_blocking` |
| Per-team kill-switch + LLM cost cap | **Eng leader** | `team-config.yaml` `feature_flags:` block (registry PR) |
| Generate-and-Filter parameters (n candidates, filter passes) | **Platform team** | Test Gen Service global config; per-team overrides via `ai_test_quality:` |
| `pr_must_link_requirement` enforcement | **Tech lead** | repo's CI workflow |
| `@no-requirement` opt-out criteria | **Eng leader** | org policy doc |
| Prompt regression goldens | **Platform team** | Test Gen Service `prompts/eval/` |
| Mutation score target per service | **Tech lead + QA** | `team-config.yaml` `mutation_score_target` |

Pattern: **Eng leader sets policy and budgets; QA sets quality thresholds; Tech lead sets repo-local enforcement; Platform team owns shared infra.**

#### 5.2.3 What it blocks on failure

| Failure | Blocks | Recovery |
| --- | --- | --- |
| `pr_must_link_requirement` violated | Merge | Add `@req-{ID}` or `no-requirement` label |
| Stage 1A acceptance test fails | Merge (Phase 2+); warn-only Phase 1 | Fix code or update AC + regenerate |
| Stage 1B contract verification fails | Merge | Negotiate cross-team; bump contract version |
| `@e2e @blocking` fails | Deploy to prod | Block prod deploy; re-run after fix |
| Stage 4A canary fails (real-regression class) | Auto page on-call + Lark alert | Rollback decision is human |
| Mutation score below target (Phase 2+) | Warn-only Phase 2; block Phase 3 | Add scenarios that kill surviving mutants |
| Prompt regression similarity <0.85 | Prompt PR merge | Refactor prompt or update goldens |
| LLM cost cap breached | All AI generation pauses for that team | Eng leader raises budget or lowers cadence |

#### 5.2.4 Config reference (`team-config.yaml` snippet)

```yaml
quality_gate:
  must_pass:                            # blocks at the relevant phase
    pr_must_link_requirement: true      # PR phase
    coverage_threshold: 80%
    acceptance_tests_pass: true         # Stage 1A
    contract_tests_pass: true           # Stage 1B
    e2e_blocking: true                  # Deploy phase
    performance_sla_met: true
    security_scan_clean: true
  should_pass:                          # warn-only
    qa_regression_tests: true           # Stage 3A
    mutation_score_target: 0.70         # Phase 2+ → must_pass at Phase 3

  feature_flags:                        # Eng leader
    ai_test_gen_enabled: true
    ai_test_gen_block_merge_on_failure: false   # warn-only Phase 1
    ai_test_gen_max_llm_cost_per_day_usd: 50
    stages_enabled: [1a, 2b]            # incremental adoption
    stage_4b_enabled: false             # opt-in Phase 4 only

  ai_test_quality:                      # Platform-team default; teams may override
    candidates_per_generation: 5
    filter_pass_3_required: true
    prompt_regression_min_similarity: 0.85

  actions:
    on_pass: [deploy_to_production, update_meegle_status, notify_stakeholders]
    on_fail: [block_deployment, create_bug_tickets, classify_failure]
```

Per-team config is registered via a single PR to the platform-team registry — see §7.4 onboarding flow.

#### 5.2.5 Differential thresholds for `@ai-generated` files

Statistical reality from Veracode + CodeRabbit 2026: AI code carries higher defect density than human code, so it must clear a higher bar — not as punishment, but as risk-calibration.

| Threshold | Human-written | `@ai-generated` |
| --- | --- | --- |
| Line coverage | ≥ 80% | ≥ 90% |
| Mutation score (PIT) | ≥ 50% | ≥ 65% |
| Cyclomatic complexity | ≤ 15 | ≤ 10 |

CI detects AI files via the `@ai-generated` Karate tag (test files) and PR commit author = `copilot[bot]` or `coauthor: AI` (production files). Pattern from the QASkills 2026 Playbook §"Integrating AI Code Detection".

---

## 6. Execution Plan

### 6.1 Phases

```
Phase 1: POC (1 team, 1 month)
├── Wire Lark Task → Test Gen → GitHub PR pipeline (no Meegle dependency)
├── Set up Copilot Agent (Stage 2B) for auto-regression
├── Establish Acceptance Gate scaffolding in CI (warn-only)
├── Pilot 3 requirements end-to-end
└── Measure AI test rejection rate

Phase 2: Hardening (2 months)
├── Optimize prompts from POC feedback (prompt-regression goldens)
├── Build test coverage dashboard (req → test visibility)
├── Deploy Health Runner (Stage 4A) + AI failure classifier
├── Begin QA regression case conversion (Stage 3A)
└── Introduce PIT mutation testing on AI tests

Phase 3: Scale (2-3 months)
├── Onboard 3-5 additional teams
├── Contract testing rollout (Stage 1B)
├── Internal platform: shared Test Gen Service (HA)
├── Switch Lark Task → Meegle as primary trigger
└── Make E2E + QA regression blocking

Phase 4: Intelligence (ongoing)
├── Stage 4B (prod observability → test) opt-in rollout
├── Test impact analysis for CI speed
├── Self-healing E2E (Stage 3B AI healing)
└── Evaluate specialized model training
```

### 6.2 Decision Points & Asks

Concrete decisions we need so Phase 1 can start:

| # | Decision | Recommendation | Owner |
| --- | --- | --- | --- |
| D1 | Pilot team scope | flight-pricing only, 3 real requirements | Eng leader |
| D2 | Trigger source | Lark Task for POC; Meegle webhook in Phase 2 | Eng leader + IT |
| D3 | LLM gateway | Request prod gateway with $50/day budget for Phase 2 | Eng leader + Platform |
| D4 | Stage 2B parallel rollout | Start now on existing Copilot license — fastest time-to-value | Eng leader |
| D5 | QA participation | Dedicated QA per pilot team (owns AC quality + rejection rate) | QA lead |
| D6 | Acceptance Gate enforcement | Warn-only Phase 1 → blocking Phase 2 once rejection <15% | Eng leader |
| D7 | Tests-as-RED tactic | `@ignoreAtPRTest` until impl + `@assumed-spec` resolution before merge | QA lead |
| D8 | Vendor benchmark | Defer to Phase 3 | Eng leader |
| D9 | Generate-and-Filter rollout | Phase 1 from day one — adds ~$0.20/req, prevents 75%+ bad merges | Eng leader |
| D10 | Mutation testing (PIT) intro | Phase 2 for AI tests only; Phase 3 org-wide | QA lead |
| D11 | Diffblue Cover trial | Phase 3 single-team trial on legacy modules (Stage 3A) | Eng leader |

**Things we explicitly need leader commit:**

- ☐ 2 engineering weeks for Phase 1 implementation
- ☐ 1 QA representative per pilot team
- ☐ IT support for Meegle webhook + signing key (Phase 2 prerequisite)
- ☐ LLM budget approval ($50/day cap, ~$1500/month per pilot team)
- ☐ Org-wide stance on `@no-requirement` PRs

**Things we want leader's read on:**

- 🔍 Org-wide rollout sequencing (pricing → booking → payment, or worst-defect-rate first?)
- 🔍 Shared Test Gen Service (Phase 3) vs per-team copies
- 🔍 Vendor benchmark budget — quantify ROI tradeoff vs testRigor/Mabl on a single requirement?

KPIs to watch — see Appendix B.

---

## 7. Deployment & Operating Model

A frequent question: *"Is this a service we deploy once, or does every team clone-and-run?"* The answer is **a centralized control plane with a per-repo data plane.**

### 7.1 Component Ownership

| Component | Lives where | Owned by |
| --- | --- | --- |
| Test Gen Service (FastAPI), prompts, regression goldens, `test-master` snippets mirror, LLM gateway credentials, filter pipeline, Lark/Meegle/GitHub adapters, classifier prompts (4A/4B) | Single internal deployment (k8s / Cloud Run) | Platform team |
| Per-team `feature_flags` + `quality_gate` config | Lark Base / config DB; team self-edit via registry PR | Platform team enforces; team self-services |
| `domain-context.yaml` (invariants, conventions), `copilot-instructions.md` | Each target repo | Each service team |
| Karate `.feature` tests + JSON fixtures (post-merge) | Each target repo (`service-test/.../ai-generated/...`) | Each service team |
| Karate runtime + PIT mutation testing + Health Runner cron | Each target repo's CI (GitHub Actions) | Each service team |

**Summary:** the Test Gen Service is **the only thing centrally deployed**. Every team's repo gets *2 small files* + *1 GitHub Actions workflow* (health-runner). No team runs their own server. No team manages LLM credentials.

### 7.2 Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│ TRIGGER LAYER (org-level)                                                │
│  Meegle webhook │ Lark Task event │ GitHub PR webhook (2B) │             │
│                                     Datadog/Sentry alerts (4B)           │
└─────────────────────────────┬───────────────────────────────────────────┘
                                ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ TEST GEN SERVICE  (centrally deployed; HA in Phase 3)                    │
│  ┌──────────────┐  ┌────────────────────────────┐  ┌──────────────────┐ │
│  │ Webhook      │─▶│ Prompt builder              │─▶│ Generate-and-    │ │
│  │ adapters     │  │  • loads stage-X.j2         │  │ Filter pipeline  │ │
│  │ (HMAC)       │  │  • loads test-master refs   │  │ (§1A.6)          │ │
│  └──────────────┘  │  • fetches per-repo         │  └────────┬─────────┘ │
│  ┌──────────────┐  │    domain-context.yaml      │           │           │
│  │ Feature-flag │─▶│  • per-team feature flags   │  ┌────────▼─────────┐ │
│  │ store        │  └────────────────────────────┘  │ LLM gateway      │ │
│  └──────────────┘                                    │ (gpt/gemini/    │ │
│                                                       │ claude)          │ │
│                                                       └────────┬─────────┘ │
│                                          ┌────────────────────▼─────────┐ │
│                                          │ GitHub Issue/PR opener +     │ │
│                                          │ Lark task patcher            │ │
│                                          └──────────────────────────────┘ │
└─────────────────────────────────────────────────────────────────────────┘
                                ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ TARGET REPO LAYER (per-team, e.g. traveloka/fpr-fprtckt)                 │
│  • domain-context.yaml      ◀── read by Test Gen Service                 │
│  • copilot-instructions.md  ◀── read by Copilot Coding Agent             │
│  • service-test/.../ai-generated/req-{ID}/*.feature  ◀── committed       │
│  • .github/workflows/health-runner.yml   (Stage 4A, team-owned)          │
│  • build.gradle: PIT mutation testing    (Phase 2+)                      │
└─────────────────────────────────────────────────────────────────────────┘
```

### 7.3 Three-Phase Deployment Progression

| Phase | Form factor | Trigger | Onboarding | Target users |
| --- | --- | --- | --- | --- |
| **Phase 1 — POC** | Local script (`tools/test_gen/poc.py`) | Manual; Lark Task polled via MCP | Personal credentials in env | Designer + 1 pilot team |
| **Phase 2 — Internal Service** | FastAPI on internal k8s, single replica | Lark event subscription + Meegle webhook (HMAC) | PR-based: each team adds the 3 files + opens registry PR | 3-5 pilot teams |
| **Phase 3 — Self-Serve Platform** | Multi-replica HA + dashboard + observability | All sources (Meegle/Lark/GitHub/prod telemetry) | Web onboarding flow; team can self-toggle stages | Org-wide |

### 7.4 Onboarding (Phase 2 model — the realistic ask)

Each new team ships **one PR** to their own repo (3 files) plus **one PR** to the platform-team registry:

| File | Where | Purpose |
| --- | --- | --- |
| `domain-context.yaml` | Team repo root | 10-30 lines: service name, key concepts, invariants, Karate path conventions |
| `copilot-instructions.md` | Team repo root | Tag conventions + the 7-mode anti-pattern rubric (copy from template) |
| `.github/workflows/health-runner.yml` | Team repo `.github/workflows/` | Cron canary against prod (copy from template) |
| `team-config.yaml` entry | Platform-team registry PR | `quality_gate` thresholds + `feature_flags` (see §5.2.4) |

Templates live in the [POC repo](https://github.com/panlina-cmd/ai-test-gen-poc). After registry PR merges, Test Gen Service auto-discovers the team. **Estimated total onboarding: <4 hours.**

### 7.5 Runtime Ownership

| Concern | Owner | SLA |
| --- | --- | --- |
| Test Gen Service uptime | Platform team on-call | 99.5% (degrades read-only on LLM outage) |
| LLM gateway availability | Platform + provider relationship; auto-failover Phase 3 | depends on provider |
| Per-team `domain-context.yaml` accuracy | Service team | best-effort; quarterly review |
| AI-generated tests in `main` | Service team after merge (like any code) | n/a |
| Mutation score per service | QA + service team | reviewed monthly |
| Prompt regression suite | Platform team | block on threshold breach |
| Acceptance rate dashboard | QA lead + Platform team | monthly |
| Stage 4B auto-tickets | Platform team triages first; service team owns the bug | next-sprint |

### 7.6 Failure Modes & Blast-Radius Isolation

| Failure | Blast | Containment |
| --- | --- | --- |
| LLM gateway outage | All AI generation pauses | Service falls back to "skipped"; humans write tests until restored |
| One team's prompt regresses | That team only | `feature_flags.stages_enabled` per-team override |
| Bad prompt PR merged | Next gen cycle for all | Prompt regression gate; rollback via revert PR |
| Mutation gate too strict | That team's CI only | Per-team `mutation_score_target` override |
| Stage 4B auto-bug spam | Lark notifications | Per-team `stage_4b_enabled` kill-switch + global rate-limit |

---

## 8. POC Status (live snapshot)

Last validated against a real run on **2026-05-07**.

| Artifact | Location |
| --- | --- |
| POC repo (poller, prompt template, domain context) | https://github.com/panlina-cmd/ai-test-gen-poc |
| Lark task input | [`t291051 [Campaign Support] Search Form Condition Type or Route N sign`](https://applink.larksuite.com/client/todo/detail?guid=b08d81ca-1a06-4eb0-af52-ab620a925648&suite_entity_num=t291051) |
| Generated tests | `traveloka/fpr-fprtckt` branch `ai-tests/req-t291051`, path `service-test/src/test/java/fprtckt/campaignRulesService/ai-generated/req-t291051/` |
| Draft PR | https://github.com/traveloka/fpr-fprtckt/pull/1573 |

**What the POC validated (Stage 1A only):**

- ✅ Lark Task → AC extraction works on **unstructured prose** — 7 testable ACs from free-form PRD discussion
- ✅ Karate `.feature` + JSON fixtures generated, conforming to fprtckt's existing convention
- ✅ Bi-directional Lark ↔ PR linkage (task description ↔ PR body)
- ✅ `@assumed-spec` flow: AI flags placeholder API contract for human PRD reconciliation
- ✅ `@ignoreAtPRTest` prevents tests-before-code from breaking PR CI while `@assumed-spec` is unresolved
- ✅ Worktree-based isolation: AI Tests branch created without disturbing dev's working changes

**What still needs validation:** real LLM call end-to-end (gateway wired, sandbox-blocked); AC change workflow (§1A.4); bi-directional Meegle traceability (Phase 2); all other stages (1B, 2A, 2B, 3A, 3B, 4A, 4B).

**Recommended next slice:** Stage 2B — leverages existing Copilot license, no LLM gateway dependency.


---

# Appendix

> Reference material relocated from main body. Cross-referenced from §4-§7 as needed.

## A. AI Coverage Matrix

The full per-sub-stage AI mechanism + automation target — referenced from §4 preamble and §3.3.

| Stage | AI role | Concrete AI mechanism | Human role | Automation target |
| --- | --- | --- | --- | --- |
| **1A** Req-driven gen | ★★★★ Generator | LLM extracts AC → Karate scenarios; Generate-and-Filter pipeline (§1A.6) | AC review, `@assumed-spec` reconciliation | 95% |
| **1B** Contract | ★★ Detector + drafter | LLM mines PR diff → flags API surface changes → drafts Pact/SCC; classifies breaking-change risk | Approve published contract; cross-team negotiation | 70% |
| **2A** Property | ★★ Translator | LLM converts `domain-context.yaml` invariants → jqwik `@Property` Java; mines existing tests for implicit invariants | Approve invariant set | 80% |
| **2B** Copilot regression | ★★★★ Generator | Copilot reads PR diff + existing patterns → generates Karate tests | Review generated tests | 90% |
| **3A** QA conversion | ★★★★ Converter | Bulk-convert QA spreadsheets/Confluence → Karate; classifies convertible/needs-rewrite/obsolete | Approve coverage of original intent | 85% |
| **3B** E2E stitching | ★★★ Composer + healer | Walks `@e2e` scenarios, builds journey graph; auto-heals locators on schema drift; flakiness classifier | Approve journey design | 80% |
| **4A** Health Runner | ★★★ Classifier + prioritizer | Cron canaries; LLM classifies failures (flaky/infra/regression/business); dedups alerts; anomaly detection | Investigate routed alerts | 90% |
| **4B** Prod observability | ★★★ Feedback closer | Scans prod logs/traces/error budgets → drafts repro test → opens auto-bug; loops back to 1A | Triage auto-tickets | 85% |

**`test-master` per-stage loading** (referenced from §5.1):

| Sub-stage | test-master sections loaded | What it influences |
| --- | --- | --- |
| 1A gen | `tdd-iron-laws` + `testing-anti-patterns` + Quick-Start | Generated `.feature` style + assertion specificity |
| 1A.6 filter pass 2 | `testing-anti-patterns.md` Detection Checklist | Drops tautological / mock-pattern candidates (LLM-as-judge) |
| 1B contracts | `references/integration-testing.md` | Contract field expectations + breaking-change risk |
| 2A property | `references/qa-methodology.md` (pairwise + risk-based) | jqwik distributions + edge-case lists |
| 2B Copilot | All 5 anti-patterns + TDD Iron Laws | Repo `copilot-instructions.md` for Copilot |
| 3A QA conversion | `references/qa-methodology.md` + `references/e2e-testing.md` | Risk-based prioritization + 5-Whys for needs-rewrite |
| 3B E2E stitching | `references/e2e-testing.md` + `references/automation-frameworks.md` | Journey design + flakiness heuristics |
| 4A failure classifier | `references/qa-methodology.md` 5-Whys + defect template | Failure categorization + hypothesis drafting |
| 4B incident-to-test | `references/qa-methodology.md` defect report + anti-patterns | Reproduction + auto-bug-ticket structure |
| §5.1 review checklist | `testing-anti-patterns.md` Detection Checklist | TM1-TM5 + complete-mocks + TDD checks |
| §5.2 quality gate | Production Release Gate template | Our gate structure |
| §B KPIs | DRE / Leakage / Effectiveness / ROI formulas | Formulas verbatim |

**What `test-master` is *not*** (anti-overclaim): not a runtime service or autonomous classifier (it's markdown loaded into LLM prompts); not Karate/Java specific (examples are Jest/Pytest/Playwright — we map to Karate via prompt templates); does not cover mutation testing or Meegle/Lark integration (those are our extensions).

**What is deliberately *not* AI:**

| Decision | Owner | Why not AI |
| --- | --- | --- |
| Defining business invariants | Service team / QA | Wrong-invariant cost is too high; humans own source-of-truth |
| Approving merge | Reviewer (human) | Mandatory in TRiSM; AI proposes, human disposes |
| Setting quality thresholds | QA lead | Policy decision, not generation |
| Triaging real prod bugs | On-call | Decision authority must be human |

**Framework ambition:** automate generation and analysis; keep judgment human.

---

## B. Success Metrics & Formulas

Referenced from §6.

### B.1 Outcome KPIs (what business cares about)

| Metric | Current | Phase 1 | Phase 3 |
| --- | --- | --- | --- |
| Requirement → test gen time | Manual 2-4h | AI 5min + review 30min | AI 5min + review 15min |
| AC test coverage | Not measured | ≥80% | ≥95% |
| Automated coverage | ~50% | ≥70% | ≥85% |
| Defect escape rate | Baseline | -30% | -60% |
| Release frequency | Weekly | Weekly | Daily |
| Test maintenance cost | High | -20% | -50% |

### B.2 AI-Specific Quality KPIs (the *generator's* health, watched weekly)

| KPI | Definition | Industry benchmark | Our target | Phase |
| --- | --- | --- | --- | --- |
| **Acceptance rate** | merged_ai_tests / generated_ai_tests | Meta TestGen-LLM **73%**; mature 80-90% | ≥70% | Phase 1 |
| **AI test rejection rate** | (changed + deleted) / generated | best-in-class 8-10% | ≤15% | Phase 1 |
| **Mutation score** (post-impl) | killed/total via PIT on `@ai-generated` | senior humans 78%; AI alone 58-62%; AI+human 74% | ≥70% | Phase 2 |
| **Filter pass-through rate** | survivors / candidates | Meta MGLT ~25% | 20-40% | Phase 2 |
| **Prompt-regression similarity** | cosine vs golden | n/a | ≥0.85 | Phase 1 |
| **Tautological-assertion ratio** | tautological / total (per §5.1) | n/a | ≤5% | Phase 1 |

### B.3 Formulas (verbatim from `test-master/references/qa-methodology.md`)

```
DRE (Defect Removal Efficiency)  = defects_in_test / (defects_in_test + defects_in_prod)   target >95%
Leakage                          = defects_in_prod / total_defects                          target <5%
Test Effectiveness               = defects_caught_by_automation / total_defects             target >90%
Automation ROI                   = (time_saved - maintenance - build_cost) / build_cost
AC test coverage                 = ACs_with_≥1_test / total_ACs                             sample-validated quarterly
```

**Why mutation score over coverage** — 2026 IEEE study: 98% line coverage can still miss 25% of injected bugs. Coverage rewards quantity; mutation rewards meaningfulness.

---

## C. Industry Landscape & Benchmarks

> Enterprise case studies have been promoted to **§2 Industry Validation** in the main body. The remaining sections cover academic SOTA, tool comparison, and market context.

### C.1 Academic State of the Art (2026)

- **APITestGenie** (arXiv 2026): generates valid API tests from natural-language requirements + OpenAPI at **89% success** on real-world APIs.
- **Multi-Step Generation for System-Level Requirements** (ACL 2025 industry): iterative agentic LLM pipelines yield **30-40% effort reduction**; few-shot adds another **+30%** quality.
- **Spec-to-Eval discipline** (Tianpan, 2026-04): convert English requirements into *falsifiable criteria* before writing tests. Our `[ACn]` extraction + `@assumed-spec` enforce this.

### C.2 Tool Comparison — Where We Sit

| Tool | Layer | Hard numbers | Where it fits us |
| --- | --- | --- | --- |
| **Diffblue Cover** | Java unit test | 81% avg coverage; 100% compile rate; 20× productivity vs general AI | ⚠ Best-in-class for unit-test layer (orthogonal to 1A); Phase 3 trial for Stage 3A legacy modules |
| **GitHub Copilot Coding Agent** | Code-driven (PR diff) | 5-29% line cov; 60-89% mutation | ✅ Stage 2B — already paid for |
| **Claude Code** (CLI) | Code-driven | 7-17% cov; 60-89% mutation | ⚠ Ad-hoc dev use only |
| **Qodo Gen** | Java unit | 4.9× lower cov than Diffblue; 12-42% don't compile | ❌ Not competitive |
| **testRigor / Mabl / Functionize** | UI / NL spec | Plain-language tests | ❌ Wrong layer; vendor cloud lock-in |
| **Spring Cloud Contract** | Contract | Native Java, no broker | ✅ Stage 1B |
| **Promptfoo / LangSmith** | Prompt eval | Standard for prompt regression | ✅ §1A.6 prompt regression |
| **PIT (pitest.org)** | Mutation testing | Java native | ✅ §1A.6 mutation-guided |
| **Custom (our Stage 1A)** | Acceptance from req | Tests in our repo, our CI; LLM-agnostic | ✅ Backbone — **no commercial product fills this layer for Karate** |

**Honest read on Diffblue.** Strongest commercial Java AI test gen vendor (81% cov, 100% compile). But targets *unit tests* generated *from existing code*. We solve the inverse: *acceptance tests* generated *before code* from requirements. Two layers complement; neither replaces the other.

### C.3 Market Context

- AI-enabled testing market: **$57.5B (2024) → $652.9B (2034), 27.5% CAGR**.
- 2026 Gartner key capabilities: agentic, self-healing, explainability, TRiSM, elastic scalability — our framework addresses each (agentic = §1A.1 unified pathway; explainability = `@ai-generated` + PR provenance; TRiSM = `@assumed-spec` + kill-switch + LLM cost cap).
- **40% of testers globally already use AI tools** for test gen (avoautomation.com, 2026). Adoption is table stakes; the question is *quality of integration*.

---

## D. Honest Assessment

| ✅ Evidence-supported (with hard numbers) | ⚠ Conditionally effective | ❌ Hype |
| --- | --- | --- |
| AI generates Java tests with **73% acceptance** (Meta 2024) when generate-and-filter applied | Autonomous Agentic Testing (needs human goals) | AI replaces QA |
| Mutation-guided iteration lifts mutation 62%→74% | NL → perfect tests on first shot (needs structured AC + filter) | Zero-maintenance tests |
| Self-healing locators (UI; mature) | Property-based (depends on invariant quality) | AI finds all edge cases |
| Test impact analysis speeds CI 30-40% | Contract testing (needs cross-team cooperation) | One tool solves all |
| Health checks catch degradation | Diffblue 81% Java unit (commercial-grade) | LLM beats senior humans on mutation (still 58-62% vs 78%) |

**Failure-mode prevalence in raw AI output (2026 IEEE + industry studies):**

- 55% describe code rather than requirements (F1 — fragile to refactor)
- 41% cover only happy paths (F2)
- 34% mock behavior instead of asserting outcomes (F3)
- AI tests pass compilers 92% but only catch 58-62% of injected mutations (F4 — vs 78% human baseline)
- **45% of AI-generated code introduces OWASP Top 10 vulnerabilities** (Veracode 2026; Java >70%)
- **1.7× more issues per PR** vs human-written (CodeRabbit 2026 — 10.83 vs 6.45 issues/PR)
- **AI-generated tests rarely test what they cover** — high coverage with low mutation score is the norm; mutation testing is the only reliable test-quality signal

These rates motivate Generate-and-Filter (§1A.6) and the §5.1 anti-pattern screen. **Without them, raw AI test generation is *worse* than human-written tests on the metrics that matter.** With Generate-and-Filter applied, the *filtered* output reaches PR — and Meta's 73% engineer acceptance is what we benchmark against, not the raw 60-80% mergeable rate.

---

## E. References

**Industrial-scale LLM test gen (Meta — most cited, directly comparable to our Java/Kotlin context)**
1. [Alshahwan et al., *Automated Unit Test Improvement using LLMs at Meta*, FSE 2024 / arXiv 2402.09171](https://arxiv.org/abs/2402.09171) — TestGen-LLM, 73% acceptance, Instagram + Facebook
2. [*Mutation-Guided LLM-based Test Generation at Meta*, arXiv 2501.12862](https://arxiv.org/html/2501.12862v1) — ACH, 10,795 Kotlin classes
3. [*Observation-based unit test generation at Meta*, arXiv 2402.06111](https://arxiv.org/html/2402.06111v1) — TestGen-obs, 518 tests, 5,702 faults

**Mutation testing & AI test quality measurement**
4. [*Mutation Testing Exposes What AI-Generated Test Suites Actually Miss* (AI:Productivity, 2026)](https://aiproductivity.ai/news/mutation-testing-ai-generated-tests/)
5. [*AI-Generated Tests: Quality, Coverage, Trust* (PanDev Metrics, 2026)](https://pandev-metrics.com/docs/blog/ai-generated-tests-quality)
6. [*How to Test AI-Generated Code: An SDET's 2026 Playbook* (QASkills.sh)](https://qaskills.sh/blog/testing-ai-generated-code-sdet-playbook)
7. [PIT mutation testing for Java](https://pitest.org/)

**Prompt evaluation & regression suites**
8. [Promptfoo Tutorial 2026](https://noqta.tn/en/tutorials/promptfoo-llm-evals-testing-ai-apps-2026)
9. [LangSmith Evaluation Types](https://docs.langchain.com/langsmith/evaluation-types)
10. [Best Prompt Testing Tools In 2026 (Adaline)](https://www.adaline.ai/blog/best-prompt-testing-tools-in-2026)

**Diffblue Cover benchmarks (Java unit-test layer)**
11. [Diffblue Cover vs Claude, Copilot & Qodo: 2025 Benchmark](https://www.diffblue.com/resources/diffblue-cover-vs-ai-coding-assistants-benchmark-2025/)
12. [Diffblue Testing Agent enterprise benchmark (81% coverage)](https://www.diffblue.com/resources/benchmark-report-autonomous-unit-test-generation-at-enterprise-scale/)

**Enterprise case studies (2026)**
13. [Trusted Shops -90% with BrowserStack](https://enterprise.browserstack.com/case-study/trusted-shops-achieves-90-reduction-in-test-creation-effort-with-browserstack-ai-powered-test-management)
14. [Insurance -80% with CoTester](https://testgrid.io/blog/cotester-ai-test-generation-insurance-case-study/)
15. [B2B SaaS regression 3w→4h, -65% prod bugs](https://aisoftwaredev.io/case-studies/qa-transformation/index.html)
16. [Clearpoint Strategy: 250 E2E, $500K/yr saved](https://www.checksum.ai/case-studies/clearpoint-strategy-qa-automation-savings)
17. [AI Test Case Maintenance: 400 cases, 4 agents](https://blog.qatestlab.com/2026/03/24/ai-test-case-maintenance-400-cases-4-agents-proven-results/)

**Academic & methodology (2026)**
18. [APITestGenie (arXiv 2026)](https://arxiv.org/html/2604.02039v1)
19. [Spec-to-Eval (Tianpan, 2026-04)](https://tianpan.co/blog/2026-04-14-spec-to-eval-translating-product-requirements-into-falsifiable-llm-criteria)
20. [Multi-Step Generation for System-Level Requirements (ACL 2025)](https://aclanthology.org/2025.acl-industry.11/)
21. [LLM-Driven Test Case Generation: Practical Enterprise Guide (Avo)](https://avoautomation.com/blog/llm-driven-test-case-generation-a-practical-enterprise-guide)

**Industry analysis**
22. [Gartner Magic Quadrant for AI-Augmented Software Testing 2025](https://www.uipath.com/resources/automation-analyst-reports/gartner-magic-quadrant-ai-augmented-software-testing-tools)
23. [Uber DragonCrawl: AI-Powered Mobile Testing](https://www.zenml.io/llmops-database/dragoncrawl-uber-s-journey-to-ai-powered-mobile-testing-using-small-language-models)
24. [The State of AI Testing in 2026](https://www.plaintest.dev/blog/state-of-ai-testing-2026/)
25. [QA Trends 2026: AI, Agents, Future of Testing (Tricentis)](https://www.tricentis.com/blog/qa-trends-ai-agentic-testing)

**Internal**
- Original: AI-Powered Testing Strategy for Pricing Services (Lark Wiki)
- Meegle Requirement Management Platform
- GitHub Enterprise Copilot Agent Documentation
- `test-master` skill at `~/.github/skills/test-master/`
