# Design: Bot Deployment & Traffic Recording

Date: 2026-06-03

---

## Problem Statement

Two remaining tasks for the AI Test Gen POC:

1. **Bot service deployment** — Currently runs locally (FastAPI + ngrok). Need a stable URL for team use. But `copilot` CLI engine requires local binary, so cloud deployment only supports `gemini` and `copilot-agent` engines.

2. **Traffic recording** — Need a way to capture real API traffic as seed data for AI test generation. The fpr-fprtckt repo already has a Mountebank recording/playback infrastructure with 305 stubs.

---

## Part 1: Bot Service Deployment

### Constraint Analysis

| Engine | Dependency | Cloud-compatible? |
|--------|-----------|-------------------|
| `gemini` | GenAI Gateway API | ✅ Yes |
| `copilot-agent` | GitHub API (create issue + assign) | ✅ Yes |
| `copilot` (CLI) | Local `copilot` binary + auth | ❌ No |

### Decision: Deploy with Railway (Option C)

**Rationale:**
- POC stage — speed over perfection
- Zero AWS config needed (no OIDC, no ECR, no ECS)
- Free tier sufficient for low-traffic bot
- Dockerfile already exists and works
- Can migrate to Traveloka AWS later for team adoption

**Trade-offs accepted:**
- `copilot` CLI engine disabled in cloud (graceful error message returned)
- Not in Traveloka VPC (GenAI Gateway must be publicly accessible from Railway)
- Limited observability vs ECS

### Architecture

```
Lark Cloud → Railway (HTTPS) → FastAPI (uvicorn:8080)
                                  ├── /lark/webhook (bot commands)
                                  ├── /healthz
                                  └── Engines:
                                       ├── gemini → GenAI Gateway API
                                       └── copilot-agent → GitHub API (create issue)
```

### Implementation Steps

1. Add engine availability check — if `copilot` engine selected in cloud, return friendly error
2. Verify GenAI Gateway is accessible from external networks (or add proxy)
3. Deploy to Railway:
   - Connect GitHub repo
   - Set env vars: `LARK_APP_ID`, `LARK_APP_SECRET`, `LARK_VERIFICATION_TOKEN`, `LARK_ENCRYPT_KEY`, `GITHUB_TOKEN`, `GENAI_GATEWAY_URL`
   - Get stable public URL
4. Update Lark app webhook URL from ngrok → Railway URL
5. Verify bot responds to all 3 commands (`genspec`, `agent`, `help`)

### Engine Availability Guard

```python
# In bot_integration.py
CLOUD_AVAILABLE_ENGINES = {"gemini", "copilot-agent"}

def check_engine_availability(engine: str) -> Optional[str]:
    """Returns error message if engine unavailable, None if OK."""
    if engine == "copilot" and os.environ.get("DEPLOYMENT_ENV") == "cloud":
        return ("⚠️ `copilot` engine requires local Copilot CLI and is not available "
                "in cloud deployment. Use `--engine gemini` or `--engine copilot-agent` instead.")
    return None
```

### GenAI Gateway Access

Current gateway: `https://genai.stg.tvlk-data.com/chat/completions`

This is a staging endpoint — likely internal. Options:
- **A. Verify it's publicly accessible** (test from external network)
- **B. If internal only: use public Gemini API directly** (needs API key change)
- **C. If internal only: deploy bot inside Traveloka VPC instead** (Option A from previous design)

Decision: Test accessibility first. If blocked, fall back to public Gemini API with a separate key.

---

## Part 2: Traffic Recording for AI Test Generation

### Goal

Capture real request/response pairs from the fprtckt service and convert them into a format the AI test generator can use as "seed context" — enabling it to write tests with realistic payloads and accurate assertions.

### Existing Infrastructure

fpr-fprtckt already has a Mountebank recording system:

```
service-test/service/fprtckt/test-infrastructure/
├── data/mountebank-mbdb/25252/
│   ├── imposter.json          (305 stub predicates — downstream services)
│   └── stubs/                 (305 recorded request/response pairs)
├── data/haproxy/
│   ├── conf-proxy-recording/  (HAProxy routes to Mountebank as proxy)
│   └── conf-proxy-playback/   (HAProxy routes to Mountebank for replay)
└── docker-compose.yml         (full infra: HAProxy, Mountebank, LocalStack, DNS)
```

**Key insight:** The existing stubs record **downstream** traffic (fprtckt → external services), NOT the inbound API requests to fprtckt itself. They are used for playback during service tests — mocking external dependencies.

### What We Actually Need

For AI test generation, we need **inbound** request/response pairs:
- Client → fprtckt API request (the test input)
- fprtckt → Client response (the expected output for assertions)

### Approach: Shadow Replay as Traffic Source

The shadow replay feature (PR #1624) already does this:
1. Sends requests from `test-cases.json` to both baseline and candidate
2. Captures both responses
3. Compares them

**We can reuse this data flow:**
- The 333 test cases in `test-cases.json` ARE our recorded traffic (request payloads)
- The responses from staging ARE our expected outputs
- We just need to capture and format them for the AI context agent

### Recording Pipeline Design

```
Phase 1: Capture (one-time or periodic)
─────────────────────────────────────────
test-cases.json → send to staging → capture responses → store as seed data

Phase 2: Feed to AI
─────────────────────────────────────────
seed data → context_agent → enriched prompt → AI generates tests
```

### Implementation: Record Script

A Python script that:
1. Reads `test-cases.json` (333 entries with endpoint, apiPath, requestPath)
2. Sends each request to staging (`https://fprtckt.fpr.stg-tvlk.cloud`)
3. Captures the response
4. Writes a consolidated seed file per endpoint

**Output format** (AI-readable):

```json
{
  "endpoint": "bundling",
  "apiPath": "/calculate/bundling",
  "recordings": [
    {
      "testCase": "bulkComplexCondition...",
      "request": { ... },
      "response": { "status": 200, "body": { ... } },
      "recordedAt": "2026-06-03T10:00:00Z"
    }
  ]
}
```

### Where Recordings Live

```
service-test/service/fprtckt/shadow-replay/recordings/
├── bundling.json              (16 recordings)
├── connectingREST.json        (261 recordings)
├── decipher.json              (2 recordings)
├── nonconnecting.json         (35 recordings)
├── pricingSimulator.json      (1 recording)
├── ticketoptionbasicinventory.json (17 recordings)
└── ticketoptionbasicinventorydecipher.json (1 recording)
```

### Integration with Context Agent

The `context_agent` in the LangGraph pipeline currently reads:
- PRD document
- Design documents
- Code files from the repo

Add: **recorded traffic as a new context source type**

```python
# In context_agent or bot_integration.py
def load_traffic_recordings(endpoint: str) -> str:
    """Load recorded traffic for a specific endpoint as context."""
    recording_path = f"service-test/service/fprtckt/shadow-replay/recordings/{endpoint}.json"
    # Fetch from GitHub API
    content = gh_get_file_content(REPO, recording_path)
    # Summarize for token efficiency (first 5 recordings, truncate large responses)
    return format_recordings_for_context(content, max_recordings=5)
```

### Alternative Considered: Live Recording Mode

For future (not POC scope):
- Add a `record` Lark bot command that starts a recording session
- Routes traffic through Mountebank in proxy mode
- Captures new stubs automatically
- Useful when new endpoints are added

---

## Scope & Priority

| Item | Priority | Effort |
|------|----------|--------|
| Railway deployment (bot online) | P0 | 1-2 hours |
| Engine availability guard | P0 | 15 min |
| GenAI Gateway accessibility test | P0 | 15 min |
| Traffic recording script | P1 | 2-3 hours |
| Context agent integration | P1 | 1-2 hours |
| Live recording mode | P2 (future) | TBD |

### Success Criteria

1. Bot accessible via stable URL (not ngrok)
2. `genspec` and `agent` commands work from Lark without local laptop
3. Traffic recording script produces seed files for all 7 endpoints
4. Context agent can include recorded traffic in its output

---

## Risks & Mitigations

| Risk | Mitigation |
|------|-----------|
| GenAI Gateway not accessible from Railway | Fall back to public Gemini API |
| Staging service blocks external requests | Run recording script from within VPN/local |
| Large response bodies blow token budget | Truncate responses to first 2KB, keep structure |
| Railway free tier limits | Upgrade to paid ($5/mo) or migrate to ECS |
