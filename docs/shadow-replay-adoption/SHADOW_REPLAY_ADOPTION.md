# Shadow Replay Adoption Guide

Shadow replay compares a stable baseline service response against a candidate service response for the same request payloads. Those payloads can be generated from Datadog traffic by the traffic-to-test-case workflow. This is intended for integration-level regression detection, not unit-test generation.

## Goals

- Detect behavior changes in PRs using realistic traffic seeds.
- Keep replay output machine-readable for AI analysis.
- Make human approval explicit when diffs are expected.
- Avoid polluting ordinary service-test and deployment workflows.

## Non-Goals

- Do not replace existing service tests.
- Do not auto-fix assertions.
- Do not run in every `./gradlew test` invocation by default.
- Do not require all services to share the same response shape.

## Runtime Model

```text
test-cases.json
  -> shadow-replay.feature
  -> call baseline URL
  -> call candidate URL
  -> filter dynamic response fields
  -> compare filtered responses
  -> print [SHADOW DIFF DETAIL] logs
  -> analyze-shadow-diffs.py
  -> PR comment + check-run
```

## Repository Layout

Recommended target repo layout:

```text
service-test/src/test/java/
|-- ServiceTest.java
|-- ShadowReplayTest.java
`-- <service>/shadowReplay/
    |-- shadow-replay.feature
    |-- shadow-http.feature
    |-- filter-response.js
    |-- test-cases.json
    `-- requests/
```

`ShadowReplayTest.java` should be a separate runner so the dedicated CI job can execute only shadow replay. It must be guarded by `SHADOW_REPLAY_ENABLED=true`.

## Test Case Format

Each case describes one replay request:

```json
{
  "endpoint": "connecting",
  "testCase": "agentFareHappyPath",
  "apiPath": "/calculate/connecting/agentfare",
  "method": "POST",
  "headers": {
    "Accept": "application/json"
  },
  "requestPath": "classpath:<service>/shadowReplay/requests/connecting/agentFareHappyPath-request.json"
}
```

Fields:

- `endpoint`: logical endpoint group, used in logs and reports
- `testCase`: stable case name
- `apiPath`: path appended to baseline/candidate base URLs
- `method`: HTTP method, currently expected to be `POST` unless templates are extended
- `headers`: optional request headers
- `requestPath`: classpath payload location

## Response Filtering

Use `filter-response.js` to remove volatile fields before comparison.

Common ignored fields:

- `timestamp`
- `traceId`
- `requestId`
- `debugInfo`
- `obscuredDebugInfo`
- encrypted debug fields
- generated IDs that are intentionally different

Keep the ignore list conservative. Ignoring business fields defeats the purpose of replay.

## CI Contract

A shadow replay CI integration should:

1. Build/deploy baseline and candidate or locate existing environments.
2. Run `ShadowReplayTest` with:
   - `SHADOW_REPLAY_ENABLED=true`
   - `SHADOW_BASELINE_URL`
   - `SHADOW_CANDIDATE_URL`
   - optional `SHADOW_REPLAY_THREADS`
3. Preserve replay logs.
4. Run AI analysis over `[SHADOW DIFF DETAIL]` records.
5. Publish the result to the PR.
6. Create/update a `Shadow Replay Regression` check-run.

The replay analyzer is intentionally separate from the Karate runner. The runner emits structured logs; the analyzer consumes those logs and writes PR-facing output. Keep this boundary stable so services can share the same analyzer while owning their own test seeds and ignore paths.

Expected log records:

- `[SHADOW CONFIG]`
- `[SHADOW SCAN]`
- `[SHADOW SKIP]`
- `[SHADOW DIFF START]`
- `[SHADOW DIFF DETAIL]`
- `[SHADOW DIFF END]`

## Approval Contract

Expected diffs should be approved explicitly, for example by a PR comment:

```text
shadow-replay/approve
```

The approval job needs these minimum `GITHUB_TOKEN` permissions:

```yaml
permissions:
  pull-requests: read
  checks: write
```

`pull-requests: read` is required if the job calls `gh pr view` to resolve the PR head SHA. `checks: write` is required to create or update the check-run.

## Isolation From Ordinary Service Tests

This is the most important adoption rule.

Ordinary service tests should exclude `@shadowReplay`:

```java
tagsFilter.add("~@shadowReplay");
```

That exclusion is not enough if `ShadowReplayTest.java` is a separate JUnit class. Any workflow that runs `./gradlew test` can still execute `ShadowReplayTest`.

Therefore, the runner must contain an explicit opt-in guard:

```java
if (!"true".equalsIgnoreCase(System.getenv("SHADOW_REPLAY_ENABLED"))) {
  return;
}
```

Do not trigger shadow replay from broad conditions such as `SERVICE.startsWith("<service>")`. Deployment workflows often set service names like `<service>-flight`, which can accidentally run shadow replay and pollute service-test reports.

## Rollout Plan

1. Add the runner and templates.
2. Add 5-10 smoke cases.
3. Run locally against staging/candidate URLs.
4. Add CI replay in non-blocking mode.
5. Review false positives and update ignore paths.
6. Enable check-run gating.
7. Add human approval flow.
8. Expand seed coverage.

## Adoption Checklist

- [ ] `ShadowReplayTest` requires `SHADOW_REPLAY_ENABLED=true`
- [ ] ordinary `ServiceTest` excludes `~@shadowReplay`
- [ ] `test-cases.json` validates against schema
- [ ] every `requestPath` exists
- [ ] baseline URL is reachable from the runner
- [ ] candidate URL is reachable from the runner
- [ ] volatile fields are ignored
- [ ] protobuf-capable endpoints force `Accept: application/json`
- [ ] CI logs contain `[SHADOW DIFF DETAIL]`
- [ ] check-run name is stable
- [ ] approval job has `pull-requests: read` and `checks: write`
