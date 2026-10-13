# mutiny: 4 test(s) that catch what the suite missed in shop/refunds.py

### 4 new test(s) that catch 9 bug(s) your suite currently lets through

Mutiny broke this code 19 ways. The suite caught 9 and passed 10: those are changes you could merge today with a green pipeline.

Every test below was **run, not read**: it passes on the code as written and fails on the broken version, twice each, in a fresh copy of the repository. The full suite is green with all of them added.

| where | the change your suite missed | test | on your code | on the change |
|---|---|---|---|---|
| `shop/refunds.py:20` | `==` → `!=` | `tests/test_mutiny_refunds_l20_ff3d22.py` | passes | **fails** |
| `shop/refunds.py:20` | `'role'` → `''` | `tests/test_mutiny_refunds_l20_902e8b.py` | passes | **fails** |
| `shop/refunds.py:22` | `'shipped'` → `''` | `tests/test_mutiny_refunds_l22_2530b6.py` | passes | **fails** |
| `shop/refunds.py:25` | `False` → `True` | `tests/test_mutiny_refunds_l25_c7195b.py` | passes | **fails** |
| `shop/refunds.py:26` | `<` → `<=` | `tests/test_mutiny_refunds_l20_ff3d22.py` (same test) | passes | **fails** |
| `shop/refunds.py:15` | `24` → `25` | `tests/test_mutiny_refunds_l20_ff3d22.py` (same test) | passes | **fails** |
| `shop/refunds.py:20` | `'staff'` → `''` | `tests/test_mutiny_refunds_l20_902e8b.py` (same test) | passes | **fails** |
| `shop/refunds.py:21` | `True` → `False` | `tests/test_mutiny_refunds_l20_902e8b.py` (same test) | passes | **fails** |
| `shop/refunds.py:23` | `False` → `True` | `tests/test_mutiny_refunds_l22_2530b6.py` (same test) | passes | **fails** |

<details><summary><code>tests/test_mutiny_refunds_l20_ff3d22.py</code>: evidence</summary>

The change your suite passed:
```diff
--- original
+++ mutant
@@ -13,5 +13,5 @@
 def can_cancel(user, order, hours_since_purchase):
     """Customers may cancel their own unshipped order within a day. Staff always may."""
-    if user.get('role') == 'staff':
+    if user.get('role') != 'staff':
         return True
     if order.get('shipped'):
```
What the new test says about it:
```
Traceback (most recent call last):
  File "/tmp/mutiny-7h9z0mh_/repo/tests/test_mutiny_refunds_l20_ff3d22.py", line 78, in <module>
    _fn()
  File "/tmp/mutiny-7h9z0mh_/repo/tests/test_mutiny_refunds_l20_ff3d22.py", line 72, in test_can_cancel_non_staff_can_cancel_recent_order
    assert can_cancel(user, order, hours_since_purchase) == False
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AssertionError
```
Written in 2 attempt(s).
</details>

<details><summary><code>tests/test_mutiny_refunds_l20_902e8b.py</code>: evidence</summary>

The change your suite passed:
```diff
--- original
+++ mutant
@@ -13,5 +13,5 @@
 def can_cancel(user, order, hours_since_purchase):
     """Customers may cancel their own unshipped order within a day. Staff always may."""
-    if user.get('role') == 'staff':
+    if user.get('') == 'staff':
         return True
     if order.get('shipped'):
```
What the new test says about it:
```
Traceback (most recent call last):
  File "/tmp/mutiny-kc6wv2iw/repo/tests/test_mutiny_refunds_l20_902e8b.py", line 28, in <module>
    _fn()
  File "/tmp/mutiny-kc6wv2iw/repo/tests/test_mutiny_refunds_l20_902e8b.py", line 22, in test_can_cancel_staff_role_check
    assert can_cancel({"role": "staff"}, {}, 99) == True
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AssertionError
```
Written in 1 attempt(s).
</details>

<details><summary><code>tests/test_mutiny_refunds_l22_2530b6.py</code>: evidence</summary>

The change your suite passed:
```diff
--- original
+++ mutant
@@ -15,5 +15,5 @@
     if user.get('role') == 'staff':
         return True
-    if order.get('shipped'):
+    if order.get(''):
         return False
     if user.get('id') != order.get('customer_id'):
```
What the new test says about it:
```
Traceback (most recent call last):
  File "/tmp/mutiny-9c1v7qho/repo/tests/test_mutiny_refunds_l22_2530b6.py", line 36, in <module>
    _fn()
  File "/tmp/mutiny-9c1v7qho/repo/tests/test_mutiny_refunds_l22_2530b6.py", line 30, in test_can_cancel_when_order_is_empty
    assert can_cancel({"id": 1}, {"customer_id": 1, "shipped": True}, 1) == False
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AssertionError
```
Written in 2 attempt(s).
</details>

<details><summary><code>tests/test_mutiny_refunds_l25_c7195b.py</code>: evidence</summary>

The change your suite passed:
```diff
--- original
+++ mutant
@@ -18,4 +18,4 @@
         return False
     if user.get('id') != order.get('customer_id'):
-        return False
+        return True
     return hours_since_purchase < CANCEL_WINDOW_HOURS
```
What the new test says about it:
```
Traceback (most recent call last):
  File "/tmp/mutiny-t2hc2d20/repo/tests/test_mutiny_refunds_l25_c7195b.py", line 56, in <module>
    _fn()
  File "/tmp/mutiny-t2hc2d20/repo/tests/test_mutiny_refunds_l25_c7195b.py", line 50, in test_can_cancel_other_customers_order_returns_a_bool
    assert can_cancel({"id": 2}, {"customer_id": 1, "shipped": False}, 2) == False
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AssertionError
```
Written in 1 attempt(s).
</details>

**1 survivor(s) not repaired.** No test the agent wrote could tell these apart from your code. Many such mutants are *equivalent* (they change the code without changing what it does), so they are listed for a human, not hidden:

- `shop/refunds.py:15` `24` → `23`

<sub>mutiny repair agent · model `gemma-4-e2b-it-qat-q4_0` · 9 model call(s) · 674s</sub>
