# AI Test Gen POC — Lark Task → Karate Tests → PR

End-to-end POC that turns a Lark Task (describing a requirement / AC list)
into a reviewable PR with Karate test scaffolding, mirroring the Stage 1A
flow described in the [Technical Design](../../Documents/AI-Testing-Technical-Design.md)
§1A.7.

## Why this POC exists

Most teams don't yet have Meegle webhook access. We can validate the AI test
generation quality *today* by using Lark Task as both the trigger source and
the human review surface. Once the generation quality is good enough, the
trigger can be flipped to Meegle without changing anything else.

```
Lark Task ──poll/event──▶ Test Gen Service ──▶ GitHub PR ──merged──▶ Lark Task closed
```

## Repo layout

```
ai-test-gen-poc/
├── domain-context.yaml         # fprtckt invariants & conventions (consumed by LLM prompt)
├── copilot-instructions.md     # repo-level rules for any AI coding agent
├── service-test/               # Karate-style tests live here, mirrors fprtckt layout
│   └── src/test/java/fprtckt/
│       └── ai-generated/       # AI output goes here (one folder per req)
└── tools/test_gen/             # The POC poller / generator
    ├── poc.py                  # Main script
    ├── lark_client.py          # Wraps task_v2_task_list/create/patch
    ├── prompts/
    │   └── stage1a-lark-task.j2
    └── README.md
```

## Quickstart

```bash
# 1. Set credentials
export LARK_APP_ID=cli_xxx
export LARK_APP_SECRET=xxx
export OPENAI_API_KEY=sk-xxx       # or ANTHROPIC_API_KEY
export GITHUB_TOKEN=ghp_xxx        # only required if pushing to GitHub
export TARGET_TASK_GUID=b08d81ca-1a06-4eb0-af52-ab620a925648

# 2. Generate locally (no network calls beyond LLM)
python3 tools/test_gen/poc.py --task-guid $TARGET_TASK_GUID --dry-run

# 3. Run the full flow (creates a branch + commits)
python3 tools/test_gen/poc.py --task-guid $TARGET_TASK_GUID
```

## Status

- Repo skeleton & domain context
- Live demo: Campaign Support task → generated tests in `service-test/.../ai-generated/req-t291051/`
- Real Lark Open API client (POC currently uses Cursor's MCP)
- LLM call (POC currently uses Claude/Cursor as the LLM)
- GitHub PR open via REST API
- Lark IM notification on PR ready

See [docs/POC-RUN-LOG.md](docs/POC-RUN-LOG.md) for the live demo trace.