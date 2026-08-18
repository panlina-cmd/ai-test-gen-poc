# Test Contract

Use this contract for `DESIGN_TEST`, `GENERATE_TEST`, Test PR creation, and manifest updates. It combines test readiness, configuration evidence, Oracle Preflight, artifact generation, and repository-neutral PR rules.

## Behavior coverage and quality review

The Behavior and Risk Matrix is the canonical design coverage ledger. Every in-scope PRD/TDD behavior and all changed business branches must have exactly one disposition: planned Case, evidence-backed existing coverage, or evidence-backed out-of-scope. Manual setup, low priority, configuration mismatch, difficult fixtures, or uncertain expected results never justify silent omission.

Use risk-based depth, equivalence partitioning, and pairwise selection to remove redundant inputs without merging distinct business outcomes. A generated test asserts an observable business result with a specific expected value. Reject tests that only prove mock calls, implementation details, truthiness, or participation in a selection pipeline. Test-owned mocks must include every field consumed on the target call path, and each Case must run independently of Case order.

These quality rules adapt the applicable `test-master` integration-test principles: test actual observable outcomes rather than mocks, use specific assertions, keep Cases independent, and make fixtures/mocks complete for the consumed path. Happy, error, boundary, equivalence-partitioning, and pairwise Cases require requirement, changed-branch, or material-risk evidence; never add them only to increase Case count.

Before emitting an automated Case, score Requirement Evidence, Code Path, Fixture Trigger, Expected Result, and Executability as `HIGH`, `MEDIUM`, or `LOW` with evidence. Do not average the dimensions. A `LOW` Fixture Trigger or Expected Result withholds the executable Case while preserving its Intent and risk in the plan. See `reliability-gate.md`.

The DESIGN_TEST Review Gate reports `Finding ID | Target | Severity | Problem | Evidence | Suggested Fix | Status` for missing behavior, unsupported expected result, fixture realism, incomplete mock, order dependency, and redundancy. Any unresolved blocking finding prevents generation.

## Knowledge authority and test-level boundary

Current confirmed requirement and technical-design evidence has highest authority for desired behavior. Current machine-readable contracts and verified code at the pinned commit have highest authority for implementation facts. Confirmed business rules may support an oracle; QA E2E cases and Test Patterns may add scenarios, inputs, and risks but cannot override newer evidence.

QA E2E evidence never closes Service Test coverage. Only `SERVICE_TEST + FULL` evidence closes a Service Test Intent. Decompose a QA case into preconditions, input partition, business action, expected business outcome, and risk. Translate it only when the Service Test layer can observe a response, downstream request, persisted state, event, tracking behavior, or error contract and current evidence supports a `SPECIFIC` or `RELATIONAL` oracle. Otherwise retain it as `E2E_RISK_EVIDENCE`; never invent a weak assertion to force automation.

Knowledge may improve risk coverage but never automatically raises Requirement Evidence, Expected Result, Fixture Trigger, or Executability confidence. A related retained item requires an adopted/adapted Intent mapping or an explicit rejection reason.

## Execution and readiness

Every planned Case has independent `execution` and `readiness` fields:

| State | Meaning | Continuation |
|---|---|---|
| `AUTOMATED + READY` | Internal CI can run the request and deterministic oracle now. | Run in Internal PR CI. |
| `AUTOMATED + BLOCKED` | An owner must satisfy a manual prerequisite first. | `gatekeeper/test` starts a new complete CI run and executes the verifier again. |
| `MANUAL + PENDING_EVIDENCE` | CI cannot produce the oracle; an evidence contract is required. | Submit `gatekeeper/manual-result`; CI rerun does not execute it. |

No other pairing is valid. Manual setup does not make a Case manual-only. Never represent a manual-only Case as a no-op or `@ignore` Karate Scenario.

## Configuration Profiles and Action Cards

Group shared setup into Configuration Profiles and ordered Execution Phases. A blocked automated phase has one Action Card with Phase ID, affected Case IDs, owner, operational deep link, captured original state, required state, ordered setup steps, executable read-back verifier and expected result, continuation command `gatekeeper/test`, cleanup steps, cleanup verifier, and evidence destination.

If an exact value, access path, owner, safe cleanup, or verifier is missing or cannot be derived, return `NEEDS_INPUT`. GitHub Actions cannot resume a suspended job: continuation starts a new run and executes the verifier again while preserving prior phase evidence.

A manual evidence contract states owner, precondition, ordered actions, observable oracle, evidence types/destination, and cleanup. The authenticated human owner supplies external input rather than becoming an agent writer. `gatekeeper/manual-result` validates identity, Case set, Test PR head SHA, evidence URLs, and cleanup; the Supervisor then records `OWNER_ATTESTED` without executing Service Tests.

## Live configuration

When Feature Control, Autopilot, Baseline Pricing, or another pricing rule changes eligibility or expected behavior, query read-only effective state in exactly `sstg`. Never substitute prod/production unless the task explicitly targets it.

Use `fpr-tool-shared` and `fpr-tool-pricing` only with identifiers evidenced by PRD, TDD, code, fixtures, or PR. Typical read-only operations are `get_fpc_feature_control`, `load_autopilot_rules`, and `load_baseline_pricing_rules`; never call updates or infer keys.

Record environment, configuration identity, operation/revision, observed state, required state, checked at, durable/redacted evidence, affected Intent/Case IDs, and `VERIFIED`, `MISMATCH`, or `UNAVAILABLE`. Internal CI reads mutable state again.

- Matching observed/required state plus a CI verifier: `AUTOMATED + READY`.
- A deterministic repository fixture, isolated scope, or idempotent setup API may create required state.
- Read-only tools cannot change a mismatched state; with an automatable request/oracle use `AUTOMATED + BLOCKED` plus Action Card.
- Unavailable query: use deterministic repository evidence or classify conservatively; never claim enabled/disabled.

For unchanged negative behavior already covered by an equivalent existing Service Test, do not generate or duplicate a Case. Record `REUSED_EXISTING_COVERAGE` with test path, Scenario/Case, commit/revision, and Intent. Generate when behavior changed or coverage is weaker.

## Oracle Preflight

Before creating or updating a Test PR, every automated assertion must bind:

| Field | Required content |
|---|---|
| Requirement statement | Authoritative behavior or AC. |
| Code branch | Entry point and implementing branch. |
| Fixture trigger | Exact fields reaching the branch. |
| Observed response field | Concrete response/state asserted. |
| Expected-value derivation | Evidence or calculation from input and configuration. |

Reject the assertion or return `NEEDS_INPUT` when a link is missing; use `WRONG_ORACLE` when the conclusion exceeds evidence. Prefer deterministic business output. Logs, metrics, and traces are supporting evidence unless telemetry is the required output.

For selection pipelines prove, in order, data accepted, candidate created, eligibility after applicable rule checks, then final selection/ranking and returned effect. Participation does not prove selection. A threshold/bound claim connects fixture and effective configuration to the claimed final selection. Never reuse one Scenario as both prerequisite verifier and business Case when outcomes differ, or weaken the business oracle to pass preflight.

## Repository-neutral artifact and manifest

Discover the repository's Service Test framework, generated-test root, helpers, fixtures, and Internal PR CI entry before writing code. Never assume a module, package, language root, or product name.

The repository adapter or evidenced convention defines `generated_test_root` and `manifest_path`. If `manifest_path` is absent, use `.gatekeeper/service-test/test-manifest.json`. Keep test paths repository-relative, write exactly one manifest, and record both paths as repository evidence.

```bash
python3 scripts/validate_test_manifest.py <manifest_path>
```

The manifest maps every requirement/Intent to each planned `TC-nnn` Case and dependencies to executable `PRE-nnn` verifiers. A verifier is a tagged framework scenario or read-only HTTP GET plus assertion; notes or owner statements are not verifier evidence.

## Completeness and generated-code gate

Every in-scope Intent maps to at least one planned Case or cited existing coverage. Priority, risk, configuration mismatch, or manual setup affects order/readiness, never inclusion. Report generation completeness, automation potential, currently runnable coverage, executed coverage, and manual completion separately.

Before `TEST_GENERATED`:

1. map every artifact/scenario to exact Case and Intent IDs;
2. run parse, compile, lint, schema, duplicate, tag, fixture-reference, and repository-convention checks;
3. pass Oracle Preflight;
4. verify configured Internal PR CI discovers the target suite;
5. record repository, Test PR, and full head commit in the canonical Test Document;
6. resolve every blocking GENERATE_TEST Review Gate finding.

Generation succeeds only at 100% Intent disposition. `WITHHELD_LOW_CONFIDENCE` applies to an Intent before Case ID allocation; all allocated Cases remain `AUTOMATED` or `MANUAL` and match the manifest/handoff. Report automated, manual, existing/out-of-scope, and withheld Intent counts separately. Targeted pre-CI verification is optional supporting evidence and never replaces Internal PR CI; its absence does not block generation.

`gatekeeper/test` starts a new complete CI run and re-executes prerequisites. `gatekeeper/manual-result` records validated owner evidence without running automated Cases. Manual tests/setup, `SHARED_EXISTING_STATE`, and `NONE` are not permanent-regression eligible; promotion requires `REPOSITORY_FIXTURE`, `IDEMPOTENT_SETUP_API`, or `ISOLATED_SCOPE`. These rules use the common workflow lifecycle and do not create a second lifecycle.

For failed or newly unblocked Cases, create a compact delta retry bundle containing requirement, code branch, fixture, assertion, CI error, and classification. Re-run Oracle Preflight only for that delta. Use deterministic validators for schema, mapping, duplicate checks, tags, fixtures, and links; use model reasoning for interpretation, oracle derivation, and diagnosis.
