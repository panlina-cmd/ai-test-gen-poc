# Design: Workflow Merge, Traffic Recording, and Bot Deployment

Date: 2026-06-02

---

## Task 1: Workflow Merge + Tests Non-Blocking ✅ DONE

**Problem:** AI-generated test PRs on `panlina-cmd/fpr-fprtckt` might fail CI, blocking merge.

**Solution:** Already resolved:
- Fork has **no branch protection** on master — PRs can be merged regardless of CI status
- Org-dependent CI workflows (ci.yaml, ci_test.yaml, fprtckt_dev_ecs.yaml, fprtckt_ecs.yaml, library_release.yaml, test_branch_creator.yaml) have been **disabled** via API — they can't run without traveloka org secrets anyway
- Only active workflows: `ai-testgen-manual.yml`, `Branch Cleaner`, `Shadow Replay POC Validation`, `Copilot cloud agent`

**No further action needed.**

---

## Task 2: Traffic Recording Exploration

### Existing Infrastructure (already in fpr-fprtckt)

The repo already has a **Mountebank-based recording/playback** system in `service-test/service/fprtckt/test-infrastructure/`:

| Component | Role |
|-----------|------|
| **HAProxy** (conf-proxy-recording) | Intercepts all outbound HTTP/HTTPS from tested-service, forwards to Mountebank |
| **HAProxy** (conf-proxy-playback) | Routes to Mountebank which replays recorded responses |
| **Mountebank** (port 25252) | Records/replays HTTP stubs; 305 stubs already recorded |
| **LocalStack** | S3, DynamoDB, SQS, SNS — local AWS service emulation |
| **DNS (CoreDNS)** | Routes service hostnames to HAProxy |

### How Recording Works

```
tested-service → DNS (CoreDNS) → HAProxy (recording mode)
                                    ↓
                         Mountebank (proxy → real staging backend)
                                    ↓
                         Records request/response pair as .json stub
```

### How Playback Works

```
tested-service → DNS (CoreDNS) → HAProxy (playback mode)
                                    ↓
                         Mountebank (matches request → returns recorded response)
```

### Approach for AI Test Gen

**Recommended: Leverage existing Mountebank infrastructure**

1. **Record new traffic** for a target endpoint:
   - Start test infra in recording mode (`conf-proxy-recording`)
   - Send real requests to the tested-service (via staging proxy or manual)
   - Mountebank auto-records stubs

2. **Use recorded traffic as seed data for AI test generation:**
   - AI reads the recorded stubs (`data/mountebank-mbdb/25252/stubs/`)
   - Each stub has: request predicate + response body + headers
   - AI uses these as ground truth for exact-value assertions

3. **Replay during test execution:**
   - Generated Karate tests run against playback-mode infra
   - Mountebank returns recorded responses → deterministic assertions

### Alternative: Shadow Traffic from Production

For future consideration (not POC scope):
- Deploy a sidecar/proxy in staging that mirrors production traffic
- Write to Mountebank's recording format
- Enables "production-realistic" test data without manual seed creation

### Next Steps for POC

- [ ] Script to convert Mountebank stubs → AI-readable seed format (JSON summary)
- [ ] Add a `record` command to the Lark bot that triggers recording session
- [ ] Integrate recorded stubs into the `context_agent` for better assertions

---

## Task 3: Lark Bot Service Deployment

### Current State

- **Local:** FastAPI on port 8088, ngrok tunnels Lark webhook traffic
- **Deployment artifacts already exist:**
  - `Dockerfile` — multi-stage build, uvicorn on port 8080
  - `.github/workflows/deploy-ecs.yml` — CI/CD to AWS ECS Fargate
  - `deploy/aws-setup.md` — full IaC walkthrough (ECR, ECS, ALB, EFS, Secrets Manager)
  - `deploy/ecs-task-definition.json` — task def template
  - `deploy/create-secrets.sh` — creates secrets in AWS Secrets Manager

### Architecture (designed, not yet deployed)

```
Lark Cloud → ALB (HTTPS) → ECS Fargate Task → FastAPI (uvicorn)
                                                  ↓
                                           EFS (SQLite state)
                                                  ↓
                                       Secrets Manager (env vars)
```

### What's Needed to Deploy

1. **AWS Account Access** — need admin role in a Traveloka AWS account (or personal account)
2. **GitHub Secrets:**
   - `AWS_ROLE_ARN_DEPLOY` — IAM role trusted by GitHub OIDC
3. **GitHub Variables:**
   - `AWS_REGION` (ap-southeast-1)
   - `ECR_REPOSITORY` (testgen-service)
   - `ECS_CLUSTER` (testgen-cluster)
   - `ECS_SERVICE` (testgen-service)
4. **DNS / ALB:** Public ALB with HTTPS listener for Lark webhook callback URL
5. **Secrets Manager:** LARK_APP_ID, LARK_APP_SECRET, LARK_VERIFICATION_TOKEN, LARK_ENCRYPT_KEY, GITHUB_TOKEN (PAT)

### Deployment Options

| Option | Pros | Cons |
|--------|------|------|
| **A. Traveloka AWS (recommended)** | Same VPC as other services, existing ALB, team can access | Needs approval/account access |
| **B. Personal AWS** | Full control, fast to set up | Costs money, isolated from team |
| **C. Railway/Render/Fly.io** | Zero AWS config, free tier | Less control, not in Traveloka network |
| **D. Keep ngrok (status quo)** | Already works | Unstable, requires laptop to be on, not shareable |

### Recommended: Option A with fallback to C

For POC stage, a **managed platform** (Railway/Render) is fastest to get running. When ready for team adoption, migrate to Traveloka AWS.

### Minimal Deployment Checklist (Option C — e.g. Railway)

- [ ] Push Dockerfile (already exists)
- [ ] Set env vars (LARK_*, GENAI_GATEWAY_URL, GITHUB_TOKEN)
- [ ] Get public URL
- [ ] Update Lark app webhook URL from ngrok → stable URL
- [ ] Verify bot responds

### Full Deployment Checklist (Option A — ECS)

Follow `deploy/aws-setup.md` steps 1-10:
- [ ] Step 1: Pre-requisites (VPC, subnets)
- [ ] Step 2: Create ECR repository
- [ ] Step 3: Create EFS filesystem + access point
- [ ] Step 4: Create task execution role
- [ ] Step 5: Create Secrets Manager secret
- [ ] Step 6: Security groups (task, EFS, ALB)
- [ ] Step 7: Register task definition
- [ ] Step 8: Create/configure ALB target group + listener rule
- [ ] Step 9: Create ECS service
- [ ] Step 10: Configure GitHub OIDC + deploy role
- [ ] Update Lark app webhook URL

---

## Dependencies Between Tasks

```
Task 1 (done) → independent
Task 2 (recording) → feeds into better test generation quality
Task 3 (deployment) → makes bot accessible without ngrok
```

Tasks 2 and 3 are independent and can be done in parallel.
