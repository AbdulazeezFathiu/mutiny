# Submission: GitLab "Life After Code" (Transcend), Path B

Deadline **27 Oct 2026, 13:00 UTC** (Devpost rules §1). Judging 28 Oct to 14
Nov; the deployment must stay live until about 16 Nov. **Do not change the
repository or video after submitting**: the FAQ says changes during judging
put eligibility at risk.

Targets: **Best Hands-off (Path B), $5k**, plus one special prize. Each project
can win one Path prize and one special. **Most Environmentally Impactful** (opt
in; carbon section below) is the better special for this entry: diff scoping
is a real, measured lever. **Most Stages Covered** is judged on "the most
creative way" and per-stage evidence, so claim only the stages whose row in
the evidence table below has a link.

Two rules decide eligibility and the category (official rules, read 14 Oct;
details in `docs/GITLAB-RUNBOOK.md`):

- **Path B requires a live deployment** that is public and stays up until
  about 16 Nov. The shop service on Google Cloud Run is that deployment
  (runbook step 9); without it the entry is ineligible. Being on Google Cloud
  also earns the up-to-0.2 bonus.
- **Hands-off is "a full loop from code to production with no human in the
  middle".** The loop here ends in production: a merge that passes mutiny's
  checks ships the shop to Cloud Run. Enter **Hands-off** only if the filmed
  run shows the auto-merge and the production deploy with no human step
  (runbook step 6, part 5). Otherwise enter **Supervised** and replace
  "hands-off" in this copy with "the human approves the merge".

Five equal criteria: Technological Implementation, Design, Potential Impact,
Innovation, Presentation ("does the video clearly demonstrate the automation
running end to end?").

Status words used below: **PENDING-<step>** means the claim needs that step of
`docs/GITLAB-RUNBOOK.md` to have run; fill in the link, or delete the claim,
before submitting. Everything not marked has run (locally) and is evidenced in
the repository.

| marker | what resolves it | where |
|---|---|---|
| PENDING-6 | the first Duo flow session and the demo MR's two pipelines (part 5: the merge reaching production) | runbook step 6 |
| PENDING-7 | the tag pipeline publishing the wheel | runbook step 7 |
| PENDING-8 | the scheduled pipeline's issue | runbook step 8 |
| PENDING-9 | the Cloud Run deploy of the shop and the board (Path B's required URL) | runbook step 9 |
| PENDING-original | the original project made public, its URL pasted | runbook step 10.2 |
| PENDING-energy | the energy numbers re-run on your own machine | `docs/CARBON.md`, "Re-run on your own machine" |
| PENDING-library | the python-slugify MR and session URLs (optional beat) | `docs/REAL-LIBRARY.md`, "On GitLab" |

---

## Project name

mutiny: prove your tests can fail

## Elevator pitch (200 characters)

Your pipeline is green. A GitLab Duo flow breaks the merge request on purpose,
writes the test for every bug the suite missed, and commits only tests it has
proven to catch them.

## Text description

### The problem

Coding agents write most of the tests in a merge request now, and those tests
pass. Passing is not the same as testing. A test that only checks a return
type, or that never reaches the branch that matters, is green forever and
catches nothing. Coverage cannot see this: the line ran. Reviewers cannot see
it either, because nothing is red.

The demo merge request adds an order-cancellation rule with 12 passing tests
at 100% line coverage. Change one word in its permission check, line 25,
`return False` to `return True`, and every test still passes. Any customer can
now cancel anyone's order.

### What mutiny does on every merge request

1. **Breaks what the merge request changed, on purpose.** Mutiny mutates the
   functions the diff touched (flipped conditions, shifted boundaries, dropped
   return values, changed constants) and runs the suite against each mutant in
   a fresh copy of the repository. A mutant the suite still passes is a
   *survivor*: a concrete bug you could merge today with a green pipeline.
   Every survivor is re-run before it is reported, so a flaky suite cannot
   invent findings. On the demo merge request: 19 mutants, 10 survivors,
   score 47%, under the 60% gate.
2. **Shows them where reviewers look.** Survivors are written as a GitLab Code
   Quality report, on the exact line they changed. Survivors in a function
   whose name says it guards something (`can_`, `auth`, `token`,
   `permission`, `validat`, ...) are marked critical: a name heuristic.
3. **Writes the missing tests with GitLab Duo.** A three-agent GitLab Duo Agent
   Platform flow (hunt, repair, publish) starts when a merge request is
   opened. The repair agent writes a test per survivor, guard code first.
   (Defined and validated; its first run on GitLab.com is PENDING-6.)
4. **Proves every test before anyone reviews it.** `mutiny verify` runs each
   draft against the code as written (it must pass) and against the mutant (it
   must fail), twice each, in fresh copies, and the whole suite must stay green.
   Drafts that read the source file instead of calling the code are rejected
   without running. Unproven drafts are deleted, never committed.
5. **Proves them again in the pipeline.** The flow's publish step is a model
   too, so the pipeline does not take its word: the `mutiny:reverify` job
   rebuilds the mutant named in each committed test's header and runs the same
   proof. One unproven test fails the pipeline, and a failed pipeline never
   auto-merges.
6. **Ships the evidence.** The proven tests are committed to the merge request
   branch with a note showing, per test, the change the suite missed and the
   test's failing output on it. The pipeline re-runs, the score rises, and the
   score gate clears. With the `mutiny:hands-off` label the merge request
   auto-merges. Survivors no test could kill become an issue for a human,
   labelled as possibly equivalent, instead of being hidden. (Commit, note,
   gate and auto-merge on GitLab.com: PENDING-6; the loop itself is measured
   locally, below.)
7. **Ships to production, and watches it** (PENDING-9). The merge starts a
   pipeline on main that checks again before it ships: `mutiny:release-gate`
   mutation tests what the merge changed against the same score policy, and
   `mutiny:reverify` re-proves every agent-committed test. Only then does
   `deploy:shop` deploy the shop service to Google Cloud Run as the
   `production` environment: a new revision with no traffic, smoke tested
   ("a customer may NOT cancel someone else's order"), then given the traffic.
   A revision that fails the smoke test never serves a request. The same smoke
   test runs after every deploy and daily. Main also deploys the mutiny board
   (score, proven tests and their evidence, score per pipeline, a badge), and
   a scheduled pipeline files an issue when the score falls.

The model drafts. Mutiny decides, twice: once before the commit and once in
the pipeline. That is what makes hands-off safe.

Measured on the demo merge request (13 Oct 2026, `mutiny repair` with
Gemma 4 E2B on a CPU standing in for Duo, on a borrowed machine no longer
available; the GitLab run replaces this as the evidence): 4 proven tests killed 9 of the 10
survivors, line 25's test on the first draft; the score went from 47% to 95%
and the gate cleared; `mutiny reverify` re-proved all 4. Evidence:
`docs/demo/cancel/`. The same loop through the Duo flow on GitLab.com is
PENDING-6.

### How it uses GitLab Duo Agent Platform

- **Custom flow** `flows/mutiny.yml`: three `AgentComponent`s chained by
  routers. `hunt` uses `get_merge_request`, `list_merge_request_diffs`,
  `run_command` and `create_merge_request_note`, and falls back to git if
  `get_merge_request` returns 404; `repair` uses `create_file_with_contents`,
  `edit_file`, `grep` and `run_command` (to call `mutiny verify`); `publish`
  uses `create_commit`, `create_merge_request_note` and `create_issue`.
  Started by flow triggers set in **AI** > **Triggers** (merge request created,
  assign reviewer, mention). The flow session itself: PENDING-6.
- **Custom agent** `agents/mutiny-explainer.yml` for Duo Chat on a merge
  request: reads the MR, its diff, the code and the mutiny job's log (web UI
  tools only), ranks survivors, and refuses to claim a test kills a mutant
  without `mutiny verify`.
- **Execution environment** `.gitlab/duo/agent-config.yml` (installs mutiny
  and pytest for the flow); **rules** `AGENTS.md` (read by the flow through
  `context:inputs.user_rule`); **Code Review flow instructions**
  `.gitlab/duo/mr-review-instructions.yaml`; an agent **skill**
  `skills/mutiny/SKILL.md`, passed to the flow through
  `context:inputs.workspace_agent_skills` (skills need Premium or Ultimate).
- The flow and agent pass GitLab's AI Catalog validator
  (`components/ai-catalog@0.0.32`, schemas identical to gitlab-org/gitlab
  master on 13 Oct 2026), which the pipeline runs on every pipeline through the
  same CI component.

### DevSecOps stages, with evidence

One link per stage, filled in from the runbook. Select on the form only the
stages that have a link.

| stage | what proves it | evidence | status |
|---|---|---|---|
| Plan | scheduled pipeline's `plan:issue` opens "mutiny: N untested change(s)" | issue URL | PENDING-8 (needs token + schedule) |
| Create | Duo flow session writes and commits proven tests (`mutiny:` commit) | session URL, commit URL | PENDING-6 |
| Verify | `mutiny:mr:shop` on the MR diff fails the gate at 47%, Code Quality on line 25 | job URL, MR URL | PENDING-6 |
| Package | tag pipeline publishes the wheel to the package registry | package URL | PENDING-7 |
| Secure | `semgrep-sast` and `secret_detection` run in the MR pipeline (`AST_ENABLE_MR_PIPELINES`) | two job URLs | PENDING-6 |
| Release | `deploy:shop` ships the merge to Cloud Run as `production` after `mutiny:release-gate` and `mutiny:reverify` pass; traffic moves only after the smoke test | environment URL, job URL | PENDING-9 (GCP), then PENDING-6 part 5 |
| Configure | the flow's runtime as code (`.gitlab/duo/agent-config.yml`, its setup in the session log); WIF set up as code (`deploy/gcp/setup.sh`) | session log line, file links | PENDING-6; WIF PENDING-9 |
| Monitor | `monitor:shop` smoke tests production's permission rules after each deploy and daily; `monitor:board` keeps the score history | job URLs | PENDING-9 (GCP) |
| Govern | `mutiny:reverify` re-proves Duo's tests; the score gate goes red to green; `validate-items` checks the flow | three job URLs | PENDING-6 |

GCP is not optional for Path B (see the top of this file). Without a schedule
and token, drop Plan.

### Google Cloud

Production is the shop service on **Cloud Run**, deployed from GitLab CI with
**Workload Identity Federation** (no service account key exists anywhere),
next to the mutiny board. Deploy code: `examples/shop/Dockerfile`,
`deploy/gcp/` (`setup.sh` one-time infra, `wif-login.sh`, `deploy-shop.sh`
no-traffic deploy, smoke test, promote; `smoke_shop.py`; `stage.sh` and
`deploy.sh` for the board). The service, the smoke test (including that it
rejects a revision with line 25 flipped) and the pipeline wiring are tested
locally (`tests/test_shop_service.py`); nothing has been deployed yet. On
GitLab, Duo writes the tests; Gemma 4 on a CPU is for local and self-hosted
runs, and the pipeline does not call it.

Deployed project URL (Path B, required): **PENDING-9** (the shop's
`production` URL). Board: **PENDING-9**.

### What is new since 5 October (Path B)

The original project, mutiny's mutation engine (MIT, first commit 14 Sep
2026, last commit 17 Sep 2026, branch `master`), is at **PENDING-original
(make it public, then paste its URL)**. It found survivors and reported them;
it wrote no code and had no CI integration. Everything below was built in the
submission period, on 13 and 14 Oct 2026 (branch `first-place`):

- the repair agent (`mutiny/repair.py`): draft, verify, feedback loop, sweep
- `mutiny verify`, the proof any agent's test must pass, and `mutiny reverify`,
  the same proof in the pipeline
- merge request publishing through the GitLab and GitHub APIs
  (`mutiny/publish.py`), diff-scoped runs (`mutiny/scope.py`), the Code
  Quality report, guard tagging, badge, history and issues (`mutiny/gitlab.py`)
- the GitLab Duo flow, agent, agent-config, rules and skill
- `.gitlab-ci.yml` and the whole pipeline
- the shop as a deployed service, the release gate, the no-traffic deploy
  with a smoke test before promotion, and the Cloud Run board
- the demo target `examples/shop` and the demo merge request
- the Gemma 4 study (`research/`, `docs/paper/`)

### Prior art, and what is new

Google showed diff-scoped mutation testing at code review (Petrović et al.,
IEEE TSE 2021). Meta's ACH showed that LLMs can write tests that kill
mutants, and only shows engineers tests that build, pass consistently and
catch the fault (Foster et al., arXiv 2501.12862; 73% accepted); its
successor JiTTest generates such tests at code-change time (arXiv 2601.22832,
FSE 2026 industry track). Mutahunter is the open-source LLM mutation tester
(AGPL-3.0; it does not write tests). Mutiny brings both ideas to any GitLab
merge request as a Duo flow that commits by itself, and adds one thing their
in-house pipelines did not need: **when the test is committed by another
agent, CI re-proves it from the mutant it carries** (`mutiny:reverify`), so
no model's word reaches the main branch or production. It makes no model
judgement about equivalence: unkillable survivors go to a human. Links and
quotes: README, "Prior art, and what is new here".

### Impact

For maintainers merging code and tests written by coding agents: the review
question "do these tests test anything?" gets an executed answer on every
merge request, at the line, with the fix attached. Measured on real
libraries with good suites (python-slugify 84%, semver 79%, tabulate 82%,
inflection 91%; 3,004 mutants, zero flaky verdicts): even good suites let real
changes through. And agent-written tests need the check: in our study, on
survivors a test can catch (proven by an equivalence audit), 73% to 86% of
the green tests a small model wrote caught nothing. Mutiny merged none of
them.

### Challenges

- Making verdicts trustworthy: reused working copies produced wrong verdicts in
  both directions because CPython reuses a stale `.pyc` when a mutation keeps
  the file's size and mtime. Every mutant now runs in a fresh copy.
- A small model writes tests that pass and test nothing. Measured (Gemma 4
  E2B, 157 runs over four libraries, `docs/paper/RESULTS.md`): an
  equivalence audit found 6 of the 32 survivors equivalent and proved a
  killing test for the rest; on those 26, 66 of 77 green drafts caught
  nothing (86% [72%, 97%]); on the 16 catchable through ordinary calls in the
  default configuration, 30 of 41 (73% [48%, 92%]). A green test is not
  evidence. The verifier exists because of that.
- Hands-off without a human checking the model, when the model also does the
  committing: solved by making acceptance executable twice, in the agent loop
  and again in the pipeline.

### Built with

GitLab Duo Agent Platform (custom flow, custom agent, AI Catalog), GitLab
CI/CD, GitLab Code Quality, GitLab SAST and Secret Detection, GitLab package
registry, Google Cloud Run, Workload Identity Federation, Gemma 4, Python.

### Environmental impact (opt in)

Method: Software Carbon Intensity, SCI = (E x I) + M per R, with R = one
merge request. Measured on python-tabulate's own suite (1,777 mutants) on a
borrowed shared machine (Ryzen 9 9900X) that is no longer available, so
**re-run on your own machine before submitting and paste those numbers
instead** (`docs/CARBON.md`, "Re-run on your own machine"; the scoped run takes
seconds). PENDING-energy. Script and raw output in the repository
(`research/energy.py`, `docs/energy/`, `docs/CARBON.md`):

- **Diff scoping, measured: 518x less CPU time.** Mutation-testing the whole
  package took 5,541 CPU-seconds; a merge request touching one median function
  (6 mutants) took 10.7. Energy is estimated from that CPU time at 5 W per busy
  hardware thread (TDP / threads), because the machine's energy counters need
  root; the ratio is measured. SCI at 150 gCO2e/kWh (an assumption for
  europe-west1): about 1.2 g CO2e for the whole package, about 0.002 g for the
  scoped merge request.
- **Measuring it found a bug, now fixed.** The first scoped run took 130
  CPU-seconds, about 120 of them spent building every mutant in the file and
  discarding all but six. The scope is now applied before mutants are built.
- **Kill-first ordering.** Runs stop at the first failing test (`-x`), and
  killed mutants are not re-run; only survivors are confirmed.
- **Sweep.** One proven test is tried on the other survivors before the model
  is asked again. On the demo merge request, 5 of 9 kills came from the sweep:
  4 tests and 4 model conversations killed 9 survivors.
- **The model is the big cost, and it is bounded.** A local Gemma 4 E2B repair
  of the demo merge request used about 5,100 CPU-seconds (about 7.1 Wh
  estimated), as much as mutation-testing all of tabulate; `--max-repairs`
  caps it per merge request, and on GitLab the Duo flow does this step.
- Embodied carbon M is omitted; it scales with the same machine time.

---

## Demo video (under 3:00). Hero inside the first 20 seconds.

Film from the real run of `docs/GITLAB-RUNBOOK.md` step 6. Read every number
off the screen of that run; the numbers below are what the local rehearsal
gives and what the run should show.

**0:00 to 0:20. The hero.** GitLab merge request "Add order cancellation
rules". The pipeline widget: tests green, **test coverage 100%** (the
`shop:coverage` job), and `mutiny:mr:shop` red. Cut to the Code Quality
finding on line 25: *Untested guard: `False -> True`. The suite passes with it
applied.* Voice: "This merge request has twelve passing tests and 100%
coverage. Mutiny flipped one word in its permission check, so any customer can
cancel anyone's order, and every test still passed. The gate says no."

**0:20 to 0:50. Duo writes the fix.** The Duo flow session (**AI** >
**Sessions**): hunt posts the survivors note; repair writes
`test_mutiny_refunds...`; `mutiny verify` prints `"proven": true`. Voice: "A
GitLab Duo flow writes the missing tests, and mutiny runs each one against the
real code and the broken one. Only tests that pass on one and fail on the
other are kept."

**0:50 to 1:15. The pipeline checks Duo.** The `mutiny:` commit; the new
pipeline; the `mutiny:reverify` log: `N proven, 0 failed`; the score above
60%, the gate green; auto-merge. Voice: "Duo's commit is not trusted either.
The pipeline rebuilds every mutant and proves every test again. No human
checked the model's work. The proof did, twice."

**1:15 to 1:45. It ships.** The merge's pipeline on main: release gate,
`deploy:shop` ("smoke test passed", "promoted ... to 100% of traffic"), then
in a terminal `curl $SHOP/version` showing the merge commit and the new
`cancel` rule, and the cancel call for someone else's order answering
`"allowed": false`. Voice: "Nobody touched it after the merge request was
opened. It is live, and production still says no." Then the pipeline graph:
SAST and secret detection on the merge request. Name on screen only the
stages that ran.

**1:45 to 2:15. Why trust it.** In a terminal: replace a proven test with one
that cannot tell the versions apart, run `mutiny reverify`: `failed`. An
unkillable survivor going to a human as possibly equivalent. One line on
prior art: "Google and Meta showed this works inside their own walls. Mutiny
brings it to every GitLab merge request, and because another agent commits
the test, the pipeline proves it again."

**2:15 to 2:45. Who it is for.** "If agents write your code and your tests, the
tests need an adversary." Real library numbers. "In our study, on bugs a
test can catch, about three in four of the green tests a small model wrote
caught nothing." Diff scoping: the measured energy saving.

**2:45 to 2:58.** Close on the green pipeline: "Your pipeline is green. Now it
means something."

Record with a real person's voice (Subomi), not TTS. No third-party music or
logos.

---

## Before submitting (Subomi)

Follow `docs/GITLAB-RUNBOOK.md` in order. Then:

- [ ] Every PENDING in this file replaced with a link, or the claim deleted
- [ ] Original project public, URL pasted (Path B requires it)
- [ ] Video under 3:00, **public** on YouTube (the rules say "publicly visible")
- [ ] Deployed shop URL pasted and answering; GCP billing left on until 16 Nov
- [ ] Environmental prize opted in on the form; carbon section pasted
- [ ] Stages selected on the form = rows with a link (they "will be validated")
- [ ] Submitted by 26 Oct; then freeze until 16 Nov
