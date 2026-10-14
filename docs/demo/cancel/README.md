# The demo merge request, as it actually ran

`scripts/demo_mr.py` opens the merge request the video is about: "Add order
cancellation rules". It adds `can_cancel` to `examples/shop/shop/refunds.py`
and four tests of the kind a coding assistant writes. Rebuild it offline with
`python3 scripts/demo_mr.py --local DIR`.

## Before: green, 100% line coverage, and line 25 is not tested

```text
$ pytest -q                      12 passed
$ coverage report                shop/refunds.py   16   0   100%
$ python3 -m mutiny DIR --test "python3 -m pytest -q -x" --no-docker \
      --diff-base HEAD~1 --fail-under 60
  9 killed, 10 survived
  47% of breakages were noticed.
    line 25    False -> True          <- any customer can cancel anyone's order
  mutation score 47% is under the 60% this pipeline requires      (exit 4)
```

```python
    if user.get("id") != order.get("customer_id"):
        return False          # line 25; mutiny makes it `return True`, all 12 tests pass
```

## The repair (13 Oct 2026, Gemma 4 E2B on CPU)

`python3 -m mutiny repair DIR --findings f.json --max-repairs 5`, with
`gemma-4-E2B_q4_0-it.gguf` served by llama.cpp (build 11583) on 8 CPU threads
at `nice 15`, no GPU, on a shared machine (AMD Ryzen 9 9900X):

> Run on a borrowed shared machine that is no longer available to the author,
> so this run cannot be reproduced on the same hardware. The tests, drafts and
> `repair.json` are the record; to reproduce, run the command above on your own
> machine with Gemma 4 E2B in llama.cpp or Ollama (`docs/CARBON.md`, "Re-run on
> your own machine"). On GitLab the Duo flow does this step instead.

| survivor | outcome |
|---|---|
| line 25 `False -> True` | `test_mutiny_refunds_l25_c7195b.py`, **first draft**, 44 s |
| line 20 `== -> !=` | `test_mutiny_refunds_l20_ff3d22.py`, 2 drafts; also kills line 26 `< -> <=` and line 15 `24 -> 25` |
| line 20 `'role' -> ''` | `test_mutiny_refunds_l20_902e8b.py`, first draft; also kills line 20 `'staff' -> ''` and line 21 `True -> False` |
| line 22 `'shipped' -> ''` | `test_mutiny_refunds_l22_2530b6.py`, 2 drafts; also kills line 23 `False -> True` |
| line 15 `24 -> 23` | not repaired after 3 drafts (cut off mid-reasoning; passed on both versions; failed on the original); stays for a human |

4 tests, written and proven, kill 9 of the 10 survivors (5 by the sweep: a
proven test tried on the other survivors before the model is asked again).
9 model calls, 674 s wall for the whole run, full suite green with all four
added. `repair.json` holds every draft and verdict; `PR.md` is the merge
request description it would send; `calls.json` the API calls a live run makes.

These files were written by the repair agent before the `# mutiny-mutant:`
header line existed; `mutiny reverify` matches them by path, line and change.

## After: the gate clears

With the four tests committed on the branch:

```text
$ python3 -m mutiny reverify DIR
 proven  tests/test_mutiny_refunds_l20_902e8b.py  shop/refunds.py:20:16:constant:'role'->''
 proven  tests/test_mutiny_refunds_l20_ff3d22.py  shop/refunds.py:20:7:compare:==->!=
 proven  tests/test_mutiny_refunds_l22_2530b6.py  shop/refunds.py:22:17:constant:'shipped'->''
 proven  tests/test_mutiny_refunds_l25_c7195b.py  shop/refunds.py:25:15:constant:False->True
reverify: 4 proven, 0 failed, 0 stale -> ok

$ python3 -m mutiny DIR ... --diff-base <the MR's base> --fail-under 60
  18 killed, 1 survived
  95% of breakages were noticed.                                   (exit 0)
```

Checked by hand too: with the four tests, `pytest` passes (16 tests); with
line 25 changed to `return True`, exactly `test_mutiny_refunds_l25_c7195b.py`
fails.

This run used `mutiny repair` with a local model. On GitLab the same loop is
the Duo flow (`flows/mutiny.yml`); that has not run yet (see
`docs/GITLAB-RUNBOOK.md`, step 6).
