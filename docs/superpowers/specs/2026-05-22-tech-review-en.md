# AI-Driven Integration Test Platform — Tech Review

> **Team:** Flight Pricing (fprtckt)  
> **Author:** Pan Lina  
> **Date:** 2026-05-22  
> **Status:** In Progress (Flow A MVP done, Flow B building)

---

## 1. Problem

| Pain Point | Current State | Goal |
|------------|---------------|------|
| Slow feature verification | Manual integration test writing, long PR cycle | PR push → AI auto-generates tests → CI runs → 2-5 min feedback |
| Difficult regression detection | Implicit regressions rely on manual QA | Every PR auto-compares old/new response → AI classifies diff |
| Low test coverage | 146 modules, ~50% automation coverage | AI continuously accumulates service tests, steadily increasing coverage |

---

## 2. Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                    Trigger (fpr-fprtckt repo)                        │
│   PR push  │  /approve-spec comment  │  Lark Bot  │  Manual        │
└───────────────────────────┬─────────────────────────────────────────┘
                            │  workflow_dispatch (Cross-Repo)
┌───────────────────────────▼─────────────────────────────────────────┐
│                    AI Agent (Separate repo: ai-test-gen-poc)         │
│                                                                      │
│   ┌──────────────────────┐         ┌──────────────────────┐        │
│   │   Flow A             │         │   Flow B             │        │
│   │   Feature Test Gen   │         │   Regression Replay  │        │
│   └──────────┬───────────┘         └──────────┬───────────┘        │
│              │                                  │                    │
└──────────────┼──────────────────────────────────┼───────────────────┘
               │                                  │
┌──────────────▼──────────────────────────────────▼───────────────────┐
│                    Output (Write back to fpr-fprtckt PR)             │
│   GitHub Check Run  │  PR Comment  │  Lark Card  │  Auto PR        │
└─────────────────────────────────────────────────────────────────────┘
```

**Key Design Decisions:**

| Decision | Choice | Rationale |
|----------|--------|-----------|
| AI Agent code location | Separate repo (ai-test-gen-poc) | Decoupled, reusable across services, independent iteration |
| Trigger mechanism | GitHub Actions workflow_dispatch | Zero infra maintenance, native PR context |
| LLM | Gemini 2.5 Flash | Low cost, fast, existing gateway available |
| Test framework | Karate (reuse existing) | Team already has service-test infrastructure and CI |
| Cross-repo communication | Classic PAT + workflow_dispatch | Simple, reliable, no additional services needed |

---

## 3. Flow A: New Feature Test Generation

**Trigger condition:** PR introduces a new feature (LLM Planner auto-determines)

```
PR push → Planner determines Flow A is needed
    → Context Agent collects PR diff + code + seeds
    → Generator Agent (Gemini) generates YAML test spec
    → Reviewer Agent (≤3 rounds self-review)
    → spec_to_karate.py converts to .feature file
    → Git push to PR branch
    → fpr-fprtckt CI auto-executes (ECS sandbox)
    → GitHub Check "AI Integration Test" displays results
```

**Accumulation:** Generated `.feature` files become permanent service tests after merge, auto-replayed on every PR CI run.

**Current status:** ✅ MVP completed (end-to-end working)

---

## 4. Flow B: Regression Replay

**Trigger condition:** Nearly all PRs (safety net)

```
PR push → Load all seeds (6 endpoints, full replay)
    → Start dual-image sandbox: old (main) + new (PR)
    → Send identical requests to both old & new
    → JSON deep diff to compare responses
    → AI Classification (Gemini): expected / regression / noise
    → GitHub Check "Regression Replay" displays results
```

**Dual-image implementation:**
- Reuse existing docker-compose infrastructure (Postgres, Redis, Mongo, WireMock, LocalStack)
- Add a new `fprtckt-new` container (different image tag, different IP)
- fprtckt does not write to DB (only writes to Redis cache), both instances share infra without conflicts

**Accumulation:** Seeds + ignore rules + baseline serve as regression spec, continuously accumulated.

**Current status:** 🚧 Building (Week 1-2)

---

## 5. Result Presentation

### 5.1 Flow A — GitHub Check

A **"AI Integration Test"** card appears in the PR's Checks tab:

```
✅ AI Integration Test — All 12 scenarios passed
   Duration: 4m 12s | Coverage: 85/100

   ├── ✅ connecting_happy_path: 200 OK, response matches
   ├── ✅ connecting_multi_segment: 200 OK, 3 fares returned
   ├── ❌ connecting_negative_price: Expected 400, got 500
   └── ...
```

### 5.2 Flow B — GitHub Check

A **"Regression Replay"** card appears in the PR's Checks tab:

```
✅ Regression Replay — No regressions detected

   Endpoint              Seeds   Pass    Diff
   /calculate/connecting   15     15 ✅    0
   /calculate/agentfare    10      9 ✅    1 🔄
   /pricing/ncrules         8      8 ✅    0
   /calculate/bundling     12     12 ✅    0

   🔄 Expected Changes: 1
     • /calculate/agentfare: surcharge field added (matches PR intent)

   ❌ Regressions: 0
   🔇 Noise: 0
```

### 5.3 Lark Notification

After completion, a Lark Card is sent to the team group chat, including pass/fail summary + link to full report.

---

## 6. Planner Routing (When to Run Which Flow)

| Trigger Scenario | Flow A | Flow B | Notes |
|------------------|:------:|:------:|-------|
| PR push — new feature | ✅ | ✅ | Both flows run |
| PR push — refactor/fix | ❌ | ✅ | Only verify nothing is broken |
| PR push — config/test only | ❌ | ✅ | Low risk, lightweight regression |
| Bot `@testgen genspec` | ✅ | ❌ | Manually request test generation |
| Bot `@testgen regression` | ❌ | ✅ | Manually request regression run |

**On PR push, the LLM Planner Agent auto-determines** (analyzes PR title + file list + diff summary), cost: one LLM call (~a few hundred tokens).

---

## 7. Cost Analysis

| Item | Flow A | Flow B |
|------|--------|--------|
| LLM calls | ~3-5 per PR (Generator + Reviewer) | ~1 per PR (Classifier) |
| Token estimate | ~5000-10000 tokens/PR | ~2000 tokens/PR |
| Compute | ECS sandbox 4-5 min | Docker dual-image 2-3 min |
| Trigger frequency | Only new feature PRs (~30%) | Nearly all PRs (~90%) |
| Gemini Flash cost | ~$0.01-0.02/PR | ~$0.005/PR |

---

## 8. Implementation Timeline

| Phase | Content | Timeline | Status |
|-------|---------|----------|--------|
| **Phase 1** | Flow A MVP: AI generation → Karate → CI → Check | Week 1-2 | ✅ Done |
| **Phase 2** | Flow B MVP: Dual-image replay → diff → AI classification → Check | Week 3-4 | 🚧 In Progress |
| **Phase 3** | Enhancements: Lark Bot interaction, blocking signal, auto seed recording | Week 5-6 | Planned |
| **Phase 4** | Production Hardening: Monitoring, fallback, extension to other services | Week 7-8 | Planned |

---

## 9. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Unstable AI-generated test quality | False positives/negatives | Reviewer Agent ≤3 rounds self-review + manual approve gate |
| Inaccurate regression classification | Developers lose trust | Initially report-only (non-blocking), enable blocking after accuracy threshold is met |
| GHA runner resource/timeout | Long-running PRs get stuck | 6h timeout safeguard + manual cancellation option |
| Slow dual-image startup | PR feedback cycle lengthens | Docker layer cache + pre-pull base image |
| LLM API unavailable | Pipeline failure | Graceful degradation (skip AI, report raw diff directly) |

---

## 10. Future Extensions

- **Extension to other services:** fpr-fare-engine, fprlari only need trigger workflow + endpoint configuration
- **Production traffic recording:** Low sampling + PII scrub → continuously update seeds
- **Blocking signal:** After accuracy reaches threshold, regression = block merge
- **Self-healing:** Test failure → AI auto-fix → re-run
