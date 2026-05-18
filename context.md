# AI Test Gen POC — Project Context

> This file captures the full project history, decisions, architecture, and service context for continuity across sessions.

---

## 1. Project Overview

**Name**: AI-Driven Traffic Replay & Mutation Integration Testing Platform  
**Repo**: `ai-test-gen-poc` (under traveloka GitHub org)  
**Owner**: Pan Lina (QA/Platform Engineering)  
**Status**: Design complete, ready for V1 implementation  

**One-liner**: AI generates declarative YAML test specs by mutating real production traffic seeds, executes them in an isolated docker-compose sandbox, and reports results directly on PRs.

---

## 2. Strategic Positioning

### What we DON'T do (avoid overlap with IDE tools)
- ❌ AI-generated unit tests (Copilot/Cursor already does this better)
- ❌ AI-generated service test code (.feature files)
- ❌ Full-stack test code that devs must maintain

### What we DO (differentiated value)
- ✅ Traffic replay + targeted mutation (real data as seeds)
- ✅ Declarative YAML specs (no test code maintenance)
- ✅ PR-level integration validation with sandbox isolation
- ✅ Call chain visibility (show devs how their change fits in the call graph)
- ✅ Automated regression from accumulated PR specs
- ✅ Self-heal with strict constraints (AI can fix mutations, NOT assertions)

---

## 3. Target Service: fprtckt (Flight Pricing)

| Item | Detail |
|------|--------|
| Language | Java 21 + Spring Boot |
| Communication | HTTP/REST via OpenFeign + OkHttp (not gRPC) |
| Deployment | AWS ECS Fargate SPOT + CodeDeploy |
| Container | Gradle JIB → ECR |
| CI/CD | GitHub Actions |
| Monitoring | Datadog APM (dd-java-agent 1.56.3) + Micrometer StatsD |
| Modules | 146 Gradle modules |
| Existing tests | 396 Karate service tests |

### Related Repos
| Repo | Purpose |
|------|---------|
| `fpr-fprtckt` | Main flight pricing service |
| `be-e2e-automation` | Backend E2E test repo (organized by @domain/@service) |
| `bei-backend-ci-cd-platform` | Reusable CI/CD workflows (ECS Fargate + CodeBuild) |
| `ai-test-gen-poc` | This project — AI test generation platform |

---

## 4. Existing Infrastructure (Reusable)

| Component | Location | Status |
|-----------|----------|--------|
| **HAProxy** (recording/playback) | `fpr-fprtckt/service-test/.../test-infrastructure/` | ✅ Works locally, not used in CI |
| **Mountebank** (HTTP mock/stub) | Same docker-compose | ✅ 305 stubs, 357KB imposter data |
| **Docker-compose sandbox** | 13 containers (Postgres, MongoDB, Redis, LocalStack, etc.) | ✅ Ready |
| **Sqitch** | DB migration + test data init | ✅ |
| **CoreDNS** | Container service discovery | ✅ |
| **Karate framework** | BDD service tests | ✅ 396 tests |

### Current CI Architecture (existing, NOT modified)
```
GitHub Actions → bei-backend-ci-cd-platform (reusable workflow)
  → Build PR image → push ECR
  → Spawn ECS Fargate task (staging VPC)
  → Run Karate tests via CodeBuild against real staging downstream
```

### Our New CI (parallel, non-blocking)
```
GitHub Actions → ai_integration_test.yaml (NEW)
  → Build PR image (local docker, no ECR push)
  → Start docker-compose sandbox (playback mode)
  → AI Planner generates YAML spec
  → Python executor runs spec against sandbox
  → Post results to PR comment
  → Tear down sandbox
```

---

## 5. Architecture — Four Phases

| Phase | Name | Input | Output |
|-------|------|-------|--------|
| **1** | Traffic Capture & Context Assembly | Production traffic, PR diff, PRD | Context Bundle |
| **2** | AI Mutation & Orchestration | Context Bundle | YAML Spec |
| **3** | Deterministic Execution & Sandbox Isolation | YAML Spec | Assertion Results |
| **4** | Self-Heal & Diagnosis | Failed Results | Final PR Report |

### Key Data Flow
```
Mountebank imposter.json (existing 305 stubs)
  + PR Diff (GitHub API)
  + PRD (Lark URL in PR description)
  + API Contract (Feign interface scan)
  + Call Chain (static analysis)
       ↓
  AI Planner (LLM) → YAML Spec
       ↓
  Python Executor (runner.py)
    → Load seed JSON from Mountebank/S3
    → Deep copy + apply JSONPath mutations in-memory
    → Send mutated request to sandbox
    → Evaluate assertions
       ↓
  Reporter (reporter.py) → PR Comment
```

---

## 6. Two Execution Modes

### PR Mode (per-PR, ephemeral)
- Trigger: PR opened/synchronize
- AI generates YAML spec fresh each time
- Specs NOT persisted (one-time validation)
- Passing specs auto-promote to regression (via PR)

### Regression Mode (persistent, scheduled)
- Trigger: Daily/weekly cron or manual
- Specs stored in `specs/regression/{service}/`
- Version controlled, human-approved
- Replay seeds without mutation + boundary tests
- Baseline snapshot comparison

### Spec Promotion Flow
```
PR spec passes → Auto-create PR to append to specs/regression/
  → Human review & approve → Merge
  → All future CI runs execute these specs
```

---

## 7. Seed Sources (Where JSON Comes From)

| Source | Location | When to Use |
|--------|----------|-------------|
| Mountebank imposter | `data/mountebank-mbdb/25252/imposter.json` | V1 — already available |
| S3 captured traffic | `s3://fpr-test-seeds/{service}/{endpoint}/{date}.jsonl` | V2 — Spring Filter on staging |
| AI-constructed from contract | In-memory (Feign interface + DTO scan) | New endpoints with no traffic |
| Inline in YAML spec | Directly in spec file | Manual edge cases |

**Important**: Mutations are in-memory only. Original seed JSON is never modified.

---

## 8. Key Design Decisions (from discussions)

| Decision | Rationale |
|----------|-----------|
| YAML spec, not test code | Lower maintenance; declarative; auditable |
| Docker-compose sandbox, not ECS | Faster, cheaper, isolated; ECS is V3 |
| AI cannot modify assertions | Prevents self-heal from masking real bugs |
| HEALED_PASS ≠ PASS | Requires human review before merge |
| Non-blocking CI check | Don't block existing flow; build trust first |
| Call chain in PR report | Dev needs to see blast radius of their change |
| Regression specs accumulate from PRs | Coverage grows organically |
| PII filtered at capture time | Security requirement; LLM never sees raw PII |
| GenAI Gateway (SGP region) | Company policy; data stays in region |

---

## 9. Evolution Roadmap

### V1 — MVP (single endpoint tech validation)
- 1 endpoint: `calculateBundlingPricingBulk`
- Use existing Mountebank stubs as seeds
- Python executor (runner.py + reporter.py)
- GitHub Actions workflow
- Success criteria: >95% CI stability, <10min, ≥1 real regression caught

### V2 — Smart Enhancement
- AI Planner automation (PR diff + seed → YAML spec)
- PRD parsing from Lark URL
- Failure diagnosis (classify: spec error / real bug / infra)
- Snapshot baselines
- Feign Interceptor for staging traffic capture
- Regression mode with Datadog APM Top N
- Lark Bot trigger (manual)

### V3 — Scale
- Multi-service support
- ECS ephemeral sandbox (cloud, concurrent PR isolation)
- Auto seed refresh from staging
- Quality gate (optional merge blocker)
- Traffic diff (old vs new version response comparison)
- Regression coverage dashboard

---

## 10. Discussion History Summary

| Date | Topic | Key Outcome |
|------|-------|-------------|
| 2026-05-13 | E2E test generation design | Initial POC spec; AC auto-routing (service/e2e/both); repair-first filter |
| 2026-05-14 | Shift from full-scan to traffic-driven | Datadog APM + Logs; chaos testing; Gherkin AC format |
| 2026-05-14 | Architecture diagrams | 6 drawio files created (traffic-driven, E2E, chaos) |
| 2026-05-15 | Strategic pivot to traffic mutation platform | New design doc; avoid overlap with Copilot/Cursor |
| 2026-05-15 | HAProxy/Mountebank investigation | Confirmed: works locally, not in CI; 305 stubs available |
| 2026-05-15 | CI integration design | New parallel workflow, docker-compose sandbox, not ECS |
| 2026-05-15 | Production traffic capture | Can't use HAProxy in prod; need Spring Filter or Datadog APM |
| 2026-05-15 | Spec persistence strategy | PR specs promote to regression; accumulate over time |
| 2026-05-15 | No-traffic seed strategy | AI constructs from contract; mutate existing seeds; PRD examples; inline |
| 2026-05-15 | Call chain analysis | Added to Phase 1 context + PR report visualization |
| 2026-05-15 | English version + drawio | Full EN translation + 5 EN drawio diagrams |

---

## 11. Design Documents

| File | Description |
|------|-------------|
| `docs/superpowers/specs/2026-05-15-ai-traffic-mutation-platform-design.md` | Main design (Chinese) |
| `docs/superpowers/specs/2026-05-15-ai-traffic-mutation-platform-design-en.md` | Main design (English) |
| `docs/superpowers/specs/2026-05-14-intelligent-test-agent-design.md` | Earlier agent design (Chinese) |
| `docs/superpowers/specs/2026-05-14-intelligent-test-agent-design-en.md` | Earlier agent design (English) |
| `docs/superpowers/specs/diagrams/` | All architecture & workflow drawio files (CN + EN) |

---

## 12. Open Questions / Future Considerations

- How to handle flaky tests from sandbox timing issues?
- Cost model for LLM calls per PR (estimate token usage)?
- How to measure "test coverage improvement" from this platform?
- Should regression mode results go to Lark group chat or a dashboard?
- When to transition from docker-compose sandbox to ECS ephemeral (V3 trigger)?

---

## 13. Quick Reference — Key Paths

```
ai-test-gen-poc/
├── docs/superpowers/specs/          # Design documents + diagrams
├── ai_executor/                     # (V1 to build) Python executor
│   ├── planner.py                   # AI Planner (LLM → YAML spec)
│   ├── runner.py                    # Executor (YAML → HTTP → assertions)
│   └── reporter.py                  # PR comment reporter
├── specs/regression/                # (V1 to build) Persistent regression specs
├── .github/workflows/               # CI workflow
│   └── ai_integration_test.yaml    # New AI test workflow
└── context.md                       # ← This file
```

```
fpr-fprtckt/service-test/service/fprtckt/test-infrastructure/
├── docker-compose.yml               # 13-container sandbox
├── playback-config.yml              # Mountebank playback mode
├── data/
│   ├── haproxy/conf-proxy-recording/  # HAProxy recording config
│   ├── haproxy/conf-proxy-playback/   # HAProxy playback config
│   └── mountebank-mbdb/25252/imposter.json  # 305 stubs (seed source for V1)
```
