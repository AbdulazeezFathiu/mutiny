---
name: mutiny
description: Find the changes a test suite would not notice (mutation testing) and write tests that are proven to catch them. Use when asked whether tests are good enough, after writing tests for new code, or when a merge request adds code with tests.
---

# mutiny

1. Mutation test what changed:
   `python3 -m mutiny <target> --test "<suite command>" --no-docker --diff-base origin/<base> --json mutiny-findings.json`
2. Each entry in `survivors` is a change to the code the suite passes. Read the
   function and decide what input exposes it.
3. Write a plain test (`def test_...`, plain `assert`, call the code, never
   read the source) in `<target>/tests/`.
4. Prove it: `python3 -m mutiny verify <target> --findings mutiny-findings.json --mutant <index> --test-file <path>`.
   Keep the test only if the JSON says `"proven": true`; otherwise fix it using
   the outputs in the JSON, at most three times, then delete it.
5. Report proven tests with their failing output on the mutant. Report the
   survivors you could not kill as possibly equivalent, not as fixed.
