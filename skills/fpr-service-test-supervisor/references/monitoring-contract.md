# Monitoring Contract

## What to observe

Per stage record Session/lifecycle, request/result and input/output hashes, timing, attempt, Worker, external wait, result, owner, next action, and evidence links. For CI add queue/execution time, run ID, commit, discovered/executed Cases, and report URI.

Duration targets only emit `SLOW_STAGE` with the wait reason. Declare a stall only after a read-only health check identifies an actionable cause. Follow the Session contract before replacement.

## Failure routing

| Classification | Meaning | Supervisor action | Primary owner |
|---|---|---|---|
| `MISSING_CONTEXT` | Required business fact or target revision is unavailable | `NEEDS_INPUT`; specify exactly what to add | Developer |
| `TEST_DEFECT` | Generated test, fixture, or test-owned mock is wrong | Allow Runner test-only repair within the attempt limit | Test workflow |
| `WEAK_INTENT` / `WRONG_ORACLE` | Test design is incomplete or expected behavior is wrong | Prepare structured feedback, gate at `GENERATE_TEST`, and wait for the explicit stage command | Test workflow, then developer if requirement is unclear |
| `PRODUCT_DEFECT` | Evidence indicates the implementation violates the requirement | Stop automatic repair and close failed | Developer |
| `ENVIRONMENT_FAILURE` | CI, STG, datastore, DNS, or dependency is unavailable | Preserve test unchanged; close blocked/failed with environment evidence | Environment/CI owner |
| `CONFIGURATION_FAILURE` | Required rule, feature control, credential, or test configuration is invalid | Stop and name the configuration owner/action | Configuration owner |
| `AGENT_FAILURE` | Worker, tool, permission, or handoff protocol failed | Retry only a proven transient operation; otherwise stop | Workflow owner |
| `UNKNOWN` | Evidence cannot distinguish the cause | No repair; request the missing diagnostic evidence | Workflow owner |

## Repair and retry

Allow the original CI run plus two classified repair attempts. For `TEST_DEFECT`, Runner may change generated tests or test-owned fixtures/mocks, never production code, environments, Test Intent, or Oracle. Do not repair environment/unknown failures as tests.

Each attempt uses a new Test PR head commit and CI run ID. Preserve previous attempts in the Test Document. Never overwrite failure evidence or report a later green result without the full attempt history.

## Explainability

Supervisor must explain stage, last checkpoint, Worker/wait, elapsed time, input hash, expected output, evidence, owner, and next action. Missing fields block closure.
