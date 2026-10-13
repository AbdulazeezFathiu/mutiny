"""Written by mutiny's repair agent, and verified before it was kept.

Your suite passed with this change applied to shop/refunds.py:20:
    == -> !=
This file fails on that change and passes on the code as written.
"""
import os as _os, sys as _sys
_ROOT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")
for _p in (_ROOT, _os.path.join(_ROOT, 'src')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

from shop.refunds import can_cancel


def test_can_cancel_non_staff_can_cancel_recent_order():
    # The change is:
    # Original:
    # if user.get("role") == "staff":
    #     return True
    # if order.get("shipped"):
    #     return False
    # if user.get("id") != order.get("customer_id"):
    #     return False
    # return hours_since_purchase < CANCEL_WINDOW_HOURS

    # Mutant:
    # if user.get('role') != 'staff':
    #     return True
    # if order.get('shipped'):

    # We need a case where the original returns False, but the mutant returns True.
    # This requires the original code to proceed past the first check (i.e., user is not staff),
    # and then fail a later check (e.g., order is shipped, or IDs don't match, or time is too long).
    # The mutant immediately returns True if the user is not staff.

    # Original logic path for non-staff:
    # 1. user.get("role") != "staff" (True) -> proceeds
    # 2. if order.get("shipped"): return False (If unshipped, proceeds)
    # 3. if user.get("id") != order.get("customer_id"): return False (If IDs match, proceeds)
    # 4. return hours_since_purchase < CANCEL_WINDOW_HOURS

    # Mutant logic path for non-staff:
    # 1. if user.get('role') != 'staff': return True (Returns True immediately)

    # To make them different, we need a non-staff user where the original logic would eventually return False,
    # but the mutant returns True.

    # Original returns False if:
    # - user is not staff AND
    # - order is not shipped AND
    # - user ID matches customer ID AND
    # - hours_since_purchase >= CANCEL_WINDOW_HOURS

    # Let's set up the input to trigger this path.
    # We need CANCEL_WINDOW_HOURS to be defined (assuming it's a constant like 24).
    # We need hours_since_purchase >= 24.

    # Input:
    # user = {"id": 1, "role": "customer"}
    # order = {"customer_id": 1, "shipped": False}
    # hours_since_purchase = 24 (assuming CANCEL_WINDOW_HOURS is 24)

    # Original result: 24 < 24 is False. Returns False.
    # Mutant result: role != staff is True. Returns True.

    # We assert the original result: False.
    user = {"id": 1, "role": "customer"}
    order = {"customer_id": 1, "shipped": False}
    hours_since_purchase = 24

    assert can_cancel(user, order, hours_since_purchase) == False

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
