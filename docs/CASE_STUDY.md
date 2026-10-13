# Pointed at libraries people actually depend on

A mutation tester is easy to make look good on code chosen to make it look good.
So this is Mutiny run against real, maintained, widely installed Python
libraries, with their own suites, unmodified.

Reproduce every row with the study harness, which pins each library to a
commit (`research/repos.json`):

```bash
python3 research/harness.py prepare && python3 research/harness.py mutate
```

Every run used `confirm=2`, which re-runs each apparent survivor so a flaky
suite cannot manufacture a finding. **Zero flaky verdicts in every run below.**

## The numbers (13 October 2026, pinned commits)

| library | commit | mutation score | killed | runnable | survived | wall time, 6 workers |
|---|---|---|---|---|---|---|
| python-slugify | `54d81f63df` | **84%** | 313 | 372 | 59 | 29 s |
| semver | `84561d5526` | **79%** | 402 | 510 | 108 | 58 s |
| tabulate | `268615a5c2` | **82%** | 1,451 | 1,777 | 326 | 19 min |
| inflection | `88eefaacf7` | **91%** | 314 | 345 | 31 | 41 s |

3,004 runnable mutants, 524 confirmed survivors. These are not bad suites, and
saying so is the point: a tool that reports every library as a disaster is a
tool nobody believes twice.

The September run of the same tool on the then-current python-slugify scored
93% over 209 mutants. Upstream has changed since, and 43 of today's 59
survivors sit in two files, `_legacy.py` and the CLI entry point
`__main__.py`: the score moved because the code did.

## What the survivors are actually made of

A raw score flatters and damns in equal measure, so the survivors were read
rather than counted.

**Some mutants cannot be killed by anyone.** They change the code without
changing its behaviour, so no test can distinguish them, and reporting them as
gaps in someone's tests is a lie.

(This reading was done on the September run.) In slugify, three of the remaining survivors are comparison boundaries in the
truncation logic. They look exactly like classic off-by-one findings. A search
over 208 inputs per mutant, four phrases against every `max_length` from 0 to 25
with `word_boundary` both ways, found **no input that distinguishes any of them
from the real library**. They are equivalent.

Two more looked alarming and were not:

- Flipping a public default (`word_boundary` from `False` to `True`) produced
  byte-identical output on every input tried.
- Narrowing the UTF-16 surrogate guard by one codepoint **was** caught: the
  suite failed immediately. Only widening it survives, and widening admits two
  codepoints nobody has an opinion about.

**Some mutants should never have been generated at all.** Nine of slugify's
original twenty-four survivors were strings inside `Literal[...]` type aliases.
Annotations are not executed, so those mutants survive every suite ever written.
Excluding them took the score from 89% to 93% and, more importantly, took nine
meaningless rows out of a report where they sat next to the real findings. A
reader who checks two survivors and finds both meaningless stops reading the
rest, which costs more than the wrong number does.

Mutiny now excludes annotations and docstrings for the same reason.

## What this says about the score

**The score is a floor, not a grade.** Equivalent mutants are a known ceiling of
the technique and no amount of engineering removes them, so a suite at 93% with
15 survivors, most of them unkillable, is closer to done than the number looks.

Read the findings. Do not chase the number.

## What it cost

Between three and twenty minutes per library on one laptop, six workers, each
mutant a full isolated run of the library's own suite. The work is embarrassingly
parallel and every mutant needs a genuinely clean environment, which is why this
belongs on sandbox infrastructure rather than on one machine: reusing a working
directory silently corrupted verdicts here twice, once through threads sharing a
copy and once through Python running a previous mutant's cached bytecode.
