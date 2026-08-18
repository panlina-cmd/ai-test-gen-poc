# TestGen Test Document Contract

Create one canonical Markdown Test Document after Context handoff preflight. Import the immutable `COLLECT_CONTEXT/CONTEXT_READY` checkpoint and bind the document to the work item, ContextBundle URI/Hash, target repository, and Test PR when known.

## TestGen-owned content

TestGen owns:

- identity/frontmatter and upstream Context reference;
- TestGen-derived `Test Intent Definitions` (`Test Intent | Requirement ID | Fault Hypothesis | Evidence`) and matching `test_intent_ids` metadata;
- one Test Knowledge Queries table (`Query ID | Family | Required For | Question | Status | Citation | Telemetry ID`);
- one Knowledge Disposition Ledger (`Knowledge ID | Type | Test Level | Query ID | Disposition | Derived Intents | Translation | Reason`);
- one Knowledge Intent Matrix (`Intent ID | Risk | Query IDs | Lookup Status | Adopted Knowledge | Rejection Evidence`);
- one Behavior and Risk Matrix (`Behavior ID | Source | Source ID | Business Outcome | Fault Hypothesis | Input Partition | Risk | Disposition | Mapping | Evidence`) covering requirement behavior and changed branches, with every planned Case mapped from at least one behavior;
- Test Plan, configuration profiles, execution phases, prerequisites, and `DESIGN_TEST` review findings;
- Generated Artifacts, Case mapping, manifest, Test PR/commit, and `GENERATE_TEST` review findings;
- one Generation Reliability summary with deterministic status, per-dimension confidence evidence, confidence distribution, withheld Intent IDs, verdict, duration, and tokens;
- exactly one Targeted Pre-CI Verification outcome row inside Generated Artifacts;
- Stage History through `GENERATE_TEST/TEST_GENERATED`.

Leave Execution Results and Evaluation and Gate as explicit pending markers for Runner. Do not fabricate CI results, timing, classifications, or final metrics.

Targeted pre-CI runtime execution is supporting evidence, not formal Internal PR CI. Always record the selected policy and one outcome. Bind candidate modes to the full SHA; `SHARED_STG` uses `NOT_VERIFIED`. Keep it out of Execution Results. Preserve first-attempt result, failure classification, initial/final pass rates, and the repair ledger. A blocked start uses `NOT_RUN` with concrete evidence. `PASSED` evidence must be durable HTTPS or SHA-256; `SKIPPED` reason and evidence must carry concrete `SUPERVISOR:` provenance. `NOT_RUN` and `SKIPPED` require Reliability `STATIC_ONLY`; `TARGETED_RUNTIME_PASS` requires `PASSED` evidence for the same candidate SHA.

## Stage transitions

Start in `CONTEXT_READY`. `DESIGN_TEST/TEST_PLANNED` changes only Test Plan and its review gate. `GENERATE_TEST/TEST_GENERATED` changes only Generated Artifacts and its review gate. Each success increments the revision once and appends one immutable Stage History row with `Revision | Stage | Result | Completed At | Evidence Hash`.

On a validated `NEEDS_REGENERATION` handoff for `WRONG_ORACLE` or `WEAK_INTENT`, preserve Runner execution/evaluation evidence and perform one explicit `FAILED -> PLANNED` reset. Set `reset_from_revision` to the failed revision and `invalidation_reason` to the evidence-backed finding. Regenerate invalidated TestGen-owned sections; never silently overwrite prior Stage History.

Every Test Document Intent must have a disposition. Withheld low-confidence Intents receive no Case ID; every allocated Case has one generated/manual mapping and remains manifest/handoff consistent. Blocking deterministic findings prevent stage success. Low-confidence business risk produces `PASS_WITH_RISK` without mandatory human interaction. Embedded generated source, raw logs, secrets, and stack traces are prohibited; link durable artifacts instead.

Every knowledge query and retained result must also have a deterministic disposition. `NO_RELEVANT_KNOWLEDGE_FOUND` is a completed lookup. An unavailable required P0 query blocks `TEST_PLANNED`; optional `FAILURE_HISTORY` never blocks. QA E2E evidence remains identified as E2E and cannot claim Service Test equivalence.

Validate the new document and every transition with `scripts/validate_test_document.py` and `scripts/validate_test_document_transition.py`. At `GENERATED` and later, pass the machine-readable Generation Reliability JSON as the validator's second path argument; missing or invalid Reliability evidence blocks validation. Freeze the exact `GENERATED` document bytes and Hash in `TestRunHandoff`; Runner must never rewrite TestGen-owned sections.
