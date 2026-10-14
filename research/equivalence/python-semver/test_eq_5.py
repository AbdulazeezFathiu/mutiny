"""Written by mutiny's repair agent, and verified before it was kept.

Your suite passed with this change applied to src/semver/version.py:744:
    the value -> None
This file fails on that change and passes on the code as written.
"""
# mutiny-mutant: src/semver/version.py:744:16:return:the value->None
import os as _os, sys as _sys
_ROOT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")
for _p in (_ROOT, _os.path.join(_ROOT, 'src')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

import sys
import types

# Provide a stand-in for the optional native parsing backend so that the
# backend branch of Version.parse is exercised.
_backend = types.ModuleType("fast_semver_rs_backend")


def _parse_parts(text):
    major, minor, patch = text.split(".")
    return (int(major), int(minor), int(patch), None, None)


_backend.parse_parts = _parse_parts
sys.modules["fast_semver_rs_backend"] = _backend

import semver  # noqa: E402


def test_parse_with_native_backend_returns_version():
    v = semver.Version.parse("1.2.3")
    assert v is not None
    assert (v.major, v.minor, v.patch) == (1, 2, 3)
    assert str(v) == "1.2.3"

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
