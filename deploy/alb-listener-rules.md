# ALB Listener Rules — `testgen-service`

The same Fargate task serves three categories of HTTP traffic. They
share a single target group (`testgen-tg`, port 8080) but want very
different access controls. This doc captures the recommended rule set
on the public ALB and the one tweak the service needs if you want to
lock down `/v1/*`.

```
                       ┌──────────────────────────────────────────┐
public internet ──────▶│ public ALB (existing)                    │
                       │ ├── /lark/events*  → testgen-tg (no auth)│
                       │ ├── /healthz       → testgen-tg (no auth)│
                       │ └── /v1/*          → testgen-tg (X-API-Key)│
                       └──────────────────────────────────────────┘
                                        │
                                        ▼
                                 testgen Fargate task
                                  /lark/events  (Lark Bot callback)
                                  /healthz      (ALB healthcheck + ops)
                                  /v1/runs/...  (internal REST API)
```

## Listener rules

Add these in priority order on the public ALB's HTTPS listener (443).
Rule numbers are arbitrary; pick anything that doesn't collide with
other tenants on the same ALB.

| Priority | Match | Action | Why |
| --- | --- | --- | --- |
| 100 | `path-pattern = /lark/events*` | forward → `testgen-tg` | Lark Open Platform calls this from Lark-controlled IPs; signature is verified inside the app via `LARK_VERIFICATION_TOKEN`. Cannot use ALB-level auth — Lark won't sign requests. |
| 105 | `path-pattern = /healthz` | forward → `testgen-tg` | Used by the ALB target-group healthcheck **and** by on-call (`curl` smoke test from a dev laptop). Returns no sensitive data — just `{"status":"ok",...}`. |
| 110 | `path-pattern = /v1/*` AND `http-header X-API-Key = <api-key>` | forward → `testgen-tg` | Internal REST API. See "Gating /v1/* with an API key" below. |
| 999 (default) | * | fixed-response 404 | Catch-all so the ALB doesn't surface anything else. |

Example AWS CLI for the `/v1/*` rule with header match:

```bash
aws elbv2 create-rule \
    --listener-arn "${ALB_LISTENER_ARN}" \
    --priority 110 \
    --conditions \
        '[{"Field":"path-pattern","Values":["/v1/*"]},
          {"Field":"http-header",
           "HttpHeaderConfig":{"HttpHeaderName":"X-API-Key",
                                "Values":["__REPLACE_WITH_KEY__"]}}]' \
    --actions Type=forward,TargetGroupArn=${TG_ARN}
```

> Embedding the key value in the rule means **rotating the key requires
> updating the ALB rule and every internal caller**. For Phase 1 with
> ~3 internal callers this is fine; if you grow past that, switch to
> putting the rule on path only and validating the header inside
> FastAPI (so the secret stays in Secrets Manager, not in CloudFormation /
> Terraform state).

## Gating `/v1/*` with an API key

Two options. Phase 1 picks (a) for simplicity; (b) is the upgrade path
once internal users grow past a handful.

### (a) ALB header-match rule (no app change required)

- The header value is set on the ALB rule (above).
- ALB drops requests without the header at L7 → never hits the app.
- Rotate by updating both the rule and the value in Secrets Manager
  `testgen/api/internal_key`. Internal callers fetch it via:
  `aws secretsmanager get-secret-value --secret-id testgen/api/internal_key`.

### (b) FastAPI middleware (recommended once usage grows)

Add a `dependencies=[Depends(require_api_key)]` to the `/v1/*` router
in `service.py` (out of scope for the deployment package — listed here
so the future change is tracked):

```python
def require_api_key(x_api_key: str = Header(...)) -> None:
    expected = os.environ["TESTGEN_API_KEY"]
    if not hmac.compare_digest(x_api_key or "", expected):
        raise HTTPException(401, "missing or invalid X-API-Key")
```

`TESTGEN_API_KEY` would then be added to the task definition `secrets`
list with `valueFrom = arn:.../testgen/api/internal_key-XXXXXX`. ALB
keeps a path-only rule.

## Internal-only alternative (defer)

If you want `/v1/*` not exposed to the public internet at all, attach a
**second** listener on a separate **internal** ALB (in the same VPC,
private subnets only). Same target group works because Fargate tasks
are reachable from anything that can route to their ENIs.

```
internal ALB (only reachable from VPC) ─── /v1/* ──▶ testgen-tg
public ALB                                 ─── /lark/events* ──▶ testgen-tg
                                           └── /healthz       ──▶ testgen-tg
```

This is strictly better security but adds ~$20/month and needs a DNS
entry inside the VPC. Stick with option (a) for Phase 1.

## Where the API key lives

Provision it once:

```bash
aws secretsmanager create-secret \
    --region "${AWS_REGION}" \
    --name testgen/api/internal_key \
    --description "Static API key for /v1/* on the public ALB" \
    --secret-string "$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
```

Internal callers retrieve it ad-hoc:

```bash
INTERNAL_KEY=$(aws secretsmanager get-secret-value \
    --secret-id testgen/api/internal_key \
    --query SecretString --output text)

curl -H "X-API-Key: ${INTERNAL_KEY}" \
    "https://${ALB_DNS}/v1/runs/run_xxxxxxxxxxxx"
```

Or pin it in a teammate's `~/.zshrc` for ergonomic curl-ing — fine for
Phase 1.
