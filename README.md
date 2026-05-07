# AI Test Gen POC — Lark Task → Karate Tests → PR

End-to-end POC implementing **Stage 1A** of the [AI Testing Technical Design](docs/AI-Testing-Technical-Design.md):
turn a Lark Task (free-form requirement / AC list) into a reviewable Draft PR with Karate test scaffolding.

```
Lark Task ──poll/event──▶ Test Gen Service ──▶ GitHub Draft PR ──reviewed──▶ Lark Task closed
```

## For leaders / first-time readers

> Read these in order:
> 1. **[`docs/EXEC-SUMMARY.md`](docs/EXEC-SUMMARY.md)** — one-pager (5-min read)
> 2. **[`docs/AI-Testing-Technical-Design.md`](docs/AI-Testing-Technical-Design.md) §0 + §11.5** — Executive Summary & Decision Points
> 3. **[`docs/DEMO-SCRIPT.md`](docs/DEMO-SCRIPT.md)** — 25-min walkthrough script
> 4. **[`docs/MULTI-AGENT-PLAYWRIGHT-PLAN.md`](docs/MULTI-AGENT-PLAYWRIGHT-PLAN.md)** — landing plan for the AISD multi-agent (Claude + Playwright) case study cited below
> 5. **[Draft PR #1573](https://github.com/traveloka/fpr-fprtckt/pull/1573)** — the actual output

## Why this POC matters (in 2026 numbers)

| | |
| --- | --- |
| Best-in-class enterprise reduction in test creation effort | **-90%** (Trusted Shops / BrowserStack) |
| Best-in-class regression cycle reduction | **3 weeks → 4 hours (-98%)** (B2B SaaS / Claude+Playwright) — landing plan: [docs/MULTI-AGENT-PLAYWRIGHT-PLAN.md](docs/MULTI-AGENT-PLAYWRIGHT-PLAN.md) |
| Production bug reduction in same case | **-65%** |
| Academic SOTA for req-driven test generation | **89%** valid scripts (APITestGenie 2026) |
| AI testing market CAGR 2024 → 2034 | **27.5%** ($57B → $653B) |
| % of testers globally already using AI test gen | **~40%** (Avo 2026) |

We're choosing **build-our-own** for Stage 1A (see design doc §9.3) because tests must live in our repos, plug into Meegle/Lark/GitHub Enterprise natively, and stay LLM-agnostic — none of which the vendor SaaS tools (testRigor / Mabl / Functionize) do.

## Why Lark Task as the trigger

Most teams don't have Meegle webhooks wired yet. We validate the AI test-generation quality *today* using Lark Task as both the trigger source and the human review surface. Once quality is good enough, the trigger flips to Meegle without changing the rest.

## Live demo run (2026-05-07)

| Input | [`t291051 [Campaign Support] Search Form Condition Type or Route N sign`](https://applink.larksuite.com/client/todo/detail?guid=b08d81ca-1a06-4eb0-af52-ab620a925648&suite_entity_num=t291051) — free-form prose, no `[ACn]` markers, no API spec |
| --- | --- |
| AC extraction | 7 testable ACs auto-extracted from prose (incl. 2 explicit regression-fixes) |
| Generated artifacts | 2 `.feature` files (8 scenarios), 8 JSON request fixtures |
| Target repo | `traveloka/fpr-fprtckt`, branch `ai-tests/req-t291051` |
| Path in repo | `service-test/src/test/java/fprtckt/campaignRulesService/ai-generated/req-t291051/` |
| Tags applied | `@fprtckt @ai-generated @req-t291051 @assumed-spec @ignoreAtPRTest` |
| Draft PR | https://github.com/traveloka/fpr-fprtckt/pull/1573 |
| Lark task patched | description appended with AC list, generated files, assumptions, open questions |

Full trace: [docs/POC-RUN-LOG.md](docs/POC-RUN-LOG.md)
Draft PR body: [docs/PR-BODY-DRAFT.md](docs/PR-BODY-DRAFT.md)

## Repo layout

```
ai-test-gen-poc/
├── README.md                     # ← you are here
├── domain-context.yaml           # fprtckt invariants & conventions (LLM input)
├── copilot-instructions.md       # repo-level rules for any AI coding agent
├── docs/
│   ├── AI-Testing-Technical-Design.md   # full framework design
│   ├── EXEC-SUMMARY.md                  # one-pager for leadership
│   ├── DEMO-SCRIPT.md                   # 25-min meeting walkthrough
│   ├── POC-RUN-LOG.md                   # full trace of the 2026-05-07 run
│   └── PR-BODY-DRAFT.md                 # PR body template (used by handoff.sh)
├── service-test/                  # mirrors fprtckt's layout for reference
│   └── src/test/java/fprtckt/ai-generated/req-t291051/
│       ├── searchFormCondition.feature
│       ├── routeNSign.feature
│       └── data/                 # 8 JSON fixtures
└── tools/test_gen/
    ├── poc.py                    # main script: Lark task → branch + commit
    ├── smoke_llm.py              # health check for the LLM gateway
    ├── handoff.sh                # one-shot interactive runner
    └── prompts/
        └── stage1a-lark-task.j2  # prompt template
```

## Quickstart

```bash
# 1. Install deps
pip3 install --user httpx pyyaml

# 2. Smoke test the LLM gateway
cd tools/test_gen
LLM_API_KEY=sk-xxx python3 smoke_llm.py
# expects: [smoke] OK

# 3. Run the full flow against a Lark task
LARK_APP_ID=cli_xxx \
LARK_APP_SECRET=xxx \
LLM_API_KEY=sk-xxx \
python3 poc.py --task-guid <GUID>

# 4. Or use the interactive handoff script (commits + push + Draft PR)
./tools/test_gen/handoff.sh
```

## Status

- [x] Repo skeleton, domain context, prompt template
- [x] Live demo: Campaign Support task → tests in `fpr-fprtckt:ai-tests/req-t291051`
- [x] Lark MCP wiring: read task, patch description, custom fields
- [x] Worktree-based commit (doesn't disturb dev's working branch)
- [x] SAML SSO push to `traveloka/fpr-fprtckt`
- [x] `@ignoreAtPRTest` tag prevents PR CI breakage during placeholder phase
- [ ] LLM call end-to-end (gateway wired but not run end-to-end yet)
- [ ] Lark event subscription (currently uses MCP polling)
- [ ] GitHub Issue → Copilot Agent assignment (POC opens PR directly; production should go through Copilot per design §1A.1)
- [ ] Bi-directional Meegle field updates (deferred to Phase 2)

## Known limitations

1. **Service name is a placeholder** — `campaignRulesService` was a reasonable guess from the Lark task description. PRD review must confirm or rename. Current `@assumed-spec` tag flags this; reviewer renames the directory + drops the tag.
2. **API contract assumed** — `POST /api/campaign/match` and the response schema (`{matched, matchedBy, matchReason, ...}`) were inferred from the prose. PRD reconciliation pending.
3. **Tests will FAIL when run** today — that's by design (Stage 1A = tests before code). `@ignoreAtPRTest` keeps them out of PR CI until they're reconciled.

See [docs/POC-RUN-LOG.md §Open questions](docs/POC-RUN-LOG.md) for what to validate.

## Next slices (not yet started)

| Stage | Description | Why next |
| --- | --- | --- |
| 2B | Copilot Agent auto-regression on PR diff | Existing Copilot license; fastest time-to-value |
| 1A v2 | Re-run on a task with a real PRD | Validate LLM quality on structured input |
| 3A | Bulk-convert QA manual cases to Karate | Largest coverage uplift |

## License

Internal Traveloka use. Not for distribution.
