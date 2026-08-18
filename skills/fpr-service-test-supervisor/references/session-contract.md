# Session Contract

## Phase 1 local POC

Keep one control record per Run Key. Each explicit stage command launches one clean Worker Session. AgentCore may replace the launcher without changing `worker-request-v1`, `worker-result-v1`, or state contracts.

For desktop POC use `list_projects`, `create_thread`, and `read_thread`. Before launch, verify the saved project has a valid HEAD, ref, and repository. On worktree failure, fall back to an existing clean worktree; the Worker still verifies the commit. Do not use `fork_thread` or follow-up context. Changed inputs require a new request and Session.

## Create

1. Build `worker-request.json` from the canonical checkpoint and durable artifacts.
2. Run `scripts/validate_worker_request.py`; do not launch on any error.
3. Start a new Worker Session with the Skill, request, artifacts, and exact-commit repository access.
4. Persist Session ID, stage, Worker, attempt, request hash, timestamps, and lifecycle before accepting progress.

Pass artifacts, never chat, scratch notes, credentials, copied sources, or model state. Allow one `active_session` per Run Key.

## Monitor

Inspect without new business instructions. Record lifecycle, progress, elapsed time, and wait reason. Duration never stops a healthy run.

Do not let Runner continue automatically from `EXECUTE_TEST` into `EVALUATE`. Close the execution Session after its checkpoint. When the user explicitly requests `EVALUATE`, create a fresh Runner Session bound to the accepted CI run, exact commit, report, Case IDs, and evidence hashes. Never start concurrent Runner Sessions.

## Collect

Require durable outputs and `worker-result.json`. Validate Session, inputs, stage, attempt, hashes, commit, PR/CI binding, and empty publication claims. Chat or unbound green status is not evidence.

## Close

After validation, move the Session ID, request hash, result hash, timing, evidence hash, and deterministic checkpoint key into `stage_history`, then set `active_session` to null. For a successful non-terminal stage, set the next `current_stage` and `AWAITING_NEXT_STAGE`, display the result and next available command, and stop. The Supervisor-owned `CLOSE` checkpoint uses null Worker Session/request/result fields and binds its canonical write-back through `evidence_sha256`. Publish only after the Session is closed. A Worker Session cannot remain open when the run enters `AWAITING_NEXT_STAGE`, `NEEDS_INPUT`, `CLOSE`, `COMPLETED`, or `FAILED`.

## Resume and regeneration

`NEEDS_INPUT` closes the Worker and stores the expected state plus resume token. After the user supplies the fact and explicitly requests the stage again, verify that condition and start a new Worker Session for the same stage. Reuse validated completed artifacts; never replay completed Workers or restore old model memory.

`WEAK_INTENT` or `WRONG_ORACLE` gates the run at `GENERATE_TEST`. After the user explicitly requests that stage, start a new TestGen Session with the frozen ContextBundle, previous Test artifacts, and structured regeneration feedback. Never reopen the old TestGen Session.

## Lost or interrupted Session

Before retrying a lost Session, check durable outputs and external CI progress. If a valid result already exists, collect it idempotently. Otherwise classify the interruption as `AGENT_FAILURE`, preserve the request and partial evidence, close the Session, and retry only a proven transient operation. Never use a lost Session lifecycle as a waiting state and never launch a replacement while the old Session is still active.
