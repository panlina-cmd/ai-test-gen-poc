# TestGen v1.2 Quality Gates Design

Date: 2026-08-18
Status: Approved design pending written-spec review
Affected skills: `fpr-generate-service-test`, `fpr-service-test-supervisor`

## Problem

TestGen v1.1 can return `TEST_GENERATED/PASS_WITH_RISK` after withholding any number of low-confidence Intents, including high-risk in-scope acceptance criteria. The current validators check artifact shape and per-Case confidence but do not prove end-to-end coverage from ContextBundle acceptance criteria to executable or explicitly blocked Service Test outcomes.

The Pricing Sandbox run for Meegle item 12361762 exposed six concrete failures:

1. Four of eight designed Intents were withheld while generation still succeeded.
2. High-risk AP/BP fallback and unsupported-envelope behavior were omitted instead of decomposed into testable outcomes.
3. Unit tests were cited as existing coverage for Service Test behavior even though the test layers serve different purposes.
4. Withheld Intents existed only in the Reliability Report and were absent from the canonical Test Intent Definitions.
5. `testClasses` evidence was sufficient for several Cases to claim HIGH Executability even though no generated Scenario ran.
6. Targeted Pre-CI was silently omitted because the Worker Request did not select it and v1.1 defines it as opt-in.

## Goals

- Make critical in-scope Intent recall a hard generation gate.
- Preserve every Context acceptance criterion through a canonical disposition chain.
- Prevent unit or component tests from replacing Service Test coverage.
- Decompose uncertain oracles before withholding an entire behavior.
- Make Pre-CI policy explicit, defaulted, and observable.
- Bound Executability confidence by actual runtime evidence.
- Keep the Supervisor stage state machine unchanged.
- Add deterministic tests and a Pricing Sandbox golden regression so these failures cannot recur silently.
- Produce a deterministic Test Suite Adequacy verdict based on business outcomes and fault hypotheses, never raw Case count.

## Non-goals

- Do not introduce a fixed minimum Case count.
- Do not weaken or invent business oracles to improve coverage.
- Do not make Pre-CI replace formal Internal PR CI in `EXECUTE_TEST`.
- Do not allow TestGen to change production code or shared configuration.
- Do not change the public workflow stages or their transitions.

## Workflow

The public state machine remains:

```text
GENERATE_TEST
├── TEST_GENERATED → AWAITING_NEXT_STAGE(EXECUTE_TEST)
└── NEEDS_INPUT    → remain at GENERATE_TEST
```

`NEEDS_INPUT` is the existing blocking result for missing authoritative evidence, fixture capability, safe observability, or a required Pre-CI environment. No new Supervisor state is introduced.

## Canonical Intent Disposition Ledger

The Test Document gains one canonical `Intent Disposition Ledger`. Every Test Intent, including withheld Intents, must first appear in `Test Intent Definitions` and then exactly once in this ledger.

Required columns:

| Field | Contract |
|---|---|
| Intent ID | Unique `TI-nnn` declared in Test Intent Definitions. |
| Requirement IDs | One or more ContextBundle `AC-nnn` IDs. |
| Risk | `P0`, `P1`, or `P2`; P0 is generation-critical. |
| Scope | `IN_SCOPE` or `OUT_OF_SCOPE`, supported by frozen evidence. |
| Disposition | One allowed disposition below. |
| Mapping | Case ID, Service Test identity, or gap ID. |
| Coverage Layer | `SERVICE_TEST`, `COMPONENT_TEST`, `UNIT_TEST`, `MANUAL`, or `NONE`. |
| Equivalence | `FULL`, `PARTIAL`, or `NONE`. |
| Evidence | Durable evidence references. |
| Owner | `TESTGEN`, `DEV`, `QA`, or `SERVICE_OWNER`. |
| Unblock Condition | Concrete evidence or capability needed; `NONE` for closed dispositions. |

Risk mapping is deterministic: a Behavior and Risk Matrix row marked `HIGH` maps to a `P0` Intent, `MEDIUM` maps to `P1`, and `LOW` maps to `P2`. When one Intent aggregates rows, it inherits the highest risk. TestGen may raise risk with evidence but may not lower this mapped value.

Allowed dispositions:

- `GENERATED_CASE`
- `BLOCKED_CASE`
- `MANUAL_EVIDENCE`
- `REUSED_SERVICE_TEST`
- `WITHHELD_LOW_CONFIDENCE`
- `OUT_OF_SCOPE`

Hard rules:

1. Every in-scope ContextBundle AC appears in the Behavior and Risk Matrix.
2. Every Behavior maps to one or more declared Intents.
3. Every declared Intent appears exactly once in the disposition ledger.
4. Every generated Case maps back to at least one Intent and AC.
5. `P0 + IN_SCOPE + WITHHELD_LOW_CONFIDENCE` is invalid and returns `NEEDS_INPUT`; because `HIGH` deterministically maps to `P0`, every high-risk in-scope withheld Intent is blocking.
6. `OUT_OF_SCOPE` requires authoritative frozen evidence; difficulty, missing fixture, or missing oracle is not out of scope.

## Existing Coverage Semantics

Existing coverage must identify its test layer and semantic equivalence.

Only `SERVICE_TEST + FULL` may use `REUSED_SERVICE_TEST` and close a Service Test Intent. `UNIT_TEST`, `COMPONENT_TEST`, or `PARTIAL` coverage may support Code Path, Fixture Trigger, or Expected Result evidence but cannot close the Intent.

The validator must reject a reused mapping without a repository-relative test path, stable Scenario identity, pinned commit, `SERVICE_TEST` layer, and `FULL` equivalence.

## Test Suite Adequacy

Generation reports `SUFFICIENT` only when every P0 in-scope business outcome and material fault hypothesis has one of two outcomes: an executable Service Test with a specific oracle, or a blocking `NEEDS_INPUT` disposition. Case count is not an input to this verdict.

The canonical adequacy matrix records `Intent ID | Business Outcome | Fault Hypothesis | Service Case | Oracle Strength | Fault Injection | Verdict`. A Case may satisfy multiple rows only when one execution and one observable result genuinely detect every listed fault. Shared tags or requirement mappings alone do not prove equivalence.

Adequacy rules:

1. P0 business-outcome coverage is 100% or generation blocks.
2. Every generated Case identifies at least one distinct fault it must detect; redundant Cases do not increase coverage.
3. Oracle strength is `SPECIFIC`, `RELATIONAL`, or `WEAK`; P0 rows reject `WEAK` oracles.
4. The fault-injection contract uses the extensible bounded grammar `OPERATION:target`, where `OPERATION` matches `[A-Z][A-Z0-9_]+` and `target` matches `[A-Za-z0-9_.:/-]+` and contains at least one alphanumeric character. Separator- or punctuation-only targets are invalid. Operations and target segments equal to `RANDOM`, `ANY`, `UNBOUNDED`, `EVERYWHERE`, or `MUTATE_ANYTHING` are rejected case-insensitively. `NEEDS_INPUT` uses only `BLOCKED:GAP-<digits>`; executable rows cannot use the blocked form.
5. Pre-CI proves executability, while golden or mutation evaluation proves defect-detection intent. Neither substitutes for the other.

`TEST_GENERATED` requires `adequacyVerdict=SUFFICIENT` in addition to Reliability `PASS` or eligible `PASS_WITH_RISK`.

## Oracle Decomposition

Before assigning `WITHHELD_LOW_CONFIDENCE`, TestGen must split a composite outcome into independently observable oracle slices.

Each slice records:

- outcome;
- observable field or state;
- expected-result evidence;
- confidence;
- selected disposition.

Example for an unsupported envelope:

| Oracle slice | Expected disposition |
|---|---|
| Exact HTTP status/body | May remain LOW if contract is unspecified. |
| No partial patch application | Generate when a relational result is available. |
| Subsequent normal request is uncontaminated | Generate when request isolation is observable. |
| Internal `finally` cleanup | Unit/component evidence may support but not replace endpoint behavior. |

Withhold audit is required for every LOW slice and records inspected fixtures, attempted triggers, attempted relational or metamorphic oracles, why blocked/manual automation is unavailable, owner, and unblock condition.

## Pre-CI Policy

Every `GENERATE_TEST` Worker Request contains:

```json
{
  "pre_ci_policy": {
    "mode": "BEST_EFFORT",
    "adapter": "AUTO",
    "skip_reason": null
  }
}
```

Modes:

- `BEST_EFFORT`: default. Run the generated requirement tag when a supported adapter and environment are ready. If unavailable, record structured `NOT_RUN` evidence and continue with bounded confidence.
- `REQUIRED`: failure to start or finish Pre-CI returns `NEEDS_INPUT`. TestGen automatically upgrades P0 Cases when runtime evidence is necessary to prove fixture trigger or executability.
- `SKIP`: accepted only when Supervisor explicitly supplies a non-empty reason. Worker cannot choose silent skip.

Adapter selection remains `FL_STG`, `LOCAL_PROXY`, or `SHARED_STG` under the existing safety constraints. `SHARED_STG` never validates an undeployed candidate SHA.

The Test Document always contains a Targeted Pre-CI section with one of `PASSED`, `FAILED`, `NOT_RUN`, or `SKIPPED`. `NOT_RUN` and `SKIPPED` require structured reason, missing conditions, selected policy, and affected Case IDs.

Pre-CI remains supporting evidence. Formal candidate validation still belongs to `EXECUTE_TEST` and Internal PR CI.

## Executability Confidence

Reliability validation caps Executability by evidence level:

| Evidence level | Maximum Executability |
|---|---|
| Parse, compile, fixture resolution, and Scenario discovery only | MEDIUM |
| Targeted Pre-CI runtime pass against the intended candidate or an explicitly qualified deployed target | HIGH |
| Formal Internal PR CI pass | HIGH |

Arbitrary evidence strings cannot elevate the level. Reliability data must contain a machine-readable `verificationLevel` such as `STATIC_ONLY`, `TARGETED_RUNTIME_PASS`, or `FORMAL_CI_PASS`.

## Contract and Validator Changes

### fpr-generate-service-test

- Bump skill version to 1.2.0.
- Update generation, test, reliability, Pre-CI, Test Document, and benchmark contracts.
- Add the Intent Disposition Ledger and Oracle Slice/Withhold Audit structures to templates.
- Bump Generation Reliability schema to 1.1.0.
- Extend reliability validation with risk, scope, disposition, oracle decomposition, and verification-level rules.
- Add a machine-readable adequacy summary and reject `TEST_GENERATED` evidence unless its verdict is `SUFFICIENT`.
- Extend Test Document validation so declared, planned, generated, blocked, reused, out-of-scope, and withheld Intent sets reconcile exactly.
- Add a cross-artifact coverage validator taking ContextBundle, Test Document, manifest, and Reliability Report.

### fpr-service-test-supervisor

- Keep the current stage enum, transitions, and state schema.
- Extend `worker-request-v1` so `pre_ci_policy` is required only for `GENERATE_TEST`.
- Update the template, JSON schema, Python validator, and session contract.
- Set `BEST_EFFORT/AUTO` by default unless an explicit stage request selects `REQUIRED` or `SKIP`.

## Failure Handling

- Critical withheld Intent: return `NEEDS_INPUT` with Intent/AC IDs, missing evidence, owner, and unblock condition.
- Required Pre-CI unavailable: return `NEEDS_INPUT` with adapter, environment, and readiness evidence.
- Best-effort Pre-CI unavailable: retain `TEST_GENERATED` eligibility only if no other blocking gate fails; cap Executability at MEDIUM and record `NOT_RUN`.
- Runtime assertion failure: preserve first-attempt evidence and use the existing classification and bounded repair rules. Do not alter an oracle from observed output alone.
- Undefined requirement term such as BPF: keep it in scope when the requirement says it is in scope, classify as P0/P1 based on business risk, and block on owner-provided identity and observable rather than fabricating a Case.

## Verification Strategy

Implementation follows RED-GREEN-REFACTOR for skills and validators.

### RED

Use the Pricing Sandbox generation artifacts as the observed baseline failure and add deterministic fixtures that demonstrate:

- P0 in-scope withheld currently passes;
- unit coverage currently closes a Service Test Behavior;
- withheld Intents can disappear from Test Intent Definitions;
- static-only evidence currently claims HIGH Executability;
- missing Pre-CI policy currently validates;
- Pre-CI omission currently has no structured reason.

Run pressure scenarios against v1.1 instructions to capture agent rationalizations around minimum-case reduction, existing coverage, and optional Pre-CI.

### GREEN

Add the minimal contract wording, schema fields, validators, and templates that make each RED fixture fail for the intended reason and valid v1.2 fixtures pass.

### REFACTOR

Run pressure scenarios again with v1.2, close any new loopholes, and keep validator error messages actionable.

## Golden Regression Acceptance Criteria

The Pricing Sandbox benchmark must prove that v1.2:

1. preserves AP/BP combined behavior as a critical Intent;
2. rejects unit/component coverage as a Service Test substitute;
3. decomposes the unsupported-envelope oracle and retains testable no-partial/no-leak slices;
4. blocks tracking suppression on missing safe observability instead of silently succeeding;
5. blocks undefined BPF behavior on owner context without inventing an oracle;
6. caps static-only Executability at MEDIUM;
7. requires an explicit Pre-CI policy and result/reason;
8. never reports `TEST_GENERATED` while a P0 in-scope Intent remains withheld.

Release requires validator unit tests, valid/invalid artifact fixtures, the golden benchmark, pressure-scenario compliance, and no regression in existing valid v1.1 handoffs except where the new safety contract intentionally rejects them.

## Compatibility

- Supervisor workflow stages and state transitions are unchanged.
- Existing non-Generate worker requests remain valid.
- Generation Reliability 1.0 reports remain readable for historical evidence but cannot produce a new v1.2 `TEST_GENERATED` handoff.
- New Generate requests require `pre_ci_policy`; omission produces an actionable validation error.
- Existing Test Documents remain historical artifacts; regeneration under v1.2 upgrades the document structures and revision.
