# AWS ECS Fargate — One-Time Setup for `testgen-service`

This walkthrough provisions every AWS resource the AI Test Gen service
needs to run on **single-task Fargate** with EFS-backed SQLite state and
a public ALB listener for the Lark webhook.

> **Audience**: a Traveloka platform engineer with admin (or equivalent)
> credentials in the target AWS account.
> **Time**: ~45 min end-to-end (most of it is waiting for ALB / EFS to
> become available).
> **Re-runs**: every step below is either idempotent or guarded — you
> can re-run the script after a partial failure and continue.

## 0. Conventions used in this doc

Replace the following placeholders before running each command. They
appear in `ecs-task-definition.json`, the GitHub Actions workflow, and
the runbook too — so set them once in your shell:

```bash
export AWS_REGION=ap-southeast-1
export ACCOUNT_ID=123456789012
export VPC_ID=vpc-xxxxxxxx
export SUBNET_IDS="subnet-aaaaaaaa,subnet-bbbbbbbb"   # private subnets, ≥2 AZs
export ALB_ARN=arn:aws:elasticloadbalancing:${AWS_REGION}:${ACCOUNT_ID}:loadbalancer/app/<name>/<id>
export ALB_LISTENER_ARN=arn:aws:elasticloadbalancing:${AWS_REGION}:${ACCOUNT_ID}:listener/app/<name>/<id>/<listener>
export ECS_CLUSTER=testgen-cluster
export ECS_TASK_SG=sg-task-xxxxxxxx                    # see step 6
export ECS_EFS_SG=sg-efs-xxxxxxxx                      # see step 3
```

---

## 1. Pre-requisites

- AWS CLI v2 configured with the admin role for the target account
  (`aws sts get-caller-identity` should print the right account).
- Region picked: prefer **same region as the team's other services** to
  keep cross-AZ data transfer within the VPC.
- VPC + at least **two private subnets in different AZs** (Fargate is
  AZ-redundant only when you give it ≥2 subnets).
- Public ALB to attach the Lark webhook listener to (or create one in
  step 8). Internal `/v1/*` traffic can share the same ALB with a host /
  path rule, see `alb-listener-rules.md`.
- The repo cloned locally: every CLI snippet below assumes `pwd` is the
  repo root.

---

## 2. Create the ECR repository

```bash
aws ecr create-repository \
    --region "${AWS_REGION}" \
    --repository-name testgen-service \
    --image-scanning-configuration scanOnPush=true \
    --image-tag-mutability MUTABLE
```

Capture the resulting `repositoryUri`:

```bash
export ECR_REPO_URI=$(aws ecr describe-repositories \
    --region "${AWS_REGION}" \
    --repository-names testgen-service \
    --query 'repositories[0].repositoryUri' --output text)
echo "${ECR_REPO_URI}"
# ➜ 123456789012.dkr.ecr.ap-southeast-1.amazonaws.com/testgen-service
```

---

## 3. Create the EFS file system + access point

EFS holds `state.db` so a task replacement (deploy, healthcheck failure,
spot interruption) doesn't lose in-flight runs.

```bash
# 3a. File system
export EFS_ID=$(aws efs create-file-system \
    --region "${AWS_REGION}" \
    --performance-mode generalPurpose \
    --throughput-mode bursting \
    --encrypted \
    --tags Key=Name,Value=testgen-state Key=service,Value=testgen \
    --query FileSystemId --output text)
echo "${EFS_ID}"
```

```bash
# 3b. Security group for the EFS mount targets — allows NFS (2049) only
# from the ECS task SG.
export ECS_EFS_SG=$(aws ec2 create-security-group \
    --region "${AWS_REGION}" \
    --group-name testgen-efs-sg \
    --description "Allow NFS 2049 from testgen ECS tasks" \
    --vpc-id "${VPC_ID}" \
    --query GroupId --output text)
```

```bash
# 3c. Mount targets — one per subnet. Each ECS task will mount via the
# AZ-local target automatically.
IFS=',' read -ra SUBNET_LIST <<< "${SUBNET_IDS}"
for SUBNET in "${SUBNET_LIST[@]}"; do
    aws efs create-mount-target \
        --region "${AWS_REGION}" \
        --file-system-id "${EFS_ID}" \
        --subnet-id "${SUBNET}" \
        --security-groups "${ECS_EFS_SG}"
done
```

```bash
# 3d. Access point pinned to UID/GID 10001 (matches the Dockerfile user)
# so files inside /app/data are owned by `app`.
export EFS_AP_ID=$(aws efs create-access-point \
    --region "${AWS_REGION}" \
    --file-system-id "${EFS_ID}" \
    --posix-user Uid=10001,Gid=10001 \
    --root-directory '{
        "Path": "/testgen",
        "CreationInfo": {
            "OwnerUid": 10001,
            "OwnerGid": 10001,
            "Permissions": "0750"
        }
    }' \
    --tags Key=Name,Value=testgen-state-ap \
    --query 'AccessPointId' --output text)
echo "${EFS_AP_ID}"
```

> **Step 6 wires up the ECS task SG → EFS SG ingress rule.** Until then
> mount targets exist but tasks can't reach them.

---

## 4. Create the CloudWatch log group

```bash
aws logs create-log-group \
    --region "${AWS_REGION}" \
    --log-group-name /ecs/testgen-service

aws logs put-retention-policy \
    --region "${AWS_REGION}" \
    --log-group-name /ecs/testgen-service \
    --retention-in-days 30
```

---

## 5. Create Secrets Manager entries

Edit `deploy/secrets-manager-template.json` and replace every
`SecretString` placeholder with real values (do **not** commit this file
back to git after editing — it'll show up in `git diff`). Then:

```bash
AWS_REGION="${AWS_REGION}" ./deploy/create-secrets.sh
```

The script prints the ARN of each secret. Copy each ARN and replace the
matching `valueFrom` placeholder in `deploy/ecs-task-definition.json`
(the trailing 6-char suffix Secrets Manager appends is part of the ARN).

---

## 6. Create IAM roles

### 6a. `ecsTaskExecutionRole` (probably already exists)

If your account already has this role, just attach the inline policy
below to it. To create from scratch:

```bash
cat > /tmp/ecs-trust.json <<'JSON'
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Service": "ecs-tasks.amazonaws.com"},
    "Action": "sts:AssumeRole"
  }]
}
JSON

aws iam create-role \
    --role-name ecsTaskExecutionRole \
    --assume-role-policy-document file:///tmp/ecs-trust.json

aws iam attach-role-policy \
    --role-name ecsTaskExecutionRole \
    --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy
```

Inline policy granting access to **only the 7 testgen secrets**:

```bash
cat > /tmp/testgen-secrets.json <<JSON
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": ["secretsmanager:GetSecretValue"],
    "Resource": [
      "arn:aws:secretsmanager:${AWS_REGION}:${ACCOUNT_ID}:secret:testgen/lark/app_id-*",
      "arn:aws:secretsmanager:${AWS_REGION}:${ACCOUNT_ID}:secret:testgen/lark/app_secret-*",
      "arn:aws:secretsmanager:${AWS_REGION}:${ACCOUNT_ID}:secret:testgen/lark/bot_open_id-*",
      "arn:aws:secretsmanager:${AWS_REGION}:${ACCOUNT_ID}:secret:testgen/lark/verification_token-*",
      "arn:aws:secretsmanager:${AWS_REGION}:${ACCOUNT_ID}:secret:testgen/lark/encrypt_key-*",
      "arn:aws:secretsmanager:${AWS_REGION}:${ACCOUNT_ID}:secret:testgen/llm/api_key-*",
      "arn:aws:secretsmanager:${AWS_REGION}:${ACCOUNT_ID}:secret:testgen/github/token-*"
    ]
  }]
}
JSON

aws iam put-role-policy \
    --role-name ecsTaskExecutionRole \
    --policy-name testgen-secrets-read \
    --policy-document file:///tmp/testgen-secrets.json
```

### 6b. `testgen-task-role` (new — for the **container's** AWS calls)

This role is what `tools/test_gen/...` runs as inside the task. It needs
EFS read/write to the access point and CloudWatch Logs write.

```bash
aws iam create-role \
    --role-name testgen-task-role \
    --assume-role-policy-document file:///tmp/ecs-trust.json

cat > /tmp/testgen-task-policy.json <<JSON
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "EFSAccessPointRW",
      "Effect": "Allow",
      "Action": [
        "elasticfilesystem:ClientMount",
        "elasticfilesystem:ClientWrite",
        "elasticfilesystem:ClientRootAccess"
      ],
      "Resource": "arn:aws:elasticfilesystem:${AWS_REGION}:${ACCOUNT_ID}:file-system/${EFS_ID}",
      "Condition": {
        "StringEquals": {
          "elasticfilesystem:AccessPointArn":
            "arn:aws:elasticfilesystem:${AWS_REGION}:${ACCOUNT_ID}:access-point/${EFS_AP_ID}"
        }
      }
    },
    {
      "Sid": "CloudWatchLogsWrite",
      "Effect": "Allow",
      "Action": [
        "logs:CreateLogStream",
        "logs:PutLogEvents"
      ],
      "Resource": "arn:aws:logs:${AWS_REGION}:${ACCOUNT_ID}:log-group:/ecs/testgen-service:*"
    }
  ]
}
JSON

aws iam put-role-policy \
    --role-name testgen-task-role \
    --policy-name testgen-task-inline \
    --policy-document file:///tmp/testgen-task-policy.json
```

### 6c. ECS task security group + EFS ingress

```bash
export ECS_TASK_SG=$(aws ec2 create-security-group \
    --region "${AWS_REGION}" \
    --group-name testgen-task-sg \
    --description "AI Test Gen Fargate tasks" \
    --vpc-id "${VPC_ID}" \
    --query GroupId --output text)

# Egress is allowed by default (Lark, GenAI gateway, GitHub).
# Ingress only opens 8080 from the ALB SG (filled in step 8).
# EFS ingress: NFS 2049 from the task SG → EFS SG.
aws ec2 authorize-security-group-ingress \
    --region "${AWS_REGION}" \
    --group-id "${ECS_EFS_SG}" \
    --protocol tcp --port 2049 \
    --source-group "${ECS_TASK_SG}"
```

---

## 7. Register the task definition

Open `deploy/ecs-task-definition.json` and substitute every placeholder
that's still `ACCOUNT_ID`, `REGION`, `fs-XXXXXXXX...`, `fsap-XXXX...`,
or `-XXXXXX` (secret ARN suffix). Then:

```bash
aws ecs register-task-definition \
    --region "${AWS_REGION}" \
    --cli-input-json file://deploy/ecs-task-definition.json
```

Capture the new revision number from the output (`taskDefinition.revision`).

---

## 8. Create the ALB target group + listener rule

```bash
# Target group — type "ip" because Fargate uses awsvpc networking.
export TG_ARN=$(aws elbv2 create-target-group \
    --region "${AWS_REGION}" \
    --name testgen-tg \
    --protocol HTTP --port 8080 \
    --vpc-id "${VPC_ID}" \
    --target-type ip \
    --health-check-protocol HTTP \
    --health-check-path /healthz \
    --health-check-interval-seconds 30 \
    --health-check-timeout-seconds 5 \
    --healthy-threshold-count 2 \
    --unhealthy-threshold-count 3 \
    --query 'TargetGroups[0].TargetGroupArn' --output text)
```

```bash
# Listener rule — match /lark/events* on the public ALB. Priority 100 is
# arbitrary; pick something that doesn't conflict with existing rules.
aws elbv2 create-rule \
    --region "${AWS_REGION}" \
    --listener-arn "${ALB_LISTENER_ARN}" \
    --priority 100 \
    --conditions 'Field=path-pattern,Values=/lark/events*' \
    --actions Type=forward,TargetGroupArn=${TG_ARN}

# Health check path also needs to be reachable for the ALB itself.
# /healthz is exempt from auth in service.py so it's safe to expose.
aws elbv2 create-rule \
    --region "${AWS_REGION}" \
    --listener-arn "${ALB_LISTENER_ARN}" \
    --priority 110 \
    --conditions 'Field=path-pattern,Values=/healthz' \
    --actions Type=forward,TargetGroupArn=${TG_ARN}
```

Open ALB → ECS task ingress on port 8080:

```bash
ALB_SG=$(aws elbv2 describe-load-balancers \
    --region "${AWS_REGION}" \
    --load-balancer-arns "${ALB_ARN}" \
    --query 'LoadBalancers[0].SecurityGroups[0]' --output text)

aws ec2 authorize-security-group-ingress \
    --region "${AWS_REGION}" \
    --group-id "${ECS_TASK_SG}" \
    --protocol tcp --port 8080 \
    --source-group "${ALB_SG}"
```

Listener-rule design for the **internal `/v1/*` API** is in
[`alb-listener-rules.md`](./alb-listener-rules.md) — defer that until
the public webhook is healthy.

---

## 9. Push the first image and create the ECS service

> Chicken-and-egg: ECS needs a service definition pointing at an image,
> and CI builds + pushes the image. For the very first deploy, push
> manually:

```bash
aws ecr get-login-password --region "${AWS_REGION}" \
    | docker login --username AWS --password-stdin "${ECR_REPO_URI}"

docker build -t testgen-service:bootstrap .
docker tag  testgen-service:bootstrap "${ECR_REPO_URI}:latest"
docker push "${ECR_REPO_URI}:latest"
```

Create the cluster + service:

```bash
aws ecs create-cluster \
    --region "${AWS_REGION}" \
    --cluster-name "${ECS_CLUSTER}" \
    --capacity-providers FARGATE FARGATE_SPOT \
    --default-capacity-provider-strategy capacityProvider=FARGATE,weight=1
```

```bash
aws ecs create-service \
    --region "${AWS_REGION}" \
    --cluster "${ECS_CLUSTER}" \
    --service-name testgen-service \
    --task-definition testgen-service \
    --desired-count 1 \
    --launch-type FARGATE \
    --enable-execute-command \
    --network-configuration "awsvpcConfiguration={subnets=[${SUBNET_IDS//,/,}],securityGroups=[${ECS_TASK_SG}],assignPublicIp=DISABLED}" \
    --load-balancers "targetGroupArn=${TG_ARN},containerName=testgen,containerPort=8080" \
    --health-check-grace-period-seconds 60 \
    --deployment-configuration "minimumHealthyPercent=100,maximumPercent=200" \
    --tags key=service,value=testgen
```

Wait for stability:

```bash
aws ecs wait services-stable \
    --region "${AWS_REGION}" \
    --cluster "${ECS_CLUSTER}" \
    --services testgen-service
```

---

## 10. Configure Lark Event Subscription URL

Get the public DNS:

```bash
aws elbv2 describe-load-balancers \
    --region "${AWS_REGION}" \
    --load-balancer-arns "${ALB_ARN}" \
    --query 'LoadBalancers[0].DNSName' --output text
```

If you have a Route 53 alias (recommended), use it (e.g.
`https://testgen.tools.tvlk.cloud/lark/events`). In Lark Open Platform
→ **Event Subscriptions** → **Request URL**:

1. Set the URL to `https://<your-host>/lark/events`.
2. Click **Verify**. The bot replies to the URL-verification challenge
   (handled by `lark_bot.py`) and Lark marks the URL as **Verified**.
3. Subscribe to the `im.message.receive_v1` event.

If verification fails see step 12 (Troubleshooting).

---

## 11. Smoke test

```bash
ALB_DNS=$(aws elbv2 describe-load-balancers \
    --region "${AWS_REGION}" --load-balancer-arns "${ALB_ARN}" \
    --query 'LoadBalancers[0].DNSName' --output text)

curl -sS -o /dev/null -w "%{http_code}\n" "https://${ALB_DNS}/healthz"
# expect: 200

curl -sS "https://${ALB_DNS}/healthz" | python3 -m json.tool
# expect: {"status":"ok","mock_llm":"0",...}
```

If you need to roll out a fresh image after the first push, just trigger
a new GitHub Actions deploy on `main` — the workflow ends with
`aws ecs update-service --force-new-deployment`.

### GitHub Actions secrets to set after this walkthrough

In the GitHub repo's **Settings → Secrets and variables → Actions**:

| Scope | Name | Value |
| --- | --- | --- |
| Secret | `AWS_ROLE_ARN_DEPLOY` | ARN of the deploy IAM role (OIDC trust to GitHub Actions) |
| Variable | `AWS_REGION` | e.g. `ap-southeast-1` |
| Variable | `ECR_REPOSITORY` | `testgen-service` |
| Variable | `ECS_CLUSTER` | `testgen-cluster` |
| Variable | `ECS_SERVICE` | `testgen-service` |

(See `.github/workflows/deploy-ecs.yml` for the exact references.)

---

## 12. Troubleshooting common cases

| Symptom | Likely cause | What to check |
| --- | --- | --- |
| Task starts then exits within 30 s | App crash on boot — usually a missing env var | `aws logs tail /ecs/testgen-service --since 5m` — look for the Python traceback |
| Healthcheck always failing, target group shows `unhealthy` | ALB → task SG ingress rule missing on port 8080, or EFS mount fails (UID mismatch) | `aws ec2 describe-security-groups --group-ids ${ECS_TASK_SG}` — verify port 8080 ingress from ALB SG. EFS access-point UID/GID must be `10001` |
| Logs say `Failed to retrieve secret` | `ecsTaskExecutionRole` missing `secretsmanager:GetSecretValue` for that ARN | Re-attach the inline policy from step 6a; redeploy |
| Lark URL verification fails | Verification token mismatch, or encrypt-mode toggle in Lark App doesn't match `LARK_ENCRYPT_KEY` env | Compare values in Secrets Manager vs Lark Open Platform exactly. If "Encryption" is OFF in Lark, the secret must be empty string |
| 502 from ALB | Task crashed mid-request | `aws ecs describe-tasks` for `stoppedReason`, plus CloudWatch logs |
| `state.db is locked` errors | Ran `--desired-count 2` — SQLite over EFS only supports a single writer | `aws ecs update-service --desired-count 1`. Migrate to RDS before scaling out |
| EFS mount times out at task start | EFS SG missing ingress 2049 from task SG, or mount target not in the AZ the task landed in | `aws efs describe-mount-targets --file-system-id ${EFS_ID}` — every subnet must have one |

---

## What's intentionally not in this doc

- **WAF rules / Shield** — handled by Traveloka platform team at the
  ALB level; out of scope for the service.
- **Auto-scaling** — Phase 1 is single-task. Migrating to multi-task
  requires moving state out of SQLite first (see `RUNBOOK.md` §6).
- **Custom domain + ACM cert** — assumed to already exist on the public
  ALB; we just attach a listener rule.
