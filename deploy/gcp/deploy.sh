#!/usr/bin/env bash
# Deploy the mutiny board to Google Cloud Run.
#
#   GCP_PROJECT=my-project GCP_REGION=europe-west1 deploy/gcp/deploy.sh <findings.json> [repair.json] [report.html]
#
# Needs an authenticated gcloud (locally: `gcloud auth login`; in GitLab CI the
# deploy job authenticates with Workload Identity Federation, no key file).
# The service is public: it is a status page, and it serves nothing but the
# run's summary. Prints the service URL.
set -euo pipefail
: "${GCP_PROJECT:?set GCP_PROJECT}"
REGION=${GCP_REGION:-europe-west1}
SERVICE=${MUTINY_SERVICE:-mutiny-board}
STAGE=$("$(dirname "$0")/stage.sh" "$@")
gcloud run deploy "$SERVICE" \
  --project "$GCP_PROJECT" --region "$REGION" \
  --source "$STAGE" \
  --allow-unauthenticated \
  --cpu 1 --memory 256Mi --min-instances 0 --max-instances 2 \
  --concurrency 40 --timeout 30 \
  --labels app=mutiny,managed-by=gitlab-ci \
  --quiet
URL=$(gcloud run services describe "$SERVICE" --project "$GCP_PROJECT" --region "$REGION" --format 'value(status.url)')
curl -fsS "$URL/healthz" >/dev/null
echo "$URL"
