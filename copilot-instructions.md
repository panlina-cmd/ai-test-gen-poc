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

## What NOT to generate (reconciled anti-pattern rubric)

This rubric combines test-master's canonical 5 anti-patterns (`~/.github/skills/test-master/references/testing-anti-patterns.md`, MIT, by Jeff Allan) with two newer modes from 2026 LLM-test studies. Both LLM (at gen time) and human reviewer (at PR time) screen for all 7:

**From test-master (canonical 5, validated since 2024):**

| # | Failure mode | Examples to **never** produce |
| --- | --- | --- |
| TM1 | **Testing mock behavior** | `verify(repo).save(any())` or `expect(mock).toHaveBeenCalled()` — assert real outcomes instead |
| TM2 | **Test-only methods in production** | `_resetForTesting()` polluting prod classes — use fresh test instances |
| TM3 | **Over-mocking** | Mocking every dependency; "what did we actually test?" — keep some real components |
| TM4 | **Incomplete mocks** | `{success: true}` only; production crashes on missing fields |
| TM5 | **Tests as afterthought** | Skipping tests with intent to add later |

**From 2026 LLM-test studies (PanDev Metrics, AI:Productivity, QASkills) — measured frequencies in raw AI output:**

| # | Failure mode | Frequency | Examples to **never** produce |
| --- | --- | --- | --- |
| F1 | **Test describes code instead of requirement** | ~55% | Asserting things only because the implementation happens to do them; tests that break on any refactor |
| F2 | **Happy-path only — no negatives or boundaries** | ~41% | Every Scenario uses valid inputs; no invalid/null/overflow/edge values |

Plus the perennial:
- Tests that depend on prior test execution order (test-master MUST NOT)
- Hardcoded magic numbers without context

**For every Scenario you generate, before output, self-check:**
1. Does the assertion read a real response/state field with a specific value? (anti-TM1, anti-TM4)
2. Does the assertion match the *AC text*, not the *imagined implementation*? (anti-F1)
3. Is there a negative or boundary scenario somewhere in the file for the same AC? (anti-F2)
4. Are there any test-only methods or fixtures hidden in production code? (anti-TM2)
5. Did you mock more than necessary, or is at least one real component being exercised? (anti-TM3)

## Generation discipline (from §1A.6 of the design doc)

If you are running in a Generate-and-Filter pipeline, return **N independent candidates** (default N=5), not one. Do not de-duplicate at generation time — that's the filter's job. Vary scenarios across candidates (different boundary values, different negative branches, different ordering) so the filter has real choice.

If you are running in a one-shot mode (Phase 1 POC), still self-check against F1-F4 above.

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
- [ ] Each negative case has ≥1 Scenario — F2 screen
- [ ] Assertions are specific (no truthy-only) — test-master constraints
- [ ] Assertions verify outcomes, not mocks — TM1 screen
- [ ] Mocks are complete (match real API shape) — TM4 screen
- [ ] Tests aren't structured to mirror impl — F1 screen
- [ ] No test-only methods in production code — TM2 screen
- [ ] At least one real component is exercised — TM3 screen
- [ ] Tags include @fprtckt, @ai-generated, @req-{ID}
- [ ] Test data is co-located in data/

## Model & prompt
- LLM: <model name + version>
- Prompt template: <git path + commit hash>
- Filter pass-through: N candidates → M survived (e.g. 5 → 2)

## Quality KPIs (when impl lands)
- [ ] Mutation score ≥70% via PIT (run on `@req-{ID}` tests after impl PR)
- [ ] Acceptance rate ≥70% (this PR's % of scenarios merged unchanged)
```
