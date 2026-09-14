# Mutiny

**Your tests pass. Prove they could ever fail.**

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

## Run it

```bash
python3 -m mutiny <repo> --test "python3 -m pytest -q" --workers 8

python3 tests/test_units.py        # hermetic, a few seconds
python3 tests/test_correctness.py  # ground truth, tens of seconds
```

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

No mutant was ever reported flaky, in either direction, in any run.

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

Two suites, for two different jobs.

`tests/test_correctness.py` computes ground truth the slow, unimpeachable way,
one fresh copy per mutant, and requires 1, 2, 4 and 8 workers to agree with it
exactly. Both bugs above are pinned there. It takes tens of seconds, because
that is what proving a verdict costs.

`tests/test_units.py` is hermetic and runs in a few seconds. It covers the
parts that need no suite at all: the AST transformations, the classification in
`judge`, the scoring, and the engine's orchestration driven by a fake executor
that runs no tests. That is what made mutation testing this project against
itself affordable, and it is the suite to run on every keystroke.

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

Semantic mutants from Nemotron, the sandbox executor, and the test-writing
repair step need a Nebius account.

## Built for
Nebius x NVIDIA Global AI Hackathon 2026, Coding and Agentic Engineering track.
Deadline 30 Oct 2026. Builds on Craft, an existing agentic coding CLI by the same author;
the mutation engine, sandbox orchestration and test synthesis are new work for this event.

## Licence
MIT
