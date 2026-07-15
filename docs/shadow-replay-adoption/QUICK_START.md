# AI Test Quick Start

This is the shortest path for a backend repo to start using traffic-generated AI tests.

The first milestone is not to hand-write replay files. The first milestone is:

```text
bump BEI library
-> staging starts logging RPC request bodies
-> scheduled workflow converts Datadog logs into test cases
-> auto PR updates shadowReplay/test-cases.json and requests/
```

Shadow replay execution can be enabled after the repo has useful generated seeds.

## 1. Bump BEI Library

Update the target service to a BEI library version that emits staging RPC request logs.

For fprtckt, the required version is:

```text
11.3.132
```

Expected effect:

- staging requests are logged with JSON-RPC request body
- logs contain enough fields for Datadog extraction:
  - service name
  - environment
  - endpoint URL/path
  - JSON-RPC method
  - request body
  - trace id when available

After bumping the dependency, deploy the service to staging and verify Datadog has logs matching:

```text
service:<service> env:staging "Received JSON-RPC request"
```

For one endpoint, verify:

```text
service:<service> env:staging "Received JSON-RPC request" "<endpoint-path>"
```

Example:

```text
service:fprtckt env:staging "Received JSON-RPC request" "/calculate/connecting/agentfare"
```

## 2. Add the One-Click Generation Workflow

Copy this one-file workflow into the target repo:

```text
.github/workflows/generate-shadow-replay-cases.yml
```

Use this template from the kit:

```text
templates/generate-shadow-replay-cases.yml
```

Replace placeholders:

- `<service>`: Datadog service name and service-test package folder
- `<endpoint-path>`: endpoint to sample from, for example `/calculate/connecting/agentfare`
- `BASE_BRANCH`: target branch, usually `master`

The workflow downloads the shared generator from:

```text
https://raw.githubusercontent.com/panlina-cmd/ai-test-gen-poc/main/docs/shadow-replay-adoption/templates/generate-shadow-cases.py
```

For production hardening, pin `GENERATOR_URL` to a commit SHA instead of `main`.

Required GitHub secrets:

```text
DD_API_KEY
DD_APP_KEY
```

### Create Datadog Credentials

The generator calls the Datadog Logs Search API directly. It needs an organization API key and an application key owned by an identity that can read the target service's logs.

1. Create or choose a dedicated Datadog service account for this workflow. Do not use a departing engineer's personal application key.
2. In Datadog, go to `Organization Settings -> API Keys`, select `New Key`, name it `<service>-shadow-replay`, and store the value as the repository secret `DD_API_KEY`.
3. Go to `Organization Settings -> Service Accounts`, open the service account, then create an `Application Key` named `<service>-shadow-replay`. Grant it the least privilege that permits Logs Search API reads for the service and staging log indexes. Store the value as `DD_APP_KEY`.
4. In GitHub, go to `Settings -> Secrets and variables -> Actions`, and add both repository secrets. Do not put either value in workflow YAML, a local `.env` file committed to git, or pull-request logs.

Datadog may show an application-key secret only at creation time. Copy it into the GitHub secret immediately; create a replacement key if it was not retained. The API key and application key are both required by the Logs Search API.

Before enabling the schedule, validate the credentials locally or from a secure runner with a narrow query:

```bash
python .github/scripts/generate-shadow-cases.py \
  --service <service> \
  --endpoint <endpoint-path> \
  --lookback 1d \
  --max-traces 1 \
  --cases-per-method 1 \
  --output /tmp/shadow-replay-validation
```

Set `DD_API_KEY` and `DD_APP_KEY` in that command environment rather than placing their values on the command line. A `401` or `403` means the key is invalid or its owner lacks access to the required log data/index.

The workflow can run manually or weekly. It writes:

```text
service-test/src/test/java/<service>/shadowReplay/test-cases.json
service-test/src/test/java/<service>/shadowReplay/requests/
```

Then it opens or updates:

```text
auto/shadow-replay-cases
```

If the repo cannot download the shared generator at runtime, copy the generator into the target repo:

```text
.github/scripts/generate-shadow-cases.py
```

The workflow will use the local script when it exists.

## 3. Run the Workflow

Trigger:

```text
Actions -> Generate Shadow Replay Cases -> Run workflow
```

Expected successful PR:

```text
chore: update shadow replay test cases (<date>)
```

The PR should contain only generated seed files:

```text
service-test/src/test/java/<service>/shadowReplay/test-cases.json
service-test/src/test/java/<service>/shadowReplay/requests/
```

If no PR is created, check:

- staging has traffic for the endpoint
- Datadog query returns logs
- `DD_API_KEY` and `DD_APP_KEY` are configured
- the endpoint filter matches the logged path

## 4. Enable Shadow Replay Execution

After generated seeds exist, copy replay templates:

```text
templates/ShadowReplayTest.java
templates/shadow-replay.feature
templates/shadow-http.feature
templates/filter-response.js
templates/ci-shadow-replay.yml
```

Target layout:

```text
service-test/src/test/java/
|-- ShadowReplayTest.java
`-- <service>/shadowReplay/
    |-- shadow-replay.feature
    |-- shadow-http.feature
    |-- filter-response.js
    |-- test-cases.json
    `-- requests/
```

Important: `ShadowReplayTest` must be opt-in only:

```text
SHADOW_REPLAY_ENABLED=true
```

Do not trigger it from ordinary deployment service tests.

## 5. Validate Locally

Run replay explicitly:

```bash
cd service-test
SHADOW_REPLAY_ENABLED=true \
SHADOW_BASELINE_URL=<baseline-url> \
SHADOW_CANDIDATE_URL=<candidate-url> \
./gradlew test --tests ShadowReplayTest
```

For endpoints that can return protobuf, add this header in generated or curated cases:

```json
{
  "headers": {
    "Accept": "application/json"
  }
}
```

## 6. Wire PR Gate

Use `templates/ci-shadow-replay.yml` as the starting point.

Required behavior:

- run only when explicitly requested, for example `shadow-replay/retry`
- set `SHADOW_REPLAY_ENABLED=true`
- upload logs with `[SHADOW DIFF DETAIL]`
- run AI analysis
- publish/update `Shadow Replay Regression`
- allow human approval via `shadow-replay/approve`

Approval job permissions:

```yaml
permissions:
  pull-requests: read
  checks: write
```

## Guardrails

- Do not hand-edit generated payloads unless debugging a generator issue.
- Do not auto-update assertions from traffic.
- Keep generated PRs scoped to `shadowReplay/test-cases.json` and `shadowReplay/requests/`.
- Keep replay opt-in with `SHADOW_REPLAY_ENABLED=true`.
- Exclude `@shadowReplay` from ordinary service test runners.
- Add volatile fields to `ignorePaths`, for example `traceId`, `requestId`, `obscuredDebugInfo`.
