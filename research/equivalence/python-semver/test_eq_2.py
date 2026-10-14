"""Written by mutiny's repair agent, and verified before it was kept.

Your suite passed with this change applied to src/semver/_deprecated.py:66:
    or -> and
This file fails on that change and passes on the code as written.
"""
# mutiny-mutant: src/semver/_deprecated.py:66:12:boolop:or->and
import os as _os, sys as _sys
_ROOT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")
for _p in (_ROOT, _os.path.join(_ROOT, 'src')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

import warnings
import semver


def test_deprecated_message_uses_replace_name():
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        v = semver.parse_version_info("1.2.3")
    assert v.major == 1
    msgs = [str(x.message) for x in w]
    assert any("Use 'semver.version.Version.parse' instead." in m for m in msgs), msgs


def test_deprecated_message_without_replace_uses_func_name():
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        semver.bump_major("1.2.3")
    msgs = [str(x.message) for x in w]
    assert any("Use the respective 'semver.Version.bump_major' instead." in m for m in msgs), msgs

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
