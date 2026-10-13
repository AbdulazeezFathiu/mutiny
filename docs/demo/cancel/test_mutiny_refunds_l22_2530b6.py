"""Written by mutiny's repair agent, and verified before it was kept.

Your suite passed with this change applied to shop/refunds.py:22:
    'shipped' -> ''
This file fails on that change and passes on the code as written.
"""
import os as _os, sys as _sys
_ROOT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")
for _p in (_ROOT, _os.path.join(_ROOT, 'src')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

from shop.refunds import can_cancel


def test_can_cancel_when_order_is_empty():
    # Test case where order is empty, which causes the difference between checking for "shipped" and checking for ""
    # Original code: if order.get("shipped"): return False (False if "shipped" key is missing)
    # Mutant code: if order.get(''): return False (Always False, as order.get('') returns None)
    # If order is {}, order.get("shipped") is None (falsy). Original continues.
    # If order is {}, order.get('') is None (falsy). Mutant continues.
    # The difference must occur when `order.get("shipped")` is True, but `order.get('')` is False (which is always true).

    # Let's try an order where "shipped" is True.
    # Original: order = {"shipped": True}. `order.get("shipped")` is True. Returns False.
    # Mutant: order = {"shipped": True}. `order.get('')` is None (falsy). Condition is False. Continues.
    # The mutant will proceed to check customer ID, which might lead to a different outcome than the original returning False immediately.

    # Input: user is not staff, order is shipped, customer ID matches.
    assert can_cancel({"id": 1}, {"customer_id": 1, "shipped": True}, 1) == False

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
