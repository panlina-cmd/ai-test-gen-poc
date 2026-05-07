# Landing the AISD Multi-Agent (Claude + Playwright) Case Study at Traveloka

> **Source case study:** AISD — *"Regression testing: 3 weeks → 4 hours. Same engineers, new tooling."*
> [aisoftwaredev.io/case-studies/qa-transformation](https://aisoftwaredev.io/case-studies/qa-transformation/index.html)
> Cited in [`docs/AI-Testing-Technical-Design.md` §9.1](./AI-Testing-Technical-Design.md#91-recent-enterprise-case-studies-2026) and [`README.md`](../README.md).
>
> **Headline numbers:** Test case creation **5d → 1.5d (-70%)**; regression cycle **3w → 4h (-98%)**; **-65% prod bug escape**; performance test coverage 0 → full.
>
> **Stack the case study used:** Playwright · OpenAI · custom test gen · 6-stage pipeline.

---

## 0. Why this document exists

The AISD numbers are quoted in our top-level docs to anchor the *opportunity size*, but we have not written down how to actually translate that case study into our own stack. Their stack is Playwright + UI-heavy B2B SaaS; ours is Java services + Karate API tests + a developing E2E layer. A literal port doesn't fit. This doc:

1. Recovers the actual AISD pipeline (the source post is short on internals; we infer the multi-agent shape from neighboring 2026 case studies — OpenObserve, TestDino — that publish theirs).
2. Maps each AISD stage to its Traveloka equivalent and labels each as *reuse from POC*, *extend POC*, or *new build*.
3. Picks a multi-agent decomposition that is implementable on top of the existing `tools/test_gen/poc.py` rather than a rewrite.
4. Says concretely where Playwright fits at Traveloka and where it does not — Karate covers most of what AISD used Playwright for.
5. Defines a phased rollout in technical milestones (not calendar weeks).

This is a *landing plan*, not a redesign. The 4-stage framework in `AI-Testing-Technical-Design.md` is unchanged; this doc is a delta on top of it that operationalizes the AISD-style results for stages 1A, 2B, and 3B, and adds a Stage 4-perf component the design doc does not yet cover.

---

## 1. TL;DR

- **Adopt the multi-agent pattern, not the literal Playwright stack.** The AISD result comes from agent decomposition + a tight CI loop, not from Playwright specifically. We can capture the *shape* of those test-creation and regression-cycle wins on our existing Karate layer first (magnitude TBD by measurement), with no browser infra dependency.
- **Add Playwright only for browser-level cross-service flows** (e.g. one canonical booking funnel) once the agent loop is validated on Karate. This is Stage 3B work, not Stage 1A.
- **Reuse 70% of the existing POC.** `poc.py` is a single-agent script today; we split it into 5 specialist agents that hand off via `runs/<req-id>/<stage>.json` files, the same pattern OpenObserve and TestDino published.
- **The fast win is Stage 2B failure-triage automation**, not Stage 1A test generation. That's what produces the 3w→4h regression cycle number — humans stop classifying flaky-vs-real, the agent does it.

---

## 2. What AISD actually built (reconstructed)

The AISD page describes a 6-stage pipeline but does not publish internals. The agent shape below is reconstructed by triangulating with two 2026 case studies that *do* publish theirs and report similar numbers:

- **OpenObserve** ([blog](https://openobserve.ai/blog/autonomous-qa-testing-ai-agents-claude-code)): 8 specialist Claude agents across a 6-phase pipeline; 380 → 700+ tests; flakiness -85%; analysis 45-60 min → 5-10 min.
- **TestDino** ([blog](https://testdino.com/blog/claude-code-with-playwright/)): 4-agent pipeline (Exploration / Test Case Gen / Automation / Maintenance) with file-based handoffs and human checkpoints before code runs.

```
AISD 6-stage pipeline                Multi-agent shape (reconstructed)
─────────────────────────            ─────────────────────────────────
1. Bug + requirements intake     →   (no agent — webhook + queue)
2. AI test generator             →   AC Extractor  →  Spec Resolver  →  Test Author
3. E2E test runner (Playwright)  →   Test Runner (deterministic)
4. Performance monitor           →   Perf Author + Perf Runner
5. Quality gate                  →   Failure Triage  +  Reviewer
6. Auto-documentation            →   Doc Summarizer
```

**Two mechanisms drive the headline numbers:**

| Mechanism | Where the time savings come from | Mapped to AISD metric |
| --- | --- | --- |
| Specialist agents handing off via files (no shared memory blow-up) | Test generation no longer single-shot; each agent gets a smaller, well-typed input | 5d → 1.5d test creation |
| Agent-driven failure triage (real bug / flaky / test-wrong) on regression runs | QA stops manually re-running and classifying every red CI run | 3w → 4h regression cycle |
| Tests-before-code from requirements + boundary/negative coverage from the same prompt | Defects caught at acceptance test time, not in prod | -65% prod bug escape |

This last mapping matters: *the prod-bug-escape number is mostly a Stage 1A property, not a Playwright property.* It comes from generating negative + boundary coverage from acceptance criteria. Our existing POC already does Step 1 of this; the upgrade is making it more rigorous via an agent that *checks* the test suite against the AC list and rejects coverage gaps.

---

## 3. Why a literal port doesn't fit Traveloka

| Dimension | AISD case study | Traveloka POC today |
| --- | --- | --- |
| Test layer | Browser E2E (Playwright) | API service tests (Karate) |
| Trigger source | Bug tracker + requirements doc | Lark Task (POC) → Meegle (Phase 2) |
| Codebase shape | Single B2B SaaS web app | Many Java services per team |
| Tests-in-repo? | Their cloud, generated to repo | Always in our repo (`traveloka/fpr-*`) |
| LLM | OpenAI direct | Internal gateway (`genai.stg.tvlk-data.com`), model-agnostic |

**Implications:**

1. **Don't pick Playwright for service tests.** Karate covers the API-flow scope at lower infra cost (no browser pool, no headless flakiness, runs in our existing JUnit harness).
2. **Don't try to one-shot Stage 1A + Stage 3B + Stage 4 (perf) at the same time.** AISD's customer was UI-heavy; their "multi-agent" win was concentrated in browser flow generation. We'll capture our equivalent win in two passes: Karate-side first (matches our POC), then Playwright-side for one browser flow.
3. **Keep the LLM gateway abstraction.** AISD locked to OpenAI; we keep `LLM_MODEL` as an env var (existing in `poc.py` line 148). Multi-agent does not change this — each agent reads it.
4. **Put Playwright tests in the *consumer* repo, not this POC repo.** Same rule as Karate (`@req-{ID}` lives in `service-test/` of the target repo). For browser flows that means a frontend app repo, *not* this scaffold.

---

## 4. Stage-by-stage mapping (AISD → Traveloka)

For each AISD stage: where it goes in our 4-stage framework, what we already have, and what to build.

### Stage 1 — Intake (bug reports + requirements)

| | |
| --- | --- |
| AISD | Bug tickets + feature specs flow into pipeline |
| Traveloka equivalent | `AI-Testing-Technical-Design.md` §1A.1 trigger sources: Meegle webhook, Lark Task, PR file diff (Stage 2B) |
| POC status | Lark Task path validated 2026-05-07 (`POC-RUN-LOG.md`); Meegle webhook deferred |
| Action | None new for this plan; existing trigger module is sufficient |

### Stage 2 — AI test generator (Stage 1A + Stage 2B in our framework)

| | |
| --- | --- |
| AISD | LLM-driven test creation from natural language; human approves before suite entry |
| Traveloka equivalent | `tools/test_gen/poc.py` + `prompts/stage1a-lark-task.j2` |
| POC status | Single-agent prompt; one-shot LLM call; produces `.feature` + JSON |
| Action | **Decompose into 5 specialist agents** — see §5. This is the core of "landing" the AISD pattern. |

### Stage 3 — E2E runner

| | |
| --- | --- |
| AISD | Playwright on every PR; parallel execution; sub-5-min feedback |
| Traveloka equivalent | Karate suite tagged `@e2e` (design §3B); Playwright suite for browser flows (NEW) |
| POC status | Karate `@e2e` is a manifest convention that exists but is not blocking; no browser layer |
| Action | (a) Make Karate `@e2e` blocking (design §3B). (b) **Add one Playwright suite for one browser flow** — see §7. |

### Stage 4 — Performance monitor

| | |
| --- | --- |
| AISD | Load + stress baked into CI; regressions caught pre-merge |
| Traveloka equivalent | None today |
| POC status | Not in design doc explicitly — design §11 phase 4 lists "AI failure auto-triage" but not perf-in-CI |
| Action | **Add a Perf Author agent** to the multi-agent pipeline that emits k6 or Gatling scripts from the same AC list. Run as a *non-blocking* warning gate first; flip to blocking only when SLO baselines are stable. |

### Stage 5 — Quality gate

| | |
| --- | --- |
| AISD | Auto pass/fail vs thresholds; human review only on edge cases |
| Traveloka equivalent | Acceptance Gate spec in design §7 |
| POC status | Specified, not enforced; `pr_must_link_requirement` rule pending CI workflow |
| Action | Already on the roadmap (design §11.5 D6: warn-only Phase 1, blocking Phase 2). **Add the Failure Triage agent** so the "human review only on edge cases" promise is real, not aspirational. |

### Stage 6 — Auto-documentation

| | |
| --- | --- |
| AISD | Test results, coverage maps, release notes generated from runs themselves |
| Traveloka equivalent | None today; PR body is hand-templated in `PR-BODY-DRAFT.md` |
| POC status | The PR-body section is filled by the LLM during generation; nothing reads back the *run* output |
| Action | **Doc Summarizer agent** reads Karate JSON report + Playwright trace + Failure Triage output, writes a structured PR comment + Lark Task patch on each CI run. Low-risk, high-visibility. |

---

## 5. Multi-agent decomposition (the actual implementation)

Five agents, file-based handoff, single CI runner. Pattern matches OpenObserve / TestDino. All agents call the same LLM gateway used today (`call_llm` in `poc.py`); they differ only in prompt, input schema, and output schema.

```
                   ┌──────────────────────────────────────────┐
Lark Task / PR  ──▶│ Orchestrator (thin Python, no LLM call)  │
                   └─────┬────────────────────────────────────┘
                         │ runs/{req-id}/0_intake.json
                         ▼
                   ┌──────────────────┐
                   │ 1. AC Extractor  │  prompt: ac-extract.j2
                   └─────┬────────────┘  output: list of testable [ACn]
                         │ runs/{req-id}/1_acs.json
                         ▼
                   ┌──────────────────┐
                   │ 2. Spec Resolver │  prompt: spec-resolve.j2
                   └─────┬────────────┘  output: resolved API contract OR @assumed-spec list
                         │ runs/{req-id}/2_spec.json
                         ▼
                   ┌──────────────────┐
                   │ 3. Test Author   │  prompt: stage1a-lark-task.j2 (existing, narrowed)
                   └─────┬────────────┘  output: .feature + JSON files
                         │ runs/{req-id}/3_tests/...
                         ▼
                   ┌──────────────────┐
                   │ 4. Reviewer      │  prompt: review-checklist.j2 (encodes design §6)
                   └─────┬────────────┘  output: pass/fix-list; loops back to (3) up to N=2 times
                         │ runs/{req-id}/4_review.json
                         ▼
                   ┌──────────────────┐
                   │ 5. Doc Summarizer│  prompt: pr-body.j2
                   └─────┬────────────┘  output: PR body markdown
                         │ runs/{req-id}/5_pr-body.md
                         ▼
                  git branch + Draft PR (existing handoff.sh)
```

### Why this shape

- **AC Extractor + Spec Resolver split** — today's prompt does both at once and that's why `@assumed-spec` shows up as a tag instead of a structured field. Splitting lets the Spec Resolver actually *try* to fetch the API contract (from OpenAPI artifacts or a known spec doc) before falling back to assume-mode.
- **Reviewer loop** — encodes the checklist in `AI-Testing-Technical-Design.md §6` as machine-checkable. Catches over-mocking, vague assertions, missing negatives. Capped at N=2 retries to bound LLM cost.
- **Doc Summarizer separated from Test Author** — because the PR body in single-shot generation is the lowest-quality part of today's output (LLM optimizes for the test code and treats the body as filler). A dedicated agent gets it right.

### Failure Triage (separate, runs in CI not in test gen)

Lives in a different workflow (`.github/workflows/triage-failed-tests.yml`) on the *target repo*, triggered by `karate-test` job failure:

```
red CI run  ──▶  Triage agent reads:
                  - failed scenario tags (@req-{ID}, @ai-generated, @flaky-history)
                  - last 3 runs of same scenario from CI artifacts
                  - latest commit diff
                ──▶  classification:
                       - real_bug         → comment on PR + Lark notify
                       - flaky_test       → reroll + open `@flaky-cleanup` issue
                       - test_wrong       → propose .feature patch in same PR
                       - infra            → reroll + page on-call
```

This is the **single biggest lever** for the 3w → 4h regression cycle number. Today QA runs the regression suite and humans classify every red. Triage automation collapses that to humans only on `real_bug`.

### Handoff format

Every agent's I/O is a JSON file under `runs/{requirement_id}/`. Schema versioned. This makes:

- Each agent independently testable (replay a fixture, assert on output).
- Failures debuggable by reading the file, no LLM black box.
- Cost-traceable (each file logs token count + model + prompt hash).
- Resumable (orchestrator restarts at the first missing file).

This is exactly the `file-based handoff` pattern from TestDino and the Council-of-Sub-Agents pattern from OpenObserve. We're copying their best practice, not inventing.

---

## 6. Reuse vs build (versus the existing POC)

| Component | Today | Multi-agent | Action |
| --- | --- | --- | --- |
| Lark client (`LarkClient`) | ✅ | ✅ unchanged | Reuse |
| `call_llm` gateway wrapper | ✅ | ✅ called per-agent | Reuse |
| `parse_explicit_acs` | ✅ | Becomes fallback inside AC Extractor | Reuse, narrowed |
| `stage1a-lark-task.j2` | One mega-prompt | Becomes the Test Author prompt only | Split into 5 prompts |
| `domain-context.yaml` | ✅ | ✅ read by every agent | Reuse |
| `handoff.sh` (branch + commit + PR) | ✅ | ✅ runs at end of pipeline | Reuse |
| `runs/{req-id}/` directory | ❌ | New: per-request artifact dir | Build |
| Orchestrator | `main()` in `poc.py` is a script | Refactor to dispatch agents in order, resume on missing file | Refactor |
| Reviewer agent | ❌ | New | Build |
| Spec Resolver agent | ❌ | New | Build |
| Doc Summarizer agent | ❌ | New | Build |
| Failure Triage workflow | ❌ | New, lives in target repo | Build |
| Playwright runner | ❌ | New, scoped to one browser flow | Build (Phase 3) |
| Perf Author agent | ❌ | New | Build (Phase 4) |
| Karate `@e2e` blocking | ❌ | Cut over (design §3B) | Config change |

**~70% of the Python plumbing reuses today's `poc.py`.** The bulk of the new work is prompts (additive, no breakage risk), the Triage workflow on the target repo, and — for full AISD parity — the Playwright suite.

---

## 7. Where Playwright actually fits at Traveloka

Decision: **Playwright is not a Stage 1A tool. It's a Stage 3B tool, and it covers exactly one role: cross-service browser flows the user actually clicks through.** Karate is wrong for that role because it doesn't render a browser; everything below the URL is invisible to it.

Concrete recommendation:

1. **Pick one canonical browser flow** as the Playwright pilot. Best candidate: the booking funnel (search → fare → ancillary → payment → confirm). This is the flow that touches the most services, has the highest customer impact, and is the closest analogue to what AISD's customer was protecting.
2. **Host the Playwright project in the frontend repo that owns the page**, not in this POC. Same convention as Karate (`@req-{ID}` lives in `service-test/` of `traveloka/fpr-*`).
3. **The Test Author agent grows a second output mode** that emits `*.spec.ts` instead of `.feature` when the AC class is `cross-service-ui`. Selection is by `domain-context.yaml` field `ai_generation_targets: [karate, playwright]`.
4. **Locator strategy**: prefer `data-testid` attributes — the case study's "auto-heal" property is brittle without them. Add a Reviewer rule: reject any generated locator that uses a CSS-only selector for a non-static element.
5. **CI runner**: Playwright in containerized GitHub Actions runners (`mcr.microsoft.com/playwright:v1.x-jammy`). Parallelism via `--shard`. Target sub-5-min like AISD.

**What Playwright does not replace:**

- Service tests — Karate keeps that role.
- Contract tests — Spring Cloud Contract / Pact (design §1B) keeps that role.
- Property-based — jqwik (design §2A) keeps that role.

Playwright is *additive*, not a swap.

**Honest cost:** A single Playwright suite is cheap (one runner, one repo). Maintaining N suites across N frontend repos is not. Phase C of this plan therefore stops at one suite until we measure stability.

---

## 8. Phased rollout (technical milestones)

Five phases, each independently merge-able. No calendar weeks given — agents do not estimate calendar time well. Estimates here are in *units of integration risk* (low / medium / high).

### Phase A — Multi-agent refactor on Karate (low risk)

Goal: get the AISD-style 5-agent pipeline running for our existing Stage 1A path. **Captures the 5d → 1.5d test creation number.**

Deliverables:

- [ ] `tools/test_gen/agents/` directory: one Python module per agent, each takes `runs/{req-id}/N_input.json` and writes `N+1_output.json`.
- [ ] 5 prompts in `prompts/`: `ac-extract.j2`, `spec-resolve.j2`, `stage1a-lark-task.j2` (narrowed to test authoring), `review-checklist.j2`, `pr-body.j2`.
- [ ] Orchestrator in `poc.py` becomes a dispatch loop with resume-from-missing-file semantics.
- [ ] Replay test: each agent has a fixture under `tests/fixtures/{agent}/` and a unit test asserting deterministic output for `temperature=0`.
- [ ] One real run on a new Lark task that exercises all 5 agents end-to-end.

Risk: low. All work is additive in the Python codebase; existing single-shot path stays as a fallback feature flag (`MULTI_AGENT=0`).

### Phase B — Failure Triage agent (medium risk)

Goal: cut the regression cycle the way AISD did. **Captures the 3w → 4h regression cycle number.**

Deliverables:

- [ ] `.github/workflows/triage-failed-tests.yml` in `traveloka/fpr-fprtckt` (one target repo first).
- [ ] Triage prompt that reads: failed scenario, last 3 runs from CI artifacts, latest commit diff, `@req-{ID}` linked to the change.
- [ ] Output: GitHub Check with classification + suggested action (`real_bug` / `flaky` / `test_wrong` / `infra`).
- [ ] On `test_wrong`: agent posts the proposed `.feature` patch as a PR comment (suggested-change format). It does **not** auto-commit; reviewer applies it via the GitHub "Apply suggestion" button.
- [ ] Lark notification on `real_bug` to the requirement's owner.

Risk: medium. The classifier *can* be wrong; mitigation is mandatory human ack on `real_bug` (cannot auto-close), no auto-commit on `test_wrong`, and a kill switch (label `triage:manual`).

### Phase C — Playwright pilot, one browser flow (medium risk)

Goal: AISD parity on the layer they actually used Playwright for.

Deliverables:

- [ ] Picked browser flow + frontend repo (decision needed before Phase C starts — see §10).
- [ ] `playwright.config.ts` + one `*.spec.ts` for the canonical flow.
- [ ] Test Author agent grows the `playwright` output mode; `domain-context.yaml` carries `ai_generation_targets`.
- [ ] CI runner job: `mcr.microsoft.com/playwright:vX-jammy`, sharded, sub-5-min target.
- [ ] Trace artifact uploaded on failure, consumed by Doc Summarizer.

Risk: medium. New runner stack, new flake mode, new selectors. Mitigation: pilot one flow only; `@playwright @ignoreAtPRTest` initially; flip to blocking only after 50 stable green runs.

### Phase D — Perf Author + non-blocking gate (medium risk)

Goal: the perf coverage AISD bakes into CI. Initially warning-only.

Deliverables:

- [ ] Perf Author agent emits k6 (preferred — JS, easy to author) or Gatling (Java, matches our stack — pick at start of phase) scripts from the same AC list.
- [ ] CI job runs perf in PR phase, posts SLO comparison vs main.
- [ ] Warning-only at first; block on regression > threshold (set per-team in `domain-context.yaml`, e.g. `perf_regression_block_pct: 10`) only after a 50-run stable-comparison baseline is collected.

Risk: medium. Perf flakiness is real. Run on a dedicated runner pool, not shared with functional tests.

### Phase E — Doc Summarizer + close the loop (low risk)

Goal: the auto-doc property of AISD's pipeline.

Deliverables:

- [ ] Summarizer reads Karate JSON + Playwright trace + Triage classification.
- [ ] Posts a structured PR comment per CI run (replaces today's static template).
- [ ] Patches the Lark Task with run-time results (today's flow only patches at generation time).

Risk: low. Read-only side effects; failure mode is a missing comment.

---

## 9. Pre-conditions and asks

These map to existing decision points in `AI-Testing-Technical-Design.md §11.5`. Nothing new is being asked here that isn't already in flight; this plan just makes the asks specific.

| # | Pre-condition | Status today | Owner |
| --- | --- | --- | --- |
| P1 | LLM gateway accessible in CI (not just dev box) | Wired in `poc.py`; not exercised in CI | Eng leader + Platform (D3 in §11.5) |
| P2 | LLM cost cap enforced (`ai_test_gen_max_llm_cost_per_day_usd`) | Specified in §7, not implemented | Test Gen Service owner |
| P3 | One pilot Karate target repo with `domain-context.yaml` | ✅ `traveloka/fpr-fprtckt` (live POC) | Done |
| P4 | One pilot frontend repo for Phase C | Not picked | Eng leader (this is a *new* decision delta from §11.5) |
| P5 | CI runner pool capacity for Playwright + perf | Default GHA Linux runners cover Phase A/B; Phase C/D may need self-hosted | Platform |
| P6 | QA representative for Reviewer agent calibration | D5 in §11.5 (dedicated QA per pilot) | QA lead |

**Concrete decision delta from §11.5 introduced by this plan:**

- **D9 (new): Playwright pilot frontend repo.** Recommendation: pick the booking funnel host repo because it has the highest cross-service surface and matches AISD's case study scope. Alternative: defer until Phase B is green (avoid concurrent new-stack risk).

---

## 10. Risks, caveats, and what we're not claiming

**What this plan claims:**

1. The agent decomposition pattern (Phase A) will reduce *test creation time* on Stage 1A by a meaningful margin. The exact margin depends on prompt iteration; AISD reports 70%, OpenObserve reports a comparable 45-60 min → 5-10 min for related tasks. We should not promise a number until we've measured one.
2. The Failure Triage agent (Phase B) is the lever for regression cycle compression. This is a recoverable, high-value, medium-risk bet.
3. Playwright is *additive*, not a replacement for Karate.

**What this plan does not claim:**

- That we will hit AISD's exact numbers. AISD's customer was a single B2B SaaS app; we are a multi-service platform. The shape of the wins should generalize; the magnitude will differ.
- That multi-agent eliminates human review. AISD explicitly keeps humans in the loop ("human reviews + approves before they enter the suite", "human review only on edge cases"). So do we — the Reviewer agent is a *first pass*, not the gate. Gate is still the Draft PR.
- That this is cheap. LLM cost grows ~5x per request (5 agents instead of 1). Mitigated by: caching identical agent inputs (hash on prompt), capping retries at N=2 in the Reviewer loop, the daily cost cap from §7. Expected ceiling is well within the $50/day budget at one pilot team's request volume; needs measurement.

**Honest risks:**

- **Reviewer false-positives.** The Reviewer agent could reject good tests. Mitigation: log every rejection with reason; sample-audit weekly; tune prompt.
- **Triage false-negatives on `real_bug`.** Worst case is a real bug classified as flaky and silently rerolled. Mitigation: any test that fails ≥2x in a 24h window auto-escalates to `real_bug` regardless of agent classification.
- **Playwright maintenance debt.** One suite is cheap, ten is not. Phase C is gated by stability data, not by appetite.
- **Prompt drift across 5 agents.** Today there's one prompt to maintain; tomorrow there are five. Mitigation: prompt-version pinned in `model_metadata`; replay tests on every prompt change.

---

## 11. What lands in this repo vs target repos

This POC repo (`ai-test-gen-poc`) gains:

- `tools/test_gen/agents/` (new — Phase A)
- `tools/test_gen/prompts/` (split into 5 templates — Phase A)
- `tools/test_gen/tests/fixtures/` (new, replay fixtures per agent — Phase A)
- Perf Author agent module (Phase D)
- Doc Summarizer agent module (Phase E)
- This planning doc + cross-links

Target repos (e.g. `traveloka/fpr-fprtckt`, plus the eventual frontend repo) gain:

- `.github/workflows/triage-failed-tests.yml` (Phase B)
- `playwright/` directory + CI job (Phase C, frontend repo only)
- `perf/` directory + CI job (Phase D)
- `domain-context.yaml` field `ai_generation_targets` (additive)

No target-repo work happens in this scaffold. Target-repo PRs are opened via the existing `handoff.sh` flow.

---

## 12. References

- AISD case study (the one the user asked about): https://aisoftwaredev.io/case-studies/qa-transformation/index.html
- OpenObserve "Council of Sub Agents" (multi-agent precedent with published internals): https://openobserve.ai/blog/autonomous-qa-testing-ai-agents-claude-code
- TestDino Claude Code + Playwright 4-agent pipeline (file-based handoff pattern): https://testdino.com/blog/claude-code-with-playwright/
- Our framework that this plan is a delta on: [`docs/AI-Testing-Technical-Design.md`](./AI-Testing-Technical-Design.md)
- POC artifacts: [`docs/POC-RUN-LOG.md`](./POC-RUN-LOG.md), [`README.md`](../README.md)
- Existing Stage 1A code: [`tools/test_gen/poc.py`](../tools/test_gen/poc.py), [`tools/test_gen/prompts/stage1a-lark-task.j2`](../tools/test_gen/prompts/stage1a-lark-task.j2)
