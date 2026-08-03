# Shadow Replay: Step-by-Step Service Adoption Guide

This guide is the implementation path for a backend service that wants
traffic-driven regression checks in pull requests. Follow the steps in order.
Do not enable merge blocking until the validation gates in Step 10 pass.

## What You Will Have

After adoption, the service has two independent workflows:

```text
Staging traffic -> Datadog -> generated request fixtures -> reviewable seed PR

PR candidate + master baseline -> replay the same fixtures -> diff report
  -> expected-new-API classification or human approval -> merge decision
```

The traffic workflow creates and refreshes inputs. The replay workflow compares
the baseline and candidate. Neither replaces existing unit or service tests.

## Step 0: Choose a Safe First Scope

Start with one to three high-volume, read-only or calculation endpoints.

Good first endpoints:

- fare or price calculations
- search and quote APIs
- read-only rule retrieval APIs

Do not replay a request that changes shared staging state by default. Examples
include create, update, delete, upsert, publish, or configuration mutation
operations. A write endpoint needs an isolated database or an explicit cleanup
strategy before it can join replay.

Record these decisions before continuing:

| Decision | Example |
| --- | --- |
| Base branch | `master` |
| First endpoints | `/v1/quote`, `/v1/search` |
| Baseline | current `master` image/environment |
| Candidate | the PR image/environment |
| Unsafe endpoints | `/rules/upsert`, `/config/publish` |
| Initial gate mode | report-only |

## Step 1: Confirm Runtime and CI Prerequisites

The service needs all of the following.

1. **Staging request logging.** Bump the BEI library to `11.3.132` or a newer
   version that emits `Received JSON-RPC request` logs with the request body,
   URL/path, RPC method, service name, environment, and preferably trace ID.
2. **Datadog visibility.** Deploy the library change to staging and verify this
   query returns real requests:

   ```text
   service:<service> env:staging "Received JSON-RPC request"
   ```

3. **Two runnable versions.** The CI runner must be able to call both a master
   baseline and a PR candidate. Use the existing BEI reusable service-test
   workflow if the service uses it; otherwise add a dedicated job that builds
   and starts both images.
4. **A dedicated replay runner.** Replay must be opt-in and must not run during
   normal deployment or broad service-test execution.
5. **Safe downstream behavior.** Use the same mock, sandbox, DNS, profile, and
   authentication setup for baseline and candidate. Differences in downstream
   data are not code regressions.

### Services Without CI or Service Tests

This is supported. Create a minimal, separate `service-test` module or runner
only for shadow replay. It needs Karate (or an equivalent HTTP client), the
request fixture directory, and one explicit test entry point. Do not wait for a
full human-authored service-test suite before starting traffic recording.

The CI work is still mandatory: without a job capable of starting baseline and
candidate together, the service can generate fixtures but cannot compare them.

## Step 2: Add the Replay Directory

Create this layout, replacing `<service>` with the test-resource package name:

```text
service-test/src/test/java/
|-- ShadowReplayTest.java
`-- <service>/shadowReplay/
    |-- shadow-replay.feature
    |-- shadow-http.feature
    |-- filter-response.js
    |-- endpoint-mapping.json
    |-- test-cases.json
    `-- requests/
```

Copy these kit templates as the initial implementation:

```text
templates/ShadowReplayTest.java
templates/shadow-replay.feature
templates/shadow-http.feature
templates/filter-response.js
templates/test-cases.json
```

`ShadowReplayTest` must immediately return unless this is set:

```text
SHADOW_REPLAY_ENABLED=true
```

Exclude `@shadowReplay` from the ordinary service-test runner as well. The
explicit environment guard is still required because separate test classes can
be discovered by broad Gradle test commands.

## Step 3: Configure Endpoint Mapping and Response Filtering

Create `endpoint-mapping.json`. It maps a stable fixture directory name to the
actual HTTP path:

```json
{
  "quote": "/v1/quote",
  "search": "/v1/search"
}
```

Every path extracted from Datadog must exist in this file. Treat an unmapped
path as a configuration error, not as a fallback to a guessed URL. Add the
mapping and rerun generation.

In `filter-response.js`, remove only genuinely volatile response fields, such
as `traceId`, `requestId`, timestamps, or encrypted debug blobs. Never ignore
prices, availability, rule decisions, error codes, or other business output.

For endpoints that return protobuf unless requested otherwise, define:

```json
{
  "headers": {
    "Accept": "application/json"
  }
}
```

in the corresponding case metadata.

## Step 4: Add the Local Traffic Generator

Copy `templates/generate-shadow-cases.py` into the target repository:

```text
.github/scripts/generate-shadow-cases.py
```

Keep the generator in the target repository after adoption. This makes its
behavior reviewable and pins it to the same revision as the workflows. Do not
download an unpinned script from a moving `main` branch at workflow runtime.

Configure the generator to:

1. search only `Received JSON-RPC request` staging logs;
2. extract the body, endpoint path, RPC method, and trace ID;
3. deduplicate canonical JSON request bodies;
4. retain a bounded number of samples for each endpoint/method;
5. fail with a clear list when Datadog finds an endpoint absent from
   `endpoint-mapping.json`;
6. write only `shadowReplay/requests/` and `shadowReplay/test-cases.json`.

For a critical endpoint with meaningful business shapes, add a service-specific
scenario key. Fprtckt uses this for `calculateConnectingAgentFare` so high
volume near-duplicate requests do not crowd out route, passenger, provider, or
fare variations. Keep generic endpoints on the normal sampling limit.

## Step 5: Create Datadog Credentials and GitHub Secrets

Create a dedicated Datadog service-account API key and application key with
read access to the target staging log index. Add them in the target repository:

```text
Settings -> Secrets and variables -> Actions

DD_API_KEY
DD_APP_KEY
```

Do not commit either key, add it to a PR body, or print it in workflow logs.

Validate the credentials with one small manual workflow run. A `401` or `403`
means the key is invalid or cannot read the service/index. A successful request
with zero logs usually means the BEI logging upgrade is not deployed, the
Datadog service name/environment is wrong, or staging received no traffic.

## Step 6: Add the Traffic-to-Fixture Workflow

Copy `templates/generate-shadow-replay-cases.yml` to:

```text
.github/workflows/generate-shadow-replay-cases.yml
```

Set the service-specific values:

```yaml
SERVICE_NAME: <Datadog service name>
BASE_BRANCH: master
OUTPUT_BASE: service-test/src/test/java
MAX_TRACES: "500"
```

Use both `workflow_dispatch` and a weekly schedule. The workflow needs:

```yaml
permissions:
  contents: write
  pull-requests: write
```

It should open or update `auto/shadow-replay-cases` and change only:

```text
service-test/src/test/java/<service>/shadowReplay/test-cases.json
service-test/src/test/java/<service>/shadowReplay/requests/
```

Run it manually first. Review the generated PR before merging:

- every generated path has an endpoint mapping;
- all requests are safe to replay;
- payloads do not contain secrets or unredacted personal data;
- fixtures contain useful variation rather than ID-only duplicates.

Do not enable auto-merge until this review is routine and the generated traffic
has been classified as replay-safe.

## Step 7: Prove Replay Locally or in a Dedicated CI Job

Run the dedicated replay runner against known reachable baseline and candidate
instances:

```bash
cd service-test
SHADOW_REPLAY_ENABLED=true \
SHADOW_BASELINE_URL=<baseline-url> \
SHADOW_CANDIDATE_URL=<candidate-url> \
SHADOW_REPLAY_THREADS=10 \
./gradlew test --tests ShadowReplayTest
```

Verify that logs contain structured records for configuration, scans, skips,
timings, and diffs:

```text
[SHADOW CONFIG]
[SHADOW SCAN]
[SHADOW SKIP]
[SHADOW DIFF DETAIL]
[SHADOW TIMING]
```

Before moving on, deliberately compare two identical revisions. The expected
result is zero unexplained diffs. Fix connectivity, mock data, dynamic fields,
or serialization differences before treating any diff as a code signal.

## Step 8: Add the PR Replay Workflow

Copy `templates/ci-shadow-replay.yml` and adapt it to the service's deployment
topology. A correct PR workflow does this in order:

1. resolve the PR head SHA;
2. build/start master as baseline and the PR as candidate;
3. run `ShadowReplayTest` with `SHADOW_REPLAY_ENABLED=true`;
4. upload or retain runner logs;
5. parse `[SHADOW DIFF DETAIL]` records;
6. publish a stable `Shadow Replay Regression` check run and PR report.

Run replay only through an explicit command such as `shadow-replay/retry`, or
after an existing dedicated service-test gate. It must not be triggered by a
deployment branch name or ordinary `./gradlew test`.

For the approval job, use at least:

```yaml
permissions:
  pull-requests: read
  checks: write
```

`pull-requests: read` is required when the workflow resolves the PR head with
`gh pr view`; `checks: write` updates the check run.

## Step 9: Define Diff and New-API Policy Before Blocking Merges

Adopt these defaults unless the service has a documented reason to differ:

| Baseline | Candidate | Result |
| --- | --- | --- |
| 2xx | same filtered response | pass |
| 2xx | 4xx/5xx or different business response | regression, block |
| 404 | 2xx | expected new API, report but do not block |
| unavailable/5xx from baseline infrastructure | skip and report infrastructure issue |
| known intended behavior change | report and require human approval |

The human approval command is:

```text
shadow-replay/approve
```

Limit it to `OWNER`, `MEMBER`, or `COLLABORATOR`. The command marks the current
PR head's `Shadow Replay Regression` check successful; it must not approve an
older SHA after new commits are pushed.

## Step 10: Roll Out the Gate

Use this sequence:

1. **Report-only:** run replay on selected PRs and collect false positives.
2. **Non-blocking check:** publish the PR report and check run, but do not make
   it required.
3. **Required check:** make `Shadow Replay Regression` a branch-protection
   requirement only after the rate of unexplained infrastructure skips and
   false diffs is acceptable.
4. **Human approval:** keep `shadow-replay/approve` available for expected
   behavioral changes.
5. **Expand coverage:** add endpoints gradually, classifying every new traffic
   source as safe or unsafe for replay.

## Step 11: Operate It

For every traffic-generation workflow, notify the owning Lark group with:

- workflow success or failure;
- logs fetched, unique endpoint/method pairs, and new request count;
- generated PR URL when fixtures changed;
- workflow URL;
- unmapped endpoint list when generation fails.

Use either the existing AI Test Gen Lark app bot (with group messaging
permission and target `chat_id`) or a group Custom Bot webhook stored as a
GitHub Actions secret. Never place a webhook URL in repository files.

Review these signals weekly:

- fixture count and scenario distribution per critical endpoint;
- endpoint mapping failures;
- replay pass/diff/skip rates;
- approval frequency and reason;
- time to detect a real regression.

## Final Adoption Checklist

- [ ] BEI logging version is deployed to staging and Datadog contains request bodies.
- [ ] `DD_API_KEY` and `DD_APP_KEY` are repository secrets with Logs Search read access.
- [ ] `endpoint-mapping.json` covers every generated endpoint.
- [ ] Generated payloads have been reviewed for replay safety and data exposure.
- [ ] `ShadowReplayTest` is opt-in through `SHADOW_REPLAY_ENABLED=true`.
- [ ] Ordinary service tests exclude `@shadowReplay`.
- [ ] Baseline and candidate are reachable with equivalent downstream setup.
- [ ] Dynamic response fields are filtered conservatively.
- [ ] Replay emits structured diff logs and retains them as CI evidence.
- [ ] Baseline `404` to candidate `2xx` is classified as an expected new API.
- [ ] `Shadow Replay Regression` is created for the current PR SHA.
- [ ] `shadow-replay/approve` is restricted and has `pull-requests: read` plus `checks: write`.
- [ ] Lark notification is configured for traffic-generation runs.
