#!/usr/bin/env bash
# Ship the shop service (examples/shop) to Google Cloud Run, safely:
#
#   GCP_PROJECT=my-project [GCP_REGION=europe-west1] [SHOP_COMMIT=<sha>] deploy/gcp/deploy-shop.sh
#
# 1. Build examples/shop/Dockerfile with Cloud Build and deploy it as a new
#    revision that gets NO traffic, under a tag of its own.
# 2. Smoke test that revision on its tag URL (deploy/gcp/smoke_shop.py): up,
#    the commit we meant to ship, and the permission rules still refuse.
# 3. Only then move 100% of traffic to it. If the smoke test fails, the live
#    revision keeps serving and this script exits 1, failing the pipeline.
#
# The first deploy has no live revision to protect (Cloud Run refuses
# --no-traffic on a new service), so it deploys, then smoke tests the URL.
# Needs an authenticated gcloud (CI: deploy/gcp/wif-login.sh) and python3.
# Prints the service URL on its last line.
set -euo pipefail
: "${GCP_PROJECT:?set GCP_PROJECT}"
REGION=${GCP_REGION:-europe-west1}
SERVICE=${SHOP_SERVICE:-mutiny-shop}
COMMIT=${SHOP_COMMIT:-${CI_COMMIT_SHA:-local}}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
G=(--project "$GCP_PROJECT" --region "$REGION" --quiet)
FLAGS=(--source "$ROOT/examples/shop" --allow-unauthenticated
       --cpu 1 --memory 256Mi --min-instances 0 --max-instances 2
       --concurrency 40 --timeout 30
       --set-env-vars "SHOP_COMMIT=$COMMIT"
       --labels app=mutiny-shop,managed-by=gitlab-ci)

if gcloud run services describe "$SERVICE" "${G[@]}" --format 'value(metadata.name)' >/dev/null 2>&1; then
  TAG="c-$(printf '%s' "$COMMIT" | tr -cd 'a-z0-9' | cut -c1-12)"
  [ "$TAG" = "c-" ] && TAG="c-$(date +%s)"
  gcloud run deploy "$SERVICE" "${G[@]}" "${FLAGS[@]}" --no-traffic --tag "$TAG" >&2
  read -r REV CANDIDATE < <(gcloud run services describe "$SERVICE" "${G[@]}" --format json |
    python3 -c "import json,sys; t=[x for x in json.load(sys.stdin)['status'].get('traffic',[]) if x.get('tag')==sys.argv[1]]; print(t[0]['revisionName'], t[0]['url'])" "$TAG")
  echo "candidate revision $REV at $CANDIDATE (no traffic yet)" >&2
  if ! python3 "$ROOT/deploy/gcp/smoke_shop.py" "$CANDIDATE" "$COMMIT" >&2; then
    echo "smoke test failed on $REV: production keeps its current revision" >&2
    exit 1
  fi
  gcloud run services update-traffic "$SERVICE" "${G[@]}" --to-revisions "$REV=100" >&2
  gcloud run services update-traffic "$SERVICE" "${G[@]}" --remove-tags "$TAG" >&2 || true
  echo "promoted $REV to 100% of traffic" >&2
else
  gcloud run deploy "$SERVICE" "${G[@]}" "${FLAGS[@]}" >&2
fi

URL=$(gcloud run services describe "$SERVICE" "${G[@]}" --format 'value(status.url)')
python3 "$ROOT/deploy/gcp/smoke_shop.py" "$URL" "$COMMIT" >&2
echo "$URL"
