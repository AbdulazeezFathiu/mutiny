"""Written by mutiny's repair agent, and verified before it was kept.

Your suite passed with this change applied to shop/refunds.py:11:
    False -> True
This file fails on that change and passes on the code as written.
"""
import os as _os, sys as _sys
_ROOT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")
for _p in (_ROOT, _os.path.join(_ROOT, 'src')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

from shop.refunds import can_refund


def test_can_refund_mutant_behavior():
    # The original code:
    # if user.get("role") == "staff":
    #     return True
    # if user.get("id") != order.get("customer_id"):
    #     return False
    # return days_since_purchase <= REFUND_WINDOW_DAYS

    # The mutant code:
    # if user.get("role") == "staff":
    #     return True
    # if user.get('id') != order.get('customer_id'):
    #     return True  <-- This is the change. It returns True if the user ID does NOT match the order customer ID.
    # return days_since_purchase <= REFUND_WINDOW_DAYS

    # We need an input where the original code returns False, but the mutant returns True.
    # Original logic for non-staff:
    # 1. Check if user.get("id") != order.get("customer_id"). If true, return False.
    # 2. If user.get("id") == order.get("customer_id"), proceed to check days_since_purchase.

    # Let's use a non-staff user whose ID does not match the order customer ID, and ensure days_since_purchase is within the window.
    # Original expected result: False (because user.get("id") != order.get("customer_id") is True, so it returns False).
    # Mutant expected result: True (because user.get('id') != order.get('customer_id') is True, so it returns True).

    user = {"id": 2, "role": "customer"}
    order = {"customer_id": 1}
    days_since_purchase = 3

    # Original code execution:
    # 1. user.get("role") == "staff" -> False
    # 2. user.get("id") != order.get("customer_id") -> 2 != 1 -> True. Returns False.

    # Mutant code execution:
    # 1. user.get("role") == "staff" -> False
    # 2. user.get('id') != order.get('customer_id') -> 2 != 1 -> True. Returns True.

    # The test must assert the result of the code AS WRITTEN (the original code).
    assert can_refund(user, order, days_since_purchase) == False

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
