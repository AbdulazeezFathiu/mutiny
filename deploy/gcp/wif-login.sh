#!/usr/bin/env bash
# Authenticate gcloud inside a GitLab CI job with Workload Identity Federation:
# GitLab's OIDC token is exchanged for short-lived Google credentials, so no
# service-account key is ever stored in GitLab.
#
# The job must declare:
#   id_tokens:
#     GCP_ID_TOKEN:
#       aud: https://iam.googleapis.com/projects/$GCP_PROJECT_NUMBER/locations/global/workloadIdentityPools/$GCP_WIF_POOL/providers/$GCP_WIF_PROVIDER
# and the CI/CD variables GCP_PROJECT, GCP_PROJECT_NUMBER, GCP_WIF_POOL,
# GCP_WIF_PROVIDER and GCP_SERVICE_ACCOUNT (see deploy/gcp/README.md).
set -euo pipefail
: "${GCP_ID_TOKEN:?declare id_tokens: GCP_ID_TOKEN in the job}"
: "${GCP_PROJECT_NUMBER:?}" "${GCP_WIF_POOL:?}" "${GCP_WIF_PROVIDER:?}" "${GCP_SERVICE_ACCOUNT:?}"
DIR=${CI_BUILDS_DIR:-/tmp}
echo "$GCP_ID_TOKEN" > "$DIR/.gcp_id_token.jwt"
cat > "$DIR/.gcp_wif.json" <<JSON
{
  "type": "external_account",
  "audience": "//iam.googleapis.com/projects/$GCP_PROJECT_NUMBER/locations/global/workloadIdentityPools/$GCP_WIF_POOL/providers/$GCP_WIF_PROVIDER",
  "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
  "token_url": "https://sts.googleapis.com/v1/token",
  "credential_source": { "file": "$DIR/.gcp_id_token.jwt" },
  "service_account_impersonation_url": "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/$GCP_SERVICE_ACCOUNT:generateAccessToken"
}
JSON
gcloud auth login --cred-file="$DIR/.gcp_wif.json" --quiet
gcloud config set project "${GCP_PROJECT:?}" --quiet
