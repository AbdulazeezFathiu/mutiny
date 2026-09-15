"""mutiny <repo> --test "<command>" [--only path] [--workers N] [--max N]"""
import argparse
import os
import shlex
import sys

from .execute import Target
from . import engine


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mutiny")
    ap.add_argument("repo")
    ap.add_argument("--test", required=True, help="command that runs the suite")
    ap.add_argument("--only", action="append", default=None,
                    help="restrict to these source globs")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max", type=int, default=None, dest="max_mutants")
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--html", metavar="PATH",
                    help="also write a self-contained HTML report")
    a = ap.parse_args(argv)

    t = Target(root=os.path.abspath(a.repo),
               test_command=shlex.split(a.test),
               source_globs=a.only or ["**/*.py"],
               timeout=a.timeout)

    def tick(done, total):
        pct = done * 100 // max(1, total)
        sys.stderr.write(f"\r  {done}/{total} mutants ({pct}%)")
        sys.stderr.flush()

    r = engine.run(t, workers=a.workers, max_mutants=a.max_mutants, progress=tick)
    sys.stderr.write("\r" + " " * 40 + "\r")

    print(r.summary())
    if r.survived:
        print("\nWhat this suite would wave through:\n")
        for path, vs in r.by_file().items():
            print(f"  {path}")
            for v in vs[:12]:
                print(f"    line {v.mutant.line:<5} {v.mutant.original} -> {v.mutant.mutated}")
            if len(vs) > 12:
                print(f"    ... and {len(vs) - 12} more")
            print()
    for path, why in r.skipped:
        print(f"  skipped {path}: {why}")

    if a.html:
        from .report import render
        render(r, t, a.html)
        print(f"\nwrote {a.html}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
