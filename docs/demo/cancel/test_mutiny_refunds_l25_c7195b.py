"""Written by mutiny's repair agent, and verified before it was kept.

Your suite passed with this change applied to shop/refunds.py:25:
    False -> True
This file fails on that change and passes on the code as written.
"""
import os as _os, sys as _sys
_ROOT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")
for _p in (_ROOT, _os.path.join(_ROOT, 'src')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

from shop.refunds import can_cancel


def test_can_cancel_other_customers_order_returns_a_bool():
    # Original code logic:
    # 1. if user.get("role") == "staff": return True
    # 2. if order.get("shipped"): return False
    # 3. if user.get("id") != order.get("customer_id"): return False  <-- This is the line that changes.
    # 4. return hours_since_purchase < CANCEL_WINDOW_HOURS

    # The mutant changes line 3 to:
    # if user.get('id') != order.get('customer_id'): return True

    # We need an input where the original code returns False, but the mutant returns True.
    # Original code path for this test case:
    # user = {"id": 2}
    # order = {"customer_id": 1, "shipped": False}
    # hours_since_purchase = 2
    # 1. role check: False
    # 2. shipped check: False
    # 3. user.get("id") != order.get("customer_id") (2 != 1) -> True. Returns False.
    # 4. (Not reached)

    # Mutant code path for this test case:
    # user = {"id": 2}
    # order = {"customer_id": 1, "shipped": False}
    # hours_since_purchase = 2
    # 1. role check: False
    # 2. shipped check: False
    # 3. user.get('id') != order.get('customer_id') (2 != 1) -> True. Returns True.

    # The existing test calls:
    # assert can_cancel({"id": 2}, {"customer_id": 1, "shipped": False}, 2)
    # This test currently asserts the result is True (because the mutant returns True).
    # This test passes on the mutant, but fails on the original code (which returns False).

    # To make the test pass on the original code, we must assert False.
    assert can_cancel({"id": 2}, {"customer_id": 1, "shipped": False}, 2) == False

if __name__ == "__main__":
    import unittest as _ut
    for _name, _fn in sorted(dict(globals()).items()):
        if _name.startswith("test_") and callable(_fn):
            _fn()
    _cases = [_v for _v in dict(globals()).values() if isinstance(_v, type)
              and issubclass(_v, _ut.TestCase) and _v is not _ut.TestCase]
    if _cases:
        _r = _ut.TextTestRunner(verbosity=0).run(_ut.TestSuite(
            _ut.defaultTestLoader.loadTestsFromTestCase(_c) for _c in _cases))
        if not _r.wasSuccessful():
            raise AssertionError("unittest reported failures")
    print("ok")
