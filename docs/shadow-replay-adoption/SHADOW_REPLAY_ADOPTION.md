# Shadow Replay Execution and PR Gating

This document defines the replay half of the platform. For end-to-end setup,
start with [`STEP_BY_STEP_GUIDE.md`](STEP_BY_STEP_GUIDE.md).

## Runtime Contract

For every fixture, replay sends the same request to both versions:

```text
fixture -> baseline response -> filter volatile fields
        -> candidate response -> filter volatile fields
        -> compare -> structured CI log -> PR report/check
```

The runner needs:

```text
SHADOW_REPLAY_ENABLED=true
SHADOW_BASELINE_URL=<master baseline URL>
SHADOW_CANDIDATE_URL=<PR candidate URL>
SHADOW_REPLAY_THREADS=<bounded parallelism>
```

Keep the runner separate from ordinary service-test execution. A separate test
class is still discovered by broad Gradle commands, so it must have the
explicit `SHADOW_REPLAY_ENABLED` guard.

## Response Comparison

Compare status and filtered business response. Remove only volatile fields:

- timestamps;
- request/trace IDs;
- generated debug blobs;
- intentionally non-deterministic metadata.

Do not filter prices, availability, rule decisions, business errors, or any
field that a caller can observe.

The runner should emit structured records including:

```text
[SHADOW CONFIG]
[SHADOW SCAN]
[SHADOW SKIP]
[SHADOW DIFF DETAIL]
[SHADOW TIMING]
```

## Status Policy

| Baseline | Candidate | Policy |
| --- | --- | --- |
| 2xx | equivalent filtered response | pass |
| 2xx | changed status or business response | regression, block when gated |
| 404 | 2xx | expected new API, report only |
| infrastructure failure | any | skip and surface infrastructure issue |
| intentional behavioral change | changed response | human approval required |

Baseline/candidate infrastructure errors must not be reported as product
regressions. Fix the environment first.

## PR Integration

Use a dedicated job, normally after the service-test gate:

1. resolve the current PR head SHA;
2. build/start master baseline and candidate with equivalent dependencies;
3. run the replay runner;
4. preserve logs;
5. analyze diffs and publish a PR report;
6. create or update `Shadow Replay Regression` for that SHA.

The runner may begin report-only. The check becomes a required merge condition
only after the service has stable downstream setup and a conservative filter.

## Human Approval

Authorized reviewers approve expected diffs with:

```text
shadow-replay/approve
```

The approval job requires:

```yaml
permissions:
  pull-requests: read
  checks: write
```

It must resolve the current PR head SHA and update the check run for that SHA.
Restrict the command to repository `OWNER`, `MEMBER`, or `COLLABORATOR`.

## Rollout Order

1. Validate a fixed small fixture set locally or in CI.
2. Enable report-only replay on selected PRs.
3. Eliminate infrastructure skips and false diffs.
4. Publish a non-blocking check run.
5. Make the check required and enable the human approval command.
6. Expand replay-safe endpoints incrementally.
