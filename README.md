# mutiny

**Your pipeline is green. Mutiny finds the bugs your tests would let through, writes the test that catches each one, and proves it before anyone reviews it.**

```text
merge request "Add order cancellation rules"    12 tests, all passing, 100% line coverage

mutiny flips one word in the new permission check:

    def can_cancel(user, order, hours_since_purchase):
        ...
        if user.get("id") != order.get("customer_id"):
-           return False                                   # line 25
+           return True

all 12 tests still pass.  Any customer can now cancel anyone's order.
mutation score 47%, under the 60% gate: the merge request is blocked.

repair agent  ->  tests/test_mutiny_refunds_l25_c7195b.py   (Gemma 4 E2B, on a CPU, first draft, 44 s)
              passes on your code      (2 of 2 runs, fresh copy)
              FAILS on the flipped one (2 of 2 runs, fresh copy)
              full suite still green   ->  committed to the merge request, with that evidence
reverify      re-proves it from its header before anything merges
              4 proven tests kill 9 of 10 survivors: score 47% -> 95%, the gate clears
```

That is a real run with a local model, not a mock-up: the tests, every draft and the merge request description are in [docs/demo/cancel](docs/demo/cancel). `python3 scripts/demo_mr.py --local DIR` rebuilds the merge request so you can rerun it. On GitLab the same loop is a Duo flow, which has not run on GitLab.com yet (see [the status](#status-13-oct-2026)).

Coverage tells you a line ran. It cannot tell you whether anything would notice if that line were wrong. Coding agents now write most of the tests in a merge request, and those tests pass. Mutiny is the adversary that checks whether they can fail.

## How it works

1. **Break.** On every merge request, mutiny mutates the functions the diff touched: comparison boundaries, flipped conditions, dropped return values, nudged constants, and optionally the plausible wrong implementations a model proposes. Each mutant runs the suite in its own fresh copy of the repository.
2. **Find.** Every mutant the suite still passes is a *survivor*: a specific change you could merge today with a green pipeline. Survivors are re-run before they are reported, so a flaky suite cannot invent findings. They appear on the merge request diff, on the line they changed. Survivors inside a function whose name says it guards something (`can_`, `auth`, `token`, `permission`, `validat`, ...) are marked critical; a name heuristic, not an analysis.
3. **Write.** The repair agent drafts a test for each survivor, guard code first.
4. **Prove.** A draft is kept only if it passes on the code as written and fails on the mutant, twice each in a fresh copy, and the whole suite stays green with it added. A draft that reads the source file instead of calling the code is rejected without being run. A failing draft goes back to the model with the output that proves why it failed.
5. **Ship.** Proven tests are committed to the merge request, or opened as a separate one, with the evidence in the description. Survivors no proven test killed go into an issue for a human: some are *equivalent* mutants that change no behaviour (6 of 32 in the study below), and mutiny says so instead of pretending.

The model drafts. Mutiny decides. Nothing reaches a reviewer on the model's word: `mutiny repair` keeps only proven tests, and on GitLab the `mutiny:reverify` job proves every committed `test_mutiny_*.py` again, so a test an agent committed without proof fails the pipeline.

## In GitLab: a Duo Agent Platform flow

[`flows/mutiny.yml`](flows/mutiny.yml) is a three-agent **GitLab Duo** flow, started by the project's flow triggers (set in **AI** > **Triggers**: merge request created, assign reviewer, mention):

| agent | does | GitLab Duo tools |
|---|---|---|
| **hunt** | runs mutiny on the MR diff and posts the survivors as an MR note | `get_merge_request`, `run_command`, `create_merge_request_note` |
| **repair** | writes a test per survivor and runs `mutiny verify` on it until it is proven, or deletes it | `create_file_with_contents`, `edit_file`, `run_command`, `grep` |
| **publish** | commits only the proven tests to the MR branch, posts the evidence, files an issue for the rest | `create_commit`, `create_merge_request_note`, `create_issue` |

```mermaid
flowchart LR
  MR[merge request opened] --> H[hunt: mutiny on the diff]
  H -->|survivors| N1[MR note + Code Quality]
  H --> R[repair: Duo writes a test]
  R --> V{mutiny verify<br/>passes on code?<br/>fails on mutant?}
  V -->|no, with output| R
  V -->|proven| P[publish: commit to MR]
  P --> CI[pipeline re-runs: score up, gate clears]
  CI --> D[main: Cloud Run board]
  V -->|never proven| I[issue for a human]
```

Duo writes the tests and mutiny proves them. The flow's publish step is itself a model, so the pipeline does not trust it either: `mutiny:reverify` rebuilds the mutant named in each committed test's header and proves the test again (passes on the code, fails on the mutant, twice each). One unproven test fails the pipeline, and a failed pipeline never auto-merges. The pipeline ([`.gitlab-ci.yml`](.gitlab-ci.yml)) covers the rest of the lifecycle:

| stage | what happens |
|---|---|
| Plan | scheduled runs file an issue for survivors no test could kill, and flag a falling score |
| Create | the Duo flow commits proven tests to the MR (an optional CI repair job can do the same with any OpenAI-compatible model) |
| Verify | test suites, then mutiny on the MR diff, with findings in the MR's Code Quality widget |
| Package | wheel built on every main pipeline and published to the GitLab package registry on tags |
| Secure | SAST and secret detection on MR pipelines too (`AST_ENABLE_MR_PIPELINES`), plus untested guard code reported as critical |
| Release | main deploys the mutiny board to **Google Cloud Run** as the `production` environment |
| Configure | Workload Identity Federation from GitLab to Google Cloud, no stored keys ([`deploy/gcp`](deploy/gcp)); the flow's runtime as code ([`.gitlab/duo/agent-config.yml`](.gitlab/duo/agent-config.yml)) |
| Monitor | the board is smoke tested after each deploy and keeps the score per pipeline, plus a badge |
| Govern | `--fail-under` blocks merge requests below the score policy; `mutiny:reverify` re-proves every committed test; the Duo flow and agent are schema-validated in CI |

### Status (13 Oct 2026)

- **Runs today, locally:** the engine, `verify`, `reverify`, the repair agent with Gemma 4 E2B on a CPU, the demo merge request end to end (47% -> 95%), all 9 test suites. The flow and agent pass GitLab's AI Catalog validator (`components/ai-catalog@0.0.32`, whose schemas match gitlab-org/gitlab master), and `.gitlab-ci.yml` validates against GitLab's CI schema.
- **Not yet run on GitLab.com** (waiting on hackathon onboarding): the pipeline, the Duo flow session, Code Quality on a real MR, auto-merge, the schedule, the package publish. The order to switch them on is [docs/GITLAB-RUNBOOK.md](docs/GITLAB-RUNBOOK.md).
- **Not yet deployed:** the Cloud Run board (needs a Google Cloud project).

A custom Duo Chat agent ([`agents/mutiny-explainer.yml`](agents/mutiny-explainer.yml)) explains a report in plain words. [`AGENTS.md`](AGENTS.md) holds the rule every coding agent in this repository follows: a test counts only when `mutiny verify` says it is proven.

## On your machine: Gemma 4 on a CPU

The repair agent talks to any OpenAI-compatible endpoint. The default is **Gemma 4 E2B** served locally by Ollama or llama.cpp, on a CPU, with no GPU and no API key. Your source never leaves the machine.

```bash
pip install .                      # Python 3.10+, standard library only
ollama pull gemma4:e2b             # or: llama-server -m gemma-4-E2B_q4_0-it.gguf
export MUTINY_LLM_BASE_URL=http://localhost:11434/v1

mutiny path/to/repo --test "python -m pytest -q -x" --repair --pr gitlab   # dry run: writes mutiny-out/PR.md
mutiny path/to/repo --test "python -m pytest -q -x" --diff-base origin/main --fail-under 70
mutiny verify path/to/repo --findings mutiny-findings.json --mutant 3 --test-file tests/test_x.py
```

`--pr gitlab|github --live` opens the merge or pull request through the REST API (token from `MUTINY_GITLAB_TOKEN` or `MUTINY_GITHUB_TOKEN`); without `--live` it only writes what it would send. Each mutant runs in a Docker container when a daemon is available.

## Measured, not claimed

On real libraries, with their own suites, unmodified, every survivor confirmed by a second run:

| library | mutation score | mutants | survivors |
|---|---|---|---|
| python-slugify | 84% | 372 | 59 |
| semver | 79% | 510 | 108 |
| tabulate | 82% | 1,777 | 326 |
| inflection | 91% | 345 | 31 |

3,004 mutants, zero flaky verdicts. These are good suites, and the survivors are still real. Some are equivalent mutants, so the score is a floor, not a grade. On a merge request the cost is a function of the change, not the codebase: measured on tabulate, a merge request touching its median function (6 mutants) takes 10.7 CPU-seconds against 5,541 for the whole package, 518x less ([docs/CARBON.md](docs/CARBON.md)). [docs/CASE_STUDY.md](docs/CASE_STUDY.md) has the method.

**Why the proof step is not optional.** In the [Gemma 4 study](docs/paper/OUTLINE.md) (Gemma 4 E2B on a CPU, 32 real survivors in four libraries, 157 runs, every draft logged), most tests the model wrote that passed on the real code did not catch the bug they were written for. An [equivalence audit](research/equivalence.json) of every survivor no draft killed found 6 of the 32 to be equivalent (no test can catch them) and proved a killing test for the other 21. On the 26 that a test can catch, **66 of the 77 green drafts caught nothing: 86% [72%, 97%]**. Counting only the 16 a test can catch through ordinary calls in the library's default configuration: 30 of 41, 73% [48%, 92%]. The drafts called the code on input where both versions agree, or asserted nothing. A pipeline that accepts "the new test is green" would have merged them. Mutiny accepted none of them. With execution feedback the same small model produced proven tests for 15% [3%, 27%] of the catchable survivors, against 4% of all survivors from first drafts. Data and figures: [docs/paper/RESULTS.md](docs/paper/RESULTS.md).

## How this differs from Meta's ACH

Meta's ACH ([Foster et al., 2025](https://arxiv.org/abs/2501.12862)) showed that LLM-generated mutants plus LLM-generated tests that kill them work at industrial scale: engineers accepted 73% of its privacy-hardening tests. Mutiny builds on that idea and differs in where it runs and what it trusts:

| | ACH (Meta) | mutiny |
|---|---|---|
| Availability | internal to Meta (Kotlin, Android) | MIT licensed; Python; GitLab Duo flow, any CI, a laptop |
| Model | Llama 3.1 70B on Meta's infrastructure | a 2B-class Gemma 4 on a CPU, any OpenAI-compatible endpoint, or the GitLab Duo agent itself |
| Where mutants come from | an LLM, steered by a stated concern such as privacy | exhaustive deterministic operators on exactly what the merge request changed, plus optional model-written mutants |
| Equivalent mutants | an LLM judge (precision 0.79, recall 0.47 before pre-processing) | no model judgement: what no proven test kills goes to a human in an issue, labelled as possibly equivalent |
| What the reviewer gets | a test diff for human review | a test that has already passed on the original and failed on the mutant twice each in fresh copies, with that output attached; tests that read source instead of calling code are rejected before they run |

## Tests

```bash
python3 tests/test_units.py        # engine, judging, scoring (hermetic, seconds)
python3 tests/test_correctness.py  # verdicts against ground truth at 1, 2, 4, 8 workers
python3 tests/test_repair.py       # the repair loop end to end, publishing, diff scope, verify, reverify
python3 tests/test_gitlab.py       # Code Quality, guards, badge, board, the flow, the pipeline, the demo MR
python3 tests/test_semantic.py     # model-written mutants against a protocol stub
python3 tests/test_endpoint.py     # the model endpoint on its bad days
python3 tests/test_sandbox.py      # the container executor, with no daemon
python3 tests/test_report.py       # the HTML report
python3 tests/test_research.py     # the study's analysis
```

178 tests in 9 suites, standard library only. Mutiny is run against its own source, and [docs/ENGINEERING.md](docs/ENGINEERING.md) records everything that found: a `.pyc` caching bug that made reused working copies produce wrong verdicts in both directions, a suite that was quietly non-deterministic, and the equivalent mutants that cannot be killed.

## Licence

MIT. Built by Subomi Olagoke.
