"""Written by mutiny's repair agent, and verified before it was kept.

Your suite passed with this change applied to slugify/_legacy.py:159:
    > -> >=
This file fails on that change and passes on the code as written.
"""
# mutiny-mutant: slugify/_legacy.py:159:7:compare:>->>=
import os as _os, sys as _sys
_ROOT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")
for _p in (_ROOT, _os.path.join(_ROOT, 'src')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

from slugify import slugify


def test_max_length_zero_keeps_post_replacement_dashes():
    out = slugify('a b', replacements=[['a', '-x-']], replacement_stage='post', max_length=0)
    assert out == '-x--b'


def test_negative_max_length_is_ignored():
    assert slugify('hello world', max_length=-1) == 'hello-world'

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
