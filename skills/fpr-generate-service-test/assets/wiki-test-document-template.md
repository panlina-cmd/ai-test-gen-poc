<title>Service Test Document</title>

<callout emoji="💡">
**Current Result: <CONTEXT_READY, TEST_PLANNED, TEST_GENERATED, TEST_EXECUTED, COMPLETED or FAILED>**
<one sentence explaining the current outcome and whether product behavior has been evaluated>
</callout>

| Workflow Gate | Execution Status | Failure Cause | Product Verdict |
|---|---|---|---|
| **<PENDING, PASS or FAIL>** | **<status>** | **<cause>** | **<verdict>** |

**Work item:** [<work-item-id> · <title>](<work-item-url>)

**Context:** [Context Bundle](<context-bundle-url>)

**Test PR:** <link or Not created>

# 1. Result Summary

| Test Set | Result | Interpretation |
|---|---|---|
| Generated target tests | <Pending or passed / total> | <what this proves> |
| Existing baseline tests | <Pending or passed / total> | <regression interpretation> |

| Behavior Coverage | Automated Coverage | Currently Runnable Coverage | Targeted Pre-CI Result |
|---:|---:|---:|---:|
| <mapped behaviors / in-scope behaviors> | <automated behaviors / in-scope behaviors> | <ready automated / automated> | <PASSED, FAILED, NOT_RUN, or SKIPPED> |

| Manual Completion | Avoidable CI Reruns |
|---:|---:|
| <value> | <count> |

**Next action.** <one concrete action and owner>

# 2. Test Plan

<Pending: DESIGN_TEST, or Test Intent Definitions; Test Knowledge Queries with Query ID | Family | Required For | Question | Status | Citation | Telemetry ID; Knowledge Disposition Ledger with Knowledge ID | Type | Test Level | Query ID | Disposition | Derived Intents | Translation | Reason; Knowledge Intent Matrix with Intent ID | Risk | Query IDs | Lookup Status | Adopted Knowledge | Rejection Evidence; the complete Behavior and Risk Matrix; Intent-to-Case mapping; and Design Review Gate.>

## Manual Prerequisites

<Pending: DESIGN_TEST. After planning, write `None` or list every operation that cannot be automated.>

| Prerequisite | When Required | Owner | Manual Action | Expected State | Verifier | Resume Action | Status |
|---|---|---|---|---|---|---|---|
| <PRE-nnn or None> | <before phase or N/A> | <person/team or N/A> | <exact steps or N/A> | <observable state or N/A> | <executable check or N/A> | <exact workflow command/action or N/A> | <PENDING, READY, DONE, or N/A> |

# 3. Generated Artifacts

<Pending: GENERATE_TEST, or Test PR, commit, Automated Ready, Automated Blocked, Manual Only, expected-result evidence, confidence, withheld low-confidence Intents, case mapping and Generation Review Gate.>

## Generation Reliability

| Verdict | Verification Level | Deterministic Checks | HIGH | MEDIUM | LOW | Withheld Intents | Duration | Tokens | Evidence |
|---|---|---|---:|---:|---:|---|---:|---:|---|
| <PASS, PASS_WITH_RISK or FAIL> | <STATIC_ONLY, TARGETED_RUNTIME_PASS, or FORMAL_CI_PASS> | <passed / total> | <count> | <count> | <count> | <TI IDs or NONE> | <seconds> | <input + output> | <durable report link> |

Confidence is evidence-backed across Requirement Evidence, Code Path, Fixture Trigger, Expected Result, and Executability. Generation does not wait for human review; a LOW Intent remains visible but receives no executable Case ID.

## Targeted Pre-CI Verification

This is supporting generation evidence, not formal Internal PR CI evidence.

| Policy | Adapter | Status | Candidate SHA | Cases | Missing Conditions | Reason | Evidence |
|---|---|---|---|---|---|---|---|
| BEST_EFFORT | AUTO | NOT_RUN | 82f753f649d0ed8097e9fdf3bbd7ed1ee0780d72 | TC-001, TC-002, TC-003, TC-004 | LOCAL_PROXY_PORT_NOT_LISTENING | candidate runtime unavailable | readiness-check:localhost-54325:not-listening |

Use `PASSED`, `FAILED`, `NOT_RUN`, or `SKIPPED`. `PASSED` evidence is durable HTTPS or SHA-256; `TARGETED_RUNTIME_PASS` additionally requires `PASSED` for the same candidate SHA. `NOT_RUN` and `SKIPPED` require concrete missing conditions plus Reliability `STATIC_ONLY`; `SKIPPED` writes concrete reason and evidence with `SUPERVISOR:` provenance. `REQUIRED + NOT_RUN/SKIPPED` creates an OPEN BLOCKING Generate review finding.

### Repair ledger

| Round | Cases | Failure Classification | Evidence | Changed Test Assets | Oracle Impact | Targeted Result | Full Requirement Result | Duration |
|---:|---|---|---|---|---|---|---|---:|
| <1-2 or NONE> | <TC IDs> | <classification> | <independent evidence> | <paths or NONE> | <UNCHANGED or evidence-backed redesign> | <passed / attempted> | <passed / total> | <seconds> |

# 4. Execution Results

<Pending: EXECUTE_TEST in Internal PR CI, or discovered target/baseline results, CI evidence and diagnosis.>

# 5. Evaluation and Gate

<Pending: EVALUATE, or automated metrics, product verdict, and final gate. For EXECUTE_TEST/FAILED or an EVALUATE terminal result, include the five-stage Workflow Timing summary linked to workflow-timing.json; later unstarted stages use duration 0 and status NOT_STARTED. Do not fabricate timing values.>

# Stage History

| Revision | Stage | Result | Completed At | Evidence Hash |
|---|---|---|---|---|
| 1 | COLLECT_CONTEXT | CONTEXT_READY | <ISO-8601 timestamp> | <milestone evidence hash> |

---

Run key: <run-key> · Document revision: <revision> · Context: <bundle-id> / <hash-prefix> · Workflow <version>
