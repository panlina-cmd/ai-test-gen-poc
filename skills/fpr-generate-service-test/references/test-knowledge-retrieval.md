# Test Knowledge Retrieval

Use this contract only during `DESIGN_TEST` after preliminary Test Intent and risk analysis, or during explicit `WRONG_ORACLE`/`WEAK_INTENT` regeneration. Query the read-only Flight Knowledge target through `fpr-knowledgebase`; do not call Lark/Base directly and do not mutate the frozen ContextBundle.

## Query families

Run one focused question for each required family:

| Family | Purpose | Required |
|---|---|---|
| `QA_E2E_CASE` | User/API scenarios, input combinations, expected business outcomes, regression risks. | Yes |
| `BUSINESS_RULE` | Confirmed vocabulary, rules, and decisions that may support an oracle. | Yes |
| `TEST_PATTERN` | Existing Service Test/environment patterns and constraints. | Yes |
| `FAILURE_HISTORY` | Optional postmortem, incident, QA-linked issue, or regression origin. | No |

Each question has one objective. Include the feature, operation, business entity, failure mode, and decision needed when relevant. Do not combine all families into one query. Retain at most five results per family and fifteen total.

Mentioning an `fpr*` service ID narrows Knowledge retrieval to the per-service topology/postmortem bundle. Omit service IDs from QA, business-rule, and Test Pattern questions. Use a separate service-ID question only for topology or service incidents.

## Evidence classification

Record every query using:

```text
Query ID | Family | Required For | Question | Status | Citation | Telemetry ID
```

Allowed statuses:

- `HIT`: at least one citation matches the requested knowledge category.
- `NO_RELEVANT_KNOWLEDGE_FOUND`: the query completed with no relevant evidence.
- `UNAVAILABLE`: auth, permission, transport, or target failure prevented retrieval.
- `IRRELEVANT`: evidence was returned, but its citation category does not answer the question.

Confidence never overrides citation relevance. A QA query returning only topology or supplier PDFs is `IRRELEVANT`, not `HIT`.

`HIT` requires concrete citation and telemetry ID. `NO_RELEVANT_KNOWLEDGE_FOUND` is a successful lookup and does not block. `UNAVAILABLE` for a query required by a P0 Intent returns `NEEDS_INPUT` with family, impact, recovery owner, and resume condition. Optional `FAILURE_HISTORY` never blocks when empty or unavailable.

## Result disposition

Record every retained result using:

```text
Knowledge ID | Type | Test Level | Query ID | Disposition | Derived Intents | Translation | Reason
```

Allowed dispositions are `ADOPTED`, `ADAPTED`, `REJECTED_DUPLICATE`, `REJECTED_IRRELEVANT`, `REJECTED_OUTDATED`, and `REJECTED_CONFLICT`. Every disposition has a concrete reason. Adopted/adapted knowledge maps to at least one declared `TI-nnn`; rejected knowledge maps to none.

Allowed translations are:

- `TRANSLATED`: the business outcome has a current-evidence-backed Service Test observable and oracle.
- `E2E_RISK_EVIDENCE`: relevant to coverage analysis but not observable at the Service Test layer.
- `NOT_APPLICABLE`: rule or pattern evidence that is not an E2E-to-Service-Test translation.

QA E2E evidence never closes Service Test coverage and never uses `SERVICE_TEST + FULL`. Existing repository Service Tests may close an Intent only through the canonical existing-coverage ledger with exact path, Scenario, commit, and full equivalence evidence.

## Intent reconciliation

Record every Intent using:

```text
Intent ID | Risk | Query IDs | Lookup Status | Adopted Knowledge | Rejection Evidence
```

Every P0 Intent references completed `QA_E2E_CASE`, `BUSINESS_RULE`, and `TEST_PATTERN` queries. `NO_RELEVANT_KNOWLEDGE_FOUND` and `IRRELEVANT` count as completed attempts; `UNAVAILABLE` does not. Knowledge-derived Intents remain requirement-linked and must pass Oracle Preflight, Test Suite Adequacy, Reliability, and executability checks exactly like all other Intents.
