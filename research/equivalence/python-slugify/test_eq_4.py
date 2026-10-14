"""Written by mutiny's repair agent, and verified before it was kept.

Your suite passed with this change applied to slugify/_legacy.py:64:
    'anyascii' -> ''
This file fails on that change and passes on the code as written.
"""
# mutiny-mutant: slugify/_legacy.py:64:59:constant:'anyascii'->''
import os as _os, sys as _sys
_ROOT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")
for _p in (_ROOT, _os.path.join(_ROOT, 'src')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

import sys
import types

from slugify import slugify


def test_anyascii_backend_uses_anyascii_function():
    stub = types.ModuleType('anyascii')
    stub.anyascii = lambda s: 'X'
    saved = sys.modules.get('anyascii')
    sys.modules['anyascii'] = stub
    try:
        out = slugify('é', backend='anyascii')
    finally:
        if saved is None:
            del sys.modules['anyascii']
        else:
            sys.modules['anyascii'] = saved
    assert out == 'x'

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
