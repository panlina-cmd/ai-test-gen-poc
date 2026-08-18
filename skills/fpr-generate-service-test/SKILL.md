---
name: fpr-generate-service-test
version: 1.2.0
description: "[shared] Use when a validated frozen ContextBundle is ready and FPR service tests must be designed or generated before formal CI."
category: shared
---

# Generate FPR Service Tests

## Goal and routing

Run a clean TestGen Session. Consume a frozen ContextBundle, design traceable Cases, generate repository-native tests, create the Test Document and Test PR, then freeze a `TestRunHandoff` for Runner.

| Operation | Required contract |
|---|---|
| Input preflight, design, generation, and handoff | [generation-contract.md](references/generation-contract.md) |
| Case design, oracle preflight, manifest, and repository rules | [test-contract.md](references/test-contract.md) |
| Active QA/business/test knowledge retrieval | [test-knowledge-retrieval.md](references/test-knowledge-retrieval.md) |
| Create or update the Test Document | [test-document-contract.md](references/test-document-contract.md) |
| Return publication-free stage results | [publication-contract.md](references/publication-contract.md) |
| Generated artifact reliability and confidence | [reliability-gate.md](references/reliability-gate.md) |
| Skill-version golden regression | [benchmark-contract.md](references/benchmark-contract.md) |
| Optional targeted supporting verification | [targeted-pre-ci-service-test.md](references/targeted-pre-ci-service-test.md) |

## Required input

Start with the frozen ContextBundle, validated Context handoff, and pinned codebase. You must not re-read the Context Session conversation, Meegle, raw Lark/PRD/TDD bodies, scratch notes, or model state. During `DESIGN_TEST`, bounded read-only queries through `fpr-knowledgebase` are allowed only after preliminary Test Intent and risk analysis and must follow `test-knowledge-retrieval.md`. Verify the Bundle Hash, work item, repository, and target commit before design.

For `NEEDS_REGENERATION/WRONG_ORACLE` or `WEAK_INTENT`, start a fresh TestGen Session with the same frozen ContextBundle, previous `TestRunHandoff`, failed Test Document, and structured Runner regeneration feedback. Preserve failed evidence and follow the explicit reset contract before redesign. If authoritative requirement context is actually missing or conflicting, stop with `NEEDS_INPUT`; do not silently recollect or edit Context.

## Ordered stages

| Stage | Result | Exact next action |
|---|---|---|
| `DESIGN_TEST` | `TEST_PLANNED` | Continue to `GENERATE_TEST`. |
| `GENERATE_TEST` | `TEST_GENERATED` | Freeze `TestRunHandoff`; stop this Session. |

## Core invariants

1. Treat the frozen ContextBundle as immutable. Record later discoveries in the Test Document.
2. TestGen owns Test Intent. During `DESIGN_TEST`, derive a unique, requirement-linked Intent set and a complete Behavior and Risk Matrix in the Test Document, then map every Intent to an automated Case, manual evidence contract, evidence-backed existing coverage, or explicit evidence-backed out-of-scope decision.
3. After preliminary Intent design, retrieve relevant QA E2E cases, business rules, and Test Patterns. Record every focused query, citation, retained result, disposition, and Intent mapping in the Test Document. QA E2E evidence may add risk coverage but never closes Service Test coverage.
4. Derive assertions from requirements, code branches, fixtures, and observable outcomes; never invent or weaken a business oracle.
5. Generate tests in the repository's existing framework. Parse, compile, lint, resolve references, and verify Scenario discovery locally. Targeted pre-CI execution is optional supporting evidence, never a generation prerequisite or formal CI.
6. Create one Test PR and bind it to an exact head commit. Validate the generic manifest.
7. Run the Generation Reliability Gate. Confidence is derived per evidence dimension; never emit a `LOW`-confidence Case. Generation does not require human review.
8. Freeze the existing minimal `TestRunHandoff`; the hashed Test Document records the Reliability verdict without expanding the Runner contract.
9. Return one publication-free `WorkerResult` for Supervisor. TestGen does not run formal CI. It does not complete manual tests, write Meegle/Wiki workflow state, notify users, repair formal CI failures, or publish terminal status. If selected, optional pre-CI self-repair is bounded, auditable, and limited to generated test assets only; preserve the first-attempt result and never change an intended business outcome merely to make a test pass.
10. No Run Store. Durable artifacts are the ContextBundle, Test Document, GitHub PR, handoffs, and Meegle milestone.

## Output

Return a reviewed Test Document in `GENERATED`, a Test PR, validated manifest, Generation Reliability Report, exact head commit, validated `TestRunHandoff`, and `worker-result-v1` with empty `publication_claims`. A Test PR alone is not an executable handoff; Supervisor validates and publishes `TEST_GENERATED`.
