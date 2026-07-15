# Shadow Replay Adoption Kit

This kit helps a backend service adopt traffic-based AI tests without copying `fpr-fprtckt`-specific assumptions.

Start here:

1. Read `QUICK_START.md` for the shortest path.
2. Read `TRAFFIC_TO_TEST_CASES.md` to generate replay seeds from logs.
3. Read `SHADOW_REPLAY_ADOPTION.md` before wiring replay CI.
4. Copy files from `templates/` into the target repo.
5. Use `TROUBLESHOOTING.md` when replay pollutes ordinary service tests or approval fails.

## Contents

```text
.
|-- README.md
|-- QUICK_START.md
|-- TRAFFIC_TO_TEST_CASES.md
|-- SHADOW_REPLAY_ADOPTION.md
|-- TROUBLESHOOTING.md
|-- schemas/
|   |-- test-cases.schema.json
|   `-- traffic-event.schema.json
|-- templates/
|   |-- ShadowReplayTest.java
|   |-- ci-shadow-replay.yml
|   |-- filter-response.js
|   |-- generate-shadow-cases.py
|   |-- generate-shadow-replay-cases.yml
|   |-- shadow-http.feature
|   |-- shadow-replay.feature
|   `-- test-cases.json
`-- examples/
    `-- fprtckt/
```

## Design Rules

- Traffic generation writes only replay seed files.
- Shadow replay is opt-in only: `SHADOW_REPLAY_ENABLED=true`.
- Ordinary service tests must not execute `ShadowReplayTest`.
- Dynamic fields must be filtered conservatively.
- Expected diffs require explicit human approval.
- Replay output should be structured so AI analysis can explain impact.

## Current Reference Consumer

`fpr-fprtckt` is the first consumer. Its notes are under `examples/fprtckt/`.
