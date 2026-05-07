# Copilot Instructions — AI Test Gen POC

These rules apply to any AI coding agent (GitHub Copilot, Cursor, Test Gen
Service) generating Karate tests in this repo.

## Test placement

```
service-test/src/test/java/fprtckt/ai-generated/req-{requirement_id}/
├── {operation}.feature
└── data/
    ├── request_{scenario}.json
    └── expected_{scenario}.json
```

One folder per requirement. Never modify human-authored tests under sibling
folders (e.g. `pricingNCRulesService/`).

## Karate conventions

- Background: `* url fprtckt.host`
- Required tag on every Scenario: `@fprtckt`
- AI-generated tests additionally tagged: `@ai-generated @req-{ID}`
- Negative / boundary scenarios additionally tagged: `@negative` / `@boundary`
- Cross-service scenarios: `@e2e` (auto-promoted to E2E suite — see §3B)

## What to generate

For each acceptance criterion (AC):

1. **At least 1 happy-path scenario** verifying the AC's positive case.
2. **At least 1 negative scenario** when the AC implies error handling.
3. **Boundary scenarios** when the AC mentions ranges (min/max, count > N).

## What NOT to generate

- Tests that mirror implementation (testing internal calls)
- `match response != null` style assertions (must assert specific values)
- Tests that depend on prior test execution order
- Tests that mock the system under test (mocks belong upstream only)

## Required PR body sections

```markdown
## Source
- Lark Task: <url>
- Requirement: <id>
- AC list (extracted by AI):
  - [AC1] ...
  - [AC2] ...

## Generated artifacts
- service-test/.../ai-generated/req-{ID}/{operation}.feature
- service-test/.../ai-generated/req-{ID}/data/*.json

## Review checklist
- [ ] Each AC has ≥1 corresponding Scenario
- [ ] Each negative case has ≥1 Scenario
- [ ] Assertions are specific (no truthy-only)
- [ ] Tags include @fprtckt, @ai-generated, @req-{ID}
- [ ] Test data is co-located in data/

## Model & prompt
- LLM: <model name + version>
- Prompt template: <git path + commit hash>
```
