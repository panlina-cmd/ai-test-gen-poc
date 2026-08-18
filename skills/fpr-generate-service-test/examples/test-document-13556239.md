---
schema_version: "2.0"
template_version: "service-test-document-md-v2.0"
workflow_version: "0.3.0"
run_key: "13556239:r1:stg-v1:0.3.0"
target_repository: "traveloka/fpr-fprcoin"
document_id: "fpr-service-test:13556239:r1"
document_revision: "5"
current_stage: "FAILED"
last_workflow_stage: "EVALUATE"
last_result: "FAILED"
context_bundle_id: "fpr:13556239:2026-08-16"
context_bundle_url: "https://project.larksuite.com/fpr/13556239/context-bundle"
context_bundle_hash: "sha256:4cf9bbf5fdf1303d46e1b2279d64099e3a6c07f93d6d33433b8e622fb9d08d92"
test_intent_ids: "TI-001, TI-002"
test_document_url: "https://traveloka.sg.larksuite.com/docx/test-document-13556239"
source_freshness: "CURRENT"
updated_at: "2026-08-11T10:20:00+08:00"
---

# Service Test Document: Tiered Incentive Safeguards

## Context Reference

| ContextBundle ID | Link | SHA-256 | Freshness | Frozen At |
|---|---|---|---|---|
| fpr:13556239:2026-08-16 | https://project.larksuite.com/fpr/13556239/context-bundle | sha256:4cf9bbf5fdf1303d46e1b2279d64099e3a6c07f93d6d33433b8e622fb9d08d92 | CURRENT | 2026-08-16T16:30:00+08:00 |

## Test Plan

### Test Intent Definitions

| Test Intent | Requirement ID | Fault Hypothesis | Evidence |
|---|---|---|---|
| TI-001 | AC-001 | Safeguard observation accidentally changes the authoritative business result. | AC-001, BR-001, INV-001 |
| TI-002 | AC-002 | A valid zero is misclassified as anomalous. | AC-002, INV-002, EX-003 |

### Test Knowledge Queries

| Query ID | Family | Required For | Question | Status | Citation | Telemetry ID |
|---|---|---|---|---|---|---|
| KQ-001 | QA_E2E_CASE | TI-001 | Which safeguard E2E cases expose business-result regression risk? | HIT | https://traveloka.sg.larksuite.com/wiki/qa-safeguard | kb-query:qa-safeguard-001 |
| KQ-002 | BUSINESS_RULE | TI-001 | Which current safeguard rule defines the authoritative business result? | NO_RELEVANT_KNOWLEDGE_FOUND | NONE | kb-query:rule-safeguard-001 |
| KQ-003 | TEST_PATTERN | TI-001 | Which existing Service Test pattern observes the safeguard result? | NO_RELEVANT_KNOWLEDGE_FOUND | NONE | kb-query:pattern-safeguard-001 |

### Knowledge Disposition Ledger

| Knowledge ID | Type | Test Level | Query ID | Disposition | Derived Intents | Translation | Reason |
|---|---|---|---|---|---|---|---|
| KN-001 | QA_E2E_CASE | E2E | KQ-001 | ADAPTED | TI-001 | TRANSLATED | Converted the E2E regression risk into a service-observable response equality oracle. |

### Knowledge Intent Matrix

| Intent ID | Risk | Query IDs | Lookup Status | Adopted Knowledge | Rejection Evidence |
|---|---|---|---|---|---|
| TI-001 | P0 | KQ-001, KQ-002, KQ-003 | COMPLETE | KN-001 | NONE |

### Behavior and Risk Matrix

| Behavior ID | Source | Source ID | Business Outcome | Fault Hypothesis | Input Partition | Risk | Disposition | Mapping | Evidence |
|---|---|---|---|---|---|---|---|---|---|
| BH-001 | REQUIREMENT_AND_BRANCH | AC-001, BR-001 | Preserve the business result while reporting a mismatch. | Safeguard observation changes the result. | Mismatch with otherwise valid request. | HIGH | PLANNED_CASE | TC-001 | https://traveloka.sg.larksuite.com/docx/context-13556239 |
| BH-002 | REQUIREMENT | AC-002 | Accept a valid zero without an anomaly. | Zero is treated as missing. | Valid zero boundary. | MEDIUM | PLANNED_CASE | TC-002 | https://traveloka.sg.larksuite.com/docx/context-13556239 |

### Test Cases

| Test Case | Test Intent | Case Type | Scenario | Profile ID | Phase ID | Preconditions | Expected Result | Primary Oracle | Supporting Tool | Priority | Target |
|---|---|---|---|---|---|---|---|---|---|---|---|
| TC-001 | TI-001 | happy_path | Safeguard observes a mismatch | PROFILE-001 | PHASE-001 | Baseline rule is active. | Business response is unchanged and an anomaly is emitted. | Response equality and correlated anomaly event | Datadog | P0 | Service Test |
| TC-002 | TI-002 | boundary | Valid zero input is processed | PROFILE-002 | PHASE-002 | Zero-value rule is active. | Response remains valid and no anomaly is emitted. | Business result and absence of correlated anomaly | Datadog | P0 | Service Test |

### Configuration Profiles

| Profile ID | Setup Mode | Prerequisites | Setup Verification | Cleanup | Resource Lock |
|---|---|---|---|---|---|
| PROFILE-001 | AUTO | Load the baseline rule. | Rule is readable through the test API. | RESTORE_BASELINE | safeguard-rule |
| PROFILE-002 | MANUAL | Enable the zero-value rule. | Rule reports the expected zero value. | RESTORE_BASELINE | safeguard-rule |

### Execution Phases

| Phase ID | Profile ID | Test Cases | Required Action |
|---|---|---|---|
| PHASE-001 | PROFILE-001 | TC-001 | Apply and verify the automatic baseline profile. |
| PHASE-002 | PROFILE-002 | TC-002 | Ask the service owner to apply and verify the manual profile. |

### DESIGN_TEST Review Gate

| Finding ID | Target | Severity | Problem | Evidence | Suggested Fix | Status |
|---|---|---|---|---|---|---|
| DR-001 | TC-002 | NON_BLOCKING | The scenario name does not state why zero is a boundary. | TI-002 defines valid zero as the false-positive boundary. | Name the valid-zero boundary explicitly in the generated scenario. | OPEN |

## Generated Artifacts

| Test Case | Test Intent | Repository Artifact | Test Mapping | Test PR | Commit |
|---|---|---|---|---|---|
| TC-001 | TI-001 | https://github.com/traveloka/fpr-fprcoin/blob/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/service-test/safeguard.feature#L10 | scenario `read-only safeguard` | https://github.com/traveloka/fpr-fprcoin/pull/9991 | https://github.com/traveloka/fpr-fprcoin/commit/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa |
| TC-002 | TI-002 | https://github.com/traveloka/fpr-fprcoin/blob/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/service-test/safeguard.feature#L20 | scenario `valid zero` | https://github.com/traveloka/fpr-fprcoin/pull/9991 | https://github.com/traveloka/fpr-fprcoin/commit/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa |

### Targeted Pre-CI Verification

| Policy | Adapter | Status | Candidate SHA | Cases | Missing Conditions | Reason | Evidence |
|---|---|---|---|---|---|---|---|
| BEST_EFFORT | FL_STG | PASSED | aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | TC-001, TC-002 | NONE | targeted runtime verification passed | https://github.com/traveloka/fpr-fprcoin/actions/runs/9999 |

### GENERATE_TEST Review Gate

| Finding ID | Target | Severity | Problem | Evidence | Suggested Fix | Status |
|---|---|---|---|---|---|---|
| GR-001 | TC-002 | BLOCKING | The first generated assertion checked only anomaly absence and weakened the business-result assertion. | https://github.com/traveloka/fpr-fprcoin/pull/9991 | Restore the valid-zero business result assertion alongside anomaly absence. | RESOLVED |

## Execution Results

| Test Case | Test Intent | Phase ID | Result | Failure Classification | CI Evidence | Discovery Evidence | Primary Oracle Evidence | Supporting Evidence |
|---|---|---|---|---|---|---|---|---|
| TC-001 | TI-001 | PHASE-001 | PASS | NONE | https://github.com/traveloka/fpr-fprcoin/actions/runs/1001 | https://ci.example.internal/reports/1001#tc-001-discovery | https://ci.example.internal/reports/1001#tc-001 | https://app.datadoghq.com/event/explorer?query=run-1001 |
| TC-002 | TI-002 | PHASE-002 | FAIL | PRODUCT_DEFECT | https://github.com/traveloka/fpr-fprcoin/actions/runs/1001 | https://ci.example.internal/reports/1001#tc-002-discovery | https://ci.example.internal/reports/1001#tc-002 | https://app.datadoghq.com/logs?query=run-1001 |

### Execution State

| Phase ID | Status | Owner | Resume Token | Completed Cases | Cleanup Status |
|---|---|---|---|---|---|
| PHASE-001 | COMPLETED | test-agent | NONE | TC-001 | COMPLETED |
| PHASE-002 | COMPLETED | service-owner | NONE | TC-002 | COMPLETED |

### Attempt History

| Attempt | Commit | Change | CI Evidence | Result | Classification |
|---:|---|---|---|---|---|
| 1 | https://github.com/traveloka/fpr-fprcoin/commit/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | NONE | https://github.com/traveloka/fpr-fprcoin/actions/runs/1001 | FAIL | PRODUCT_DEFECT |

## Evaluation and Gate

- Gate: FAIL

| Metric | Value | Evidence |
|---|---:|---|
| requirement_coverage | 1.00 | https://ci.example.internal/evaluation/1001#requirement-coverage |
| evidence_validity | 1.00 | https://ci.example.internal/evaluation/1001#evidence-validity |
| test_intent_readiness | 1.00 | https://ci.example.internal/evaluation/1001#intent-readiness |
| intent_to_test_coverage | 1.00 | https://ci.example.internal/evaluation/1001#intent-test-coverage |
| fault_detection_rate | 0.50 | https://ci.example.internal/evaluation/1001#fault-detection |
| stability_rate | 1.00 | https://ci.example.internal/evaluation/1001#stability |
| effective_test_pr_rate | 1.00 | https://ci.example.internal/evaluation/1001#effective-pr |
| generated_code_retention | 0.95 | https://ci.example.internal/evaluation/1001#retention |
| trigger_to_green_pr_lead_time_seconds | 3600 | https://ci.example.internal/evaluation/1001#lead-time |

### Workflow Timing

| Stage | Duration Seconds | Status | Evidence |
|---|---:|---|---|
| COLLECT_CONTEXT | 1200 | COMPLETED | https://github.com/traveloka/fpr-fprcoin/actions/runs/1001/artifacts/2001#collect-context |
| DESIGN_TEST | 1200 | COMPLETED | https://github.com/traveloka/fpr-fprcoin/actions/runs/1001/artifacts/2001#design-test |
| GENERATE_TEST | 1620 | COMPLETED | https://github.com/traveloka/fpr-fprcoin/actions/runs/1001/artifacts/2001#generate-test |
| EXECUTE_TEST | 600 | COMPLETED | https://github.com/traveloka/fpr-fprcoin/actions/runs/1001/artifacts/2001#execute-test |
| EVALUATE | 180 | TERMINAL | https://github.com/traveloka/fpr-fprcoin/actions/runs/1001/artifacts/2001#evaluate |

### Quality Findings

| Finding ID | Category | Affected Target | Problem | Evidence | Suggested Improvement |
|---|---|---|---|---|---|
| QF-001 | WRONG_ORACLE | TC-002 | Anomaly absence alone cannot prove that the valid-zero business result was preserved. | https://ci.example.internal/evaluation/1001#tc-002 | Keep the business response as the primary oracle and anomaly absence as supporting evidence. |

## Stage History

| Revision | Stage | Result | Completed At | Evidence Hash |
|---:|---|---|---|---|
| 1 | COLLECT_CONTEXT | CONTEXT_READY | 2026-08-11T09:00:00+08:00 | 1111111111111111111111111111111111111111111111111111111111111111 |
| 2 | DESIGN_TEST | TEST_PLANNED | 2026-08-11T09:20:00+08:00 | 2222222222222222222222222222222222222222222222222222222222222222 |
| 3 | GENERATE_TEST | TEST_GENERATED | 2026-08-11T09:40:00+08:00 | 3333333333333333333333333333333333333333333333333333333333333333 |
| 4 | EXECUTE_TEST | TEST_EXECUTED | 2026-08-11T10:10:00+08:00 | 4444444444444444444444444444444444444444444444444444444444444444 |
| 5 | EVALUATE | FAILED | 2026-08-11T10:20:00+08:00 | 5555555555555555555555555555555555555555555555555555555555555555 |
