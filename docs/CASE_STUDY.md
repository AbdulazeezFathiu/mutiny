# Pointed at libraries people actually depend on

A mutation tester is easy to make look good on code chosen to make it look good.
So this is Mutiny run against real, maintained, widely installed Python
libraries, with their own suites, unmodified.

Reproduce any row with:

```bash
python3 -m mutiny <repo> --test "python -m pytest -q -x" --only "<pkg>/*.py" --workers 6
```

Every run used `confirm=2`, which re-runs each apparent survivor so a flaky
suite cannot manufacture a finding. **Zero flaky verdicts in every run below.**

## The numbers

| library | mutation score | killed | runnable | survived |
|---|---|---|---|---|
| python-slugify | **93%** | 194 | 209 | 15 |
| tabulate | **82%** | 1,469 | 1,794 | 325 |
| semver | **75%** | 401 | 534 | 133 |

2,537 mutants. These are not bad suites. python-slugify's is genuinely good, and
saying so is the point: a tool that reports every library as a disaster is a
tool nobody believes twice.

## What the survivors are actually made of

A raw score flatters and damns in equal measure, so the survivors were read
rather than counted.

**Some mutants cannot be killed by anyone.** They change the code without
changing its behaviour, so no test can distinguish them, and reporting them as
gaps in someone's tests is a lie.

In slugify, three of the remaining survivors are comparison boundaries in the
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
