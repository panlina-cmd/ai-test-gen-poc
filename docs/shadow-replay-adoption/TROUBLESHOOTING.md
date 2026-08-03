# Shadow Replay Troubleshooting

For the current end-to-end setup order, use
[`STEP_BY_STEP_GUIDE.md`](STEP_BY_STEP_GUIDE.md). This page covers failures
after the basic integration is in place.

## Generation fails with an unmapped endpoint

Symptom:

```text
No replay endpoint mapping for Datadog traffic: /v1/new-endpoint
```

Root cause:

The generator intentionally discovered traffic not present in
`endpoint-mapping.json`.

Fix:

1. Review whether the endpoint is read-only/calculation and safe to replay.
2. Add a stable directory name and exact path to `endpoint-mapping.json`.
3. Rerun generation.

Do not add a Datadog query filter just to hide the endpoint. For a mutating
endpoint, leave it unmapped until it has an isolated environment and cleanup
strategy.

## Generation succeeds but finds zero logs

Check the staging deployment first:

```text
service:<service> env:staging "Received JSON-RPC request"
```

If it is empty, confirm the BEI logging version is deployed, the Datadog
service name is correct, and the endpoint has received staging traffic. If the
query works in Datadog but not in CI, verify `DD_API_KEY` and `DD_APP_KEY` have
Logs Search access to the relevant index.

## Shadow replay runs during deployment service tests

Symptom:

```text
ShadowReplayTest > runShadowReplay()
feature: classpath:<service>/shadowReplay/shadow-replay.feature
```

Root cause:

`ShadowReplayTest.java` is a separate JUnit test class. Even if `ServiceTest.java` excludes `~@shadowReplay`, a broad `./gradlew test` still discovers and runs `ShadowReplayTest`.

Fix:

Require explicit opt-in:

```java
if (!"true".equalsIgnoreCase(System.getenv("SHADOW_REPLAY_ENABLED"))) {
  return;
}
```

Only the dedicated shadow replay job should set `SHADOW_REPLAY_ENABLED=true`.

## `shadow-replay/approve` fails with `Resource not accessible by integration`

Symptom:

```text
GraphQL: Resource not accessible by integration (repository.pullRequest)
```

Root cause:

The job calls `gh pr view`, but the workflow token does not have PR read permission.

Fix:

```yaml
permissions:
  pull-requests: read
  checks: write
```

## `read(requestPath)` fails

Symptom:

```text
not found: <path>/request.json
classpath:<service>/shadowReplay/shadow-replay.feature
```

Root cause:

`test-cases.json` points to a payload file that is not present in the test resources.

Fix:

- verify every `requestPath`
- prefer paths under `<service>/shadowReplay/requests/`
- add a CI preflight that checks `requestPath` existence before replay

## Baseline returns 502

Symptom:

```text
[SHADOW SKIP] Baseline unreachable ... status=502
```

Root cause:

The runner cannot reach the baseline service, or downstream staging dependencies are unhealthy.

Fix:

- check runner network path to baseline
- confirm the baseline URL is correct
- confirm required profiles and DNS behavior
- do not treat network-unreachable cases as business regressions

## Candidate returns protobuf instead of JSON

Symptom:

Response comparison fails or response parsing is unexpected.

Root cause:

Some endpoints return protobuf unless JSON is explicitly requested.

Fix:

Add headers in `test-cases.json`:

```json
{
  "headers": {
    "Accept": "application/json"
  }
}
```

## Diffs are dominated by dynamic fields

Symptom:

Every replay shows differences in trace/debug/request fields.

Root cause:

Volatile fields are not filtered.

Fix:

Add the fields to `ignorePaths` in `shadow-replay.feature` or service-specific config.

Common examples:

- `timestamp`
- `traceId`
- `requestId`
- `debugInfo`
- `obscuredDebugInfo`
- encrypted debug info fields

## AI analysis says too little

Symptom:

PR comment only says responses differ, without useful business interpretation.

Root cause:

The replay log does not include enough structured context.

Fix:

Ensure `[SHADOW DIFF DETAIL]` includes:

- endpoint
- testCase
- apiPath
- baseline/candidate status
- concise diff message
- response snippets
- extracted field-level diff values when available
