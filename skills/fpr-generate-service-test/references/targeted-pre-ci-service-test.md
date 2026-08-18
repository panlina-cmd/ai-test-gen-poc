# Targeted Pre-CI Service Test Verification

Use this reference when the Worker Request policy selects targeted runtime verification. First verify that the pinned repository contains `service-test/` as an independent Gradle project with its own executable `gradlew`. If either capability is missing, record `ADAPTER_UNSUPPORTED` and `NOT_RUN`; `REQUIRED` blocks `TEST_GENERATED`, while `BEST_EFFORT` continues with Reliability `STATIC_ONLY`. Run only generated requirement/Case tags and retain Internal PR CI as the formal runner.

## Optional static diagnostic

When this verification is selected, the static inspector may be run before optional runtime verification:

```bash
python3 scripts/inspect_generated_service_test.py \
  <generated.feature> service-test/src/test/java \
  [--required-header-path-regex '<repository-evidenced-regex>']
```

This detects recurrent generated defects including raw variable array construction and unresolved `read()`/classpath references. Pass repeatable `--required-header-path-regex` values only when repository evidence proves those endpoints require headers to be restored after a called helper. Record finding codes as warnings/supporting evidence. Inspector findings do not block `TEST_GENERATED` or change the Generation Reliability Gate verdict.

## Optional mode selection

1. Use `FL_STG` when the exact target PR SHA can be deployed and verified on Flight Staging.
2. Otherwise use `LOCAL_PROXY` when AWS access, the staging proxy, and the local candidate application are ready.
3. Use `SHARED_STG` only when the tested behavior is already deployed and the goal is generated-artifact validation rather than candidate verification. Record `NOT_VERIFIED` for candidate SHA.
4. If verification cannot start, record `CONFIGURATION_BLOCKED` and `NOT_RUN`; do not claim a pre-CI pass. If policy is `SKIP`, record `SKIPPED` with concrete `SUPERVISOR:` reason and evidence. Never omit the outcome row.

## FL_STG

Discover recent Dev deployment workflow runs whose branch starts with `test*`. Do not infer the branch from a static naming pattern. Present the candidate branch, workflow run URL/status, actor, current branch SHA, and target PR SHA, then wait for explicit developer confirmation before any update or push to the shared branch. TestGen must not force-push. Preserve the previous branch SHA as recovery evidence.

After developer confirmation, update the branch using the repository's normal non-force workflow, wait for deployment success, and verify the deployed SHA equals the target PR SHA. A green run for another SHA is not candidate evidence. Then open `service-test` as an independent project and run the generated tag with failure propagation enabled:

```bash
ENVIRONMENT=fl-stg SERVICE=@req-<id> ./gradlew test --tests "ServiceTest" -Dtest.dontIgnoreFailures=true
```

Parse Karate/JUnit reports as well as the process exit status. Use unique fixture keys and required cleanup because Flight Staging is shared. Read Feature Control and pricing configuration; do not mutate shared staging state.

## LOCAL_PROXY

Use the local staging role in the shell that will start the proxy:

```bash
assume --export LocalStagingJumpRole@tvlk-fpr-stg
python3 service-test/scripts/establish_proxy_connection.py
```

`establish_proxy_connection.py` ends in a long-running sshuttle process. Wait for proxy readiness, not process exit. Require the developer to start the current PR application from IntelliJ when it is not already listening, and verify `localhost:54325` before testing. Open `service-test` as an independent project and run:

```bash
ENVIRONMENT=local SERVICE=@req-<id> ./gradlew test --tests "ServiceTest" -Dtest.dontIgnoreFailures=true
```

The Gherkin and Cucumber for Java plugins are useful for IntelliJ authoring but are not execution prerequisites for Gradle. Stop with `ENVIRONMENT_FAILURE` when AWS credentials, proxy connectivity, or the local application is unavailable.

## SHARED_STG

Use shared staging only for behavior already deployed there. Run from `service-test`:

```bash
ENVIRONMENT=staging SERVICE=@req-<id> ./gradlew test --tests "ServiceTest" -Dtest.dontIgnoreFailures=true
```

Record `NOT_VERIFIED` for candidate SHA. This mode validates generated artifacts against deployed behavior; it does not validate unmerged application code.

## Targeting and repair

Every generated Scenario carries stable requirement and Case tags such as `@req-<id>` and `@tc-001`. Run the requirement tag once and preserve that first-attempt result before changing any artifact. Classify every failure before repair, then rerun only failed Case tags during each bounded repair round. After the failed tags pass, rerun the full requirement tag once. Do not run the full Service Test suite in a repair loop.

Follow the generic failure taxonomy and at most two repair rounds. Keep an append-only repair ledger and modify generated test assets only. Fixture values may change to create deterministic isolation when code evidence proves the trigger. An oracle may change only when independent authoritative evidence proves the original assertion contradicted the requirement or pinned implementation; record the old oracle, contradiction, and new evidence. Never turn a business assertion into a truthy check, replace an expected value with the observed response, mutate shared staging configuration, or modify production behavior. A shared-environment mismatch, unsupported expected result, or possible product defect stays visible for developer review or formal CI.
