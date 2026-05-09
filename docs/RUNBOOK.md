# `testgen-service` — Operational Runbook

The on-call dev's reference for keeping AI Test Gen healthy in production.
Pair this with `deploy/aws-setup.md` (one-time setup) and
`deploy/alb-listener-rules.md` (routing).

> **Phase 1 status (single-task Fargate)**: 1 task, 1 vCPU, 2 GB RAM,
> SQLite over EFS. **Do not scale beyond `desiredCount=1`** until the
> state store is migrated off SQLite — see [§6 Scale](#6-scale-updown).

## 1. Quick reference

| Resource | Value |
| --- | --- |
| AWS account | `ACCOUNT_ID` |
| Region | `REGION` (e.g. `ap-southeast-1`) |
| ECS cluster | `testgen-cluster` |
| ECS service | `testgen-service` |
| Task family | `testgen-service` |
| ECR repo | `ACCOUNT_ID.dkr.ecr.REGION.amazonaws.com/testgen-service` |
| CloudWatch log group | `/ecs/testgen-service` |
| Public ALB | `<alb-dns or Route53 alias>` |
| Lark webhook | `https://<alb-host>/lark/events` |
| EFS file system | `fs-XXXXXXXXXXXXXXXXX` |
| EFS access point | `fsap-XXXXXXXXXXXXXXXXX` |
| Container UID/GID | `10001:10001` |
| State path inside task | `/app/data/state.db` |
| GitHub repo | `traveloka/<this repo>` |
| Default IAM role for on-call | the standard fprtckt platform admin role |

> Replace placeholders the first time you read this; commit a copy with
> real values to your team's internal wiki if you don't want to leak
> account IDs into git.

## 2. View logs

```bash
# Tail live (most useful).
aws logs tail /ecs/testgen-service --follow --since 10m

# Filter to a single task (stream name pattern: testgen/<container>/<task-id>).
aws logs tail /ecs/testgen-service --follow --log-stream-name-prefix testgen/

# Last 1 h with grep on a token.
aws logs tail /ecs/testgen-service --since 1h --filter-pattern "ERROR"
```

Stream names follow `testgen/testgen/<task-id>`. The middle `testgen` is
the container name from the task def; the prefix `testgen` is set by
`logConfiguration.options.awslogs-stream-prefix`.

## 3. Restart the service (no image change)

When an in-memory cache or transient state needs clearing but you don't
want to bump the image:

```bash
aws ecs update-service \
    --cluster testgen-cluster \
    --service testgen-service \
    --force-new-deployment

aws ecs wait services-stable \
    --cluster testgen-cluster \
    --services testgen-service
```

This rolls the running task; deploy strategy `minimumHealthyPercent=100,
maximumPercent=200` ensures the new task is healthy before the old one
goes away. EFS keeps `state.db` intact across the swap.

## 4. Rollback to a previous version

List recent task definition revisions:

```bash
aws ecs list-task-definitions \
    --family-prefix testgen-service \
    --sort DESC --max-items 10
# ➜ arn:aws:ecs:...:task-definition/testgen-service:42
#    arn:aws:ecs:...:task-definition/testgen-service:41
#    ...
```

Roll back:

```bash
aws ecs update-service \
    --cluster testgen-cluster \
    --service testgen-service \
    --task-definition testgen-service:41

aws ecs wait services-stable \
    --cluster testgen-cluster \
    --services testgen-service
```

Each task definition revision pins a specific `image` (the GitHub
Actions workflow registers a new revision implicitly via
`force-new-deployment`, which picks up `:latest` — but you can also
explicitly point at the SHA-tagged image for a deterministic rollback).

## 5. Rotate a secret

```bash
# 5a. Update the value in Secrets Manager.
aws secretsmanager update-secret \
    --secret-id testgen/lark/app_secret \
    --secret-string "<new-value>"

# 5b. Force a new task so it picks up the new value at boot. Secrets
# are resolved by the ECS agent at task-start time, not on demand.
aws ecs update-service \
    --cluster testgen-cluster \
    --service testgen-service \
    --force-new-deployment
```

The 7 secrets the task expects:

```
testgen/lark/app_id
testgen/lark/app_secret
testgen/lark/bot_open_id
testgen/lark/verification_token
testgen/lark/encrypt_key
testgen/llm/api_key
testgen/github/token
```

If you rotate `LARK_VERIFICATION_TOKEN` or `LARK_ENCRYPT_KEY`, **also
update the value in Lark Open Platform → Event Subscriptions** at the
same time, otherwise URL-verification + signature checks will fail and
events will start returning 401.

## 6. Scale up/down

> **STOP — read this before increasing `desired-count`.**
>
> The state store is **SQLite on EFS NFS**. NFS file-locking semantics
> support exactly **one writer**. Running `desiredCount > 1` will look
> like it works for ~30 seconds and then start producing
> `database is locked` errors and partial writes. The state machine
> assumes serialised writes; corruption is real.
>
> If you need horizontal scale, the unblock is migrating
> `state_store.py` to RDS PostgreSQL (Phase 2). Don't paper over with
> file locks.

Single task, restart only:

```bash
# ↓ to 0 (full outage — drains the running task; data preserved on EFS)
aws ecs update-service --cluster testgen-cluster --service testgen-service --desired-count 0

# ↑ back to 1
aws ecs update-service --cluster testgen-cluster --service testgen-service --desired-count 1
```

## 7. Back up `state.db`

EFS is durable on its own (regional, multi-AZ), so backup is about
**point-in-time recovery from accidental writes**, not durability.

### Option A (preferred): AWS Backup on the EFS file system

Set up once via the AWS Backup console:

1. Backup vault: `default` (or a dedicated `testgen-backups`).
2. Backup plan: nightly at 03:00 UTC, retain 14 days.
3. Resource assignment: tag-based, `service=testgen` (matches the EFS
   tag set in `aws-setup.md` step 3a).

Restoration is point-and-click via the AWS Backup console.

### Option B: Lambda → S3 nightly snapshot

If you want versioned snapshots inside an S3 bucket (cheaper for large
state, easier programmatic access), wire up a small Lambda that mounts
the EFS access point and copies `state.db`. Bucket lifecycle handles
retention.

```python
# nightly_state_backup.py — deploy as a Lambda with EFS mounted at /mnt/state
# Trigger: EventBridge cron rate(24 hours)
import datetime as dt
import os
import shutil
import boto3

S3 = boto3.client("s3")
BUCKET = os.environ["BACKUP_BUCKET"]                # e.g. testgen-state-backups
PREFIX = os.environ.get("BACKUP_PREFIX", "state")
SRC    = os.environ.get("STATE_DB_PATH", "/mnt/state/state.db")


def handler(_event, _ctx):
    ts = dt.datetime.utcnow().strftime("%Y/%m/%d/%H%M")
    key = f"{PREFIX}/{ts}/state.db"
    tmp = f"/tmp/state-{ts.replace('/', '-')}.db"
    shutil.copyfile(SRC, tmp)                       # local copy avoids partial-read while sqlite writes
    S3.upload_file(tmp, BUCKET, key, ExtraArgs={"ServerSideEncryption": "AES256"})
    os.remove(tmp)
    return {"key": f"s3://{BUCKET}/{key}"}
```

Lambda config notes:
- Use the same VPC + subnets as the ECS task.
- Mount the EFS access point with UID/GID `10001`.
- Bucket should have `BlockPublicAccess=ON` and an `S3:PutObject`-only
  IAM policy on the Lambda execution role.
- The `shutil.copyfile` snapshot is consistent because the writer
  process (uvicorn worker) wraps every write in a transaction. For
  bulletproof correctness use `sqlite3 .backup` via subprocess.

### Restore flow

```bash
# Stop traffic to avoid races, restore the file, restart.
aws ecs update-service --service testgen-service --desired-count 0
# (mount EFS from a one-off EC2 / cloud9 with the same access point;
#  copy the snapshot into /testgen/state.db)
aws ecs update-service --service testgen-service --desired-count 1
```

## 8. Common alerts and what to do

| Alert | Likely cause | First action |
| --- | --- | --- |
| **Healthcheck failing** (target group `unhealthy`) | App crashed at boot, EFS mount failed, or task SG missing port 8080 ingress from ALB SG | `aws logs tail /ecs/testgen-service --since 5m` for the traceback. Check `aws ecs describe-tasks` for `stoppedReason` |
| **5xx spike on `/lark/events`** | Lark verification token mismatch (rotated on one side only), or HMAC sig failure (encrypt-mode toggle drift) | Check Secrets Manager values vs Lark Open Platform. Look at logs for `verification` / `signature` keywords |
| **LLM cost > $X/day** | Refine loop runaway (rare; capped at 10/run by `POC_REFINE_CAP`). Or unusual prompt size | Look at `refine_count` distribution: `aws logs filter-log-events --filter-pattern "refine_count"`. Lower `POC_REFINE_CAP` env temporarily |
| **ALB returns 502** | Task crashed mid-request, or task started failing healthcheck | Check logs (§2). Force new deployment (§3). If repeated, rollback (§4) |
| **GitHub PR creation 401** | `GITHUB_TOKEN` expired or revoked | Rotate the secret (§5) |
| **Lark IM 403** | App scopes missing or token expired | Check Lark Open Platform → Permissions. Rotate `LARK_APP_SECRET` (§5) |
| **`state.db` `database is locked`** | Someone bumped `desiredCount` past 1 | Set back to 1 immediately (§6) |

## 9. Disaster recovery

If `state.db` is **lost or unrecoverably corrupted**:

- All in-progress runs (`extracted`, `confirmed`, `refining`, etc.)
  are gone. Phase 1 acceptance: PMs re-issue `extract` for the runs
  they care about.
- **PR branches in GitHub are unaffected** — they live in `fpr-fprtckt`,
  not in our state.
- **Lark threads are unaffected** — but the bot will no longer recognise
  them as having an active run, so `@testgen status` returns "no run".
  Users can run `@testgen reset` (no-op for them) and start fresh.
- **No customer data** is in `state.db` — only run metadata, AC text,
  PR pointers, refine history. So loss has no privacy/compliance impact.

If the **container image** in ECR is corrupted / deleted:

- The currently running task keeps serving (image is cached on the
  Fargate node).
- Rebuild from `git` and push (steps 9 of `aws-setup.md`).

If the **secrets** are leaked:

- Rotate via §5.
- If `GITHUB_TOKEN` was leaked: revoke immediately at
  https://github.com/settings/tokens; rotate; force-redeploy.

## 10. Cost ballpark (Phase 1, single task, 24×7)

Order-of-magnitude reference; revisit when usage grows.

| Line item | $/month |
| --- | --- |
| Fargate compute (1 vCPU + 2 GB, on-demand, 24/7 in ap-southeast-1) | ~$30 |
| ALB (per-LCU + $0.0225/h share if dedicated) | ~$20 |
| EFS (≪ 1 GB stored, generalPurpose, bursting) | ~$5 |
| CloudWatch Logs (30 d retention, ~1 GB ingested) + ECR storage | ~$5 |
| **Infrastructure subtotal** | **~$60** |
| LLM token cost (estimate per design doc, Phase 1 throughput) | ~$500 |
| **Total** | **~$560** |

> If the bill diverges from this by >2× in a billing cycle, treat it as
> an alert and check §8 (LLM cost row) and CloudWatch ECS task hours.
