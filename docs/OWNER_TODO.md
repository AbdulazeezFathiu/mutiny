# Owner to-do: GitLab "Life After Code", Path B

Deadline 27 Oct 2026, 13:00 UTC; submit by 26 Oct. Everything below needs
your accounts, your camera or your call. Step numbers are
`docs/GITLAB-RUNBOOK.md`. Tick as you go.

## Today, Tue 14 Oct: GitLab onboarding (critical path)

- [ ] Join on https://gitlab-transcend.devpost.com, then **Get started** at
      https://contributors.gitlab.com/transcend-hackathon (runbook step 1).
      Provisioning takes about 24 business hours.
- [ ] Note your role and fill in the yes/no table in step 1 (variables,
      tokens, flows, triggers, runners, schedules).
- [ ] Book office hours: **15 Oct 19:00 UTC** (and 20 Oct 10:00 UTC as
      backup). Ask the step 1.4 questions, above all: can Developer + AI set
      CI/CD variables and merge? The answer decides Hands-off vs Supervised.

## Wed 15 to Thu 16 Oct: push, then Google Cloud (Path B requires it)

- [ ] Step 2: push `first-place` to the provisioned project's `main`. Check
      the first pipeline is green and visible (pipeline history is a rule).
- [ ] Step 3: create the explainer agent (5 minutes).
- [ ] Step 4: project or personal access token as `MUTINY_GITLAB_TOKEN`.
- [ ] **Step 9, by 17 Oct:** new Google Cloud project with billing on, then

      ```bash
      gcloud auth login
      GCP_PROJECT=<project> GITLAB_GROUP_ID=<top-level group id> \
        GITLAB_PROJECT_ID=<project id> deploy/gcp/setup.sh
      ```

      Paste the six variables it prints into **Settings** > **CI/CD** >
      **Variables**, run the `main` pipeline, and check `deploy:shop` and
      `monitor:shop` pass. Save the `production` URL as `SHOP_URL` (variable)
      and into the submission. Do not turn billing off until 16 Nov.
      No variables allowed? `GCP_PROJECT=<project> SHOP_COMMIT=$(git rev-parse HEAD) deploy/gcp/deploy-shop.sh`
      from the laptop, and enter Supervised.

## By Sat 18 Oct: first Duo flow session, measured

- [ ] Step 5: create and enable the flow; trigger **Merge request created**
      only (each extra trigger can start a second billed session).
- [ ] Step 6, rehearsal (not filmed):
      `MUTINY_GITLAB_TOKEN=<token> CI_PROJECT_ID=<id> python3 scripts/demo_mr.py --hands-off`
- [ ] Write down the session's credits used: ______ (estimate 18 to 32 at a
      Sonnet-class model; runbook "Duo credits"). Over 50: change "For up to 5
      survivors" to 3 in `flows/mutiny.yml` and update the flow.
- [ ] Check part 5: the merge reaches production (`curl $SHOP/version`
      shows the merge commit and `"cancel"`).
- [ ] If the session fails: save its URL and last error, and send them to me
      to fix. If no session has completed by **20 Oct**, enter Supervised and
      describe exactly what ran.
- [ ] Revert the demo merge on `main` (Revert button, merge the revert MR)
      so the next take starts from the same shop.

## 19 to 24 Oct: three filmed runs, on three different days

Budget: 3 filmed sessions plus the 18 Oct rehearsal and up to 2 debug runs
is about 200 credits at the worst-case estimate; 500 a month is the limit.

- [ ] Filmed run 1 (e.g. Sun 19 Oct): step 6, all five parts, screen
      recorded; revert after.
- [ ] Filmed run 2 (e.g. Tue 21 Oct): same; revert after.
- [ ] Filmed run 3 (e.g. Thu 23 Oct): same. Keep this merge on `main`, so
      production shows the `cancel` rule during judging.
- [ ] Optional real-library beat (two sessions): `docs/REAL-LIBRARY.md`,
      "On GitLab". Import python-slugify, Duo writes the change, mutiny's flow
      commits the proven test.
- [ ] Step 7 (tag `v0.2.0`, package) and step 8 (schedule) if your role
      allows; otherwise leave Package and Plan off the stage list.

## 24 to 26 Oct: numbers, video, submit

- [ ] Re-run the energy numbers on your own machine, plugged in
      (`docs/CARBON.md`, "Re-run on your own machine"), and replace the
      borrowed-machine figures in the carbon section (PENDING-energy).
- [ ] Make the original project public and paste its URL (PENDING-original;
      your call: GitHub `ubmids/mutiny`, branch `master`).
- [ ] Make the GitLab project public; check MIT shows in About.
- [ ] Fill every PENDING in `docs/SUBMISSION-GITLAB.md` with a link, or delete
      the claim. Select only stages with a link.
- [ ] Record the video from the script (your voice, under 2:55, no
      third-party music), upload to YouTube as **Public**.
- [ ] Submit on Devpost by **26 Oct**; opt in to Most Environmentally
      Impactful; pick Hands-off only if run 3 shows auto-merge and deploy with
      no human step.
- [ ] Freeze: no pushes, no edits, deployment kept live until about 16 Nov.
