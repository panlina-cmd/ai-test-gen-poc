---
name: fpr-service-test-supervisor
version: 1.1.0
description: "[shared] Use when one Meegle URL must start, monitor, resume, publish, and notify one complete FPR service-test workflow across Context, TestGen, and Runner Workers."
category: shared
---

# Supervise FPR Service Tests

## Goal and routing

Manage one traceable workflow from a Meegle URL. The Supervisor controls interaction and state; Workers own requirements, Test Intent, generation, repair, and evaluation.

| Operation | Required contract |
|---|---|
| Clean local Session creation, monitoring, collection, and close | [session-contract.md](references/session-contract.md) |
| Run identity, stages, handoffs, and recovery | [workflow-contract.md](references/workflow-contract.md) |
| Active monitoring, failure routing, and retry decisions | [monitoring-contract.md](references/monitoring-contract.md) |
| Meegle/Wiki checkpoints and Abot owner notification | [publication-and-notification.md](references/publication-and-notification.md) |

## Required input

Start from one Meegle URL and an explicit stage; only the initial `COLLECT_CONTEXT` may omit the stage. Load an existing checkpoint first. Resolve its frozen authoritative business revision, repository, exact commit, optional PR, workflow version, developer, and artifact links. Compute the Run Key. A business PR is optional; an exact commit is mandatory.

Later commands need only the same URL and stage. Supervisor checkpoint writes do not change Run identity. Recover canonical inputs from Meegle, Lark, GitHub, Internal CI, and frozen handoffs—not chat or old model state. Start a new Run only when authoritative business inputs change.

## Ordered workflow

1. Validate or create `supervisor-state.json`; require the requested stage to equal `current_stage`.
2. Build artifact-only `worker-request.json`, run `scripts/validate_worker_request.py`, then use the Session launcher adapter to start one fresh Worker Session and persist its Session ID. A retry uses a new Worker Session.
3. `COLLECT_CONTEXT`: run `fpr-build-context-bundle`; validate its `worker-result.json`, Bundle, Handoff, hashes, and commit; close and publish `CONTEXT_READY`.
4. `GENERATE_TEST`: run `fpr-generate-service-test` from the frozen Bundle and codebase; validate the Test Document, Test PR, manifest, TestRunHandoff, and `WorkerResult`; close and publish `TEST_GENERATED`.
5. `EXECUTE_TEST`: run `fpr-run-service-test`; validate Case IDs, commit, CI run/report, and `WorkerResult`; close and publish `TEST_EXECUTED`.
6. `EVALUATE`: start a fresh Runner Session from frozen CI evidence; accept structured evaluation only; never reinterpret the business result.
7. After steps 3–6, show the result, set the next stage and `AWAITING_NEXT_STAGE`, then stop. `NEEDS_INPUT`/`FAILED` also stop.
8. `CLOSE`: require `active_session: null`; write the Test Document result and Meegle summary; notify once; return `COMPLETED` or `FAILED`.

## Public stages and outcomes

The five public stages are `COLLECT_CONTEXT`, `GENERATE_TEST`, `EXECUTE_TEST`, `EVALUATE`, and `CLOSE`.

Each stage produces one control outcome:

- `STAGE_COMPLETED`: validate and publish the checkpoint, select the next `current_stage`, set `AWAITING_NEXT_STAGE`, show the result, and stop.
- `NEEDS_INPUT`: write the exact missing fact, owner, impact, expected state, and resume token; notify and stop this run.
- `TERMINAL`: close as `COMPLETED` or `FAILED` with durable evidence.

Never launch the next Worker automatically. Launch it only after the user explicitly requests the next stage. The command selects a stage; canonical records supply its inputs.

## Ownership and hard boundaries

- Supervisor is the only Meegle, Wiki, and notification writer; Workers return publication-free results.
- TestGen owns the Test PR and test changes. Runner owns Internal PR CI, evidence, classification, and allowed test-only repair.
- Every agent boundary is a fresh Worker Session using frozen artifacts, hashes, commits, and its Skill—not conversation state.
- No Run Store. Meegle, the stable ContextBundle, Test Document, GitHub PR, Internal CI, and frozen handoffs are the records.
- The time target is telemetry, not a termination condition; record slow stages and external waits.
- Never auto-merge, alter production code, change a business oracle, edit the ContextBundle after freeze, mutate shared environments, or retry an unclassified failure.

## Deterministic checks

Before accepting a transition, run:

```bash
python3 scripts/validate_worker_request.py worker-request.json
python3 scripts/validate_worker_result.py worker-result.json worker-request.json <active-session-id>
python3 scripts/validate_supervisor_state.py supervisor-state.json
```

Before notifying, run `python3 scripts/plan_notification.py milestone.json`. The script plans a message and performs no external write.

## Output

Return the final Supervisor state, five-stage timing, artifact and evidence links, failure classification when present, exact owner and next action, Meegle/Wiki publication result, and notification delivery result.
