# TestGen Contract

## Context handoff preflight

Run the ContextBundle and Context handoff validators from `../fpr-build-context-bundle/scripts/`. Verify the work item, Bundle SHA-256, target repository, and target commit. A mismatch is resumable `NEEDS_INPUT`; do not recollect Context in this Session.

## Regeneration entry

For `NEEDS_REGENERATION/WRONG_ORACLE` or `WEAK_INTENT`, the Local Orchestrator starts a fresh TestGen Session with the original frozen ContextBundle, previous TestRunHandoff, failed Test Document, and Runner feedback. Verify all original hashes and require affected Intent/Case IDs, authoritative evidence, requested correction, and the prior document revision. Only an actual missing or conflicting authoritative Context fact stops as `NEEDS_INPUT`; TestGen never edits the Bundle.

Do not edit the ContextBundle or discard failed evidence. Apply the Test Document `FAILED -> PLANNED` reset using `reset_from_revision` and `invalidation_reason`, then rerun `DESIGN_TEST` only for the affected design plus any downstream mappings it invalidates. Resolve the cited `WRONG_ORACLE` contradiction before producing a new Test PR, document Hash, and TestRunHandoff.

## DESIGN_TEST

Derive Test Intent from Bundle requirements, PRD/TDD behavior, business rules, examples, failure behavior, contracts, risks, its Architecture and Codebase Map, existing tests and relevant code, and the pinned implementation. Do not reopen source documents or repeat broad repository investigation; use only the frozen Bundle and pinned repository evidence.

First derive a preliminary Test Intent set and initial risk hypotheses from the frozen ContextBundle and pinned code. This preliminary design must exist before Test Knowledge Retrieval so queries describe concrete business outcomes, fault hypotheses, code paths, and observables rather than only the work-item title.

### Test Knowledge Retrieval

Run the bounded read-only workflow in `test-knowledge-retrieval.md`. Query `QA_E2E_CASE`, `BUSINESS_RULE`, and `TEST_PATTERN` separately; query optional `FAILURE_HISTORY` only when relevant. Preserve the immutable ContextBundle and do not reopen raw Lark or requirement sources.

Persist exactly one `Test Knowledge Queries`, `Knowledge Disposition Ledger`, and `Knowledge Intent Matrix` table in the Test Plan. Every retained result is adopted, adapted, or explicitly rejected. A successful no-match is valid evidence. If a required P0 query is unavailable, return resumable `NEEDS_INPUT` with the failed query family and recovery condition instead of claiming the plan is adequate.

Use two bounded semantic passes with a targeted review as the second pass:

1. **Complete design:** build one Behavior and Risk Matrix whose coverage denominator is every in-scope PRD/TDD behavior plus all changed business branches in the pinned implementation. For each row record Requirement/Branch evidence, business outcome, fault hypothesis, input partition, risk, expected-result evidence, setup, and one disposition: planned Case, evidence-backed existing coverage, or evidence-backed out-of-scope.
2. **Targeted review:** inspect only uncovered rows, high-risk expected results, fixture triggers, mock completeness, order dependencies, and suspected duplicates. Repair those rows without regenerating the entire design or rereading full Context.

Use risk-based depth rather than a fixed Case quota. Apply equivalence partitioning to behaviorally identical inputs and pairwise selection only when parameter interaction is the fault hypothesis. Add negative or boundary Cases only when requirements, changed branches, or a material risk provide evidence for them. The result is the minimum non-redundant set that preserves every distinct business outcome and material fault hypothesis; never reduce coverage merely to improve expected pass rate.

Store unique `TI-nnn` IDs in the Test Document; do not add them to the Bundle or Context handoff. Persist the canonical `Test Intent Definitions` table with exactly `Test Intent | Requirement ID | Fault Hypothesis | Evidence`, then map every Intent to a Case, evidence-backed existing coverage, or explicit out-of-scope decision. Knowledge-derived Intents remain requirement-linked and identify their knowledge evidence; knowledge alone never supplies the business oracle. Each Case records setup, observable expected result, evidence, and automation mode. Create the canonical Test Document and succeed only when the Behavior and Risk Matrix has 100% disposition coverage, knowledge evidence is completely disposed, and blocking design findings are resolved.

Success is `TEST_PLANNED`; continue immediately to `GENERATE_TEST` without notification or approval.

## GENERATE_TEST

Discover the repository's existing Service Test framework, repository adapter, and CI conventions. Generate the planned minimum non-redundant set, test-owned fixtures/mocks, and `.gatekeeper/service-test/test-manifest.json`. Run the generic deterministic checks; run repository-specific diagnostics only when their optional adapter is selected.

Targeted pre-CI runtime execution is supporting evidence, not formal Internal PR CI. Always select and record the Worker Request policy and exactly one outcome row. Use the repository adapter and generated tags only. Select `FL_STG`, `LOCAL_PROXY`, or `SHARED_STG` as defined there. Record mode/SHA, Cases, first-attempt result, duration, repairs, classification, and evidence. `SHARED_STG` validates already-deployed behavior, never candidate SHA. `NOT_RUN` or `SKIPPED` keeps Reliability at `STATIC_ONLY`; `TARGETED_RUNTIME_PASS` requires `PASSED` evidence for the same candidate SHA.

Before repair, preserve the first-attempt result and complete failure classification for each failed Case. Modify generated test assets only, with at most two repair rounds. A `WRONG_ORACLE` may change only when independent authoritative evidence from the frozen requirement, pinned code, or reproducible calculation disproves it; the observed response alone is never expected-result evidence. Never change production or shared configuration.

Append a repair ledger with Cases, classification, evidence, changed assets, oracle impact, result, and duration. Rerun failed Case tags after each round, then the full requirement tag once. Recompute affected confidence and report initial and final pass rates without overwriting first-attempt quality.

Every Intent has an automated Case, manual Case, evidence-backed coverage/out-of-scope mapping, or `WITHHELD_LOW_CONFIDENCE` disposition. A withheld Intent does not receive a `TC-nnn` ID or enter the manifest/handoff. Write `.gatekeeper/service-test/generation-reliability.json` using the example asset and run `validate_generation_reliability.py`; deterministic defects block generation. Optional feedback may improve an Intent but TestGen never waits for it. Validate the Test Document together with that report using `python3 scripts/validate_test_document.py test-document.md .gatekeeper/service-test/generation-reliability.json`, then validate the manifest and Test PR review gate. Success is `TEST_GENERATED` with `PASS` or `PASS_WITH_RISK`.

## Freeze the Runner handoff

After `TEST_GENERATED`:

1. save the exact Test Document and manifest bytes; save the Generation Reliability Report as TestGen evidence linked by the document;
2. compute lowercase SHA-256 for both;
3. fill `assets/test-run-handoff-template.json`;
4. run `python3 scripts/validate_test_run_handoff.py test-run-handoff.json --context-bundle context-bundle.md --test-document test-document.md --test-manifest .gatekeeper/service-test/test-manifest.json`;
5. return a publication-free `WorkerResult` and stop the TestGen Session;
6. let Supervisor validate the result, publish `TEST_GENERATED`, and start a fresh Runner Session with only the frozen ContextBundle, `TestRunHandoff`, Test Document, manifest, and repository access.

Do not pass TestGen raw conversation, scratch notes, source-document bodies, or model state. A changed Test Document, manifest, or PR head requires a new handoff revision.
