#!/usr/bin/env bash
# One-time Google Cloud setup for the GitLab pipeline. Run once, by a human,
# with a gcloud logged in as a project owner:
#
#   GCP_PROJECT=my-project GITLAB_GROUP_ID=123 GITLAB_PROJECT_ID=456 deploy/gcp/setup.sh
#
# Creates: a deployer service account, a Workload Identity pool + GitLab OIDC
# provider restricted to your GitLab group, and the bindings that let the one
# GitLab project impersonate the deployer. Prints the CI/CD variables to set.
set -euo pipefail
: "${GCP_PROJECT:?}" "${GITLAB_GROUP_ID:?top-level GitLab group id}" "${GITLAB_PROJECT_ID:?}"
POOL=${GCP_WIF_POOL:-gitlab}
PROVIDER=${GCP_WIF_PROVIDER:-gitlab-com}
SA_NAME=${SA_NAME:-mutiny-deployer}
SA="$SA_NAME@$GCP_PROJECT.iam.gserviceaccount.com"
NUM=$(gcloud projects describe "$GCP_PROJECT" --format 'value(projectNumber)')

gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com iamcredentials.googleapis.com sts.googleapis.com \
  --project "$GCP_PROJECT"
gcloud iam service-accounts create "$SA_NAME" --project "$GCP_PROJECT" \
  --display-name "mutiny GitLab deployer" || true
for role in roles/run.admin roles/run.sourceDeveloper roles/iam.serviceAccountUser \
            roles/serviceusage.serviceUsageConsumer roles/cloudbuild.builds.editor \
            roles/artifactregistry.admin roles/storage.admin; do
  gcloud projects add-iam-policy-binding "$GCP_PROJECT" --member "serviceAccount:$SA" \
    --role "$role" --condition None --quiet >/dev/null
done
gcloud projects add-iam-policy-binding "$GCP_PROJECT" \
  --member "serviceAccount:$NUM-compute@developer.gserviceaccount.com" \
  --role roles/run.builder --condition None --quiet >/dev/null || true

gcloud iam workload-identity-pools create "$POOL" --project "$GCP_PROJECT" \
  --location global --display-name "GitLab" || true
gcloud iam workload-identity-pools providers create-oidc "$PROVIDER" \
  --project "$GCP_PROJECT" --location global --workload-identity-pool "$POOL" \
  --issuer-uri "https://gitlab.com" \
  --attribute-mapping "google.subject=assertion.sub,attribute.project_id=assertion.project_id,attribute.namespace_id=assertion.namespace_id" \
  --attribute-condition "assertion.namespace_id=='$GITLAB_GROUP_ID'" || true
gcloud iam service-accounts add-iam-policy-binding "$SA" --project "$GCP_PROJECT" \
  --role roles/iam.workloadIdentityUser \
  --member "principalSet://iam.googleapis.com/projects/$NUM/locations/global/workloadIdentityPools/$POOL/attribute.project_id/$GITLAB_PROJECT_ID"

cat <<VARS

Set these in GitLab: Settings > CI/CD > Variables (not secret, but protect them):
  GCP_PROJECT=$GCP_PROJECT
  GCP_PROJECT_NUMBER=$NUM
  GCP_REGION=${GCP_REGION:-europe-west1}
  GCP_WIF_POOL=$POOL
  GCP_WIF_PROVIDER=$PROVIDER
  GCP_SERVICE_ACCOUNT=$SA
VARS
