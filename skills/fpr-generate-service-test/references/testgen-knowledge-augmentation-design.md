# TestGen Knowledge Augmentation Design

**Status:** Approved

**Date:** 2026-08-18

**Scope:** `fpr-build-context-bundle`, `fpr-generate-service-test`, and `fpr-knowledgebase` contracts. The Supervisor state machine is unchanged.

## 1. Problem

Test quality is not determined by case count. A generated suite is useful only when it covers the material business outcomes and fault hypotheses that are relevant to the change with valid, service-observable oracles.

The current Flight Knowledge target contains selected topology, glossary, postmortem, RFC, and supplier documents, but it does not currently index the complete FPC Wiki or the `Flight Pricing Project Testing` QA directory. That QA directory contains 39 project-level Lark Base tables with end-to-end/API black-box cases. The FPC repository remains the source of existing Service Tests.

The two test assets serve different purposes:

- QA E2E cases provide user scenarios, business outcomes, input combinations, and regression risks.
- Repository Service Tests provide service-level fixtures, mocks, framework patterns, observable oracles, and evidence of existing automated coverage.

QA E2E coverage must never substitute for Service Test coverage.

## 2. Selected Architecture

Use TestGen-owned active retrieval with a frozen knowledge snapshot.

1. ContextBuilder freezes foreground facts: PRD, technical design, API contracts, code evidence, confirmed decisions, and explicit business rules.
2. TestGen derives a preliminary Test Intent set and initial risk hypotheses from the frozen ContextBundle and pinned codebase.
3. During `DESIGN_TEST`, TestGen actively queries the Flight Knowledge target for relevant QA E2E cases, business rules, test patterns, and optional failure history.
4. TestGen validates citations, records a disposition for every retained retrieval, and freezes the exact retrieval evidence in the Test Document.
5. TestGen enhances the Intent set, translates only service-observable scenarios into Service Test Cases, and applies the Adequacy and Reliability gates.
6. Pre-CI remains supporting execution evidence. The Supervisor stages remain `DESIGN_TEST` and `GENERATE_TEST`.

Rejected alternatives:

- Context-only retrieval happens before Test Intent and risk hypotheses exist, so it is less precise for hidden failure modes.
- Unfrozen TestGen retrieval is flexible but not reproducible or auditable.

## 3. Knowledge Types

Required knowledge types:

- `QA_E2E_CASE`
- `BUSINESS_RULE`
- `TEST_PATTERN`

Optional knowledge type:

- `FAILURE_HISTORY`, including postmortems, incidents, QA-linked issues, and regression origins

There is no assumed standalone historical-defect corpus today. A missing `FAILURE_HISTORY` hit does not reduce Adequacy or block generation.

Every knowledge item should expose, when available:

```yaml
knowledgeId:
knowledgeType:
title:
businessDomain:
feature:
testLevel:
riskTags:
preconditions:
action:
expectedBusinessOutcome:
failureMode:
validity:
source:
citation:
```

For Lark Base QA cases, provenance must identify the Wiki space, Base app, table, and record. A citation to only a directory or table title is insufficient evidence for an individual Case.

## 4. Authority and Test-Level Boundaries

Evidence precedence is:

1. Current confirmed PRD and technical design
2. Current machine-readable contract and verified code at the pinned commit
3. Current confirmed business rules
4. Failure history
5. QA E2E cases
6. Existing test implementation patterns

Historical knowledge may add a risk or scenario. It must not override a newer requirement or define a new expected result by itself. Conflicts remain explicit in the Test Document.

Only `SERVICE_TEST + FULL` evidence may close a Service Test Intent. An E2E case can create or strengthen an Intent, but it cannot be cited as equivalent Service Test coverage.

## 5. Query Planner

Before retrieval, TestGen extracts:

```yaml
feature:
businessEntities:
operations:
endpoints:
changedCodePaths:
downstreamDependencies:
businessOutcomes:
initialRiskHypotheses:
```

It then issues five to eight focused queries across:

1. Similar QA E2E cases
2. Business rules
3. Failure modes such as timeout, partial result, cleanup, fallback, or concurrency
4. Optional failure history
5. Test and environment patterns

Each query has one primary objective. TestGen must not combine all keywords into one broad query.

Knowledge routing has a known constraint: mentioning an `fpr*` service ID narrows retrieval to a per-service bundle. Therefore:

- QA case, business-rule, and test-pattern queries omit `fpr*` service IDs.
- Topology, dependency, and service-incident queries use a separate question with the service ID.
- TestGen verifies that citation categories match the question. A QA query returning only topology or supplier documents is `IRRELEVANT_RETRIEVAL`, not a successful hit.

Retrieval bounds:

- Keep at most five candidates per query family.
- Keep at most two items from the same project or source document.
- Inject at most twenty retained items into Intent analysis.
- Merge semantic duplicates while preserving all provenance.
- Do not manufacture matches to satisfy a quota.

Every retained result receives one disposition:

```text
ADOPTED
ADAPTED
REJECTED_DUPLICATE
REJECTED_IRRELEVANT
REJECTED_OUTDATED
REJECTED_CONFLICT
```

No retained result may be silently discarded.

## 6. QA E2E to Service Test Translation

TestGen decomposes a QA case into:

```yaml
userScenario:
preconditions:
inputPartition:
businessAction:
expectedBusinessOutcome:
historicalRisk:
```

It then identifies a service-level observation:

```yaml
apiResponse:
downstreamRequest:
persistedState:
emittedEvent:
trackingBehavior:
errorContract:
```

Translation is allowed only when the business outcome is observable at the Service Test layer and the oracle is supported by current requirement or code evidence.

```yaml
sourceKnowledgeId:
targetIntentId:
status: TRANSLATED
preservedBusinessOutcome:
serviceLevelOracle:
```

Otherwise retain the scenario as E2E risk evidence:

```yaml
status: NOT_TRANSLATABLE_TO_SERVICE_TEST
reason:
retainedAs: E2E_RISK_EVIDENCE
```

TestGen must not invent a weak assertion to force translation.

## 7. Knowledge Snapshot

The Test Document freezes:

```yaml
snapshotId:
contextBundleHash:
targetCommit:
knowledgeRevision: <provider revision or UNKNOWN>
queries:
results:
citations:
telemetryIds:
dispositions:
derivedIntentIds:
retrievedAt:
snapshotHash:
previousSnapshot:
changeReason:
```

Lifecycle rules:

- Initial `DESIGN_TEST` creates a complete v1 snapshot.
- Syntax, fixture, path, and other implementation-only repairs reuse the same snapshot.
- `WRONG_ORACLE` or `WEAK_INTENT` regeneration may add focused retrieval. It preserves the previous snapshot, creates a new version, and records the query and Intent delta.
- A changed ContextBundle hash, target commit, or requirement revision invalidates the snapshot and requires a complete rebuild.
- An explicit Supervisor refresh may rebuild it with a recorded reason.
- A natural Knowledgebase update never mutates an active TestGen Session.
- When the provider exposes no corpus revision, record `UNKNOWN`; reproducibility relies on the frozen normalized query results, citations, telemetry IDs, and snapshot hash rather than an invented revision.

## 8. Retrieval Failure Policy

Distinguish a successful miss from an unavailable retrieval:

- Successful query with no relevant result: record `NO_RELEVANT_KNOWLEDGE_FOUND`; do not block.
- P0/HIGH-risk Intent and required retrieval unavailable because of auth, permission, transport, or target failure: return `NEEDS_INPUT`.
- P1/P2 required retrieval unavailable: generation may continue with `KNOWLEDGE_UNAVAILABLE`; Adequacy is capped at `MEDIUM`.
- Optional `FAILURE_HISTORY` unavailable or empty: record it; do not reduce Adequacy.
- A relevant high-risk item that is retained but neither mapped to an Intent nor explicitly rejected blocks `TEST_GENERATED`.

Apply bounded retry and existing Knowledge target evidence rules. Confidence bands do not override citation relevance.

## 9. Knowledge-Enhanced Adequacy

Each P0 Intent records:

```yaml
requirementEvidence:
codePathEvidence:
knowledgeLookupStatus:
adoptedKnowledge:
serviceObservableOracle:
fixtureTrigger:
executableCase:
```

Adequacy rules:

- A successful knowledge miss may pass when requirement, code, oracle, fixture, and executability evidence are sufficient.
- A related retained knowledge item requires an adopted mapping or explicit rejection reason.
- QA E2E evidence alone never satisfies Service Test coverage.
- Knowledge may improve risk coverage but never automatically raises a Case confidence band.
- Case count is never an Adequacy metric.

## 10. Rollout

### READINESS

- Exact known QA titles and records are retrievable.
- Citations resolve to specific Base/table/record provenance.
- Retrieved records contain usable precondition, action, and expected-outcome fields.
- Failure leaves current TestGen behavior unchanged.

### SHADOW

- TestGen creates a Knowledge Snapshot and proposed Intent delta.
- Retrieved knowledge does not yet alter generated Service Tests.
- Humans assess relevance and translation quality.

### ADVISORY

- Knowledge may create `KNOWLEDGE_DERIVED` Intents.
- Retrieval unavailability remains visible but does not yet enforce the P0 block.

### ENFORCED

- Enable the risk-based failure policy.
- Missing disposition for relevant high-risk knowledge blocks `TEST_GENERATED`.

## 11. Quality Evaluation

Use Direct Fare Improvement, Pricing Sandbox, and Pricing Safeguard as golden benchmarks. For each, build a human-reviewed matrix:

```yaml
qaCase:
businessRisk:
serviceTestTranslatable:
expectedIntent:
expectedOracle:
reason:
```

Run baseline TestGen and knowledge-augmented TestGen against the same ContextBundle and target commit. Compare:

- P0 translatable Intent recall
- Human acceptance of knowledge-derived Intents
- Irrelevant-knowledge adoption rate
- Incorrect business-oracle count
- E2E-to-Service-Test substitution violations
- Executable Case ratio
- First Pre-CI pass rate
- Additional generation time

Enable enforcement only when:

- P0 Intent recall does not regress and shows a material improvement.
- At least 80% of knowledge-derived Intents are accepted by human review.
- E2E-to-Service-Test substitution violations are zero.
- Knowledge introduces zero incorrect business oracles.
- Irrelevant-knowledge adoption remains below 10%.
- First Pre-CI pass rate does not materially regress.
- Improvement comes from valid risk coverage, not increased Case count.

## 12. Compatibility and Scope

- No Supervisor state or stage is added.
- The ContextBundle remains immutable input, but the former prohibition on TestGen reading Knowledgebase is relaxed only for the bounded `DESIGN_TEST` retrieval defined here.
- The frozen snapshot becomes part of Test Document validation and regeneration evidence.
- Existing Adequacy and Pre-CI work remains useful, but implementation must be replanned around this design before the paused Task 5 resumes.
- This design does not implement Knowledgebase ingestion. It assumes the Knowledgebase team publishes record-level QA evidence with valid provenance.
