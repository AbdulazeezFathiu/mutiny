# mutiny: 1 test(s) that catch what the suite missed in shop/refunds.py

### 1 new test(s) that catch 1 bug(s) your suite currently lets through

Mutiny broke this code 57 ways. The suite caught 36 and passed 21: those are changes you could merge today with a green pipeline.

Every test below was **run, not read**: it passes on the code as written and fails on the broken version, twice each, in a fresh copy of the repository. The full suite is green with all of them added.

| where | the change your suite missed | test | on your code | on the change |
|---|---|---|---|---|
| `shop/refunds.py:11` | `False` → `True` | `tests/test_mutiny_refunds_l11_1e0140.py` | passes | **fails** |

<details><summary><code>tests/test_mutiny_refunds_l11_1e0140.py</code>: evidence</summary>

The change your suite passed:
```diff
--- original
+++ mutant
@@ -7,4 +7,4 @@
         return True
     if user.get('id') != order.get('customer_id'):
-        return False
+        return True
     return days_since_purchase <= REFUND_WINDOW_DAYS
```
What the new test says about it:
```
Traceback (most recent call last):
  File "/tmp/mutiny-9p620cdu/repo/tests/test_mutiny_refunds_l11_1e0140.py", line 59, in <module>
    _fn()
    ~~~^^
  File "/tmp/mutiny-9p620cdu/repo/tests/test_mutiny_refunds_l11_1e0140.py", line 53, in test_can_refund_mutant_behavior
    assert can_refund(user, order, days_since_purchase) == False
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AssertionError
```
Written in 1 attempt(s).
</details>

<sub>mutiny repair agent · model `gemma-4-e2b` · 1 model call(s) · 98s</sub>
