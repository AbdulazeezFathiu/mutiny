"""Written by mutiny's repair agent, and verified before it was kept.

Your suite passed with this change applied to shop/refunds.py:20:
    'role' -> ''
This file fails on that change and passes on the code as written.
"""
import os as _os, sys as _sys
_ROOT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")
for _p in (_ROOT, _os.path.join(_ROOT, 'src')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

from shop.refunds import can_cancel


def test_can_cancel_staff_role_check():
    # Original code: if user.get("role") == "staff": return True
    # Mutant code: if user.get('') == 'staff': return True (user.get('') returns None, so this condition is False)
    # The original code returns True for staff.
    # The mutant code returns False for staff (since user.get('') is None).
    # We need an input that is staff, and check the expected behavior based on the original code.
    assert can_cancel({"role": "staff"}, {}, 99) == True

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
