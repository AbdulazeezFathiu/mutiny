# Runbook: from onboarding to a filmed, submitted entry

The exact sequence to follow once GitLab onboarding lands, in order, with what
you should see at each step. Every step that needs a role you may not have says
so and gives the fallback. Write each URL you collect into the evidence table
in `docs/SUBMISSION-GITLAB.md` ("DevSecOps stages, with evidence") as you go.

Deadline: **27 Oct 2026, 13:00 UTC**. Submit by 26 Oct. After submitting, do not
touch the repository, the project or the video until winners are announced.

Variables used below (fill them in once):

```bash
GL=https://gitlab.com/<group>/<project>      # the provisioned project
PID=<numeric project id>                     # project page, "Project ID", copy button
```

---

## 0. Before anything (local, 5 minutes)

Rehearse the demo merge request offline, so you know what the pipeline must show.

```bash
git clone https://github.com/ubmids/mutiny.git && cd mutiny && git checkout first-place
python3 -m venv .venv && . .venv/bin/activate && pip install -q pytest coverage
python3 scripts/demo_mr.py --local /tmp/demo
(cd /tmp/demo && python3 -m pytest -q && coverage run -m pytest -q >/dev/null && coverage report)
python3 -m mutiny /tmp/demo --test "python3 -m pytest -q -x" --no-docker \
    --diff-base HEAD~1 --json /tmp/f.json --fail-under 60
```

Expected:

- pytest: `12 passed`
- coverage: `shop/refunds.py   16   0   100%` and `TOTAL ... 100%`
- mutiny: `9 killed, 10 survived`, `47% of breakages were noticed`, a list
  that includes `line 25    False -> True`, and the last line
  `mutation score 47% is under the 60% this pipeline requires` (exit code 4).

## 1. Onboarding and your role (day 1)

1. Join on https://gitlab-transcend.devpost.com, then **Get started** at
   https://contributors.gitlab.com/transcend-hackathon. Wait for the
   provisioned project (about 24 business hours).
2. Open `$GL`. Note your role: left sidebar, **Manage** > **Members**, find
   yourself.
3. Check each of these and write yes/no next to it. Most need **Maintainer**;
   the hackathon role is "Developer + AI", which may not include them:

   | can you open... | needed for | if not |
   |---|---|---|
   | **Settings** > **CI/CD** > **Variables** > **Add variable** | the write-back token (step 4) | the CI repair job, auto-merge and the scheduled issue stay dry runs; the Duo flow still commits (it uses its own service account) |
   | **Settings** > **Access tokens** > **Add new token** | a project token (step 4) | use a personal access token in the variable instead |
   | **AI** > **Flows** > **New flow** and **Enable** | the Duo flow (step 5) | ask in Discord #transcend-hackathon or office hours (15 Oct 19:00 UTC, 20 Oct 10:00 UTC) for the flow to be enabled for you |
   | **AI** > **Triggers** > **New flow trigger** | the flow starting on an MR (step 5) | same as above |
   | **Settings** > **CI/CD** > **Runners** | shared runners (step 2) | ask the organisers (forum 45504: "pipelines fail instantly with zero jobs") |
   | **Build** > **Pipeline schedules** > **New schedule** | the daily run (step 8) | skip; drop "Plan" from the stage list |

4. Ask at office hours, in this order: can Developer + AI set CI/CD variables,
   create project access tokens, create flow triggers and pipeline schedules?
   Are shared runners on? Do Code Quality diff annotations work at this tier?
   Must the submission be the provisioned Showcase project (forum 45508)?

## 2. Push the repository (day 1, 10 minutes)

```bash
cd mutiny                       # the clone from step 0, on first-place
git remote add gitlab "$GL.git"
git ls-remote gitlab            # what is already there?
```

- If it prints nothing (empty project): `git push gitlab first-place:main`
- If it prints a `refs/heads/main` (a starter README): keep both histories,
  never force:

  ```bash
  git fetch gitlab main
  git merge --allow-unrelated-histories gitlab/main -m "merge the provisioned project"
  git push gitlab first-place:main
  ```

Expected, in **Build** > **Pipelines**: one pipeline on `main` with the jobs
`suites`, `shop:coverage`, `ground-truth`, `mutiny:reverify`, `semgrep-sast`,
`secret_detection`, `validate-items`, `mutiny:main`, `wheel`, all green. The
project overview shows **MIT License**. If the pipeline says "no runners" or
has zero jobs, see step 1.

Check the AI Catalog validation ran: open the `validate-items` job log; it ends
with `✅ All discovered items passed schema validation`.

## 3. The explainer agent (5 minutes)

**AI** > **Agents** > **New agent**:

- Display name: `Mutiny explainer`
- Description: the `description:` text of `agents/mutiny-explainer.yml`
- Visibility: **Public**
- System prompt: everything under `system_prompt:` in that file, unindented
- Tools: Get Merge Request, List Merge Request Diffs, Get Repository File,
  List Repository Tree, GitLab Blob Search, Get Job Logs

**Create agent**, then **Enable** it in the project.

Expected: on any merge request, the GitLab Duo sidebar > **Add new chat** >
"Mutiny explainer" answers "explain the mutiny job's findings on this MR".

## 4. The write-back token (optional, Maintainer)

1. **Settings** > **Access tokens** > **Add new token**: name `mutiny`, role
   **Developer**, scope `api`, expiry 30 Nov 2026. Copy it.
2. **Settings** > **CI/CD** > **Variables** > **Add variable**: key
   `MUTINY_GITLAB_TOKEN`, value the token, **Masked**, **Protected** off.

Expected: nothing visible yet. It unlocks `auto-merge` (with the
`mutiny:hands-off` label) and `plan:issue` (scheduled runs).

## 5. The Duo flow (the pass/fail item)

1. Print the flow definition to paste:

   ```bash
   sed -n '/^definition:/,$p' flows/mutiny.yml | sed '1d; s/^  //'
   ```

   It starts `version: v1` / `environment: ambient` / `components:`.
2. **AI** > **Flows** > **New flow**. Display name
   `Mutiny: prove the tests can fail`; description: the `description:` text of
   `flows/mutiny.yml`; visibility **Public**; **Configuration** > **Flow**;
   paste; **Create flow**.
3. Open the flow > **Enable** > project `$GL`. **Add triggers**:
   **Merge request** (Run when: **Created**), **Assign reviewer**, **Mention**.
   **Enable**. A service account `ai-mutiny-...` is created.
4. Check **Settings** > **General** > **GitLab Duo** > **CI/CD runner** row is
   green (flows run on a runner; select **Check again** if not).

Expected: the flow is listed in **AI** > **Flows** and the trigger in
**AI** > **Triggers**.

## 6. The demo merge request (film this; run it at least 3 times on different days)

Use a personal access token (your user, scope `api`) if you have no project
token. A merge request you open counts as a human action, which is what a
trigger needs.

```bash
MUTINY_GITLAB_TOKEN=<token> CI_PROJECT_ID=$PID python3 scripts/demo_mr.py --hands-off
```

Expected: it prints the merge request URL. Open it. Within a few minutes:

1. **Pipeline (red, on purpose).** The MR widget shows **Test coverage
   100.00%** (from `shop:coverage`), yet `mutiny:mr:shop` fails with
   `mutation score 47% is under the 60% this pipeline requires`.
   `mutiny:reverify` is green (`0 proven, 0 failed, 0 stale -> ok`).
   `semgrep-sast` and `secret_detection` ran on the MR pipeline.
2. **Code Quality.** The MR widget lists 10 findings; line 25 reads
   `Untested guard (permission, auth or validation code): False -> True. The
   suite passes with it applied.` and is **critical**; line 15 (`24 -> 23`, a
   module constant) is **minor**. If the widget is missing, the tier does not
   show it: film the job's `gl-code-quality.json` artifact instead.
3. **The Duo session.** **AI** > **Sessions** shows a running session for the
   flow. Copy its URL. In it: `hunt` runs `python3 -m mutiny ...` and posts an
   MR note with the score and the survivor table; `repair` writes
   `examples/shop/tests/test_mutiny_*.py` files and runs
   `python3 -m mutiny verify` until it prints `"proven": true`; `publish`
   commits them with a message starting `mutiny: ` and posts the evidence note.
4. **The second pipeline (green).** On the `mutiny:` commit:
   `mutiny:reverify` prints `N proven, 0 failed, 0 stale -> ok` (this is the
   pipeline re-proving Duo's tests; film this log), `mutiny:mr:shop` scores
   at least 60% and passes, and with the token set, `auto-merge` merges.

If the session fails at step 1 with a 404 from `get_merge_request` (forum
45499), the hunt prompt falls back to git; the session log says "used the
fallback". If it fails anywhere else, save the session URL and its last error,
and run the same prompts by mentioning the flow's service account on the MR
(`@ai-mutiny-... run mutiny on this merge request`).

Save for the submission: the MR URL, both pipeline URLs, the
`mutiny:reverify` job URL, the session URL.

## 7. Package (5 minutes)

```bash
git tag v0.2.0 && git push gitlab v0.2.0
```

Expected: a tag pipeline with `wheel` uploading to **Deploy** > **Package
registry** (`mutiny 0.2.0`, PyPI). The `catalog-sync` job in the same
pipeline needs a `CATALOG_SYNC_TOKEN` variable (Maintainer token, `api`); with
no token it fails. That is fine for the package; if you want the tag pipeline
green, set the variable first or skip the tag and select "Package" only if it
went green.

## 8. Schedule (optional, Maintainer or main-branch merge rights)

**Build** > **Pipeline schedules** > **New schedule**: description
`mutiny daily`, interval `0 6 * * *`, target `main`. **Save**, then **Run
pipeline schedule** (play button).

Expected: `mutiny:main` runs on the whole shop; with the token set, `plan:issue`
opens an issue titled `mutiny: N untested change(s), score X%`.

## 9. Google Cloud (optional, +0.2; about 2 hours)

Follow `deploy/gcp/README.md`:

```bash
gcloud auth login
GCP_PROJECT=<project> GITLAB_GROUP_ID=<top-level group id> GITLAB_PROJECT_ID=$PID deploy/gcp/setup.sh
```

Add the six variables it prints (**Settings** > **CI/CD** > **Variables**),
then re-run the main pipeline. Expected: `deploy:board` prints the Cloud Run
URL, **Operate** > **Environments** shows `production` with that URL,
`monitor:board` prints `board up, 1 point(s), latest score ...`. Paste the
URL into the submission ("Live URL"). It must stay up until 16 Nov.

If variables are not allowed: run `deploy/gcp/deploy.sh` by hand from your
laptop and say so in the submission; Release is then "by hand", not CI.

## 10. Measure, fill in, film, submit

1. Fill in every "PENDING" link in the evidence table in
   `docs/SUBMISSION-GITLAB.md`. Select on the Devpost form only the stages
   whose row has a link.
2. Original project URL (Path B, required): make the original public (your
   call; see the task REPORT), then paste it.
3. Record the video from the script in `docs/SUBMISSION-GITLAB.md`, your own
   voice, under 2:55, no third-party music or logos; upload to YouTube
   (public or unlisted).
4. Submit on Devpost by 26 Oct. Opt in to the Environmental prize and paste
   the carbon section.
5. Then freeze: no pushes, no edits, no new pipelines until 16 Nov.
