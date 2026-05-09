# AI Test Gen — Service API

Implements the [focused-design spec](../docs/AI-Testing-Technical-Design.md)
for the AI Testing pipeline. The Lark Bot (built separately) maps user
slash commands onto these 6 endpoints.

## Service surface

```
POST   /v1/runs                        → extract ACs from a Lark PRD
POST   /v1/runs/{run_id}/retry         → re-run Step 1 (replace ACs)
POST   /v1/runs/{run_id}/confirm       → run Step 2, filter, open Draft PR
POST   /v1/runs/{run_id}/refine        → apply reviewer feedback (capped)
POST   /v1/runs/{run_id}/finalize      → convert Draft PR to Ready
GET    /v1/runs/{run_id}                → full state snapshot
GET    /healthz                         → liveness probe
```

## Lark Bot ↔ HTTP mapping

| Bot command | HTTP call |
| --- | --- |
| `@testgen extract <url>`     | `POST /v1/runs`                            |
| `@testgen retry`             | `POST /v1/runs/{id}/retry`                 |
| `@testgen confirm`           | `POST /v1/runs/{id}/confirm`               |
| `@testgen refine <text>`     | `POST /v1/runs/{id}/refine`                |
| `@testgen finalize`          | `POST /v1/runs/{id}/finalize`              |
| `@testgen status`            | `GET  /v1/runs/{id}`                       |

## State machine

```
extracted ──confirm──▶ confirmed ──refine──▶ refining ──ok──▶ refined ──refine──▶ refining
   │                       │                                       │
   │ retry                 │ finalize                              │ finalize
   ▼                       ▼                                       ▼
retrying                finalized                              finalized
   │
   └─ retry returns to extracted (replaces AC list)

Any state can transition to `cancelled` (terminal).
After `finalized`, `refine` is locked.
```

The set of allowed transitions is enforced server-side; invalid
transitions return `409 INVALID_STATE`.

## Endpoints

### POST `/v1/runs`

Create a new run. Fetches the Lark Doc/Wiki, runs Step 1 (AC extraction),
and persists the extracted ACs.

**Request**

```json
{
  "lark_doc_url": "https://traveloka.sg.larksuite.com/wiki/RBB4w5jdLiVytEkWMJelj6xWgFZ",
  "thread_id": "thr_xxx",
  "requester": "ekin"
}
```

**Response 201**

```json
{
  "run_id": "run_a1b2c3d4e5f6",
  "status": "extracted",
  "summary": "Pricing Sandbox: replace manual JSON simulator…",
  "extracted_acs": [
    {
      "id": "AC1",
      "given": "…",
      "when": "…",
      "then": "…",
      "confidence": 0.85,
      "test_type": "service_test|e2e",
      "reasoning": "…",
      "needs_clarification": false,
      "clarification_question": null
    }
  ],
  "warnings": ["AC6: '100% match' lacks measurable definition"],
  "acs_version": 1
}
```

### POST `/v1/runs/{run_id}/retry`

Re-runs Step 1 against the cached PRD text and **replaces** the AC list
on a new version. Allowed only from `status=extracted`. Returns the
same shape as `POST /v1/runs`.

### POST `/v1/runs/{run_id}/confirm`

PM has confirmed the AC list. Runs Step 2 (Karate generation) for ACs
where `test_type == service_test`, runs the 3-layer quality filter,
and opens a Draft PR on the target repo.

**Request**: empty body `{}`.

**Response 200**

```json
{
  "run_id": "run_…",
  "status": "confirmed",
  "pr_url": "https://github.com/traveloka/fpr-fprtckt/pull/8001",
  "branch": "ai-tests/req-pricing-sandbox",
  "files_count": 9,
  "commit_sha": "1234567…",
  "filter_report": {
    "syntax": {"passed": [...], "auto_fixed": [...], "dropped": []},
    "logic":  {"passed": [...], "self_corrected": [...], "dropped": [], "missing_negatives_for_acs": []},
    "dedup":  {"passed": [...], "dropped": []},
    "summary": {"input_count": 7, "output_count": 7, "pass_rate": 1.0}
  },
  "skipped_acs": [
    {"ac_id": "AC1", "reason": "test_type=e2e, out of fprtckt service-test scope"}
  ],
  "ac_to_scenario_map": {
    "AC3": ["AC3a — …", "AC3b — …", "AC3c — …"],
    "AC4": ["AC4a — …", "AC4b — …", "AC4c — …", "AC4d — …"]
  }
}
```

### POST `/v1/runs/{run_id}/refine`

Applies reviewer feedback by asking the LLM for an `{intent, operations}`
patch and pushing the result as a new commit on the same branch.

**Request**

```json
{
  "feedback_text": "AC4 needs to also cover the case where Simulation Flag is true but no draft rule exists for the flightId",
  "scope": "AC4"
}
```

`scope` is optional; if absent the LLM uses its judgement.

**Response 200 (normal)**

```json
{
  "run_id": "run_…",
  "status": "refined",
  "commit_sha": "abcdef0…",
  "diff_url": "https://github.com/.../pull/8001/files",
  "intent": "ADD",
  "operations": [
    {
      "type": "ADD",
      "path": "service-test/.../routeNSign-draftPricing.feature",
      "search_marker": "<insert-after-last-scenario>",
      "content": "…new scenario block…"
    }
  ],
  "summary": "Added DraftRuleNotFoundFallback scenario covering AC4 edge case",
  "filter_report": { … },
  "refine_count": 1
}
```

**Response 200 (LLM asked back)**

```json
{
  "run_id": "run_…",
  "status": "confirmed",
  "needs_clarification": true,
  "question": "Should the missing-draft case still go through fprtckt or short-circuit at the Sandbox layer?"
}
```

**Response 429** when `refine_count >= POC_REFINE_CAP` (default 10):

```json
{"error_code": "REFINE_CAP", "message": "refine cap 10 reached for run run_…"}
```

**Response 422** when applying the operations would drop pass-rate below
`0.5` — this guards the PR from regressions:

```json
{"error_code": "QUALITY_REGRESSION", "message": "pass_rate 0.42 < floor 0.5; aborting refine"}
```

### POST `/v1/runs/{run_id}/finalize`

Converts the Draft PR into Ready-for-Review and locks `refine`.
Allowed only from `confirmed` or `refined`.

**Response 200**

```json
{"run_id": "run_…", "status": "finalized", "pr_url": "…", "is_draft": false, "refine_count": 1}
```

### GET `/v1/runs/{run_id}`

Full snapshot. Public shape:

```json
{
  "run_id": "run_…",
  "status": "finalized",
  "lark_doc_url": "…",
  "prd_title": "Pricing Sandbox",
  "thread_id": "thr_xxx",
  "requester": "ekin",
  "acs_version": 1,
  "acs": [ … ],
  "acs_confirmed": true,
  "github_pr_url": "…",
  "github_branch": "ai-tests/req-pricing-sandbox",
  "refine_count": 1,
  "refine_history": [
    {
      "feedback": "AC4 needs to also cover…",
      "scope": "AC4",
      "intent": "ADD",
      "operations": [ … ],
      "summary": "…",
      "commit": "abcdef0…"
    }
  ],
  "skipped_acs": [ … ],
  "ac_to_scenario_map": { … },
  "filter_report": { … },
  "current_files_count": 10,
  "created_at": "2026-05-08T10:00:00+00:00",
  "updated_at": "2026-05-08T10:15:00+00:00"
}
```

## Error envelope

All non-2xx responses use this shape:

```json
{"error_code": "<UPPER_SNAKE>", "message": "human-readable detail"}
```

| Code | HTTP | Triggered by |
| --- | --- | --- |
| `INVALID_STATE`       | 409 | Disallowed state transition (e.g. refine after finalize) |
| `NOT_FOUND`           | 404 | Unknown `run_id`                                            |
| `NO_ACS`              | 409 | `confirm` called but no ACs were extracted                  |
| `LARK_FETCH_FAILED`   | 400 | URL didn't parse or Lark API rejected the call              |
| `EXTRACT_FAILED`      | 502 | Step 1 LLM returned malformed JSON                          |
| `GENERATE_FAILED`     | 502 | Step 2 LLM returned malformed JSON                          |
| `REFINE_FAILED`       | 502 | LLM returned no operations or PATCH search-text not found   |
| `REFINE_CAP`          | 429 | `refine_count >= POC_REFINE_CAP` (default 10)               |
| `QUALITY_REGRESSION`  | 422 | Filter pass-rate < 0.5 after applying operations            |
| `GITHUB_FAILED`       | 502 | PR creation / push / mark-ready failed                      |

## Environment variables

| Var | Purpose |
| --- | --- |
| `POC_FAKE_LLM=1`        | Use canned LLM responses from `tools/test_gen/fixtures/mock-*.json` |
| `POC_FAKE_GITHUB=1`     | Use the in-memory FakePR backend instead of real GitHub             |
| `POC_USE_FIXTURE_PRD=1` | Read PRD body from `fixtures/pricing-sandbox-prd.txt` instead of Lark API |
| `POC_REFINE_CAP=N`      | Override the default refine cap (10)                                |
| `POC_DEDUP_THRESHOLD=F` | Override the dedup-filter cosine threshold (0.85)                   |
| `LLM_API_KEY`           | Bearer token for the Traveloka GenAI gateway (real-mode only)       |
| `LLM_API_URL`           | Override the gateway URL                                            |
| `LLM_MODEL`             | Model id (default `gemini-2.5-flash`)                                |
| `LARK_APP_ID` / `LARK_APP_SECRET` | Lark Open Platform credentials (real-mode only)             |
| `GITHUB_TOKEN`          | Personal access token (real-mode only)                              |
| `POC_GITHUB_REPO`       | Override the target repo (default `traveloka/fpr-fprtckt`)           |
| `GITHUB_API_URL`        | Override for GitHub Enterprise                                      |

## Local run

```bash
# Mock mode — no creds needed, full E2E works
POC_FAKE_LLM=1 POC_FAKE_GITHUB=1 POC_USE_FIXTURE_PRD=1 \
    uvicorn tools.test_gen.service:app --reload --port 8088

curl -s -X POST localhost:8088/v1/runs \
    -H 'Content-Type: application/json' \
    -d '{"lark_doc_url":"https://traveloka.sg.larksuite.com/wiki/RBB4w5jdLiVytEkWMJelj6xWgFZ"}'
```

## Test suite

```bash
# All tests, mock mode (the conftest forces POC_FAKE_* on)
.venv/bin/python -m pytest tests/ -v
```

The E2E test (`tests/test_e2e.py::test_full_pipeline_runs_to_finalized`)
drives all 6 endpoints in a single run and verifies state-machine
transitions end-to-end.
