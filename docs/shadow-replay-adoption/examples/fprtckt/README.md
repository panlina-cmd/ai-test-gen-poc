# fprtckt Shadow Replay Example Notes

`fpr-fprtckt` is the first consumer of the shadow replay pattern.

## Files

```text
.github/workflows/ci_test.yaml
.github/scripts/analyze-shadow-diffs.py
service-test/src/test/java/ShadowReplayTest.java
service-test/src/test/java/fprtckt/shadowReplay/
```

## fprtckt-Specific Gotchas

- Always ignore `obscuredDebugInfo`; it changes on every request.
- `/calculate/connecting/agentfare` can return protobuf unless `Accept: application/json` is set.
- Branches matching `test/**` deploy `fprtckt-flight`; do not let this trigger shadow replay implicitly.
- Staging baseline can return 502 if downstream services are unavailable; this should be treated as skip/noise, not a pricing regression.
- Shadow replay must not run from ordinary deployment service tests. Use `SHADOW_REPLAY_ENABLED=true` only in the dedicated shadow replay job.

## Recent Lessons

- Approval jobs that call `gh pr view` need `pull-requests: read`.
- A separate `ShadowReplayTest.java` class can be discovered by broad `./gradlew test` even when `ServiceTest.java` excludes `~@shadowReplay`.
- Missing `requestPath` files show up as `read(requestPath)` failures in `shadow-replay.feature`.
- Search all `Received JSON-RPC request` traffic, then use `endpoint-mapping.json` as the explicit replay allowlist. A URL-only Datadog query misses new endpoints when the URL is not part of the log message.
- Never replay configuration writes against shared staging by default. Generation must stop and report an unmapped path until replay safety is reviewed.
- A baseline `404` with candidate `2xx` is an expected new API and should be reported without blocking the merge; a baseline `2xx` with candidate `404` is a regression.
