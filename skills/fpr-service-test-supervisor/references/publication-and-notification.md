# Publication and Notification

## Canonical records

| System | Canonical content |
|---|---|
| Meegle | Requirement identity, current stage, result, business/Test PR links, owner, next action, final summary |
| Lark Wiki | One stable ContextBundle page and one stable Test Document/Task Index; update in place |
| GitHub | Source, generated tests, fixtures/mocks, Test PR, exact head commits |
| Internal CI | Native runs, logs, reports, discovered/executed Case evidence |

Runtime memory is not a record; write effective chat input to Meegle before resuming.

## Single-writer order

Workers return evidence. Supervisor:

1. Validates result and artifacts.
2. Updates the existing Wiki artifact when needed.
3. Upserts one matching Meegle checkpoint with links, owner, and next action.
4. Re-reads canonical state.
5. Sends at most one private notification.

Failed required publication means the stage is not complete: return resumable `NEEDS_INPUT` or `FAILED`. A notification failure is recorded but does not change the test result.

## When to notify

| Result | Notify | Message purpose |
|---|---|---|
| `CONTEXT_READY`, `TEST_EXECUTED`, internal progress | No | Show the local result and next stage without sending an extra message |
| `TEST_GENERATED` | Yes | Test PR is ready; include coverage summary and PR link |
| `NEEDS_INPUT` | Yes | Exact missing fact, why it blocks, where to add it, and resume behavior |
| `NEEDS_REGENERATION` | Yes | Explain the weak Intent/Oracle and the next design action |
| `COMPLETED` | Yes | Final gate, added/passed Cases, PR and CI evidence |
| `FAILED` | Yes | Classification, failing evidence, responsible owner, and next action |

Recipient order: Meegle developer, assigned developer, Meegle owner. Name the technical owner for environment/configuration failures. No Phase 1 group broadcast.

Key notifications by Run Key, stage, result, and recipient open ID. Retry one transient transport error. Record `DELIVERED` plus message ID or structured `FAILED`. Without Abot credentials, show the message locally and record `MANUAL_DELIVERY_REQUIRED`.
