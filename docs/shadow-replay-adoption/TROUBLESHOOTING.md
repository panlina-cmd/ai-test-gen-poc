# Shadow Replay Troubleshooting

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
