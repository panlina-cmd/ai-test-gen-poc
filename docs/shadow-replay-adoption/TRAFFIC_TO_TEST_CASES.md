# Traffic to Replay Fixtures

This document defines the current traffic-recording contract. It applies to
the reusable generator template and the fprtckt reference implementation.

## Pipeline

```text
Datadog staging logs
  -> "Received JSON-RPC request" search
  -> extract body, path, method, trace ID
  -> reject unmapped paths
  -> deduplicate canonical payloads
  -> bounded sampling by endpoint/method or scenario
  -> request JSON files + test-cases.json
  -> reviewable PR
```

## Required Log Fields

The service must emit these in its staging request log:

- JSON-RPC body containing `method`;
- HTTP URL or path;
- service name and `env:staging` tags;
- trace ID when available.

If the URL is absent, the generator cannot safely route a recorded request and
should fail rather than guess a target endpoint.

## Endpoint Mapping Is the Allowlist

`endpoint-mapping.json` maps a fixture directory to its HTTP path:

```json
{
  "quote": "/v1/quote",
  "search": "/v1/search"
}
```

The generator searches all matching JSON-RPC logs. It accepts only paths in
this mapping and reports every discovered unmapped path in one error. This
allows new production-like traffic to be visible without silently replaying
unknown or unsafe APIs.

Do not use a hard-coded Datadog URL filter as the primary allowlist. It hides
new endpoints and gives the false impression that traffic is absent.

## Sampling

The baseline policy is a bounded number of distinct payloads per
`(apiPath, method)`. Canonical JSON deduplication removes requests that differ
only in formatting.

For a high-volume endpoint whose business shape matters, implement a
scenario key. Sample independently inside each scenario so frequent requests
do not crowd out rare, relevant variants. Fprtckt does this for agentfare.

Keep all limits finite. Large fixture sets slow PR replay and make results
harder to review.

## Output

The generator writes only these paths:

```text
service-test/src/test/java/<resource-package>/shadowReplay/test-cases.json
service-test/src/test/java/<resource-package>/shadowReplay/requests/<endpoint>/
```

Each index entry must include the mapped `apiPath` and a valid classpath
`requestPath`. The generator must retain existing fixtures rather than replace
them with only the latest traffic window.

## Data and Safety Review

Before merging a generation PR:

- sanitize secrets, tokens, and inappropriate personal data at the generator;
- confirm every request is non-mutating or has strong isolation;
- verify the payload can execute without an interactive user session;
- review unexpected endpoint discoveries and either map or deliberately skip
  them.

See [`STEP_BY_STEP_GUIDE.md`](STEP_BY_STEP_GUIDE.md) for the full setup and
[`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) for common failures.
