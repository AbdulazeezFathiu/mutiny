# mutiny

**Your pipeline is green. Mutiny finds the bugs your tests would let through, writes the test that catches each one, proves it, and proves it again in CI because the agent that committed it is not trusted either.**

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
| Release | a merge that passes `mutiny:release-gate` (mutiny on what the merge changed) and `mutiny:reverify` ships the shop service to **Google Cloud Run** as `production`; the new revision gets traffic only after its smoke test passes. The mutiny board deploys alongside |
| Configure | Workload Identity Federation from GitLab to Google Cloud, no stored keys ([`deploy/gcp`](deploy/gcp)); the flow's runtime as code ([`.gitlab/duo/agent-config.yml`](.gitlab/duo/agent-config.yml)) |
| Monitor | production's permission rules are smoke tested after each deploy and daily; the board keeps the score per pipeline, plus a badge |
| Govern | `--fail-under` blocks merge requests below the score policy; `mutiny:reverify` re-proves every committed test; the Duo flow and agent are schema-validated in CI |

### Status (14 Oct 2026)

- **Runs today, locally:** the engine, `verify`, `reverify`, the repair agent with Gemma 4 E2B on a CPU, the demo merge request end to end (47% -> 95%), all 9 test suites. The flow and agent pass GitLab's AI Catalog validator (`components/ai-catalog@0.0.32`, whose schemas match gitlab-org/gitlab master), and `.gitlab-ci.yml` validates against GitLab's CI schema.
- **Not yet run on GitLab.com** (waiting on hackathon onboarding): the pipeline, the Duo flow session, Code Quality on a real MR, auto-merge, the schedule, the package publish. The order to switch them on is [docs/GITLAB-RUNBOOK.md](docs/GITLAB-RUNBOOK.md).
- **Not yet deployed:** production, the shop service on Cloud Run that a merge ships to once `mutiny:release-gate` and `mutiny:reverify` pass (smoke tested on a no-traffic revision before it gets traffic), and the mutiny board. Both need a Google Cloud project; the service, the smoke test and the pipeline wiring are tested locally (`tests/test_shop_service.py`).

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

**Why the proof step is not optional.** In the [Gemma 4 study](docs/paper/OUTLINE.md) (Gemma 4 E2B on a CPU, 32 real survivors in four libraries, 157 runs, every draft logged), most tests the model wrote that passed on the real code did not catch the bug they were written for. An [equivalence audit](research/equivalence.json) of every survivor no draft killed found 6 of the 32 to be equivalent (no test can catch them) and proved a killing test for the other 21. On the 26 that a test can catch, **66 of the 77 green drafts caught nothing: 86% [72%, 97%]**. Counting only the 16 a test can catch through ordinary calls in the library's default configuration: 30 of 41, 73% [48%, 92%]. The drafts called the code on input where both versions agree, or asserted nothing. A pipeline that accepts "the new test is green" would have merged them. Mutiny accepted none of them. With execution feedback the same small model produced proven tests for 15% [3%, 27%] of the catchable survivors, against 4% of all survivors from first drafts. Data and figures: [docs/paper/RESULTS.md](docs/paper/RESULTS.md). The study, the demo repair and the energy figures were run on a borrowed shared machine that is no longer available; the data and scripts are here, and [docs/CARBON.md](docs/CARBON.md) gives the commands to re-run them on your own.

## Prior art, and what is new here

Mutiny builds on work that already showed the pieces work, and says so:

- **Diff-scoped mutation testing at code review is Google's.** Petrović,
  Ivanković, Fraser and Just, ["Practical Mutation Testing at Scale: A view
  from Google"](https://doi.org/10.1109/TSE.2021.3107634) (IEEE TSE, 2021):
  mutants on the changed, covered lines, surfaced to the reviewer.
- **LLM-written tests that kill mutants, verified before review, are Meta's.**
  ACH ([Foster et al., 2025](https://arxiv.org/abs/2501.12862)) proposes tests
  that come with "unequivocal guarantees": they build, they "pass and do so
  consistently, so they are non-flaky", and they "catch faults that no
  existing test can catch". Engineers accepted 73% of them. Its equivalence
  detector scores precision 0.79 and recall 0.47, rising to 0.95 and 0.96 with
  simple pre-processing. Meta's newer **JiTTest** ([Becker et al., FSE 2026
  industry track](https://arxiv.org/abs/2601.22832)) moves this to code-change
  time: tests generated against a diff that fail on a problematic change.
- **Open-source LLM mutation testing exists**:
  [Mutahunter](https://github.com/codeintegrity-ai/mutahunter) (AGPL-3.0) has
  an LLM write the mutants and runs your existing tests on them.
- **"Covered but not checked"** has a name: pseudo-tested methods
  (Niedermayr, Juergens and Wagner, 2016; Descartes for PIT). Mutiny's "test
  theatre" is the same idea measured on tests an agent wrote.

What mutiny adds is narrower, and it is the part those systems did not need:

1. **A GitLab Duo flow that does the work and commits by itself.** Hunt,
   repair and publish run as Duo Agent Platform agents on the merge request,
   and the proven tests land on the MR branch without a human. ACH and
   JiTTest are in-house pipelines; Mutahunter writes no tests.
2. **Proof-carrying tests, re-proven because the committer is a model.** In
   ACH the generator and the gate are one trusted system. Here the test is
   committed by another agent, so its word is not taken: each committed test
   names its mutant in a header, and the `mutiny:reverify` job rebuilds that
   mutant from the commit and proves the test again (passes on the code,
   fails on the mutant, twice each, fresh copies). One unproven test fails the
   pipeline, and nothing merges or ships.
3. **No model judges equivalence.** What no proven test kills goes to a
   human in an issue, labelled possibly equivalent.
4. **A measured theatre rate** for small-model tests on audited,
   non-equivalent survivors (above), and MIT, Python, any CI or a laptop.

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
python3 tests/test_shop_service.py # production: the shop service, its smoke test, the release gate
```

182 tests in 10 suites, standard library only. Mutiny is run against its own source, and [docs/ENGINEERING.md](docs/ENGINEERING.md) records everything that found: a `.pyc` caching bug that made reused working copies produce wrong verdicts in both directions, a suite that was quietly non-deterministic, and the equivalent mutants that cannot be killed.

## Licence

MIT. Built by Subomi Olagoke.
