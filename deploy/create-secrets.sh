#!/usr/bin/env bash
# Bootstraps every Secrets Manager entry the AI Test Gen task definition
# expects. Idempotent-ish: re-runs `update-secret` if the secret already
# exists, so it's safe to invoke after rotating individual values.
#
# Usage:
#   AWS_REGION=ap-southeast-1 ./deploy/create-secrets.sh
#
# Optional override:
#   SECRETS_FILE=path/to/secrets.json AWS_REGION=... ./deploy/create-secrets.sh
#
# Requires: aws CLI v2, python3 (stdlib only — no jq dependency).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SECRETS_FILE="${SECRETS_FILE:-${SCRIPT_DIR}/secrets-manager-template.json}"
AWS_REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-}}"

if [[ -z "${AWS_REGION}" ]]; then
    echo "ERROR: AWS_REGION (or AWS_DEFAULT_REGION) must be set." >&2
    exit 2
fi

if [[ ! -f "${SECRETS_FILE}" ]]; then
    echo "ERROR: secrets file not found: ${SECRETS_FILE}" >&2
    exit 2
fi

# Emit one TSV row per secret — name<TAB>description<TAB>value — so we
# can iterate in pure bash without taking a jq dependency.
mapfile -t ROWS < <(python3 - "${SECRETS_FILE}" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
for s in data["secrets"]:
    name = s["Name"]
    desc = s.get("Description", "")
    val  = s.get("SecretString", "")
    print(f"{name}\t{desc}\t{val}")
PY
)

echo "About to provision ${#ROWS[@]} secret(s) in region ${AWS_REGION}."
echo "(create if missing, update value if already present)"
echo

for row in "${ROWS[@]}"; do
    IFS=$'\t' read -r NAME DESC VALUE <<< "${row}"

    if aws secretsmanager describe-secret \
        --region "${AWS_REGION}" \
        --secret-id "${NAME}" >/dev/null 2>&1; then
        echo "↻ updating ${NAME}"
        aws secretsmanager update-secret \
            --region "${AWS_REGION}" \
            --secret-id "${NAME}" \
            --description "${DESC}" \
            --secret-string "${VALUE}" >/dev/null
    else
        echo "＋ creating ${NAME}"
        aws secretsmanager create-secret \
            --region "${AWS_REGION}" \
            --name "${NAME}" \
            --description "${DESC}" \
            --secret-string "${VALUE}" \
            --tags Key=service,Value=testgen Key=managed-by,Value=create-secrets.sh >/dev/null
    fi

    ARN=$(aws secretsmanager describe-secret \
        --region "${AWS_REGION}" \
        --secret-id "${NAME}" \
        --query ARN --output text)
    echo "   arn: ${ARN}"
done

echo
echo "Done. Update deploy/ecs-task-definition.json 'valueFrom' ARNs to match the values above."
