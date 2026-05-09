# AI Test Gen POC — Lark Task → Karate Tests → PR

End-to-end POC implementing **Stage 1A** of the [AI Testing Technical Design](docs/AI-Testing-Technical-Design.md):
turn a Lark Task (free-form requirement / AC list) into a reviewable Draft PR with Karate test scaffolding.

```
Lark Task ──poll/event──▶ Test Gen Service ──▶ GitHub Draft PR ──reviewed──▶ Lark Task closed
```

## For leaders / first-time readers

> Read these in order:
> 1. **[`docs/EXEC-SUMMARY.md`](docs/EXEC-SUMMARY.md)** — one-pager (5-min read)
> 2. **[`docs/AI-Testing-Technical-Design.md`](docs/AI-Testing-Technical-Design.md) §0 + §6.2** — Executive Summary & Decision Points
> 3. **[`docs/DEMO-SCRIPT.md`](docs/DEMO-SCRIPT.md)** — 25-min walkthrough script
> 4. **[Draft PR #1573](https://github.com/traveloka/fpr-fprtckt/pull/1573)** — the actual output

## Why this POC matters (in 2026 numbers)

| | |
| --- | --- |
| Best-in-class enterprise reduction in test creation effort | **-90%** (Trusted Shops / BrowserStack) |
| Best-in-class regression cycle reduction | **3 weeks → 4 hours (-98%)** (B2B SaaS / Claude+Playwright) |
| Production bug reduction in same case | **-65%** |
| Academic SOTA for req-driven test generation | **89%** valid scripts (APITestGenie 2026) |
| AI testing market CAGR 2024 → 2034 | **27.5%** ($57B → $653B) |
| % of testers globally already using AI test gen | **~40%** (Avo 2026) |

We're choosing **build-our-own** for Stage 1A (see design doc §C.2) because tests must live in our repos, plug into Meegle/Lark/GitHub Enterprise natively, and stay LLM-agnostic — none of which the vendor SaaS tools (testRigor / Mabl / Functionize) do.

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
    ├── service.py                # FastAPI app + 6 endpoints (NEW)
    ├── lark_docs.py              # Lark Docs/Wiki adapter (NEW)
    ├── ac_extractor.py           # Step 1 AC extraction (NEW)
    ├── test_generator.py         # Step 2 Karate generation (NEW)
    ├── refine_engine.py          # /refine with ADD/PATCH/DELETE ops (NEW)
    ├── quality_filter.py         # syntax / logic / dedup filter (NEW)
    ├── few_shot.py               # in-repo example selector (NEW)
    ├── state_store.py            # SQLite-backed run state (NEW)
    ├── github_client.py          # PyGithub wrapper + mock backend (NEW)
    ├── llm.py                    # GenAI gateway client + mock mode (NEW)
    ├── poc.py                    # legacy single-shot CLI (kept)
    ├── smoke_llm.py              # health check for the LLM gateway
    ├── handoff.sh                # one-shot interactive runner
    ├── requirements.txt          # FastAPI, uvicorn, sklearn, pygithub, …
    ├── fixtures/                 # canned LLM responses for offline E2E
    │   ├── pricing-sandbox-prd.txt
    │   ├── mock-extract.json     # Step 1 mock
    │   ├── mock-generate.json    # Step 2 mock
    │   └── mock-refine.json      # /refine mock
    └── prompts/
        ├── step1-ac-extractor.j2
        ├── step2-test-generator.j2
        ├── refine.j2
        └── stage1a-lark-task.j2  # legacy prompt
```

## FastAPI service (Stage 1A, focused-design)

The single-shot `poc.py` CLI has been promoted to a 6-endpoint FastAPI
service that the upcoming Lark Bot calls into. See **[`docs/API.md`](docs/API.md)**
for the full request/response contract, state machine, and error codes.

```
POST   /v1/runs                 → extract ACs from a Lark PRD
POST   /v1/runs/{id}/retry      → re-run Step 1 (replace ACs)
POST   /v1/runs/{id}/confirm    → run Step 2, filter, open Draft PR
POST   /v1/runs/{id}/refine     → apply reviewer feedback (capped at 10/run)
POST   /v1/runs/{id}/finalize   → convert Draft PR to Ready
GET    /v1/runs/{id}            → full state snapshot
```

### Start the service

```bash
# install once
.venv/bin/pip install -r tools/test_gen/requirements.txt

# fully-offline mock mode — no creds, no network, useful for demos + tests
POC_FAKE_LLM=1 POC_FAKE_GITHUB=1 POC_USE_FIXTURE_PRD=1 \
    .venv/bin/uvicorn tools.test_gen.service:app --reload --port 8088
```

### Run the test suite

```bash
.venv/bin/python -m pytest tests/ -v
```

The suite covers Step 1 extraction, all 3 quality-filter layers, the
refine engine's operation grammar, and a full E2E walk through all 6
endpoints in mock mode.

### Key environment variables

| Var | Purpose |
| --- | --- |
| `POC_FAKE_LLM=1`        | Canned LLM responses (`fixtures/mock-*.json`) |
| `POC_FAKE_GITHUB=1`     | In-memory PR backend (no real GitHub call)     |
| `POC_USE_FIXTURE_PRD=1` | Read PRD from `fixtures/pricing-sandbox-prd.txt` |
| `POC_FAKE_LARK_IM=1`    | Bot replies go to `tests/_lark_outbox.jsonl` instead of Lark |
| `POC_REFINE_CAP`        | Refine cap per run (default 10)                |
| `POC_DEDUP_THRESHOLD`   | Dedup cosine threshold (default 0.85)          |
| `LLM_API_KEY` / `LLM_MODEL` | GenAI gateway creds                       |
| `LARK_APP_ID` / `LARK_APP_SECRET` | Lark creds                          |
| `LARK_BOT_OPEN_ID`      | Bot's own open_id (for group `@-mention` filtering) |
| `LARK_VERIFICATION_TOKEN` | URL-verification token from Lark Open Platform |
| `LARK_ENCRYPT_KEY`      | Optional event-payload encrypt key             |
| `GITHUB_TOKEN`          | GitHub creds                                  |

See `.env.example` for the full set with comments.

## Lark Bot front-end (Phase 1)

The same FastAPI process exposes `POST /lark/events`, the callback for the
`im.message.receive_v1` event subscription. PMs / devs drive the entire
pipeline by @-mentioning the bot in any chat thread:

```
@AI Test Gen Bot extract https://traveloka.sg.larksuite.com/wiki/<token>
@AI Test Gen Bot confirm
@AI Test Gen Bot refine AC4 should also cover the no-draft case
@AI Test Gen Bot finalize
```

The bot module (`tools/test_gen/lark_bot.py`) verifies the request, parses the
command, calls the corresponding `_create_run` / `_confirm_run` / … helper
in-process, formats a markdown reply, and posts it back via the Lark IM API
(`tools/test_gen/lark_im.py`). One Lark thread holds at most one active run;
`@testgen reset` releases the slot.

Setup walkthrough (Lark App config, scopes, env vars, smoke test):
**[`docs/BOT_SETUP.md`](docs/BOT_SETUP.md)**.

## Deployment

- Local + cloudflared tunnel: see `BOT_SETUP.md` §10
- AWS ECS Fargate: see `deploy/aws-setup.md` for one-time setup, `docs/RUNBOOK.md` for daily ops
- CI/CD: `.github/workflows/deploy-ecs.yml` builds on every PR and deploys on push to `main`

## Quickstart (legacy CLI path)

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
