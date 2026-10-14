"""Written by mutiny's repair agent, and verified before it was kept.

Your suite passed with this change applied to src/semver/version.py:181:
    ' is not a valid ' -> ''
This file fails on that change and passes on the code as written.
"""
# mutiny-mutant: src/semver/version.py:181:31:constant:' is not a valid '->''
import os as _os, sys as _sys
_ROOT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")
for _p in (_ROOT, _os.path.join(_ROOT, 'src')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

from semver.version import Version


def test_invalid_build_token_message():
    try:
        Version(1, 2, 3).bump_build("a..b")
    except ValueError as e:
        assert str(e).startswith("'a..b' is not a valid build token."), str(e)
    else:
        raise AssertionError("no ValueError")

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
