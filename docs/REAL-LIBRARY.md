# The real-library demo: python-slugify

The shop demo is a planted toy. This one is not: a real, widely used library,
its own suite, and a change that suite lets through.

## Target

- **python-slugify** (https://github.com/un33k/python-slugify, MIT), pinned at
  commit `54d81f63dfe1e5a35a726d212ee9f4fd5e2b3233` (the commit the study used,
  `research/repos.json`).
- **The survivor:** `slugify/slugify.py` line 110, in `smart_truncate`'s
  hard-cut path:

  ```diff
  -        delimiter = separator * (index - previous_index)
  +        delimiter = separator * (index + previous_index)
  ```

  With the change, `slugify('aa bb cc', max_length=7, algorithm='modern')`
  returns `'aa-bb'` instead of `'aa-bb-c'`: a truncated slug silently loses a
  word. The library's own suite does not notice.
- **Checked on the owner's laptop, 14 Oct 2026** (by hand, seconds, no
  mutation campaign): suite on the original `133 passed, 5 skipped`; with the
  change applied, still `133 passed, 5 skipped`; the call above gives
  `'aa-bb-c'` then `'aa-bb'`. It is not an equivalent mutant: the equivalence
  audit proved a killing test for it
  (`research/equivalence/python-slugify/test_eq_6.py`, mutant id
  `slugify/slugify.py:110:33:binop:-->+`).

## Run it locally (about 1 to 2 minutes; plug in if the battery is low)

```bash
git clone https://github.com/un33k/python-slugify && cd python-slugify
git checkout 54d81f63dfe1e5a35a726d212ee9f4fd5e2b3233
python3 -m venv .venv && . .venv/bin/activate
pip install -q -e . pytest /path/to/mutiny
python3 -m mutiny . --test "python3 -m pytest -q -x -p no:cacheprovider" \
    --only slugify/slugify.py --no-docker --workers 4 --json /tmp/slugify.json
```

Expected: a survivor list for `slugify/slugify.py` that includes
`line 110    - -> +`. Prove the killing test the way the pipeline does:

```bash
python3 -m mutiny verify . --findings /tmp/slugify.json \
    --mutant <index of the line-110 survivor> --test-file tests/test_mutiny_slugify_110.py
```

with `tests/test_mutiny_slugify_110.py` holding the one test from
`research/equivalence/python-slugify/test_eq_6.py`
(`assert slugify('aa bb cc', max_length=7, algorithm='modern') == 'aa-bb-c'`).
`verify` prints `"proven": true`.

## On GitLab (owner; two flow sessions, about 60 credits at the runbook's estimate)

The story for the video's second half: **one GitLab Duo agent writes a change
and its test in a real library; mutiny's Duo flow shows the suite cannot see a
wrong truncation, and commits a test that can.**

1. **New project** > **Import project** > **Repository by URL**:
   `https://github.com/un33k/python-slugify.git`, name `python-slugify-mutiny`,
   visibility Public. Then, locally:

   ```bash
   git clone <the new project's URL> && cd python-slugify-mutiny
   git checkout -b mutiny-setup 54d81f63dfe1e5a35a726d212ee9f4fd5e2b3233
   M=/path/to/mutiny/examples/real-library/slugify
   cp $M/.gitlab-ci.yml . && mkdir -p .gitlab/duo && cp $M/.gitlab/duo/agent-config.yml .gitlab/duo/
   cat $M/AGENTS-mutiny.md >> AGENTS.md
   sed -i '' 's#CHANGE-ME/mutiny#<group>/<mutiny project>#' .gitlab-ci.yml .gitlab/duo/agent-config.yml
   git add -A && git commit -m "Add mutiny to the pipeline" && git push -u origin mutiny-setup
   ```

   Then **Settings** > **Repository** > **Branch defaults**: default branch
   `mutiny-setup` (flows read `agent-config.yml` from the default branch, and
   merge requests target it). No force push needed.
   (The pin keeps line 110 where this file says; if you prefer the import's
   own `main`, run the local check above on it first and update the line.)
   The mutiny project must be public for `pip install git+...` to work.
2. **AI** > **Flows** > "Mutiny: prove the tests can fail" > **Enable** in this
   project, trigger **Merge request created** only.
3. **The agent-written change.** In the Web IDE or your editor with GitLab
   Duo, on a new branch, ask Duo Agentic Chat:
   *"In slugify/slugify.py, make smart_truncate treat max_length=None like 0
   (no limit), and add a test for it."* Commit what Duo writes, unedited, and
   open a merge request. Any change inside `smart_truncate` puts line 110 in
   the diff's scope.
4. Expected: `tests` green; `mutiny:mr` lists the line 110 survivor on the MR
   (and whatever else it finds in the function); the flow session proves a
   test like the one above and commits it; `mutiny:reverify` re-proves it on
   the new commit.
5. Save the MR, session and job URLs into `docs/SUBMISSION-GITLAB.md`.

This project deploys nothing, so it is the "real library" beat of the video,
not the hands-off production loop; the shop carries that.
