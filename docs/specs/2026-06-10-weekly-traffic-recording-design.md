# Weekly Traffic Recording for Shadow Replay

**Date:** 2026-06-10  
**Status:** Draft  
**Author:** Pan Lina + Copilot

## Problem

Shadow replay currently uses a static `test-cases.json` with 333 hardcoded test cases derived from existing service tests. These don't represent fresh, real-world traffic patterns and become stale over time.

## Goal

Automatically record real staging traffic weekly from Datadog and generate fresh shadow replay test cases. This ensures the shadow replay validates against current production-like request patterns.

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│  Weekly GitHub Actions Workflow (cron + manual dispatch)     │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  1. Discover fprtckt endpoints (TQS mapping API)            │
│  2. Fetch real request bodies from Datadog (TQS API)        │
│  3. Write request JSONs + test-cases.json index             │
│  4. Create PR to master                                     │
│  5. Auto-merge if CI passes                                 │
│                                                             │
└─────────────────────────────────────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────────────────────────────┐
│  Shadow Replay (existing, unchanged)                        │
├─────────────────────────────────────────────────────────────┤
│  shadow-replay.feature reads test-cases.json                │
│  Replays each request against baseline + candidate          │
│  Reports diffs via AI analysis                              │
└─────────────────────────────────────────────────────────────┘
```

## Components

### 1. GitHub Actions Workflow

**File:** `.github/workflows/generate-shadow-replay-cases.yml`

**Triggers:**
- `schedule: cron: '0 2 * * 0'` (every Sunday 02:00 UTC)
- `workflow_dispatch` (manual trigger)

**Runner:** `ubuntu-latest` (staging APIs accessible from GitHub Actions)

**Steps:**
1. Checkout master
2. Setup Python 3.11 + install `requests`
3. Run `generate-shadow-cases.py`
4. Check if files changed (`git diff`)
5. If changed: commit, push to branch `auto/shadow-replay-cases`, create PR
6. Enable auto-merge: `gh pr merge --auto --squash`

**Permissions:** `contents: write`, `pull-requests: write`

### 2. Generator Script

**File:** `.github/scripts/generate-shadow-cases.py`

**Responsibilities:**
- Call TQS mapping API to discover all fprtckt endpoints and methods
- For each endpoint/method, fetch a real request body from Datadog via TQS API
- Write individual request JSON files
- Generate `test-cases.json` index compatible with `shadow-replay.feature`
- Print summary of generated cases

**APIs used:**
- `https://auto-generate-service-test.tqs.staging-traveloka.com/getFullMapping` — endpoint discovery
- `https://auto-generate-service-test.tqs.staging-traveloka.com/getDatadogRequest` — request body fetch

**Concurrency:** Up to 20 parallel requests to TQS API (matching the template script).

**Error handling:**
- If a method has no Datadog logs → skip (don't include in test-cases.json)
- If TQS API is unreachable → fail the workflow (don't push stale data)
- Print summary: X endpoints discovered, Y methods with traffic, Z skipped

### 3. Output File Structure

```
service-test/src/test/java/fprtckt/shadowReplay/
├── shadow-replay.feature          (unchanged)
├── shadow-http.feature            (unchanged)
├── filter-response.js             (unchanged)
├── test-cases.json                (auto-generated weekly)
└── requests/
    ├── bundling/
    │   ├── calculateBundling-request.json
    │   └── calculateBundlingV2-request.json
    ├── fare/
    │   ├── calculateFare-request.json
    │   └── calculateFareV2-request.json
    └── <endpoint>/
        └── <method>-request.json
```

### 4. test-cases.json Format

Compatible with the existing `shadow-replay.feature` Scenario Outline:

```json
[
  {
    "endpoint": "bundling",
    "testCase": "calculateBundling",
    "apiPath": "/calculate/bundling",
    "requestPath": "classpath:fprtckt/shadowReplay/requests/bundling/calculateBundling-request.json"
  },
  {
    "endpoint": "fare",
    "testCase": "calculateFare",
    "apiPath": "/calculate/fare",
    "requestPath": "classpath:fprtckt/shadowReplay/requests/fare/calculateFare-request.json"
  }
]
```

### 5. Shadow Replay Feature (No Changes)

`shadow-replay.feature` already iterates over `test-cases.json` entries. The only difference is that `requestPath` will now point to `classpath:fprtckt/shadowReplay/requests/...` instead of `classpath:fprtckt/extensiveAPITest/...`.

### 6. PR Automation

The weekly workflow:
1. Creates branch `auto/shadow-replay-cases` (force-push if exists)
2. Creates PR with title: `chore: update shadow replay test cases (weekly traffic recording)`
3. PR body includes generation summary (endpoints, methods, case count)
4. Enables auto-merge (squash)
5. CI runs on the PR (including shadow replay) — validates the new cases work
6. If CI passes → auto-merged to master

## Data Flow

```
Staging traffic → Datadog APM traces
                       ↓
TQS API (getDatadogRequest) → returns captured request bodies
                       ↓
generate-shadow-cases.py → writes request JSONs + test-cases.json
                       ↓
PR to master → CI validates → auto-merge
                       ↓
Next gatekeeper/test on any PR → shadow replay uses fresh cases
```

## Rollback Strategy

- Git history preserves all previous versions of test-cases.json and request files
- If bad data lands: revert the auto-merge commit
- Weekly overwrite means next week's run self-heals

## Constraints & Assumptions

1. GitHub Actions runners can reach `*.tqs.staging-traveloka.com`
2. fprtckt service is running in staging with Datadog APM enabled
3. The TQS API returns at least one request body per active endpoint
4. The `shadow-replay.feature` Scenario Outline format remains unchanged

## Success Criteria

- Weekly workflow runs successfully and generates test cases
- Generated cases cover all active fprtckt endpoints
- Shadow replay passes with the new cases (0 unexpected diffs)
- No manual intervention needed for the weekly cycle

## Out of Scope

- Generating expected responses (shadow replay compares baseline vs candidate, not against golden files)
- Modifying the shadow replay feature file logic
- Multi-service support (fprtckt only for now)
