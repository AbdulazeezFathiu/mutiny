"""Written by mutiny's repair agent, and verified before it was kept.

Your suite passed with this change applied to slugify/__main__.py:26:
    'Output string length, 0 for no limit' -> ''
This file fails on that change and passes on the code as written.
"""
# mutiny-mutant: slugify/__main__.py:26:29:constant:'Output string length, 0 for no limit'->''
import os as _os, sys as _sys
_ROOT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")
for _p in (_ROOT, _os.path.join(_ROOT, 'src')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

import contextlib
import io

from slugify.__main__ import parse_args


def test_max_length_help_text():
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            parse_args(['slugify', '--help'])
    except SystemExit:
        pass
    out = ' '.join(buf.getvalue().split())
    assert 'Output string length, 0 for no limit' in out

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
