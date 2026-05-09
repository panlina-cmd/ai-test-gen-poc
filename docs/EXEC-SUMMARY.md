# AI-Powered Testing — One-Page Summary

> Companion to [`AI-Testing-Technical-Design.md`](./AI-Testing-Technical-Design.md). Read this first.

---

## TL;DR

We built and ran an end-to-end POC: a real Lark task became a Draft PR with 8 AI-generated Karate scenarios on `traveloka/fpr-fprtckt`, with full bi-directional traceability, in under 30 minutes of human-hands time. We're asking for greenlight to roll Phase 1 to one team for one month.

---

## The Problem (today's pricing-services testing)

| Pain | Cost |
| --- | --- |
| ~50% automated coverage; QA blocks releases | Slow release cadence |
| Tests written *after* code from Meegle requirements | AC coverage unmeasured; defects escape |
| E2E tests don't gate deploys | False sense of safety |

---

## What 2026 says about AI testing

| Source | Result |
| --- | --- |
| **Meta TestGen-LLM** (Instagram + Facebook, FSE 2024) | **73% engineer acceptance rate**; improved 11.5% of all classes attempted |
| **Meta ACH** (Android Kotlin, Q4 2024) | **10,795 classes** processed at scale; same 73% acceptance |
| Trusted Shops (BrowserStack) | **-90%** test creation effort |
| Insurance enterprise (CoTester) | **-80%** test creation time |
| B2B SaaS (Claude + Playwright) | Regression **3 weeks → 4 hours** (-98%); **-65%** prod bugs |
| Clearpoint Strategy (Checksum) | 250 E2E in 1 month; **$500K/yr** saved |
| APITestGenie (arXiv 2026) | **89%** valid test scripts from requirements + spec |
| Mutation-score reality (2026 IEEE) | LLM tests catch only **58-62%** of bugs vs **78%** human; AI+human review = **74%** |
| AI testing market | $57.5B (2024) → $653B (2034), **27.5% CAGR** |

The decision is no longer "if" — it's "how fast and how disciplined".

---

## Our Approach in One Sentence

**Requirement-Driven Testing**: tests generated from acceptance criteria *before* code is written, validated through a **Generate-and-Filter** pipeline (Meta-style), measured by **mutation score** (not coverage), and gated by human review through Draft PRs.

A 4-stage framework with **AI applied across all 8 sub-stages**:

| Stage | AI role | Stage | AI role |
| --- | --- | --- | --- |
| 1A req-driven gen | ★★★★ Generator | 3A QA conversion | ★★★★ Bulk converter (largest legacy ROI) |
| 1B contract | ★★ Drafter + risk classifier | 3B E2E | ★★★ Journey stitcher + self-heal |
| 2A property-based | ★★ Invariant translator (jqwik) | 4A health runner | ★★★ Failure classifier + anomaly detect |
| 2B Copilot regression | ★★★★ Generator | 4B prod observability | ★★★ Incident → test feedback loop |

All 8 stages plug into **one** Test Gen Service + **one** test-master quality reference (introduced in §5.1 of the design doc, with the per-stage loading map in Appendix A). Teams enable stages incrementally per their `feature_flags.stages_enabled`.

**Three architectural choices that align us with 2026 best practice:**
1. **Generate N candidates → filter to ~25%** (Meta TestGen-LLM pattern); not one-shot generation
2. **Mutation testing as quality KPI** (PIT for Java); coverage % rewards quantity, mutation rewards meaningfulness
3. **Prompt regression suite** (Promptfoo-style golden eval); every prompt change goes through CI before shipping

**One operating model that scales:**
A single internal Test Gen Service (FastAPI). Each team adds 2 config files + 1 workflow to their repo. <4 hours onboarding. Tests, CI, and ownership stay with each service team. See §7 of the design doc.

---

## POC Results (2026-05-07, real run)

```
Lark task t291051 "[Campaign Support] Search Form Condition Type or Route N sign"
   │  (free-form prose, no [ACn] markers)
   ▼
AI extracted 7 testable Acceptance Criteria
   │
   ▼
Generated 2 Karate .feature files + 8 JSON fixtures
   │  tagged: @fprtckt @ai-generated @req-t291051 @assumed-spec @ignoreAtPRTest
   ▼
Draft PR  →  traveloka/fpr-fprtckt #1573
   │
   ▼
Lark task auto-patched with PR link  ✅ bi-directional trace
```

**Validated patterns**: AC extraction from unstructured prose; convention-following file paths; `@assumed-spec` tag for honest "I'm guessing the API" flagging; `@ignoreAtPRTest` so tests-before-code don't break CI; worktree-isolated branch creation.

**Honest gaps**: real LLM gateway call still env-bound; AC change workflow not yet exercised; Meegle integration deferred to Phase 2.

---

## Why Build (not just buy testRigor / Mabl / Diffblue)

1. **No commercial tool fills the Stage 1A layer.** Diffblue does Java *unit* tests from existing code (81% coverage, best-in-class commercial). testRigor/Mabl/Functionize do UI. **Req-driven *acceptance* test gen for Karate is novel ground** — we surveyed.
2. **Tests stay in our repos** — refactorable, code-reviewed, git-tracked. Vendor cloud tests aren't.
3. **Plugs into our existing surfaces** — Meegle, Lark, GitHub Enterprise, Karate. Vendors require workflow re-shaping.
4. **LLM choice freedom** — gpt-4o ↔ gemini-2.5-flash ↔ claude on a YAML flip; no model lock-in.
5. We will still *use* the right vendor at the right layer — Diffblue for Stage 3A legacy unit tests (Phase 3 trial), Copilot for Stage 2B (already paid for), Applitools for visual (Phase 3+).

---

## The Ask — 5 Items

| # | Ask | Why |
| --- | --- | --- |
| 1 | **Greenlight Phase 1** — flight-pricing team, 3 real requirements, 1 month | Build evidence at production scale |
| 2 | **2 engineering weeks** for Lark adapter polish + CI workflow | Make Phase 1 mergeable |
| 3 | **1 dedicated QA per pilot team** | They own AC quality + measure rejection rate |
| 4 | **LLM budget** — $50/day cap (~$1.5K/month) | Run real prompts at scale |
| 5 | **Approve parallel Stage 2B activation** with existing Copilot license | Fastest time-to-value, no new infra |

Three open decisions for the leader (full table in §6.2):
- Roll-out sequencing after pilot (Pricing → Booking → Payment vs highest-defect first)
- Build a *shared* Test Gen Service (Phase 3) vs replicate-per-team
- Vendor benchmark budget — quantify ROI of custom vs testRigor/Mabl on one requirement

---

## What this is **NOT**

- ❌ AI replacing QA. We're shifting QA upstream into AC definition + review.
- ❌ Zero-touch generation. Best-in-class is **8-10% rejection rate**; we plan for it via mandatory Draft PRs.
- ❌ A vendor product purchase decision today. That's Phase 3.
- ❌ Locked to flight-pricing forever. Framework is 4-stage and team-config driven.

---

## Decision Today

**Approve Phase 1 (1 team, 1 month) and parallel Stage 2B activation.**
Everything else is ours to figure out — leader's call needed only on D1, D2, D4, D6 in §6.2.

---

**Live POC**: https://github.com/panlina-cmd/ai-test-gen-poc
**Real PR**: https://github.com/traveloka/fpr-fprtckt/pull/1573
**Lark task**: `t291051`
