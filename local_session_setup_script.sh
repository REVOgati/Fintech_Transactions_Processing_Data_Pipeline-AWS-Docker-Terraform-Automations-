#!/usr/bin/env bash
# =============================================================================
# LocalStack & Hackathon Environment Bootstrap Script
# -----------------------------------------------------------------------------
# Usage (from the ROOT of your Git repo):
#   source scripts/setup_env.sh
#
# Why `source` instead of `./scripts/setup_env.sh`?
#   Using `source` runs the commands in your CURRENT terminal session so that
#   exported AWS credentials, RAW_BUCKET, QUEUE_URL, and your activated venv
#   stay active after the script finishes.
# =============================================================================

# Ensure the script is being run from the root of the repository
if [ ! -d "infra" ]; then
  echo "[ERROR] Run this script from the root of your Git repo (where 'infra/' lives)."
  return 1 2>/dev/null || exit 1
fi

# 1. Export dummy AWS credentials & region for LocalStack
export AWS_ACCESS_KEY_ID="test"
export AWS_SECRET_ACCESS_KEY="test"
export AWS_DEFAULT_REGION="us-east-1"
export LOCALSTACK_ENDPOINT="http://localhost:4566"

echo "[OK] Exported LocalStack AWS environment variables."

# 2. Activate Python virtual environment (if present at repo root)
if [ -f "myvenv/bin/activate" ]; then
  # shellcheck disable=SC1091
  source "myvenv/bin/activate"
  echo "[OK] Activated Python virtual environment: myvenv"
else
  echo "[WARN] 'myvenv/bin/activate' not found at repo root. Skipping venv activation."
fi

# 3. Check if LocalStack is reachable on localhost:4566
if curl -sf "${LOCALSTACK_ENDPOINT}/_localstack/health" > /dev/null; then
  echo "[OK] LocalStack is UP and healthy at ${LOCALSTACK_ENDPOINT}"
else
  echo "[WARN] LocalStack is NOT responding at ${LOCALSTACK_ENDPOINT}."
  echo "       Start it with: cd ~/localstack_configuration && docker compose up -d"
fi

# 4. Convenience: populate RAW_BUCKET and QUEUE_URL if Terraform outputs exist
RAW_BUCKET=$(terraform -chdir=infra output -raw raw_bucket_name 2>/dev/null || true)
QUEUE_URL=$(terraform -chdir=infra output -raw sqs_queue_url 2>/dev/null || true)

if [ -n "$RAW_BUCKET" ]; then
  export RAW_BUCKET
  echo "[OK] RAW_BUCKET=$RAW_BUCKET"
fi

if [ -n "$QUEUE_URL" ]; then
  export QUEUE_URL
  echo "[OK] QUEUE_URL=$QUEUE_URL"
fi

echo ""
echo "Ready! Quick check:"
echo "  aws --endpoint-url=\$LOCALSTACK_ENDPOINT s3 ls"
echo "  aws --endpoint-url=\$LOCALSTACK_ENDPOINT dynamodb list-tables"