# Mutiny: the engineering notebook

The product page is the [README](../README.md). This is the long account of how
the engine was made trustworthy: every defect found, how, and what the numbers
looked like before and after. It predates the repair agent and the GitLab
integration (October 2026); where it says the repair step is still to come,
that step now exists in `mutiny/repair.py`.

Coverage tells you which lines ran. It does not tell you whether anything would have noticed
if those lines were wrong. Every team has a green badge and no idea what it actually protects.
Tests that cannot fail are not tests, they are decoration.

Mutiny points at a repo, runs the suite in an isolated sandbox to take a baseline, then breaks
the source code thousands of ways in parallel and reports which tests never noticed. For every
surviving mutation it writes the test that would have caught it, and opens a pull request.

Two things separate this from classic mutation testing:

- **Semantic mutants.** Not operator swaps. The model generates the plausible wrong
  implementation a tired engineer would actually write.
- **Scale.** Thousands of isolated builds in parallel, which is what sandbox infrastructure
  exists for.

## What it runs on

Both halves that make this more than an operator swapper are on by default, and
neither is a flag anybody has to remember.

```bash
export MUTINY_LLM_API_KEY=...          # Nebius Token Factory
export DOCKER_HOST=ssh://you@<box>     # a Nebius AI Cloud instance

python3 -m mutiny <repo> --test "python3 -m pytest -q" --workers 8
```

**Nemotron proposes the mutants an AST cannot reach.** Operator swaps give you
`<` for `<=`. They do not give you the plausible wrong implementation a tired
engineer would actually write, and that is the thing your tests most need to be
able to catch. `nvidia/Llama-3_3-Nemotron-Super-49B-v1` on Token Factory is the
default model and the default endpoint. The model is a proposer and nothing
more: everything it returns is parsed, checked against the original, and
discarded if it is markdown, prose, unparseable, or identical to the source it
was asked to break.

**The mutants execute somewhere disposable, which is the actual argument.**
Reusing a working copy produced verdicts that were wrong in *both* directions,
mutants reported killed that nothing catches and mutants reported survived that
every run catches, because Python decides a cached `.pyc` is still good from
size and mtime and a mutation frequently changes neither. For a tool whose
entire claim is that your tests are lying to you, inventing findings is the one
unrecoverable bug. A container removes the class of bug instead of defending
against it: the filesystem is created when the container starts and destroyed
when it exits, so there is no previous mutant to inherit from. The isolation is
the product and the parallelism is the point, and a thousand disposable
filesystems is a rented machine's job. `--docker-host` puts them on one.

Every run says on stderr which of the two it got, because the difference is
invisible in the score and the failure worth preventing is believing you ran
the careful version when you did not. `--no-semantic` and `--no-docker` opt out,
so it still works on a laptop with no key and no daemon.

## Run it

```bash
python3 -m mutiny <repo> --test "python3 -m pytest -q" --workers 8

python3 tests/test_units.py        # hermetic, a few seconds
python3 tests/test_correctness.py  # ground truth, tens of seconds
python3 tests/test_semantic.py     # the model path, against a protocol stub
python3 tests/test_endpoint.py     # the model path on its bad days
python3 tests/test_sandbox.py      # the container path, with no daemon
python3 tests/test_report.py       # the page
```

129 tests. The Token Factory client and the container executor are both driven
end to end by local stand-ins, so the two halves that need an account are
tested without one. That is how the five defects below were found before a
single credit was spent.

Pointed at itself, which is the only honest way to ship this:

```bash
python3 -m mutiny . --test "python3 tests/test_units.py" \
  --only "mutiny/mutate.py" --workers 8
```

## Pointed at libraries people actually depend on

| library | mutation score | mutants |
|---|---|---|
| python-slugify | **93%** | 209 |
| tabulate | **82%** | 1,794 |
| semver | **75%** | 534 |

2,537 mutants, zero flaky verdicts, every row reproducible with one command.
`docs/CASE_STUDY.md` has the method and, more usefully, what the survivors turn
out to be made of: three of slugify's look like textbook off-by-one findings and
a search over 208 inputs each proves all three are equivalent. That is the
honest ceiling of the technique, and it is why the score is a floor rather than
a grade.

## It found real holes in its own author's tests

Pointed at Hearth, a project in the same sprint, against a suite its author had
just written and believed in:

```
75 runnable mutants in 1.3s
  45 killed, 30 survived
  60% of breakages were noticed.
  40% were not. Those are changes you could ship today with a green suite.
```

The findings were not noise. A belief held by someone who does not live in the
household had no test at all. Retiring an already-retired belief had none.
Asking about a setting nobody had set had none.

The best one was subtler. A test named `test_scope_beats_everything` passed with
the scope rule deleted entirely, because the scoped belief in the fixture was
also the most recent one from a member of equal authority, so recency alone
produced the same answer. The test had never exercised the thing it was named
after. That is precisely the failure no coverage tool reports, because the line
was covered the whole time.

Four tests later, and one rewritten fixture: **60% to 73%**.

## What it does

1. **Baseline.** Run the suite untouched. If it is already failing, refuse:
   survivors from a red suite mean nothing.
2. **Mutate.** One change at a time, from the AST. Comparison boundaries,
   arithmetic, boolean operators, constants, dropped return values. Docstrings
   are excluded, because blanking one is not a breakage and they otherwise swamp
   the findings.
3. **Execute.** Each mutant in an isolated copy, in parallel.
4. **Judge.** Killed, survived, or errored. A mutant that would not run says
   nothing about the tests and is excluded from the score. A suite that hangs
   counts as having failed.
5. **Report.** How much of your coverage is theatre.

## Why this belongs on sandbox infrastructure

Not for speed. For correctness.

Two bugs in the local executor produced wrong verdicts, and both came from
reusing a working directory:

- Executors were handed to threads round-robin, so two mutants could share a
  directory and one's restore landed on the other's mutant.
- Even one thread was not safe. A mutation frequently changes neither a file's
  size nor its mtime beyond the filesystem's granularity, so Python happily ran
  the *previous* mutant's cached bytecode and the verdict belonged to a
  different mutant entirely.

Against ground truth computed with a fresh copy per mutant, a reused directory
got verdicts wrong in both directions: mutants reported killed that nothing
catches, and mutants reported survived that every run catches. For a tool whose
whole claim is that your tests are lying to you, inventing findings is the one
unrecoverable bug.

A genuinely fresh, disposable environment per mutant is therefore not an
optimisation, it is the correctness requirement. That is what Token Factory
Sandboxes are, and the executor interface here is the same either way.

## Findings are confirmed before they are reported

Every apparent survivor is re-run before it is published. Survivors are the
findings and there are far fewer of them than kills, so confirming only
survivors costs little.

It matters because a flaky suite manufactures findings. A test that fails for
its own reasons on one run and not the next reports mutants as caught or missed
at random. A mutant that survives once and is killed on a re-run is not a
finding, it is evidence the suite is not deterministic, and that is reported
separately and more loudly, because it is the bigger problem.

This caught a real one. Aloud's planning suite wrote its test film to a fixed
path in `/tmp`, so eight mutants running in parallel raced on the same file. The
symptom was one mutant in ninety-six changing its verdict between runs. Aloud's
fixture is now per-process.

## The halves that need Nebius, exercised without it

Two things make this a Nebius entry rather than a classic mutation tester:
mutants a model writes, and a throwaway sandbox per mutant. They were also the
two parts that had only ever run on their happy path, which is a bad thing to
find out on the day the key arrives.

So both are now exercised against stand-ins that speak the same protocol as the
real thing. `tests/test_endpoint.py` runs the real client against a local
OpenAI-compatible server that answers from a script, and `tests/test_sandbox.py`
runs the real container executor against a docker client that builds an image by
copying a directory and runs a container by throwing one away. Neither proves
Nebius or Docker behave as documented. Both prove this code asks for the right
things and does the documented thing with every answer it can get back, which is
the half that can be wrong here.

Five defects, and every one of them would otherwise have arrived on a real key:

- **A reply with no content crashed the file.** A reasoning model that spends its
  budget thinking answers with `content` null, and a refusal answers with an
  empty string. The first reached `.strip()` on None and raised an
  `AttributeError` this module does not catch, so it left the proposer entirely
  and took every remaining function in that file with it. The run still printed
  a score, over fewer mutants than it claimed.
- **An answer that stopped halfway did the same.** A body shorter than its
  `Content-Length` raises `IncompleteRead`, which is neither an `OSError` nor a
  `ValueError`, so it escaped the same way.
- **A rate limit threw away a whole run's semantic mutants.** 429 was treated as
  the model being down. One request per function, as fast as the files can be
  read, is exactly the traffic that earns one, so the likely outcome of a first
  real run was an operator-only report that looked complete. It is retried now,
  waiting as long as `Retry-After` asks for and no longer than a cap.
- **A dead endpoint was rediscovered once per function.** A wrong base URL or a
  rejected key gives the same answer every time, and this asked again for every
  function in the repo: two hundred functions at a ninety second timeout is five
  hours of waiting to produce the report it would have produced immediately. It
  gives up after three transport failures in a row and says why. The docstring
  already claimed that behaviour, which is how the gap survived being read.
- **The default model's own output format was rejected.** Nemotron reasons before
  it answers, and asking for JSON does not stop it writing the thinking first.
  Parsing the whole string fails on the first `<` of `<think>`, so every mutant
  from a correctly configured account would have been discarded as "answer was
  not JSON". The object is now found inside the answer rather than assumed to be
  the whole of it, and an answer with no object in it is still no finding,
  because reaching into a reply for an object must never become inventing one.

The no-op mutant is pinned at the score rather than in a list. A rewrite
identical to the original survives every suite ever written by construction, so
counting one publishes a gap in tests that are doing their job and drags the
number down with a mutant that was never a mutant.

The sandbox stub pins the parts that only exist at the moment a mutant runs. The
mutant arrives on stdin and is written by the container into its own filesystem,
so nothing is written on the host and there is no restore to land in the wrong
place. The network is off unless asked for, because one flaky call multiplied by
a thousand mutants is a fabricated finding. No memory limit is set unless asked
for, because a container killed by the OOM killer exits non-zero and is
indistinguishable from a test that failed, so a limit set too low would
manufacture kills. One image is built for the whole pool and removed by the last
executor out. A run that times out force removes the container it named, because
`--rm` only deletes a container that exits. Twenty verdicts through that path
match ground truth computed the slow way, which is the same bar the local
executor had to clear.

## Pointed at itself

A mutation testing tool that has never been mutation tested is asking for trust
it has not earned. So Mutiny was run against its own three core modules, with
every apparent survivor confirmed twice, and every survivor read one at a time.

Before is the suite that existed, six tests, all of them about verdicts. After
is those plus `tests/test_units.py`.

| module | before | after |
| --- | --- | --- |
| `mutate.py` | 18% (19 killed, 84 survived) | **99%** (98 killed, 1 survived) |
| `execute.py` | 53% (46 killed, 40 survived) | **84%** (87 killed, 16 survived) |
| `engine.py` | 21% (21 killed, 80 survived) | **78%** (74 killed, 21 survived) |

### Then its own suite stopped being deterministic

That paragraph used to end "no mutant was ever reported flaky, in either
direction, in any run". It stopped being true, and the tool said so before
anybody noticed. Run again, after the suite had grown a test that reaps a hung
process tree, it reported between eight and twelve mutants per module giving a
different answer on a re-run. In its own words, a suite that changes its mind is
a bug worth more than anything below.

One string caused it. The reaping test spawns a probe process with a marker in
its command line and counts the survivors with `pgrep`, which searches the whole
machine. The marker was a fixed string, so eight copies of the suite running at
once, which is exactly what a mutation run does to it, counted each other's
probes. Reproduced by starting eight copies a second apart: three of the eight
failed. The marker now carries the process's own pid, and the count is waited
for rather than sampled once, because a signalled process does not vanish the
instant the signal is sent.

It cost more than a flaky test usually does. A mutant whose verdict moves is
excluded from the score entirely, so every run scored a different and quieter
subset of its own mutants, and the number came out flattering: `mutate.py` read
99% where the deterministic answer is 89%. Among the mutants being dropped were
the two flags in `cleanup`, one of which decides whether a working copy is ever
deleted and the other whether an executor can be prepared again afterwards.


### And a defect in the exclusion itself

`Literal[10]` was being mutated and `Literal['fast']` was not. The check that
keeps annotations out of a run was asked on the string branch alone, so every
number and every boolean inside an annotation was mutated, survived every suite
by construction, and arrived in somebody's report as a gap in their tests.
`Annotated[int, Gt(0)]` and `Literal[0, 1]` are ordinary in any codebase that
validates its inputs.

The case study argues at length that unkillable mutants are the expensive kind
of noise, because a reader who checks two survivors and finds both meaningless
stops reading the rest. This was the tool doing exactly that to everybody whose
types contain numbers. It was found by writing a test for a survivor that looked
like nothing: an `is not` in the function that collects annotation nodes.

### Where it stands now

Every module carrying logic, against the suite that covers it, every apparent
survivor confirmed, and no flaky verdict in any run. Before is the same code
measured before this round with the flakiness above already fixed, so both
columns count the same mutants: the honest number, not the flattered one.

| module | before | after | measured against |
| --- | --- | --- | --- |
| `mutate.py` | 89% (109/123) | **99%** (123/124) | `test_units.py` |
| `execute.py` | 75% (90/120) | **77%** (92/119) | `test_units.py` |
| `engine.py` | 73% (74/101) | **76%** (77/101) | `test_units.py`, plus `test_endpoint.py` after |
| `report.py` | 22% (34/155) | **52%** (81/155) | `test_report.py` |
| `semantic.py` | 58% (86/148) | **67%** (153/227) | `test_semantic.py`, plus `test_endpoint.py` after |
| `container.py` | no suite reached it | **53%** (102/192) | `test_sandbox.py` |

`mutate.py`'s single remaining survivor is the sentinel index in `count_sites`,
which is equivalent and listed below with the others. `report.py`'s score is the
one that should be read carefully rather than celebrated: it moved because the
numbers on the page are now checked, and the seventy odd survivors that remain
are almost entirely the page's own HTML and prose. Pinning the wording of a
footer would take it to 90% and improve nothing, which is the behaviour this
tool exists to expose, so it was left alone deliberately.

What was chased, in every module, was the same short list: anything that decides
a verdict, anything that decides what is excluded from a run, anything that
decides what a reader is told, and anything on the model path that a real
endpoint can do to it. What was not chased: default timeouts nudged by one,
output caps, log and error wording, `ignore_errors` on a directory that has
already gone, and the belt-and-braces half of a pair of defences. Both halves of
that last pair were checked rather than assumed. Removing
`PYTHONDONTWRITEBYTECODE` still produces verdicts that match ground truth,
because the bytecode purge covers it, and inverting the purge refuses the run
outright rather than reporting anything. Neither can be silently wrong on its
own, which is the only reason they are allowed to survive.

### What the first round found

The worst thing it turned up was not a bug in the code. It was a hole in the
tests, one line wide, that would have invalidated every report this tool has
ever produced:

- **Nothing checked that the suite is run against the mutated file at all.**
  A working copy is made once per worker and `run_tests` calls `prepare` again
  on every run, so the latch on that flag is the only thing standing between
  writing a mutant and having it overwritten by a fresh copy before the suite
  starts. Nothing tested it. Unlatched, every suite passes, every mutant is
  published as a finding, and Mutiny tells every project it is pointed at that
  its tests catch nothing. It is silent too, because a ground truth computed
  with the same executor is wrong in exactly the same direction and agrees.

Then four defects in the code itself:

- **`judge` was throwing away real kills.** It looked for exception names in
  the output before noticing that a test had failed an assertion, and a
  traceback echoes the source line that failed, so any test *about* import
  errors had its kill filed as a mutant that never ran and dropped out of the
  score. Measured here: one per module. An assertion failure now wins, because
  it means a test ran, looked at the result and judged it.
- **Every literal `1` produced the same mutant twice.** The candidates for a
  number are itself plus one, minus one, and zero, which for `1` is 2, 0 and 0.
  One finding reported as two, and double weight in the score.
- **Two identical sites on one line shared an id**, because the id carried no
  column. `p.stdout[-4000:], p.stderr[-4000:]` in this repo is exactly that
  shape, and a ground truth keyed by id silently merged them.
- **`latest_config.py` was never mutated**, because the source exclusion asked
  whether `test_` appeared anywhere in the path. A tool that drops a file
  without a word under-reports the thing it exists to find.

What is left is mostly not worth a test, and saying so is the point. Of the 38
surviving mutants, four are equivalent and cannot be killed by anything (below).
The rest are arbitrary constants nudged by one (a 300 second default timeout
becoming 299, a 4000 character output cap becoming 3999), fields nothing reads,
belt-and-braces defences whose effect is already guaranteed by the other layer,
and the wording and indentation of report prose. Writing tests to pin those
would raise the number and improve nothing, which is the exact behaviour this
tool exists to expose.

## What it cannot tell you: equivalent mutants

Some mutations change the code without changing its behaviour, and no test can
kill them because there is nothing to catch.

A real example from Aloud. The safety check reads
`s - tolerance <= c.start`. Mutating `<=` to `<` survives every test, and
always will: with a non-zero tolerance the two sides can never be equal, so the
two operators cannot disagree. It looks like a gap in the tests and is not one.

Mutiny's own source has four, found by pointing it at itself and read one by one:

- `count_sites` builds a mutator with the sentinel index `-1`. Mutated to `-2`
  it counts identically, because the counter starts at `-1` and only ever rises,
  so neither sentinel can ever match.
- `max(0, workers - 1)` mutated to `max(-1, workers - 1)`. `range(-1)` and
  `range(0)` are both empty, so the pool comes out the same size either way.
- `return False` at the end of the exclusion check, mutated to `return None`.
  Both are falsy and the value is only ever used as a condition.
- `os.path.join(self.workdir, "repo")` with the `"repo"` blanked. The working
  copy becomes the working directory itself, which `prepare` and `cleanup` both
  handle identically.

None of those can be killed, and writing a test that pretends to would be
theatre of exactly the kind this tool exists to find.

This is a known limit of mutation testing rather than a defect here, but it
means the score is a floor and not a grade. Read the findings, do not chase the
number.

## Correctness

Six suites, for five different jobs.

`tests/test_correctness.py` computes ground truth the slow, unimpeachable way,
one fresh copy per mutant, and requires 1, 2, 4 and 8 workers to agree with it
exactly. Both bugs above are pinned there. It takes tens of seconds, because
that is what proving a verdict costs.

`tests/test_units.py` is hermetic and runs in a few seconds. It covers the
parts that need no suite at all: the AST transformations, the classification in
`judge`, the scoring, and the engine's orchestration driven by a fake executor
that runs no tests. That is what made mutation testing this project against
itself affordable, and it is the suite to run on every keystroke.

`tests/test_semantic.py` and `tests/test_endpoint.py` run the real model client
against a local OpenAI-compatible server, and `tests/test_sandbox.py` runs the
real container executor against a stand-in docker client. Both are described
above.

`tests/test_report.py` covers the page, including the numbers on it, which is
the part a reader acts on and the part that can be wrong while the terminal
summary next to it is right.

## It also found a real bug, not just missing tests

Pointed at Aloud's timed-track module, it showed that three quarters of
`schedule()` had no test: only one of its three alignments was exercised.
Writing the missing test found that `align="centre"` returned an end three
seconds past a two second gap when handed a cue too long to fit. That is the
exact overrun the entire project exists to prevent.

It was unreachable in practice, because the pipeline only ever asks for cues
that already fit. Which is precisely why nothing caught it. A safety property
that holds only because of how one caller happens to behave is not a safety
property.

Mutation score on that module: **44% to 63%**, one real bug, no false findings.

## Status

The engine, the executor, confirmation and the reporting are built and tested,
and the tool has been run against its own source.

Semantic mutants and the container executor are built, and both are exercised
end to end against stand-ins that speak their protocols, because neither an
account nor a daemon should be the difference between tested and untested code.
What an account buys is what a stub cannot: the quality of the mutants a real
Nemotron writes, and thousands of them in parallel on real sandboxes instead of
eight at a time on a laptop. The test-writing repair step is still to come.

## Built for
Nebius x NVIDIA Global AI Hackathon 2026, Coding and Agentic Engineering track.
Deadline 30 Oct 2026. Builds on Craft, an existing agentic coding CLI by the same author;
the mutation engine, sandbox orchestration and test synthesis are new work for this event.

## Licence
MIT
