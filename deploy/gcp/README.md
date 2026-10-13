# Google Cloud deployment

The **mutiny board** (`deploy/service`) runs on Cloud Run: a public page with
the last main-branch run (score, survivors, the tests the repair agent proved
with their evidence), the score per pipeline, and a README badge at
`/badge.svg`. Standard library only, 256 MiB, scales to zero.

## One-time setup (a human with an owner login)

```bash
gcloud auth login
GCP_PROJECT=<project> GITLAB_GROUP_ID=<top-level group id> GITLAB_PROJECT_ID=<project id> \
  deploy/gcp/setup.sh
```

This enables the APIs, creates a `mutiny-deployer` service account, and a
Workload Identity pool whose GitLab OIDC provider only accepts tokens from your
GitLab group and lets only this project impersonate the deployer. No key file
is created. It prints six CI/CD variables to add to the GitLab project:
`GCP_PROJECT`, `GCP_PROJECT_NUMBER`, `GCP_REGION`, `GCP_WIF_POOL`,
`GCP_WIF_PROVIDER`, `GCP_SERVICE_ACCOUNT`.

## Every main pipeline

`deploy:board` authenticates with `wif-login.sh` (GitLab's `id_tokens` OIDC
token exchanged for short-lived Google credentials), stages the run with
`stage.sh` and deploys with `deploy.sh` (`gcloud run deploy --source`). The URL
is passed to the `production` environment and to `monitor:board`, which checks
`/healthz` and the score history.

## By hand

```bash
GCP_PROJECT=<project> deploy/gcp/deploy.sh mutiny-findings.json mutiny-out/repair.json mutiny-report.html
```

## Not wired: Gemma 4 on Cloud Run

On GitLab the Duo flow writes the tests, so the pipeline needs no model. The
Gemma 4 path is for local and self-hosted runs (a laptop, your own runner).
`model/` is an untested starting point for hosting Gemma 4 E2B privately on
Cloud Run and calling it from your own machine; nothing in the pipeline uses
it, and it has not been deployed:

```bash
GCP_PROJECT=<project> deploy/gcp/model/deploy-model.sh
MUTINY_LLM_BASE_URL=<url>/v1 MUTINY_LLM_MODEL=gemma4:e2b \
  MUTINY_LLM_API_KEY=$(gcloud auth print-identity-token) mutiny repair ...
```
