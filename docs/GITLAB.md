# Running mutiny on GitLab

Everything GitLab needs is in this repository. What follows is the order to
switch it on, from nothing, in a GitLab project you control. Steps marked
**(account)** need a human with access; nothing else does.

## 1. The project

1. **(account)** Import or push this repository to the GitLab project, with
   `master` (or `main`) as the default branch, licence MIT visible.
2. Pipelines run with no configuration at all: the suites, SAST, secret
   detection and the AI Catalog validation of `flows/` and `agents/` run on
   every pipeline; mutiny runs on every merge request. Shared runners must be
   enabled (Settings > CI/CD > Runners).

## 2. Let mutiny write back (Create, Plan)

**(account)** Settings > Access tokens: a project access token, role
*Developer*, scope `api`. Save it as the CI/CD variable `MUTINY_GITLAB_TOKEN`
(masked, protected off so merge request pipelines can read it). With it, the
repair job commits proven tests to the merge request and comments the
evidence, scheduled runs file issues, and the `mutiny:hands-off` label
auto-merges. Without it, all of those are dry runs whose output is a job
artifact.

## 3. No model to configure

The GitLab Duo flow below needs no model configuration: Duo writes the tests.
The optional `mutiny:repair` CI job runs only if you set `MUTINY_LLM_BASE_URL`
to an OpenAI-compatible endpoint with a static key (`MUTINY_LLM_API_KEY`);
most projects leave it unset. Gemma 4 on a CPU is for local and self-hosted
runs, not the GitLab pipeline.

## 4. The GitLab Duo flow (Create, hands-off)

Flows and agents live in the AI Catalog. Two ways to get them there:

- **UI, fastest.** AI > Flows > New flow (the menu may read Automate on some tiers; use what the UI shows), paste the `definition:` block
  of `flows/mutiny.yml` (the part under `definition:`, unindented). Then
  AI > Agents > New agent for `agents/mutiny-explainer.yml` (system
  prompt and tools).
- **From the repository.** The pipeline includes the `components/ai-catalog`
  CI component. Create a project access token (role *Maintainer*, scope
  `api`), save it as `CATALOG_SYNC_TOKEN`, and push a tag: the `catalog-sync`
  job publishes both. `enable_in_project` is off, so enable them in the
  project afterwards (AI > Flows, Enable).

Then **(account)** AI > Triggers > New flow trigger, flow "Mutiny: prove the
tests can fail", events: *Merge request created*, *Assign reviewer* and
*Mention*. A trigger fires only on a human's action, so the hands-off loop
starts when a person opens a merge request; from there nothing waits for a
person.

`.gitlab/duo/agent-config.yml` gives the flow a Python image with mutiny and
pytest installed and PyPI reachable. It is read from the default branch only.

## 5. Google Cloud (Release, Configure, Monitor)

See `deploy/gcp/README.md`. In short: run `deploy/gcp/setup.sh` once with an
owner login, paste the variables it prints into CI/CD variables, and the next
pipeline on the default branch ships the shop service to Cloud Run as the
`production` environment (after `mutiny:release-gate` and `mutiny:reverify`
pass; smoke tested before it gets traffic) and deploys the mutiny board
alongside. Path B requires this live deployment, so it is not optional for
the hackathon entry.

## 6. Scheduled runs (Plan, Monitor)

Build > Pipeline schedules > New: daily, default branch. The run mutation
tests the demo target in full, updates the board and score history, and files
an issue for survivors still needing a human.

## The demo merge request

To show the loop end to end, open a merge request that adds a feature to
`examples/shop` with the kind of test a coding assistant writes, for example a
`can_cancel(user, order)` guard with a test that only checks the return type.
The pipeline's Code Quality widget shows the survivors on the diff; the Duo
flow (or the repair job) commits the proven tests; the next pipeline scores
higher and clears the `MUTINY_MIN_SCORE` gate.
