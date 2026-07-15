# Shadow Replay Quick Start

Use this guide to add traffic-generated shadow replay to a backend service without coupling it to `fpr-fprtckt`.

## 0. Generate Seeds From Traffic

Copy these templates into the target repo:

```text
.github/workflows/generate-shadow-replay-cases.yml
.github/scripts/generate-shadow-cases.py
```

Start with the fprtckt-style Datadog mode:

```bash
python .github/scripts/generate-shadow-cases.py \
  --service <service> \
  --endpoint <endpoint-path> \
  --cases-per-method 30 \
  --max-traces 500 \
  --lookback 14d \
  --output service-test/src/test/java
```

The generator writes `test-cases.json` and request payload files under `<service>/shadowReplay/`.

## 1. Copy Templates

Copy the files under `templates/` into the target service repo:

```text
service-test/src/test/java/<service>/shadowReplay/
|-- shadow-replay.feature
|-- shadow-http.feature
|-- filter-response.js
|-- test-cases.json
`-- requests/
```

Copy `templates/ShadowReplayTest.java` into:

```text
service-test/src/test/java/ShadowReplayTest.java
```

Replace all placeholders:

- `<service>`: service test package folder, for example `fprtckt`
- `<baseline-url>`: stable baseline service URL
- `<candidate-url>`: candidate/PR service URL

## 2. Add Seed Cases

Start with 5-10 high-value requests in `test-cases.json`.

Each case points to a request payload file:

```json
{
  "endpoint": "pricing",
  "testCase": "happyPath",
  "apiPath": "/calculate/example",
  "method": "POST",
  "headers": {
    "Accept": "application/json"
  },
  "requestPath": "classpath:<service>/shadowReplay/requests/pricing/happyPath-request.json"
}
```

Validate the file with `schemas/test-cases.schema.json`.

## 3. Run Locally

Shadow replay must be opt-in. Do not let ordinary service tests run it.

```bash
cd service-test
SHADOW_REPLAY_ENABLED=true \
SHADOW_BASELINE_URL=<baseline-url> \
SHADOW_CANDIDATE_URL=<candidate-url> \
./gradlew test --tests ShadowReplayTest
```

## 4. Wire CI

Use `templates/ci-shadow-replay.yml` as the starting point.

Required behavior:

- run shadow replay only in the dedicated workflow/job
- upload logs with `[SHADOW DIFF DETAIL]` records
- run AI analysis after replay
- publish/update a `Shadow Replay Regression` check-run
- support explicit human approval via `shadow-replay/approve`

The workflow template assumes the target repo has an analyzer script at:

```text
.github/scripts/analyze-shadow-diffs.py
```

For now, copy the analyzer from the reference consumer or platform repo and keep its log contract stable.

## 5. Guardrails

- Keep `SHADOW_REPLAY_ENABLED=false` by default.
- Exclude `@shadowReplay` from ordinary service test runners.
- Do not run `ShadowReplayTest` from deployment service tests.
- Add volatile fields to `ignorePaths`, for example `traceId`, `requestId`, `obscuredDebugInfo`.
- For endpoints that can return protobuf, force JSON with `Accept: application/json`.
