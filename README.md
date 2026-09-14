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

## Status
Scaffold. See `docs/SPEC.md`.

## Built for
Nebius x NVIDIA Global AI Hackathon 2026, Coding and Agentic Engineering track.
Deadline 30 Oct 2026. Builds on Craft, an existing agentic coding CLI by the same author;
the mutation engine, sandbox orchestration and test synthesis are new work for this event.

## Licence
MIT
