# Design: Bot Deployment & Traffic Recording

Date: 2026-06-03

---

## Problem Statement

Two remaining tasks for the AI Test Gen POC:

1. **Bot service deployment** — Currently runs locally (FastAPI + ngrok). Need a stable URL for team use. Must deploy to ECS (company standard). Copilot CLI is the best-quality engine and must work in cloud.

2. **Traffic recording** — Need to capture real production/staging traffic as seed data for AI test generation, not synthetic test requests.

---

## Part 1: Bot Service Deployment (ECS + Copilot CLI)

### Key Discovery: Copilot CLI Supports Headless Auth

Copilot CLI docs confirm:
> "Copilot CLI will use an authentication token found in environment variables.
> This method is most suitable for headless use such as automation.
> Checked in order: `COPILOT_GITHUB_TOKEN`, `GH_TOKEN`, `GITHUB_TOKEN`."
>
> Supported token types: **fine-grained PAT with "Copilot Requests" permission**

This means ALL three engines can run in ECS:

| Engine | Cloud Dependency | Status |
|--------|-----------------|--------|
| `gemini` | GenAI Gateway API | ✅ Works |
| `copilot-agent` | GitHub API (create issue) | ✅ Works |
| `copilot` (CLI) | Copilot binary + `COPILOT_GITHUB_TOKEN` env var | ✅ Works! |

### Architecture

```
Lark Cloud → ALB (HTTPS) → ECS Fargate Task → FastAPI (uvicorn:8080)
                                                 ├── /lark/webhook (bot commands)
                                                 ├── /healthz
                                                 └── Engines:
                                                      ├── gemini → GenAI Gateway API
                                                      ├── copilot-agent → GitHub API
                                                      └── copilot (CLI) → Copilot API (via binary)
                                                 ↓
                                          Secrets Manager:
                                            - LARK_APP_ID/SECRET
                                            - COPILOT_GITHUB_TOKEN (fine-grained PAT)
                                            - GITHUB_TOKEN (for gh CLI)
                                            - GENAI_GATEWAY_URL
```

### Dockerfile Changes

Add Copilot CLI binary + gh CLI to the runtime image:

```dockerfile
# In runtime stage, after COPY --from=builder
RUN apt-get update && apt-get install -y --no-install-recommends curl git \
    && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
       | dd of=/usr/share/keyrings/githubcli-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
       > /etc/apt/sources.list.d/github-cli.list \
    && apt-get update && apt-get install -y gh \
    && rm -rf /var/lib/apt/lists/*

# Install Copilot CLI (downloaded by gh on first use, or pre-install)
RUN gh copilot --version 2>/dev/null || true
# Alternative: direct binary download
# RUN curl -fsSL https://github.com/github/copilot-cli/releases/latest/download/copilot-linux-amd64 \
#     -o /usr/local/bin/copilot && chmod +x /usr/local/bin/copilot
```

### Token Requirements

Create a **fine-grained PAT** (github.com → Settings → Developer settings → Fine-grained tokens):
- Repository access: `panlina-cmd/fpr-fprtckt`
- Permissions:
  - **Copilot Requests**: Read (for Copilot CLI)
  - **Contents**: Read/Write (for git operations)
  - **Pull requests**: Read/Write (for PR creation)
  - **Issues**: Read/Write (for copilot-agent flow)

Store as `COPILOT_GITHUB_TOKEN` in AWS Secrets Manager.

### Skill Installation in Container

The Copilot CLI needs the testgen skill available. Options:
- **A. Bake into Docker image**: COPY skill files to `/home/app/.github/skills/testgen-fprtckt/`
- **B. Reference via --plugin-dir**: Doesn't work (requires plugin.yaml structure)

Decision: Option A — include skill in image.

```dockerfile
COPY skills/testgen-fprtckt/ /home/app/.github/skills/testgen-fprtckt/
```

### GenAI Gateway Access

Current: `https://genai.stg.tvlk-data.com/chat/completions` (likely internal)

Since deploying to ECS within Traveloka VPC, this should be accessible. If not:
- Deploy ECS task in same VPC/subnet as staging services
- Or use VPC endpoint / NAT gateway to reach internal services

### Implementation Steps

1. Update Dockerfile: add gh CLI + copilot binary + skill files
2. Create fine-grained PAT with Copilot Requests permission
3. Follow `deploy/aws-setup.md` for ECS infrastructure
4. Add `COPILOT_GITHUB_TOKEN` to Secrets Manager
5. Deploy and verify all 3 engines work
6. Update Lark app webhook URL → ALB endpoint

---

## Part 2: Real Traffic Recording

### Goal

Capture real production/staging traffic to fprtckt service as seed data for AI test generation — real payloads from real users, not synthetic test data.

### Existing Infrastructure Assessment

The repo's Mountebank setup records **downstream** traffic (fprtckt → external services), not inbound. We need the reverse: **inbound** requests to fprtckt and their responses.

### Approach Options

#### Option A: Istio/Envoy Sidecar Mirroring (Recommended for Traveloka)

If fprtckt runs on Kubernetes with Istio service mesh:

```
Production traffic → Istio Proxy → fprtckt service
                        ↓ (mirror)
                    Recording sink (captures request + response)
```

Istio `VirtualService` with traffic mirroring:
```yaml
apiVersion: networking.istio.io/v1
kind: VirtualService
spec:
  http:
  - route:
    - destination:
        host: fprtckt
    mirror:
      host: fprtckt-recorder
    mirrorPercentage:
      value: 10  # Mirror 10% of traffic
```

**Pros:** Zero code change to fprtckt, production-realistic, configurable percentage
**Cons:** Needs K8s/Istio access, recorder service to build

#### Option B: Application-Level Recording (Servlet Filter / Spring Interceptor)

Add a recording interceptor in fprtckt's Spring Boot app:

```java
@Component
@ConditionalOnProperty("shadow.recording.enabled")
public class TrafficRecordingFilter implements Filter {
    public void doFilter(request, response, chain) {
        // Capture request body
        // Let request through
        chain.doFilter(request, response);
        // Capture response body
        // Write to file/S3
    }
}
```

Enable via config: `-Dshadow.recording.enabled=true`

**Pros:** Full control, captures exact request/response pair, works in any environment
**Cons:** Requires code change + deploy to staging, adds latency

#### Option C: HAProxy/Nginx Access Log with Body Capture (Simplest)

If there's a reverse proxy (HAProxy/Nginx/ALB) in front of fprtckt in staging:

```
Client → HAProxy/Nginx (log full request+response) → fprtckt
              ↓
         Access log with body (custom log format)
```

For ALB: enable access logging to S3, but ALB doesn't capture request/response bodies.
For Nginx: `mirror` directive + lua body capture.

**Pros:** No app code change
**Cons:** Limited body capture depending on proxy capabilities

#### Option D: GoReplay (gor) — Traffic Capture at Network Level

Install `gor` on the staging host/pod:

```bash
# Capture traffic on port 8080, write to file
gor --input-raw :8080 --output-file requests.gor

# Replay later
gor --input-file requests.gor --output-http http://localhost:8080
```

**Pros:** Zero code change, captures raw TCP, can replay
**Cons:** Needs host/pod access, binary installation, raw format needs parsing

### Recommended Approach for POC

**Option B (Spring Interceptor)** for staging — most practical because:
1. Full control over what's captured (specific endpoints only)
2. Can filter sensitive data before recording
3. Output directly in the JSON format needed by AI context agent
4. Can be toggled on/off via Spring config (zero risk to production)
5. Run on staging only — never enable in production

### Recording Format (AI-friendly)

```json
{
  "endpoint": "/calculate/bundling",
  "method": "POST",
  "recordings": [
    {
      "id": "rec-001",
      "timestamp": "2026-06-03T10:00:00Z",
      "request": {
        "headers": { "Content-Type": "application/json" },
        "body": { ... }
      },
      "response": {
        "status": 200,
        "headers": { "Content-Type": "application/json" },
        "body": { ... }
      },
      "latencyMs": 45
    }
  ]
}
```

### Implementation Steps

1. **Create recording filter** in fprtckt (Spring Boot interceptor)
   - Only records specified endpoints (configurable)
   - Writes to local file or S3 bucket
   - Configurable sample rate (e.g., 1 in 10 requests)
   - Auto-redacts sensitive fields (PII, tokens)

2. **Deploy to staging** with recording enabled
   - `shadow.recording.enabled=true`
   - `shadow.recording.endpoints=/calculate/bundling,/calculate/connecting/agentfare,...`
   - `shadow.recording.sample-rate=0.1`
   - `shadow.recording.output=s3://testgen-recordings/fprtckt/`

3. **Conversion script** — reads recordings, formats for AI context agent
   - Truncates large responses (keep structure, limit to 2KB per response)
   - Groups by endpoint
   - Outputs to `recordings/` directory

4. **Integrate with context agent** — load relevant recordings as context

### Alternative Quick-Start (No Code Change)

If adding a filter is too heavy for POC, use the **shadow replay approach** as a proxy:
- Run shadow replay against staging with ALL test cases
- Capture the responses (which are real staging responses)
- This gives us 333 real response snapshots without any fprtckt code change

The difference from "using existing tests": the responses ARE from real staging (with real downstream data), we're just using known request payloads to trigger them. For POC this may be sufficient.

---

## Scope & Priority

| Item | Priority | Effort |
|------|----------|--------|
| ECS deployment (all 3 engines) | P0 | 3-4 hours |
| Copilot CLI in Docker (binary + token) | P0 | 1 hour |
| Skill baked into image | P0 | 15 min |
| Fine-grained PAT creation | P0 | 15 min |
| Quick-start recordings (shadow replay capture) | P1 | 2-3 hours |
| Spring recording filter (real traffic) | P2 | 1-2 days |
| Context agent integration | P1 | 1-2 hours |

### Success Criteria

1. Bot accessible via stable ALB URL (not ngrok)
2. All 3 engines work from Lark (gemini, copilot, copilot-agent)
3. At minimum: staging response snapshots captured for top endpoints
4. Context agent can include recorded traffic in its output

---

## Risks & Mitigations

| Risk | Mitigation |
|------|-----------|
| Fine-grained PAT doesn't support Copilot Requests | Use OAuth token from `gh auth` (test first) |
| Copilot CLI binary not available for linux-amd64 | Use `gh copilot` extension which downloads it |
| GenAI Gateway not reachable from ECS | Deploy in same VPC/subnet |
| Recording in staging affects performance | Sample rate + async write + staging-only |
| Sensitive data in recordings | Auto-redact PII fields before storage |
