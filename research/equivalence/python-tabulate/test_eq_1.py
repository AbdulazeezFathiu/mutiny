"""Written by mutiny's repair agent, and verified before it was kept.

Your suite passed with this change applied to tabulate/__init__.py:1118:
    the value -> None
This file fails on that change and passes on the code as written.
"""
# mutiny-mutant: tabulate/__init__.py:1118:8:return:the value->None
import os as _os, sys as _sys
_ROOT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")
for _p in (_ROOT, _os.path.join(_ROOT, 'src')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

import tabulate


def test_visible_width_without_wide_chars_mode():
    saved = tabulate.WIDE_CHARS_MODE
    tabulate.WIDE_CHARS_MODE = False
    try:
        assert tabulate._visible_width("\x1b[31mhello\x1b[0m") == 5
        assert tabulate._visible_width("abc") == 3
    finally:
        tabulate.WIDE_CHARS_MODE = saved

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
