# Leader Review — Demo Script

> **Total time**: 25 minutes (15 min demo + 10 min Q&A buffer)
> **Audience**: Eng leader (+ optionally QA lead)
> **Goal**: Get greenlight on Phase 1 + parallel Stage 2B

---

## Pre-meeting Checklist (30 min before)

- [ ] Open these 4 tabs:
  1. [`EXEC-SUMMARY.md`](./EXEC-SUMMARY.md) — render in GitHub or VS Code preview
  2. [Lark task t291051](https://applink.larksuite.com/client/todo/detail?guid=b08d81ca-1a06-4eb0-af52-ab620a925648&suite_entity_num=t291051) — show the description got patched with PR link
  3. [Draft PR #1573](https://github.com/traveloka/fpr-fprtckt/pull/1573) — files changed view
  4. [POC repo](https://github.com/panlina-cmd/ai-test-gen-poc) — `docs/` folder
- [ ] Open `AI-Testing-Technical-Design.md` §0 (Exec Summary) and §6.2 (Decision Points) bookmarked
- [ ] Have `domain-context.yaml` and `prompts/stage1a-lark-task.j2` ready to show if leader asks "how does the LLM know our domain?"
- [ ] Slack/Lark messages muted

---

## The 25-Minute Flow

### 0:00 – 1:00 · The Hook

> "I have a demo today that turns one of my real Lark tasks into a Draft PR with 8 Karate scenarios on `fpr-fprtckt`, fully traceable both directions. I want 25 minutes — 15 to walk you through, 10 for your questions and decisions. By the end I'm asking for one team for one month."

Open `EXEC-SUMMARY.md` TL;DR + the box of 2026 numbers (-90%, -80%, -98%, $500K, 89%).

> "These aren't projections. These are 2026 enterprise case studies. The market is $57B → $653B by 2034. The question isn't *if* — it's whether we build it for ourselves or rent it from a vendor."

---

### 1:00 – 4:00 · The Problem & Why Now

Show §1 (Problem Statement) — keep it to the table:
- 50% coverage, QA bottleneck, requirements disconnected from tests, E2E non-blocking, high maintenance.

> "The deepest one is requirements disconnected from tests. We write tests *after* the code, so we never measure whether the code actually meets the AC. Our AC coverage today is zero by definition."

Show §3.1 — **Code-Driven vs Requirement-Driven** (the contrast box).

> "This is the philosophical shift. Same as TDD vs writing tests after, but at the feature level. Academic SOTA — APITestGenie 2026 — gets 89% valid test generation from requirements + API spec. We're not pioneering, we're catching up."

---

### 4:00 – 6:00 · The Framework (1 minute, no deep dive)

Show §3.3 architecture picture (4 stages × 2 paths each). Don't read it.

> "Four stages: Requirement, Development, Release, Production. Each stage has a generation path and a runtime path. They're complementary — you can roll any combination. Today's POC is **only Stage 1A**, the requirement → test path. We can also flip on Stage 2B — Copilot regression for legacy code — in parallel without conflict."

---

### 6:00 – 14:00 · LIVE DEMO (8 minutes)

This is the meat. Show artifacts in order:

**6:00 — Lark task as input**
- Open Lark task t291051. Scroll to description.
- > "This is unstructured. No `[AC1]` `[AC2]` markers — just product discussion. We deliberately picked this to prove AC extraction works on real-world prose."

**7:30 — The LLM prompt**
- Open `tools/test_gen/prompts/stage1a-lark-task.j2` in POC repo.
- > "The prompt has three parts: (1) the raw Lark text; (2) `domain-context.yaml` — invariants, conventions, key concepts of fprtckt; (3) strict output JSON contract. This is the *Spec-to-Eval* discipline from the 2026 Tianpan paper — convert prose to falsifiable criteria *before* generating tests."
- Briefly open `domain-context.yaml` — point at `invariants:` (`totalFare = baseFare + tax + surcharge + serviceFee`).
- > "This is per-service. Other teams write their own."

**9:00 — The output: Draft PR**
- Open PR #1573, Files Changed tab.
- > "Two `.feature` files + 8 JSON fixtures, in `service-test/.../fprtckt/campaignRulesService/ai-generated/req-t291051/`. The path follows fprtckt's existing convention. Tags are visible at top of every feature file."
- Click on `searchFormCondition.feature`, scroll to top.
- Highlight the banner header + tags: `@fprtckt @ai-generated @req-t291051 @assumed-spec @ignoreAtPRTest`.
- > "Every AI test is tagged for provenance. `@assumed-spec` means the AI is guessing the API contract — reviewer must reconcile against PRD before removing. `@ignoreAtPRTest` keeps CI green while we work — these are TDD-style RED tests, expected to fail until impl lands."

**11:00 — Bi-directional trace**
- Switch to Lark task description, scroll to bottom.
- > "Notice the task description got patched with a link back to PR #1573. Same on the PR side — body links back to the task. Bi-directional, so we can never lose the chain."

**12:00 — PR body**
- Show PR body — extracted ACs, model & prompt metadata, review checklist, assumptions to validate.
- > "PR body is templated. Reviewer sees what the AI extracted, what model + prompt produced this, what assumptions need PRD validation, and the auto-merge eligibility checklist. This is our explainability + TRiSM story for Gartner."

**13:00 — Honest pause**
- > "Two caveats. First: the LLM call itself was wired to the gateway but not run end-to-end in this run — sandbox couldn't reach `genai.stg.tvlk-data.com`. Easy fix in production. Second: tests are RED until impl. That's *intentional* — tests-before-code. Phase 1 will validate them flipping GREEN as code lands."

---

### 14:00 – 18:00 · Industry Positioning (4 minutes)

Open §2 (Industry Validation) of the design doc.

**§2 case studies (1 min)** — let the table speak. Highlight Trusted Shops -90% and B2B SaaS -98%.

**§C.2 tool comparison (2 min)** — the build-vs-buy table. Read out the "Where it fits us" column.

> "Three reasons we keep Stage 1A custom and not buy testRigor or Mabl: (1) tests stay in our repos, refactorable; (2) we're already integrated with Meegle + Lark + GitHub Enterprise — the glue is half the value; (3) LLM swap-ability — we're not betting on one vendor's model. We're not against vendor tools — Applitools for visual, Mabl for frontend E2E remain on the table for Phase 3."

**§C.3 (1 min)** — Gartner capabilities (agentic, self-healing, explainability, TRiSM). Map each to our framework.

> "Every Gartner-required capability has a concrete artifact in our framework today, not a roadmap promise."

---

### 18:00 – 22:00 · The Ask (4 minutes)

Open `EXEC-SUMMARY.md` "The Ask" table + §6.2 of the design doc.

> "Five things I need:
> 1. Phase 1 greenlight — flight-pricing, 3 requirements, 1 month.
> 2. 2 engineering weeks of my time for adapter polish + CI workflow.
> 3. One QA dedicated to the pilot — they own AC quality.
> 4. $50/day LLM budget cap, ~$1.5K/month.
> 5. Approve parallel Stage 2B activation — Copilot license is already there.
>
> Three decisions I want your read on (D1, D2, D4, D6 in §6.2): pilot scope, trigger source, Stage 2B parallel rollout, and when we flip the Acceptance Gate from warn to blocking."

Pause. Let leader respond.

---

### 22:00 – 25:00 · Buffer

Reserved for whichever decisions/concerns come up.

---

## Anticipated Questions & Prepared Answers

**Q: How do we know the AI tests are correct?**
A: We don't — that's why every AI test is tagged `@ai-generated` and goes through Draft PR with mandatory human review. The KPI we track is *rejection rate*. Industry best-in-class is 8-10%. If we hit >25% on Phase 1, we tune the prompt or pause the pilot.

**Q: What about LLM cost at scale?**
A: At ~$0.50 per generation (gemini-2.5-flash) and ~50 requirements/month per team, that's $25/month/team. Cap is $50/day — kill-switch in `feature_flags.ai_test_gen_max_llm_cost_per_day_usd`. Costs are negligible vs QA hours saved.

**Q: Won't this just create more PRs to review?**
A: Yes, ~2-5 PRs/week per team. But (a) AI-generated PRs are smaller and conventionally formatted, so review is faster than human-written tests; (b) the QA review *is* the AC review — we'd be doing it anyway, just earlier.

**Q: Why didn't you use Copilot directly?**
A: We will — that's Stage 2B. But Copilot is *code-driven* (it generates tests from PR diffs). Stage 1A is *requirement-driven* (tests from AC, before code exists). They're orthogonal — best is to run both.

**Q: What if Meegle isn't ready?**
A: Lark Task is the bootstrap path (POC mode, validated). We don't need Meegle for Phase 1.

**Q: Can other teams just copy this?**
A: For Phase 1, yes — the pattern is `domain-context.yaml` + `copilot-instructions.md` per-repo. For Phase 3, we should consider extracting the pipeline into a shared service.

**Q: How does this avoid vendor lock-in?**
A: All artifacts (tests, fixtures, configs) live in our git. The Test Gen Service is ~500 lines of Python. LLM provider is a single config knob. We can stop using AI tomorrow and the tests still run.

**Q: What's the rollback if it goes wrong?**
A: Per-team kill-switch via `feature_flags.ai_test_gen_enabled = false`. Stops generation. Existing AI tests in repos stay (they're regular Karate tests with tags).

**Q: How do we measure success of Phase 1?**
A: Three KPIs:
- Rejection rate <15%
- AC-to-test coverage 100% on pilot requirements
- Time from "AC frozen" to "tests in main" reduced ≥50%

**Q: What about competitor evaluation? Did you benchmark against testRigor?**
A: Not yet — that's D8 in §6.2. I'd recommend a single-requirement bake-off in Phase 2 if you want hard ROI numbers. Cost is ~1 engineering week.

---

## What NOT to do in the meeting

- ❌ Don't open the LLM gateway code — too implementation-detail
- ❌ Don't dive into all 4 stages × 2 paths — just say "complementary, can mix"
- ❌ Don't apologize for the @assumed-spec tag — it's a *feature*, not a workaround
- ❌ Don't promise Phase 2/3 dates — we earn those based on Phase 1 results

## What MUST happen in the meeting

- ✅ Show the live PR — proof beats prose
- ✅ Show bi-directional Lark ↔ PR linkage — that's the wow moment
- ✅ Land the 5 asks explicitly — don't let it end fuzzy
- ✅ Close with: "Can we start Phase 1 next sprint?"
