# Archived: submission copy for Nebius x NVIDIA (not being entered)

Kept for the record. The plan of 13 Oct 2026 dropped this event to focus on
GitLab and the Gemma 4 paper track; see docs/SUBMISSION-GITLAB.md.

# Submission copy, Nebius x NVIDIA Global AI Hackathon

Track: **Coding and Agentic Engineering**. Deadline **30 October 2026, 10:00
PDT**. Judging 1 to 15 December, winners around 11 January 2027.

Four equally weighted criteria: Technological Implementation, Design, Potential
Impact, Quality of the Idea.

## The two hard gates, and how this meets them

The rules define "runs on Nebius" as "makes a runtime call to the Token Factory
inference API, **or** is deployed/run using Nebius AI Cloud compute", and
separately require at least one NVIDIA open source model.

1. **Token Factory call**: `mutiny/semantic.py` posts to
   `https://api.studio.nebius.com/v1` for every function it mutates. That is
   the default endpoint, not a configured one.
2. **NVIDIA open source model**: `nvidia/Llama-3_3-Nemotron-Super-49B-v1` is the
   default model.
3. **AI Cloud compute**: `--docker-host` puts the mutant executor on a Nebius
   instance, so the thousand disposable filesystems a real run needs are rented
   rather than borrowed from a laptop.

Both were opt-in flags until 17 September, which meant the command in the README
ran the lesser tool. They are on by default now. That mattered for honesty
before it mattered for eligibility: a score that silently covered only the AST
half read exactly like a score that covered both.

**Pre-existing project disclosure.** Mutiny existed before the submission
period. What was built inside it: the semantic mutant path against Token
Factory in full, the container executor, the whole of the endpoint and sandbox
test suites, and the restructure that made the platform the default rather than
an option. Check the window's start date against the commit log before
submitting and state the range explicitly.

---

## Elevator pitch (200 characters)

Your tests pass. Mutiny proves they could ever fail: it breaks your source
thousands of ways on rented infrastructure and reports every change no test
noticed, with the test that would have caught it.

## Text description

Coverage tells you which lines ran. It does not tell you whether anything would
have noticed if those lines were wrong. Every team has a green badge and no idea
what it actually protects. Tests that cannot fail are not tests, they are
decoration.

Mutiny points at a repository, runs the suite to take a baseline, then breaks
the source thousands of ways in parallel and reports which mutations no test
noticed. For every survivor it shows the change on its own line in your source.

Two things separate it from classic mutation testing, and both are why it
belongs on this platform rather than on a laptop.

**Nemotron proposes the mutants an AST cannot reach.** Operator swaps give you
`<` for `<=`. They do not give you the plausible wrong implementation a tired
engineer would actually write, which is the thing your tests most need to be
able to catch. The model is a proposer and nothing else: everything it returns
is parsed, checked against the original, and discarded if it is markdown,
prose, unparseable, or identical to the source it was asked to break. A mutant
that does not change behaviour is not a gap in your tests, and counting one
would bury the findings that are real.

**Isolation is the product, and it is why this needs rented compute.** Reusing
a working directory produced verdicts that were wrong in *both* directions:
mutants reported killed that nothing catches, and mutants reported survived
that every run catches. Python decides a cached `.pyc` is still good from the
source's size and mtime, and a mutation frequently changes neither, so the
interpreter runs the previous mutant's bytecode and the verdict belongs to a
different mutant entirely. For a tool whose entire claim is that your tests are
lying to you, inventing findings is the one unrecoverable bug.

A container removes that class of bug instead of defending against it. The
filesystem is created when the container starts and destroyed when it exits, so
there is nothing to inherit, no restore step that can land in the wrong place,
and no cache that can outlive the source it was compiled from. A thousand-mutant
run wants a thousand disposable filesystems, and that is a rented machine's job.

## Where Token Factory accelerated the work

Honestly, rather than flatteringly. Token Factory is not making this faster than
a local model would; it is making it *possible* to ask a 49B model for a
plausible wrong implementation of every function in a repository without owning
the hardware to serve one. A real run asks one to two questions per function.
For a repository with 200 functions that is 200 to 400 completions in a single
run, concurrent, against a model too large to sit on the machine being tested.
That is the acceleration: the model is a per-function cost inside a loop that
already runs thousands of times, so it has to be somebody else's GPU or the tool
does not exist.

The same argument applies to AI Cloud from the other end. The executor is
embarrassingly parallel and each unit is a fresh filesystem, which is the shape
sandbox infrastructure exists for.

## Proved without spending a credit

The two halves that need an account are the two halves that would otherwise be
least trustworthy, because nobody could run them. Both are driven end to end by
local stand-ins: an OpenAI-compatible server answering from a script, and a
stand-in docker binary that reproduces 20 ground-truth verdicts on a machine
with no daemon.

That found five real defects in the Token Factory path before a single credit
was spent. The worst by a distance:

**The default model's own output format was rejected.** Nemotron emits its
reasoning in `<think>` tags before the JSON. The parser discarded the whole
answer as "not JSON", so a correctly configured Nebius account would have
produced **zero** semantic mutants and reported a complete-looking score for the
AST half alone. A first real run would have burned a full repository of
completions and reported nothing from any of them.

The other four: `content: null`, which is what the model returns when it spends
its budget thinking, raised an uncaught `AttributeError` that dropped the rest
of the file's functions while the run still printed a score as if complete; a
body shorter than its `Content-Length` did the same thing by a different route;
a 429 was treated as "the model is down" rather than retried, so a first real
run at one request per function would have produced an operator-only report that
looked finished; and a dead endpoint or rejected key was rediscovered once per
function, which for 200 functions at a 90 second timeout is five hours of
waiting for a report it could have produced immediately.

## Pointed at itself, which is the only honest way to ship this

| module | before | after |
|---|---|---|
| `mutate.py` | 89% | **99%** |
| `report.py` | 22% | **52%** |
| `semantic.py` | 58% | **67%** |
| `execute.py` | 75% | **77%** |
| `engine.py` | 73% | **76%** |
| `container.py` | no suite reached it | **53%** |

The most valuable finding was about the tool's own trustworthiness rather than
its features: **its suite was non-deterministic**, 8 to 12 mutants per module
flipping between runs. Flaky mutants are excluded from the score, so every run
was quietly scoring a subset of itself, and `mutate.py` read 99% where the
honest answer was 89%. The cause was a test whose probe marker was a fixed
string, so eight parallel copies counted each other's processes.

It also found a real defect in `mutate.py`: the annotation exclusion was only
consulted on the string branch, so `Literal[10]` was mutated and `Literal['fast']`
was not. Every number and boolean inside a type annotation was being reported to
users as a gap in their tests, and no test could ever have killed it. That is
precisely the noise `docs/CASE_STUDY.md` argues is the expensive kind.

## Pointed at libraries people actually depend on

| library | mutation score | mutants |
|---|---|---|
| python-slugify | **93%** | 209 |
| tabulate | **82%** | 1,794 |
| semver | **75%** | 534 |

2,537 mutants, zero flaky verdicts, every row reproducible with one command.
`docs/CASE_STUDY.md` has the method and, more usefully, what the survivors are
made of: three of slugify's look like textbook off-by-one findings, and a search
over 208 inputs each proves all three are equivalent. That is the honest ceiling
of the technique, and it is why the score is a floor rather than a grade.

## It found real holes in its own author's tests

Pointed at three sibling projects built in the same weeks, against suites their
author had just written and believed in, it found defects no coverage tool
reports, because in every case the line was covered.

- An **open redirector**: an OAuth `/authorize` allowlist that was never filled.
- A test named `test_scope_beats_everything` that **passed with the scope rule
  deleted entirely**, because the scoped belief in its fixture was also the most
  recent one from a member of equal authority, so recency alone gave the same
  answer. The test had never once exercised the thing it was named after.
- A pipeline at **3%**, because no test had ever imported it, hiding a
  description that could play at the wrong moment in an exported film while its
  timed track validated perfectly. The track being right and the film being
  right are two different claims and only one was being checked.
- A **real-time pacing default** that no test exercised, where the wrong value
  produces no findings at all and a perfectly healthy-looking log.

## Challenges

The hardest was the one above about itself. A mutation testing tool that is
non-deterministic is worse than useless, because the mechanism that hides the
problem is the same mechanism that makes the number look good: flaky mutants are
excluded, so an unreliable suite scores higher than an honest one. Finding it
meant pointing the tool at itself and believing the answer over the flattering
one.

The second was resisting a higher score. Roughly 70 of `report.py`'s survivors
are the page's own HTML and prose, and pinning them would have moved the number
several points and improved nothing. The score is reported as a floor for that
reason, and `docs/CASE_STUDY.md` documents the equivalent mutants rather than
quietly counting them.

## What is next

A pull request per survivor with the test that kills it, which the report
already has the material for. And a hosted runner, because the natural home for
this is a nightly job against the whole repository rather than a command
somebody remembers to type.

## Tech

Python 3.14, standard library only. Nebius Token Factory with
`nvidia/Llama-3_3-Nemotron-Super-49B-v1`. Docker, locally or on a Nebius AI
Cloud instance via `--docker-host`. 129 tests, no test framework.

## Links

- Repository: https://github.com/ubmids/mutiny
- Demo video: (paste once recorded)
- Case study: `docs/CASE_STUDY.md`

---

## Demo video, under 3 minutes

**0:00 to 0:20.** A green test suite and a coverage badge at 100%. Say: "This
suite passes. This coverage report says every line ran. Neither of them tells
you whether anything would have noticed if the code were wrong."

**0:20 to 0:50.** Run mutiny. Show the stderr lines naming Nemotron on Token
Factory and the container host. Say: "It breaks the source thousands of ways. A
model proposes the wrong implementations an AST cannot reach, and every mutant
runs in a filesystem that did not exist a moment ago and will not exist a moment
later."

**0:50 to 1:30.** The report. The score, then scroll to a survivor sitting on
its own line of source. Say: "This is a change you could ship today with a green
suite."

**1:30 to 2:10.** The sibling findings. Lead with `test_scope_beats_everything`
passing with the scope rule deleted. Say: "The line was covered the entire time.
That is the failure no coverage tool reports."

**2:10 to 2:40.** The honesty. Show the equivalent mutants in the case study and
the footer saying the score is a floor, not a grade. Then the non-determinism
finding about itself. Say: "Pointed at itself it found that its own suite was
unreliable, and an unreliable suite scores higher, because flaky mutants are
excluded. It was reporting 99 where the honest answer was 89."

**2:40 to 2:55.** Close on the survivor from shot three.

---

## Before submitting

- [ ] Nebius account, then one real run end to end against Token Factory
- [ ] `--docker-host` pointed at a real AI Cloud instance for one full run
- [ ] README states where Nemotron and Token Factory were used, which the rules
      require explicitly. Done, see "What it runs on".
- [ ] Pre-existing project disclosure, with the commit range inside the window
- [ ] Repository public with an OSS licence
- [ ] Demo video under 3 minutes, publicly visible
- [ ] Secret sweep before flipping public
- [ ] Submitted before 30 October, 10:00 PDT
