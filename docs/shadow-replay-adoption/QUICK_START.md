# Shadow Replay Quick Start

Use this page for the shortest correct route. The full operational guide is
[`STEP_BY_STEP_GUIDE.md`](STEP_BY_STEP_GUIDE.md).

## 1. Make Traffic Recordable

1. Bump the service to BEI `11.3.132` or newer.
2. Deploy to staging.
3. Confirm Datadog returns real requests:

   ```text
   service:<service> env:staging "Received JSON-RPC request"
   ```

4. Create repository secrets `DD_API_KEY` and `DD_APP_KEY` with Logs Search
   read access.

## 2. Add the Minimum Files

Copy these templates into the target repository:

```text
templates/generate-shadow-cases.py
  -> .github/scripts/generate-shadow-cases.py
templates/generate-shadow-replay-cases.yml
  -> .github/workflows/generate-shadow-replay-cases.yml
templates/ShadowReplayTest.java
templates/shadow-replay.feature
templates/shadow-http.feature
templates/filter-response.js
templates/test-cases.json
templates/endpoint-mapping.json
  -> service-test/src/test/java/<resource-package>/shadowReplay/
```

Replace every `<...>` placeholder. Set `SERVICE_NAME` to the Datadog service
name and `RESOURCE_PACKAGE` to the service-test resource package; they may be
different.

## 3. Map Only Safe Endpoints

Add only read-only or calculation paths to `endpoint-mapping.json`:

```json
{
  "quote": "/v1/quote"
}
```

The generator scans all JSON-RPC traffic and fails if it encounters an
unmapped endpoint. Add a mapping only after confirming the request is safe to
replay. Do not map write/configuration endpoints without an isolated
environment and cleanup strategy.

## 4. Generate and Review Fixtures

Run **Actions -> Generate Shadow Replay Cases -> Run workflow**. The workflow
opens or updates `auto/shadow-replay-cases` when it finds new safe traffic.

Review the generated PR before merging:

- payloads contain no secrets or inappropriate data;
- every request is replay-safe;
- fixture paths match `endpoint-mapping.json`;
- cases are not ID-only duplicates.

Auto-merge is intentionally not enabled by the template.

## 5. Run Replay Explicitly

```bash
cd service-test
SHADOW_REPLAY_ENABLED=true \
SHADOW_BASELINE_URL=<baseline-url> \
SHADOW_CANDIDATE_URL=<candidate-url> \
./gradlew test --tests ShadowReplayTest
```

The runner must remain opt-in. Exclude `@shadowReplay` from ordinary service
tests and deployment workflows.

## 6. Add the PR Gate Last

Start report-only. Once baseline/candidate infrastructure and response
filtering are stable, publish the `Shadow Replay Regression` check. Then make
it required and allow authorized reviewers to approve intended diffs with:

```text
shadow-replay/approve
```

Baseline `404` plus candidate `2xx` is an expected new API: report it, but do
not block the merge.
