# Notes for coding agents (GitLab Duo, Claude Code, Codex, ...)

## mutiny settings

- target directory: `examples/shop`
- test command: `python3 -m pytest -q -x -p no:cacheprovider`
- mutiny's own source: target `.`, test command `python3 tests/test_units.py`,
  `--only mutiny/mutate.py --only mutiny/execute.py --only mutiny/engine.py`

## The one rule

A test only counts as catching a bug when `python3 -m mutiny verify` says
`"proven": true` for it. That command runs the test on the code as written
(must pass) and on the mutant (must fail), twice each, in fresh copies. Never
describe a test as killing a mutant on any other evidence, and never commit an
unproven test written for a mutant. `verify` writes a `# mutiny-mutant:` header
into the file it proves; keep it, because the pipeline's `mutiny:reverify` job
proves the file again from that header and fails the merge request if it
cannot.

## Commands

```bash
python3 -m mutiny <target> --test "<cmd>" --no-docker --diff-base origin/main --json mutiny-findings.json
python3 -m mutiny verify <target> --findings mutiny-findings.json --mutant <index> --test-file <path>
python3 -m mutiny reverify <target>     # what the pipeline runs: every test_mutiny_*.py, proven again
python3 -m mutiny repair <target> --findings mutiny-findings.json --out mutiny-out   # needs MUTINY_LLM_BASE_URL
```

## Tests for this repository

Each suite is a plain script: `python3 tests/test_<name>.py`. Run
`tests/test_units.py` and `tests/test_repair.py` before committing; the rest
are listed in README.md.
