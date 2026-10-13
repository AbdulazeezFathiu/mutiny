#!/usr/bin/env bash
# Deploy Gemma 4 E2B (Ollama, CPU) to Cloud Run as a private service, for
# running mutiny's repair agent from your own machine. Not used by the GitLab
# pipeline (the CI job has no Google identity), and not yet deployed or tested.
# Callers with roles/run.invoker authenticate with an identity token:
#   MUTINY_LLM_API_KEY=$(gcloud auth print-identity-token)
set -euo pipefail
: "${GCP_PROJECT:?set GCP_PROJECT}"
REGION=${GCP_REGION:-europe-west1}
SERVICE=${MUTINY_MODEL_SERVICE:-mutiny-gemma}
gcloud run deploy "$SERVICE" \
  --project "$GCP_PROJECT" --region "$REGION" \
  --source "$(dirname "$0")" \
  --no-allow-unauthenticated \
  --cpu 4 --memory 8Gi --min-instances 0 --max-instances 1 \
  --concurrency 1 --timeout 900 --no-cpu-throttling \
  --labels app=mutiny,part=model --quiet
gcloud run services describe "$SERVICE" --project "$GCP_PROJECT" --region "$REGION" \
  --format 'value(status.url)'
