"""Written by mutiny's repair agent, and verified before it was kept.

Your suite passed with this change applied to src/semver/__main__.py:21:
    == -> !=
This file fails on that change and passes on the code as written.
"""
# mutiny-mutant: src/semver/__main__.py:21:7:compare:==->!=
import os as _os, sys as _sys
_ROOT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")
for _p in (_ROOT, _os.path.join(_ROOT, 'src')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

import sys
import io
import contextlib
import semver.__main__ as smain


def test_main_does_not_touch_sys_path_when_imported_as_package():
    before = list(sys.path)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = smain.main(["compare", "1.0.0", "2.0.0"])
    assert rc == 0
    assert buf.getvalue().strip() == "-1"
    assert sys.path == before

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
