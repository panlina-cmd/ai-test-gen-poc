# Workflow Contract

## Run identity

A Meegle URL plus explicit stage starts or resumes a run. Only the initial command defaults to `COLLECT_CONTEXT`. Calculate:

```text
Run Key = SHA-256(Meegle item ID + authoritative business revision + repository + target commit + workflow version)
```

Load the existing checkpoint before reading current Meegle metadata. Its `work_item.revision` is the frozen revision of authoritative requirements and linked source documents, not the revision created by Supervisor milestone writes. Reuse it unless those business-source versions or hashes changed; then create a new Run Key and discard old CI evidence. A Test PR is optional input. Requested stage must equal checkpointed `current_stage`.

## Worker boundary

| Stage | Worker | Required successful output |
|---|---|---|
| `COLLECT_CONTEXT` | Context Agent | Frozen ContextBundle, Context Handoff, exact Bundle Hash |
| `GENERATE_TEST` | TestGen Agent | Test Document, Test PR/head commit, manifest, TestRunHandoff |
| `EXECUTE_TEST` | Runner Agent | CI run/report and Case evidence bound to the Test PR head |
| `EVALUATE` | Runner Agent | Classification, attempt history, evaluation, final gate or regeneration feedback |
| `CLOSE` | Supervisor | Canonical write-back and notification result |

Each Worker gets a clean `worker-request-v1` Session and returns `worker-result-v1`. Follow [session-contract.md](session-contract.md). Require empty `publication_claims`; validate request hash, Session ID, inputs, and outputs.

## Legal transitions

```text
COLLECT_CONTEXT --CONTEXT_READY--> AWAITING_NEXT_STAGE(GENERATE_TEST)
GENERATE_TEST   --TEST_GENERATED--> AWAITING_NEXT_STAGE(EXECUTE_TEST)
EXECUTE_TEST    --TEST_EXECUTED--> AWAITING_NEXT_STAGE(EVALUATE)
EVALUATE        --EVALUATION_PASSED/EVALUATION_FAILED--> AWAITING_NEXT_STAGE(CLOSE)
CLOSE           --COMPLETED/FAILED--> terminal
```

`AWAITING_NEXT_STAGE(X)` means `current_stage: X`, `status: AWAITING_NEXT_STAGE`, and no active Session. Display the result and next stage, then stop. Only explicit request `X` changes it to `RUNNING`.

Any active stage may return `NEEDS_INPUT` or `FAILED`. `NEEDS_INPUT` keeps the current stage and requires a deterministic resume cursor. A resumed run rechecks the stated expected condition and runs only when the user explicitly requests that stage again; it does not replay completed Workers.

`WEAK_INTENT` and `WRONG_ORACLE` create structured regeneration feedback and gate the run at `GENERATE_TEST`. A fresh TestGen Session starts only after the user explicitly requests that stage. They do not edit the frozen ContextBundle. If authoritative requirement context is missing, use `NEEDS_INPUT` at the current stage instead.

## Checkpoint rule

A stage completes only when these agree:

1. Valid request/result, closed Session, and artifact hashes.
2. Canonical Wiki stage content.
3. Matching Meegle result and durable links.

Use `SHA-256(run_key | stage | result | attempt | evidence_sha256)` as the checkpoint key. Repeated publication with the same key is a no-op; a different payload under the same key is a conflict. Worker stages bind `evidence_sha256` to their accepted result/evidence bytes. `CLOSE` binds it to the canonical write-back payload and has no Worker Session.

At a stage gate, recover inputs from canonical systems instead of chat: Meegle owns work-item identity, stage, owner, and durable links; Lark owns the stable ContextBundle and Test Document; GitHub owns code, PR, and exact commits; Internal CI owns runs, logs, reports, and execution evidence.
