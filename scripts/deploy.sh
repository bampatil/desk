#!/usr/bin/env bash
# Ch 15: deploy is ONE command:  bash scripts/deploy.sh   (add --dry-run to stop after the gate)
# 1. eval gate: a release whose scorecard is below 80% never reaches Azure.  2. build + deploy on Azure Container Apps.
# Secrets are read from .env into Container Apps *secrets* (never printed, never in the image).
set -euo pipefail
cd "$(dirname "$0")/.."
export LLM_FALLBACK=${LLM_FALLBACK:-bedrock}   # gate runs with the same failover as production
APP=${DESK_APP:-desk-api}; RG=${DESK_RG:-desk-rg}; LOC=${DESK_LOCATION:-centralindia}

echo "== 1/2 eval gate (provider ${EVAL_PROVIDER:-groq})"
desk eval --provider "${EVAL_PROVIDER:-groq}" --trials 1 --min-pass 0.8 >/dev/null 2>&1 \
  || { echo "BLOCKED: eval gate failed, nothing deployed."; exit 1; }
echo "gate passed"
[ "${1:-}" = "--dry-run" ] && { echo "dry run: would now run az containerapp up -n $APP -g $RG"; exit 0; }

echo "== 2/2 build in Azure and deploy"
set -a; source .env; set +a                         # values stay in this shell; nothing is echoed
[ -n "${DESK_TENANTS:-}" ] || { echo "Set DESK_TENANTS in .env (real API keys per tenant) before deploying."; exit 1; }
az containerapp up -n "$APP" -g "$RG" -l "$LOC" --source . --ingress external --target-port 8000
az containerapp secret set -n "$APP" -g "$RG" --secrets \
  tenants="$DESK_TENANTS" groq-key="$GROQ_API_KEY" aws-id="$AWS_ACCESS_KEY_ID" aws-secret="$AWS_SECRET_ACCESS_KEY" >/dev/null
az containerapp update -n "$APP" -g "$RG" --cpu 1.0 --memory 2.0Gi --set-env-vars \
  DESK_TENANTS=secretref:tenants GROQ_API_KEY=secretref:groq-key GROQ_MODEL="$GROQ_MODEL" AWS_ACCESS_KEY_ID=secretref:aws-id \
  AWS_SECRET_ACCESS_KEY=secretref:aws-secret AWS_REGION="$AWS_REGION" BEDROCK_MODEL_ID="$BEDROCK_MODEL_ID" \
  MAX_SPEND_USD="${MAX_SPEND_USD:-10}" >/dev/null
URL=$(az containerapp show -n "$APP" -g "$RG" --query properties.configuration.ingress.fqdn -o tsv)
echo "deployed: https://$URL/health"; curl -s "https://$URL/health"; echo
