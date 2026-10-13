# What a mutiny run costs, in carbon

Method: the Green Software Foundation's Software Carbon Intensity,
**SCI = (E x I) + M per R**, with the functional unit **R = one merge request**.
Every input below is either measured on this project or an assumption stated
next to it, so anyone can redo the arithmetic with their own figures.

## Where the energy goes

A mutation run costs one suite run per mutant. Nothing else is close: parsing,
mutating and reporting are milliseconds. So the lever is how many mutants a
merge request has to run, and how long each run lasts.

## Measured

| | mutants | wall time | source |
|---|---|---|---|
| tabulate, whole package, 6 workers | 1,777 | 1,125 s | `docs/CASE_STUDY.md` |
| one median tabulate function (diff-scoped MR) | 6 | about 4 s | 1,678 mutants in `tabulate/__init__.py`, 59 functions, median 6, 90th percentile 37 |
| reduction, median function | **280x** fewer suite runs | | |
| reduction, 90th percentile function | **45x** | | |

Three more things cut the work, all on by default:

- the suite is run with `-x` in CI, so a killed mutant stops at the first
  failing test, and most mutants are killed;
- only survivors are re-run for confirmation, never kills;
- the repair agent tries each proven test against the other survivors in the
  same file before asking the model again. In the first real run on the toy
  shop, one test killed five survivors for one model conversation.

## Estimate

Assumptions, to be replaced with your own:

- **Power per busy core: 7 W** (a 16-core, 125 W server CPU at full load,
  divided evenly; laptops are lower, older servers higher).
- **Grid intensity I: 150 gCO2e/kWh** (order of magnitude for Belgium,
  `europe-west1`, where the Cloud Run board is deployed; use Electricity Maps
  for the hour you run in).
- **Embodied M**: omitted here; it scales with the same CPU-seconds, so the
  ratio between scoped and full runs is unchanged.

| run | CPU-seconds | energy E | SCI per merge request |
|---|---|---|---|
| whole-package mutation of tabulate | about 6,750 (1,125 s x 6 workers) | 13 Wh | **about 2 g CO2e** |
| diff-scoped, median function | about 24 | 0.05 Wh | **about 0.007 g CO2e** |

The repair agent's cost per survivor is measured in the Gemma 4 study
(`docs/paper/RESULTS.md`, median seconds per episode, 10 CPU threads, no GPU),
and the same arithmetic applies: seconds x threads x 7 W.

## Design choices made for this

- Scope to the diff by default in merge request pipelines; whole-repository runs
  only on the default branch and on a schedule.
- A 2B-class model on CPU rather than a large hosted model for the repair
  agent; the study measures what that gives up.
- Cloud Run board: 256 MiB, scales to zero, no database.
