<title><work-item-id> - <title></title>

<callout emoji="💡">
**AI Service Test · <current-stage>**
<one-sentence current outcome>
</callout>

# Current Result

| Generation Decision | Business Coverage | Testability Coverage | Evidence Coverage |
|---|---|---|---|
| **<GENERATE or NEEDS_INPUT>** | **<0-100%>** | **<0-100%>** | **<0-100%>** |

| Workflow Gate | Execution Status | Failure Cause | Product Verdict |
|---|---|---|---|
| **<PENDING, PASS, or FAIL>** | **<NOT_STARTED, PLANNED, GENERATED, TARGET_PASS, TARGET_FAIL_BASELINE_PASS, ALL_FAIL, or BLOCKED>** | **<NONE, PRODUCT_DEFECT, TEST_DEFECT, ENVIRONMENT_FAILURE, or UNKNOWN>** | **<PENDING, PASS, FAIL, or INCONCLUSIVE>** |

**Target Result:** <pending or passed / total>

**Manual Prerequisites:** <Pending design, None, or N open with owner names>

**Next Action:** <one concrete action and owner>

# Coverage Funnel

| Automation Potential | Currently Runnable Coverage | Manual Completion | Avoidable CI Reruns |
|---:|---:|---:|---:|
| <ready + blocked automated / planned> | <ready automated / planned> | <completed manual / manual total> | <count> |

| Stage | Count | Coverage | Visual |
|---|---:|---:|---|
| In-scope Intents | <count or NOT_AVAILABLE> | <100% or NOT_AVAILABLE> | <🟩🟩🟩🟩🟩🟩🟩🟩🟩🟩 or NOT_AVAILABLE> |
| Planned Cases | <count or NOT_AVAILABLE> | <planned / in-scope intents or NOT_AVAILABLE> | <10-segment bar or NOT_AVAILABLE> |
| Generated Cases | <count or NOT_AVAILABLE> | <generated / planned or NOT_AVAILABLE> | <10-segment bar or NOT_AVAILABLE> |
| Executed Cases | <count or NOT_AVAILABLE> | <executed / planned or NOT_AVAILABLE> | <10-segment bar or NOT_AVAILABLE> |
| Passed Cases | <count or NOT_AVAILABLE> | <passed / executed or NOT_AVAILABLE> | <10-segment bar or NOT_AVAILABLE> |
| Manual Pending | <count or NOT_AVAILABLE> | <pending / planned manual or NOT_AVAILABLE> | <10-segment bar or NOT_AVAILABLE> |

# Execution Breakdown

| Mode | Passed | Failed | Blocked | Pending | Total |
|---|---:|---:|---:|---:|---:|
| Automated Ready | <count or NOT_AVAILABLE> | <count or NOT_AVAILABLE> | 0 | <count or NOT_AVAILABLE> | <count or NOT_AVAILABLE> |
| Automated Blocked | <count or NOT_AVAILABLE> | <count or NOT_AVAILABLE> | <count or NOT_AVAILABLE> | <count or NOT_AVAILABLE> | <count or NOT_AVAILABLE> |
| Manual Only | <count or NOT_AVAILABLE> | <count or NOT_AVAILABLE> | 0 | <count or NOT_AVAILABLE> | <count or NOT_AVAILABLE> |

# Blocking Action Cards

| Phase | Cases | Owner | Required State | Read-back | Continuation | Cleanup | Evidence Destination |
|---|---|---|---|---|---|---|---|
| <PHASE-nnn or NOT_AVAILABLE> | <Case IDs> | <owner> | <exact state> | <verifier> | <`gatekeeper/test` executes these Cases, or manual evidence only> | <steps/verifier> | <destination> |

# Quality Analysis

| Metric | Value | Status | Evidence |
|---|---:|---|---|
| generation_completeness | <percentage or NOT_AVAILABLE> | <PASS, FAIL, or NOT_AVAILABLE> | <canonical document section> |
| execution_coverage | <percentage or NOT_AVAILABLE> | <PASS, FAIL, or NOT_AVAILABLE> | <CI/manual evidence> |
| pass_rate | <percentage or NOT_AVAILABLE> | <PASS, FAIL, or NOT_AVAILABLE> | <CI/manual evidence> |
| evidence_completeness | <percentage or NOT_AVAILABLE> | <PASS, FAIL, or NOT_AVAILABLE> | <oracle evidence links> |
| automation_rate | <percentage or NOT_AVAILABLE> | <INFO or NOT_AVAILABLE> | <generated mappings> |
| manual_completion_rate | <percentage or NOT_AVAILABLE> | <PASS, FAIL, or NOT_AVAILABLE> | <manual evidence> |
| generated_test_defect_rate | <percentage or NOT_AVAILABLE> | <PASS, FAIL, or NOT_AVAILABLE> | <failure classifications> |
| open_blocking_findings | <count or NOT_AVAILABLE> | <PASS, FAIL, or NOT_AVAILABLE> | <Review Gate findings> |

# Failure Analysis

| Classification | Count | Affected Cases | Required Action |
|---|---:|---|---|
| PRODUCT_DEFECT | <count or NOT_AVAILABLE> | <Case IDs or NOT_AVAILABLE> | <owner and action or NOT_AVAILABLE> |
| TEST_DEFECT | <count or NOT_AVAILABLE> | <Case IDs or NOT_AVAILABLE> | <owner and action or NOT_AVAILABLE> |
| ENVIRONMENT_FAILURE | <count or NOT_AVAILABLE> | <Case IDs or NOT_AVAILABLE> | <owner and action or NOT_AVAILABLE> |
| UNKNOWN | <count or NOT_AVAILABLE> | <Case IDs or NOT_AVAILABLE> | <owner and investigation or NOT_AVAILABLE> |

# Attempt Timeline

| Attempt | Commit | Result | Classification | CI or Manual Evidence |
|---|---|---|---|---|
| <attempt number or NOT_AVAILABLE> | <full commit or NOT_AVAILABLE> | <result or NOT_AVAILABLE> | <classification or NOT_AVAILABLE> | <durable link or NOT_AVAILABLE> |

# Documents

| Document | Purpose |
|---|---|
| [Context Bundle](<context-bundle-url>) | Business and engineering context, rules, contracts, code map, gaps, and evidence. |
| [Service Test Document](<service-test-document-url>) | Test Intent, test plan, Test PR, CI execution, diagnosis, evaluation, and stage history. |

<!-- Publish this final resource block in a separate XML update after the Task Index body. -->
<sub-page-list></sub-page-list>
