# Mutiny spec

## Requirements from the hackathon

- Must run on **Nebius Token Factory or Nebius AI Cloud** (runtime API calls, or deployment
  via Serverless Jobs / Endpoints / DevPods).
- Must use **at least one NVIDIA open source model**. Nemotron is the one they want to see.
- Public repo with a visible open source licence, README with setup and run steps, demo URL,
  and a video under 3 minutes.
- Pre-existing projects are allowed if the submission explains what was added during the
  window. Craft predates this, so that disclosure goes in the README and the submission.

## Why Token Factory is load-bearing, not decorative

Mutation testing is embarrassingly parallel and needs throwaway isolation per mutant: run
thousands of independently broken builds without contaminating each other. That is what
Sandboxes exist for. Judging criterion one asks how effectively the project uses their
platform, and "we could not do this without the sandboxes" is the strongest possible answer.

## Pipeline

1. **Baseline.** Clone target repo into a sandbox, install, run the suite, record pass set
   and per-test timing.
2. **Mutate.** Nemotron generates *semantic* mutants: the plausible wrong implementation a
   tired engineer would write. Not operator swaps. Each mutant is a single-function diff.
3. **Execute.** Fan out one sandbox per mutant batch. A mutant is *killed* if any test that
   passed at baseline now fails. A mutant that survives means nothing noticed.
4. **Report.** Rank surviving mutants by blast radius. Name the tests that claim to cover
   the mutated line and did not fail. This is the headline number: coverage versus theatre.
5. **Repair.** For high-value survivors, synthesise the test that kills the mutant, verify it
   fails against the mutant and passes against clean source, and open a PR.

Step 5 verification is non-negotiable. A generated test that passes both ways is exactly the
theatre this project exists to expose.

## Tavily ($3,000 prize)

Load-bearing, not bolted on. When a surviving mutant matches a known vulnerability class or
a documented library gotcha, search for the real-world incident it corresponds to and cite it
in the report. Turns "this line is untested" into "this line is untested, and here is what
happened to someone who shipped it."

## Proof for the demo

Run it against Craft (1122 tests) and a well-known public repo with a proud coverage badge.
Publish what it finds, including anything embarrassing in Craft. Honest numbers are the
differentiator, and nobody else in this field will submit measurements.
