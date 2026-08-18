# Generation Reliability Gate

Run after generation and before `TestRunHandoff`. This is not formal CI and does not wait for human review.

## Deterministic blockers

All applicable checks require evidence: manifest/schema, parse/compile, Scenario discovery, tags, feature/read/classpath resolution, JSON fixtures, repository conventions, duplicate IDs, and Case-to-Intent mapping.

Repair mechanics and rerun failed checks. Never change a business assertion to pass.

## Optional repository-specific diagnostics

When targeted Pre-CI is selected, inspect generated Karate artifacts:

```bash
python3 scripts/inspect_generated_service_test.py \
  <generated-feature-path> <classpath-root> \
  [--required-header-path-regex '<repository-evidenced-regex>']
```

It detects invalid Karate arrays and unresolved `read()`/classpath references. Header-loss checks require caller-supplied, repository-evidenced path regexes. Record warnings as supporting evidence; they must not change the Gate verdict or block `TEST_GENERATED`. This is inspection, not execution.

## Evidence-backed confidence

Record each dimension per automated Case:

| Dimension | Evidence question |
|---|---|
| Requirement Evidence | Does PRD/TDD evidence state the intended behavior? |
| Code Path | Are the entry point and affected branch identified? |
| Fixture Trigger | Do exact request/configuration fields reach that branch? |
| Expected Result | Is the observable value derived from authoritative evidence or reproducible calculation? |
| Executability | Are discovery, dependencies, prerequisites, fixture completeness, and isolation satisfied? |

Each dimension needs evidence. Overall confidence is the lowest dimension; never average critical gaps upward.

- `HIGH`: direct consistent evidence.
- `MEDIUM`: named, bounded inference.
- `LOW`: missing, contradictory, or non-reproducible evidence.

Allocate Case IDs only to `HIGH`/`MEDIUM` candidates. Preserve `LOW` Intents with reasons but do not put them in the manifest/handoff. Feedback is optional.

## Verdict

- `PASS`: deterministic checks pass and every emitted Case is `HIGH` or `MEDIUM`.
- `PASS_WITH_RISK`: deterministic checks pass and one or more `LOW` planned Cases are visibly withheld.
- `FAIL`: a deterministic check fails or any emitted Case has a `LOW` dimension.

Run:

```bash
python3 scripts/validate_generation_reliability.py .gatekeeper/service-test/generation-reliability.json
```

Use `assets/generation-reliability-example.json` as the output shape.

After an optional evidence-backed repair, recompute every affected Case dimension. Preserve the pre-repair distribution and first-attempt result in the Test Document; only the final distribution enters the frozen Reliability Report.

Publish verdict, evidence, confidence distribution, withheld IDs, duration, and tokens. Runner owns execution and completion.
