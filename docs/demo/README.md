# The demos, as they actually ran

- [`cancel/`](cancel): **the demo merge request** (`scripts/demo_mr.py`, the one
  the video shows): `can_cancel` at 100% coverage, line 25 `False -> True`
  survives, Gemma 4 E2B writes the killing test on its first draft, 4 proven
  tests take the score from 47% to 95%.
- This folder: the first run, on the shop as it is in the repository
  (`can_refund`), described below.


`examples/shop` has 8 tests, all passing, at 100% line coverage. Mutiny found
21 changes that suite passes, among them `return False` to `return True` in
the refund permission check (any customer can refund any order).

The repair agent was then pointed at that survivor with Gemma 4 E2B
(`gemma-4-E2B_q4_0-it.gguf`, llama.cpp, CPU only, no GPU) on 13 Oct 2026:

- `test_mutiny_refunds_l11_1e0140.py`: the test it wrote, first draft, 1 model
  call, 98 s end to end on a shared, heavily loaded machine. The long comments
  are the model's own working, left as written.
- `repair-refund-guard.json`: the run record: both evidence runs, the diff,
  the draft log.
- `PR-refund-guard.md`: the merge request description `--pr gitlab` produced
  in dry-run mode, exactly what a live run sends.

Reproduce:

```bash
python3 -m mutiny examples/shop --test "python3 -m pytest -q -x" --no-docker --json f.json
MUTINY_LLM_BASE_URL=http://localhost:11434/v1 python3 -m mutiny repair examples/shop --findings f.json --pr gitlab
```
