# Submission: GitLab "Life After Code" (Transcend), Path B

Deadline **27 Oct 2026, 13:00 UTC** (Devpost is binding; the contributor page
says 14:00). Judging 28 Oct to 14 Nov; the deployment must stay live until about
16 Nov. **Do not change the repository or video after submitting**: the FAQ
says changes during judging put eligibility at risk.

Targets: **Best Hands-off (Path B), $5k**, plus one special prize: **Most
Stages Covered** (9 of 9 touched) or **Most Environmentally Impactful** (opt
in; carbon section below). Google Cloud bonus +0.2.

Five equal criteria: Technological Implementation, Design, Potential Impact,
Innovation, Presentation ("does the video clearly demonstrate the automation
running end to end?").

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

In the demo project, a refund module has eight tests, all passing, at 100% line
coverage. Change one word in its permission check, `return False` to
`return True`, and every test still passes. Any customer can now refund any
order.

### What mutiny does on every merge request

1. **Breaks what the merge request changed, on purpose.** Mutiny mutates the
   functions the diff touched (flipped conditions, shifted boundaries, dropped
   return values, changed constants) and runs the suite against each mutant in
   a fresh copy of the repository. A mutant the suite still passes is a
   *survivor*: a concrete bug you could merge today with a green pipeline.
   Every survivor is re-run before it is reported, so a flaky suite cannot
   invent findings.
2. **Shows them where reviewers look.** Survivors land in the merge request's
   Code Quality widget on the exact line they changed. Survivors inside
   permission, authentication or validation code are critical.
3. **Writes the missing tests with GitLab Duo.** A three-agent GitLab Duo Agent
   Platform flow (hunt, repair, publish) triggers when a merge request is
   opened. The repair agent writes a test per survivor, guard code first.
4. **Proves every test before anyone reviews it.** `mutiny verify` runs each
   draft against the code as written (it must pass) and against the mutant (it
   must fail), twice each, in fresh copies, and the whole suite must stay green.
   Drafts that read the source file instead of calling the code are rejected
   without running. Unproven drafts are deleted, never committed.
5. **Ships the evidence.** The proven tests are committed to the merge request
   branch with a note showing, per test, the change the suite missed and the
   test's failing output on it. The pipeline re-runs, the score rises, and the
   score policy gate clears. With the `mutiny:hands-off` label the merge
   request auto-merges. Survivors no test could kill become an issue for a
   human, labelled as possibly equivalent, instead of being hidden.
6. **Deploys and watches.** Main deploys the mutiny board to Google Cloud Run
   (score, survivors, proven tests with their evidence, score per pipeline, a
   README badge), tracked as the `production` environment and smoke tested
   after every deploy. A scheduled pipeline files an issue when the score falls.

The model drafts. Mutiny decides. That is what makes hands-off safe: nothing
is merged on a model's word.

### How it uses GitLab Duo Agent Platform

- **Custom flow** `flows/mutiny.yml`: three `AgentComponent`s chained by
  routers. `hunt` uses `get_merge_request`, `list_merge_request_diffs`,
  `run_command` and `create_merge_request_note`; `repair` uses
  `create_file_with_contents`, `edit_file`, `grep` and `run_command` (to call
  `mutiny verify`); `publish` uses `create_commit`, `create_merge_request_note`
  and `create_issue`. Triggers: merge request created, assign reviewer,
  mention.
- **Custom agent** `agents/mutiny-explainer.yml` for Duo Chat: explains a
  report, ranks survivors, and refuses to claim a test kills a mutant without
  `mutiny verify`.
- **Execution environment** `.gitlab/duo/agent-config.yml`; **rules**
  `AGENTS.md` (read by the flow through `context:inputs.user_rule`);
  **Code Review flow instructions** `.gitlab/duo/mr-review-instructions.yaml`;
  an agent **skill** `skills/mutiny/SKILL.md`.
- The flow and agent are validated against the AI Catalog schemas in every
  pipeline and published to the AI Catalog on tags, through the
  `components/ai-catalog` CI component.

### DevSecOps stages covered

| stage | how |
|---|---|
| Plan | scheduled runs file an issue for unkillable survivors and a falling score |
| Create | Duo flow (or the CI repair job) writes and commits proven tests |
| Verify | suites, then mutiny on the MR diff; Code Quality report |
| Package | wheel built on main, published to the GitLab PyPI registry on tags |
| Secure | SAST and secret detection; untested guard code reported critical |
| Release | Cloud Run deploy from main, `production` environment |
| Configure | Workload Identity Federation GitLab to GCP, setup as code in `deploy/gcp` |
| Monitor | post-deploy smoke test, score history and badge on the board |
| Govern | `--fail-under` score policy gates merges; flow/agent schema validation |

### Google Cloud

The board runs on **Cloud Run**, deployed from GitLab CI with **Workload
Identity Federation** (no service account key exists anywhere). Deploy code:
`deploy/gcp/` (`setup.sh` one-time infra, `wif-login.sh`, `stage.sh`,
`deploy.sh`). Optional: `deploy/gcp/model` serves **Gemma 4** on Cloud Run
(CPU, private, identity-token authenticated) for the CI repair job.

Live URL: **(paste after first deploy)**

### What is new since 5 October (Path B)

The original project, mutiny's mutation engine (MIT, first commit 14 Sep
2026), is at **(paste the public URL of the original repository)**. It found
survivors and reported them; it wrote no code and had no CI integration.
Everything below was built in the submission period (branch `first-place`,
from 13 Oct 2026):

- the repair agent (`mutiny/repair.py`): draft, verify, feedback loop, sweep
- `mutiny verify`, the proof any agent's test must pass
- merge request publishing through the GitLab and GitHub APIs
  (`mutiny/publish.py`), diff-scoped runs (`mutiny/scope.py`), the Code
  Quality report, guard tagging, badge, history and issues (`mutiny/gitlab.py`)
- the GitLab Duo flow, agent, agent-config, rules and skill
- `.gitlab-ci.yml` and the whole pipeline
- the Cloud Run board and the GCP deployment
- the demo target `examples/shop`

### How it differs from Meta's ACH

Meta's ACH (Foster et al., arXiv 2501.12862, 2025) generates mutants and
killing tests with Llama 3.1 70B inside Meta, and engineers accepted 73% of its
tests. Mutiny is the open, merge-request-shaped version of that idea with a
different trust model: it mutates exactly what each merge request changed,
runs on any GitLab project, uses the GitLab Duo agent or a 2B Gemma 4 on a CPU
as the writer, makes no model judgement about equivalence (unkillable
survivors go to a human), and attaches executed proof to every test before a
reviewer sees it.

### Impact

For maintainers merging code and tests written by coding agents: the review
question "do these tests test anything?" gets an executed answer on every
merge request, at the line, with the fix attached. Measured on real
libraries with good suites (python-slugify 84%, semver 79%, tabulate 82%,
inflection 91%; 3,004 mutants, zero flaky verdicts): even good suites let real
changes through. And agent-written tests need the check most: 88% of the
green tests a small model wrote in our study caught nothing.

### Challenges

- Making verdicts trustworthy: reused working copies produced wrong verdicts in
  both directions because CPython reuses a stale `.pyc` when a mutation keeps
  the file's size and mtime. Every mutant now runs in a fresh copy.
- A small model writes tests that pass and test nothing. Measured: of the
  tests Gemma 4 E2B wrote that passed on the real code, 88% did not catch the
  bug they were written for (157 runs over four libraries, `docs/paper`). The
  verifier exists because of that number.
- Hands-off without a human checking the model: solved by making acceptance
  executable, not reviewable.

### Built with

GitLab Duo Agent Platform (custom flow, custom agent, AI Catalog), GitLab
CI/CD, GitLab Code Quality, GitLab SAST and Secret Detection, GitLab package
registry, Google Cloud Run, Workload Identity Federation, Gemma 4, Python.

### Environmental impact (opt in)

Method: Software Carbon Intensity, SCI = (E x I) + M per R, with R = one merge
request. The functional unit cost is dominated by suite runs, one per mutant.

- **Diff scoping** mutates only the functions a merge request touched. Measured
  on tabulate: the whole module has 1,678 mutants; a median function has 6, so
  a one-function merge request runs **280x fewer** suites (45x at the 90th
  percentile). Estimated SCI: about 2 g CO2e for a whole-package run, about
  0.007 g for a median scoped run (assumptions and arithmetic in
  `docs/CARBON.md`).
- **Kill-first ordering.** Runs stop at the first failing test (`-x`), and
  killed mutants are not re-run; only survivors are confirmed.
- **Sweep.** One proven test is tried on the other survivors in its file before
  the model is asked again (in the demo, one test killed five survivors).
- **Small model on CPU.** The repair agent runs on a 2B-class model with no
  GPU; seconds and tokens per episode are measured in `docs/paper/RESULTS.md`.
- E from measured CPU-seconds x 7 W per busy core (stated assumption); I =
  150 gCO2e/kWh for europe-west1 (stated assumption; replace with the hour's
  Electricity Maps figure).

---

## Demo video (under 3:00). Hero inside the first 20 seconds.

**0:00 to 0:20. The hero.** GitLab merge request "Add refund rules". Pipeline
green, coverage 100%. Cut straight to the Code Quality widget on the diff:
*Critical: untested guard, `False -> True` in `can_refund`. The suite passes
with it applied.* Voice: "This merge request is green, with 100% coverage.
Mutiny just flipped one word in its refund check, so any customer can refund
any order, and every test still passed."

**0:20 to 0:50. Duo writes the fix.** The Duo flow session: hunt posts the
survivors note; repair writes `test_mutiny_refunds...`; `mutiny verify` prints
`"proven": true`, passes on the code, fails on the flip. Voice: "A GitLab Duo
flow writes the missing test, and mutiny runs it against the real code and the
broken one. Only tests that pass on one and fail on the other survive."

**0:50 to 1:15. It lands.** The `mutiny:` commit on the branch, the evidence
note on the MR, the new pipeline: score up, policy gate passes, auto-merge.
Voice: "No human checked the model's work. The proof did."

**1:15 to 1:45. The lifecycle.** Pipeline graph; the Cloud Run board with the
score per pipeline and the proven tests; the scheduled issue listing what no
test could kill. Name the stages on screen.

**1:45 to 2:15. Why trust it.** A rejected draft that read the source file. An
unkillable survivor going to a human as possibly equivalent. One line on ACH:
"Meta proved this works with a 70B model inside Meta. Mutiny brings it to
every GitLab merge request, and proves each test before you see it."

**2:15 to 2:45. Who it is for.** "If agents write your code and your tests, the
tests need an adversary." Real library numbers. Gemma 4 on a CPU: private.

**2:45 to 2:58.** Close on the green pipeline: "Your pipeline is green. Now it
means something."

Record with a real person's voice (Subomi), not TTS.

---

## Before submitting (Subomi)

- [ ] GitLab contributor onboarding (about 24 business hours): see REPORT.md
- [ ] Push this repo to the provisioned GitLab project; MIT visible; pipelines run
- [ ] `MUTINY_GITLAB_TOKEN`, flow + agent created, triggers set (docs/GITLAB.md)
- [ ] GCP project, `deploy/gcp/setup.sh`, variables, first deploy, paste URL
- [ ] Original project URL public (the GitHub repo is private today)
- [ ] Demo merge request run end to end at least twice, for pipeline history
- [ ] Video recorded, under 3:00, public or unlisted on YouTube
- [ ] Check the carbon assumptions in docs/CARBON.md; opt in to the Environmental prize on the form
- [ ] Select stages on the form (they "will be validated")
