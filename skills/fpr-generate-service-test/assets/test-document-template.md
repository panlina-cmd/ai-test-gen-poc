---
schema_version: "2.0"
template_version: "service-test-document-md-v2.0"
workflow_version: "0.3.0"
run_key: "<workItemId:contextRevision:environmentVersion:workflowVersion>"
target_repository: "<owner/repository>"
document_id: "<stable-document-id>"
document_revision: "1"
current_stage: "CONTEXT_READY"
last_workflow_stage: "COLLECT_CONTEXT"
last_result: "CONTEXT_READY"
context_bundle_id: "<bundle-id>"
context_bundle_url: "<durable-context-bundle-link>"
context_bundle_hash: "sha256:<64-lowercase-hex-characters>"
test_intent_ids: ""
test_document_url: "<stable-lark-document-link>"
source_freshness: "CURRENT"
updated_at: "<ISO-8601-timestamp>"
---

<!--
When each owning stage replaces its pending marker, include these fixed subsections:
- Test Plan: canonical Test Intent Definitions; Test Knowledge Queries with Query ID | Family | Required For | Question | Status | Citation | Telemetry ID; Knowledge Disposition Ledger with Knowledge ID | Type | Test Level | Query ID | Disposition | Derived Intents | Translation | Reason; Knowledge Intent Matrix with Intent ID | Risk | Query IDs | Lookup Status | Adopted Knowledge | Rejection Evidence; exactly one Behavior and Risk Matrix with Behavior ID | Source | Source ID | Business Outcome | Fault Hypothesis | Input Partition | Risk | Disposition | Mapping | Evidence; then the complete Case inventory, Configuration Profiles, Execution Phases, readiness classification, and the DESIGN_TEST Review Gate with Finding ID | Target | Severity | Problem | Evidence | Suggested Fix | Status.
- Generated Artifacts: separate Automated Ready, Automated Blocked, Manual Only, Oracle Preflight, Action Cards, Generation Reliability, Targeted Pre-CI Verification, and the GENERATE_TEST Review Gate. Generation Reliability records `verificationLevel`, deterministic status, HIGH/MEDIUM/LOW distribution, withheld Intent IDs, verdict, duration, tokens, and evidence. Targeted Pre-CI Verification is mandatory with exactly one `Policy | Adapter | Status | Candidate SHA | Cases | Missing Conditions | Reason | Evidence` row and retains the append-only repair ledger when repairs occur. `PASSED` evidence is durable HTTPS or SHA-256; `TARGETED_RUNTIME_PASS` additionally requires `PASSED` for the same candidate SHA. `NOT_RUN` and `SKIPPED` require `STATIC_ONLY`; `SKIPPED` writes concrete reason and evidence with `SUPERVISOR:` provenance. `REQUIRED + NOT_RUN/SKIPPED` requires an OPEN BLOCKING Generate review finding.

Canonical non-executed row example:

| Policy | Adapter | Status | Candidate SHA | Cases | Missing Conditions | Reason | Evidence |
|---|---|---|---|---|---|---|---|
| BEST_EFFORT | AUTO | NOT_RUN | 82f753f649d0ed8097e9fdf3bbd7ed1ee0780d72 | TC-001, TC-002, TC-003, TC-004 | LOCAL_PROXY_PORT_NOT_LISTENING | candidate runtime unavailable | readiness-check:localhost-54325:not-listening |
- Execution Results: show generation completeness, automation potential, currently runnable coverage, executed coverage, manual completion, and avoidable CI reruns independently.
- Evaluation and Gate for EXECUTE_TEST/FAILED or an EVALUATE terminal result: after the automated metrics, add exactly one Workflow Timing table with Stage | Duration Seconds | Status | Evidence. Use the five ordered workflow stages and copy `COMPLETED`, `TERMINAL`, `REUSED`, or `NOT_STARTED` from the durable workflow-timing.json artifact; reused or unstarted stages use duration 0. Never invent deadlines, SLA labels, breached checkpoints, or placeholder timing values.
- Evaluation and Gate when owned by EVALUATE: Quality Findings after Workflow Timing with Finding ID | Category | Affected Target | Problem | Evidence | Suggested Improvement.
-->

# Service Test Document: <work-item-title>

## Context Reference

| ContextBundle ID | Link | SHA-256 | Freshness | Frozen At |
|---|---|---|---|---|
| <bundle-id> | <durable-link> | sha256:<hash> | CURRENT | <ISO-8601-timestamp> |

## Test Plan

_Pending: DESIGN_TEST._

## Generated Artifacts

_Pending: GENERATE_TEST._

## Execution Results

_Pending: EXECUTE_TEST in Internal PR CI._

## Evaluation and Gate

_Pending: EVALUATE._

## Stage History

| Revision | Stage | Result | Completed At | Evidence Hash |
|---:|---|---|---|---|
| 1 | COLLECT_CONTEXT | CONTEXT_READY | <ISO-8601-timestamp> | <milestone-evidence-hash> |
