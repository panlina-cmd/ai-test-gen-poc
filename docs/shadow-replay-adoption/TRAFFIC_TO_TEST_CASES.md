# Traffic to Test Cases

This document describes the upstream half of the AI test platform: converting production-like traffic into replayable test seeds.

The first reference implementation is `fpr-fprtckt`:

- workflow: `.github/workflows/generate-shadow-replay-cases.yml`
- generator: `.github/scripts/generate-shadow-cases.py`
- output: `service-test/src/test/java/fprtckt/shadowReplay/test-cases.json`
- payloads: `service-test/src/test/java/fprtckt/shadowReplay/requests/`

## Pipeline

```text
traffic source
  -> TQS/AI-test proxy fetches logs/requests
  -> extract JSON-RPC body
  -> extract endpoint path
  -> deduplicate payloads
  -> sample per endpoint/method/scenario
  -> write request payload files
  -> merge test-cases.json
  -> open auto PR
```

## Recommended Reusable Workflow

The reusable `generate-shadow-replay-cases.yml` runs weekly and manually:

```yaml
on:
  schedule:
    - cron: "0 2 * * 0"
  workflow_dispatch:
```

It calls:

```bash
python .github/scripts/generate-shadow-cases.py \
  --service fprtckt \
  --mode proxy \
  --endpoint /calculate/connecting/agentfare \
  --cases-per-method 30 \
  --max-traces 500 \
  --lookback 14d \
  --output service-test/src/test/java
```

Then it checks for changes under:

```text
service-test/src/test/java/fprtckt/shadowReplay/
```

If cases changed, it creates or updates:

```text
auto/shadow-replay-cases
```

and opens a PR to `master`.

## Supported Source Modes

The generator has two modes. Business repos should use proxy mode by default.

### TQS/AI-test Proxy Mode

This is the recommended workflow mode.

Inputs:

- `--service`
- `--endpoint`
- `--cases-per-method`
- `--proxy-base-url`
- optional `TQS_PROXY_TOKEN` if the proxy requires authentication

The script uses platform-owned endpoints:

```text
https://auto-generate-service-test.tqs.staging-traveloka.com/getFullMapping
https://auto-generate-service-test.tqs.staging-traveloka.com/getDatadogRequest
```

Flow:

```text
target repo workflow
  -> TQS/AI-test proxy
  -> Datadog logs / staging RPC request records
  -> representative request payloads
```

Datadog credentials are held by the platform/proxy, not by every business repo.

### Datadog Direct Mode

This is an advanced fallback for debugging or for repos that cannot use the proxy.

Inputs:

- `DD_API_KEY`
- `DD_APP_KEY`
- `--service`
- `--endpoint`
- `--lookback`
- `--max-traces`
- `--cases-per-method`

Query shape:

```text
service:<service> env:staging "Received JSON-RPC request" "<endpoint>"
```

The generator calls Datadog Log Search API directly:

```text
POST https://api.<dd-site>/api/v2/logs/events/search
```

## Sampling Strategy

The fprtckt direct mode does more than random sampling:

1. Fetch up to 10 pages of logs, 100 logs per page.
2. Group logs by trace id.
3. Prefer multi-request traces first.
4. Deduplicate by canonical JSON payload.
5. Limit samples by `--cases-per-method`.
6. For `/calculate/connecting/agentfare`, derive scenario-aware keys from business shape.

The scenario-aware key prevents high-volume traffic with tiny ID differences from crowding out useful business variation. The fprtckt key includes dimensions such as:

- calculation mode
- currency
- passenger mix
- locale
- UI
- profile group/product/name
- provider and fulfillment
- ticket option type/name
- route and segment count
- origin/destination
- airlines/subclasses
- fare presence

Other services should define their own scenario key only when plain endpoint/method grouping loses important behavior coverage.

## Output Contract

The generator writes request payloads to:

```text
service-test/src/test/java/<service>/shadowReplay/requests/<endpoint>/<case>-request.json
```

It writes or merges index entries into:

```text
service-test/src/test/java/<service>/shadowReplay/test-cases.json
```

Example:

```json
{
  "endpoint": "connectingREST",
  "testCase": "calculateConnectingAgentFare_1_ab12cd34",
  "apiPath": "/calculate/connecting/agentfare",
  "requestPath": "classpath:fprtckt/shadowReplay/requests/agentfare/calculateConnectingAgentFare_1_ab12cd34-request.json",
  "scenario": "currency=SGD|pax=adult1|provider=amadeus"
}
```

The replay runner consumes this format directly.

## Auto PR Contract

The generation workflow should:

- run on a schedule and via manual dispatch
- write only replay seed files
- check whether generated files changed
- create/update a stable branch, for example `auto/shadow-replay-cases`
- open a PR with generation date and case count
- optionally enable auto-merge

Minimum permissions:

```yaml
permissions:
  contents: write
  pull-requests: write
```

## Adoption Checklist

- [ ] choose traffic source: Datadog direct, TQS proxy, S3 capture, VPC mirror, existing service-test corpus
- [ ] define endpoint filter
- [ ] define sampling limits
- [ ] define service-specific scenario key only if needed
- [ ] sanitize sensitive fields before writing payloads
- [ ] verify every generated `requestPath` exists
- [ ] keep generated PR scoped to `shadowReplay/test-cases.json` and `shadowReplay/requests/`
- [ ] do not auto-update assertions from generated traffic
