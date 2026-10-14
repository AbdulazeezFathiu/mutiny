# What a mutiny run costs, in carbon

Method: the Green Software Foundation's Software Carbon Intensity,
**SCI = (E x I) + M per R**, with the functional unit **R = one merge request**.
Every input below is measured on this project or is an assumption stated next
to it, so anyone can redo the arithmetic with their own figures.

## Where the energy goes

A mutation run costs one suite run per mutant, plus building the mutants.
Parsing and reporting are milliseconds. So the levers are how many mutants a
merge request has to build and run, and how long each run lasts. When the
repair agent runs on a CPU, the model is a cost of the same size again.

## Measured (13-14 Oct 2026, on a machine no longer available)

> **Where these numbers come from (read before citing them).** The energy
> runs below, the demo repair (`docs/demo/cancel/`) and the Gemma 4 study
> were run on 13 and 14 Oct 2026 on a borrowed, shared 24-thread machine
> (AMD Ryzen 9 9900X) that is not the author's and that he no longer uses.
> The scripts and raw outputs are in the repository, but the machine is not
> available to reproduce them. Treat every figure measured there as a
> **historical measurement**, and re-run the headline ones on your own
> machine before quoting them in a submission (commands in "Re-run on your
> own machine" at the end of this file). The ratio (518x) is a property of
> diff scoping and should hold on any machine; the CPU-seconds and the
> watt-hours will not match.

Machine: AMD Ryzen 9 9900X (12 cores, 24 threads, 120 W TDP), shared with
other jobs (load average 10 to 30 during the runs), every run at `nice 15`.
Target: python-tabulate at its pinned commit `268615a5`, its own suite, 6
workers. Script: `research/energy.py`; raw output in `docs/energy/`.

What is measured is **CPU time** (user + system, of mutiny and every suite it
ran). The package energy counters (RAPL in `/sys/class/powercap`, perf's
`power/energy-pkg`) need root on this machine, so **energy is an estimate**:
CPU-seconds x 5 W, the TDP shared evenly over the 24 hardware threads. That
overstates a partly idle package and ignores memory, disk and the idle floor;
it is the same factor for every row, so the ratios are measured.

| run | mutants | wall | CPU-seconds (measured) | energy E (estimated) |
|---|---|---|---|---|
| whole package | 1,777 | 872 s | 5,541 | 7.7 Wh |
| one median function, diff-scoped, before the fix below | 6 | 122 s | 130 | 0.18 Wh |
| one median function, diff-scoped, now | 6 | 2.8 s | **10.7** | **0.015 Wh** |
| **reduction, median function** | | | **518x** | |

tabulate's module has 68 functions with mutants; the median has 6 and the
90th percentile 37 (`docs/energy/tabulate-before-scope-fix.json`). A
merge request touching a 90th-percentile function runs about six times the
median's suites.

**Measuring found a bug.** The first scoped run cost 130 CPU-seconds for 6
mutants. About 120 of them went on building every mutant in the 3,000-line
module (each a deep copy and an unparse of the whole tree) and then throwing
away all but six. The scope is now applied per mutation site, by line, before
anything is built (`mutiny/mutate.py`, `generate(want=...)`), with a test
that the results are identical. Same run afterwards: 10.7 CPU-seconds.

### The repair agent

The demo merge request's repair (`docs/demo/cancel/`), Gemma 4 E2B Q4_0 in
llama.cpp on 8 threads: the model server used about **5,100 CPU-seconds
(about 7.1 Wh estimated)** for one run that proved 4 tests and killed 9 of 10
survivors with 9 model calls. Mutiny's own share (running the drafts, twice
each, in fresh copies) was about 1 CPU-second. On a CPU the model is the
dominant cost of a repair: as much as mutation-testing all of tabulate.

What cuts it, measured on that run:

- **Sweep.** Each proven test is run against the other survivors before the
  model is asked again. 5 of the 9 kills came from the sweep: 4 tests, 4
  model conversations, 9 survivors killed.
- **Guards first, capped.** `--max-repairs` (5 in CI) bounds the model calls
  per merge request; the most security-relevant survivors get them.
- **On GitLab, no local model.** The Duo flow writes the tests; its cost is
  GitLab's, not measured here.

## Estimate per merge request

Assumptions, to be replaced with your own:

- **E:** CPU-seconds x 5 W, as above.
- **Grid intensity I: 150 gCO2e/kWh** (order of magnitude for Belgium,
  `europe-west1`, where the Cloud Run board is meant to run; use Electricity
  Maps for the hour you run in).
- **Embodied M:** omitted; it scales with the same machine time, so the
  ratios hold.

| run | E | SCI per merge request |
|---|---|---|
| whole-package mutation of tabulate | 7.7 Wh | **about 1.2 g CO2e** |
| diff-scoped, median function | 0.015 Wh | **about 0.002 g CO2e** |
| local Gemma repair of the demo MR (10 survivors) | about 7.1 Wh | about 1.1 g CO2e |

## Design choices made for this

- Scope to the diff in merge request pipelines, applied before mutants are
  built; whole-repository runs only on the default branch and on a schedule.
- Kill-first: the suite runs with `-x`, so a killed mutant stops at the first
  failing test, and only survivors are re-run to confirm them.
- Sweep before asking the model again; cap the model calls per merge request.
- A 2B-class model on CPU rather than a large hosted model for local repair;
  the study (`docs/paper/RESULTS.md`) measures what that gives up.
- Cloud Run board: 256 MiB, scales to zero, no database.

## Reproduce

```bash
python3 research/harness.py prepare     # clones the four pinned libraries
python3 research/energy.py --repo <tabulate checkout> \
    --test "python -m pytest -q -x -p no:cacheprovider test" \
    --only 'tabulate/*.py' --file tabulate/__init__.py --workers 6 --out energy.json
```

Where RAPL is readable (root, or a relaxed `perf_event_paranoid`), the output
also carries `rapl_wh`, a measured package energy, next to the estimate.

## Re-run on your own machine

On a laptop, plug in first: the whole-package run is about 5,500 CPU-seconds
(roughly 10 to 15 minutes of wall time on 10 cores). The scoped run alone is
seconds. `--tdp` and `--threads` set the energy estimate; for an Apple M2 Pro
use its package power under load (about 30 W) over its 12 threads, and say
so next to the result.

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -q pytest
MUTINY_RUNS=$HOME/mutiny-runs python3 research/harness.py prepare --repos python-tabulate
T=$HOME/mutiny-runs/repos/python-tabulate
# scoped only (seconds), safe on battery:
python3 research/energy.py --repo $T \
    --test "python -m pytest -q -x -p no:cacheprovider test" \
    --only 'tabulate/*.py' --file tabulate/__init__.py --workers 4 \
    --tdp 30 --threads 12 --skip-full --out docs/energy/tabulate-scoped-own-machine.json
# whole package too (plugged in):
python3 research/energy.py --repo $T \
    --test "python -m pytest -q -x -p no:cacheprovider test" \
    --only 'tabulate/*.py' --file tabulate/__init__.py --workers 6 \
    --tdp 30 --threads 12 --out docs/energy/tabulate-own-machine.json
```

Then replace the table above with the new numbers, note the machine (model,
cores, plugged in), and update the carbon section of
`docs/SUBMISSION-GITLAB.md`. On macOS, `sudo powermetrics --samplers
cpu_power -i 1000` during the run gives a measured package power to use
instead of the estimate.

The demo repair with Gemma 4 E2B can be re-run the same way on the laptop
(`docs/demo/cancel/README.md` has the command); expect a different time and
draft count, since the model samples.

