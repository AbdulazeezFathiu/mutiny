# Study data

- `results/*.jsonl`: every episode of the study (one line per surviving mutant,
  seed and condition): every draft Gemma 4 E2B wrote, the verifier's verdict on
  it, the failing output, timings and token counts. File names are
  `<condition>.<shard>.jsonl`; `analyze.py` reads them all, drops episodes the
  model never answered (infrastructure failures, re-run) and keeps the latest
  of any duplicate.
- `pilots/`: the three pilot runs on python-slugify that shaped the harness.
  Excluded from every result; kept so that claim can be checked.
- `sample.json`: the survivors under study (the first 8 per library are used).
- `survivors.json`: every confirmed survivor per library at the pinned commits,
  without module source (regenerate full findings with
  `research/harness.py prepare && research/harness.py mutate`).
