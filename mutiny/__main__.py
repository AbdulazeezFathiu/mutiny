"""mutiny <repo> --test "<command>" [--only path] [--workers N] [--max N]

Two flags change what this is rather than how fast it runs.

`--docker` puts every mutant in its own container, which is the only way to be
certain a verdict belongs to the mutant it is filed under. `--semantic` asks a
model for the plausible wrong implementation rather than a flipped operator,
which is the half an AST cannot reach. Both are off by default, because the tool
has to work on a laptop with no daemon and no key.
"""
import argparse
import os
import shlex
import sys

from .execute import Target
from . import container, engine, semantic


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
    ap.add_argument("--docker", action="store_true",
                    help="run each mutant in its own container, so no mutant "
                         "can inherit anything from the one before it")
    ap.add_argument("--image", default=container.DEFAULT_IMAGE,
                    help="base image the mutants run in")
    ap.add_argument("--network", default="none",
                    help="container network. 'none' by default: a suite that "
                         "reaches the internet turns one flaky call into a "
                         "fabricated finding")
    ap.add_argument("--semantic", action="store_true",
                    help="also ask a model for plausible wrong implementations "
                         "(needs MUTINY_LLM_API_KEY)")
    ap.add_argument("--semantic-per-function", type=int, default=2,
                    dest="per_function")
    a = ap.parse_args(argv)

    t = Target(root=os.path.abspath(a.repo),
               test_command=shlex.split(a.test),
               source_globs=a.only or ["**/*.py"],
               timeout=a.timeout)

    def tick(done, total):
        pct = done * 100 // max(1, total)
        sys.stderr.write(f"\r  {done}/{total} mutants ({pct}%)")
        sys.stderr.flush()

    factory = None
    if a.docker:
        if not container.docker_available():
            # Refused rather than quietly falling back to the local executor.
            # Asking for isolation and silently not getting it is how a verdict
            # ends up trusted more than it deserves.
            sys.stderr.write("no Docker daemon: start it, or drop --docker to "
                             "run in local working copies\n")
            return 2
        factory = lambda: container.ContainerExecutor(
            t, image=a.image, network=a.network)

    proposer = None
    if a.semantic:
        m = semantic.from_env()
        if m is None:
            sys.stderr.write("--semantic needs MUTINY_LLM_API_KEY, and "
                             "MUTINY_LLM_BASE_URL for anything but Nebius. "
                             "Running the operator mutants alone.\n")
        else:
            sys.stderr.write(f"semantic mutants from {m.model}\n")
            proposer = semantic.hook(m, per_function=a.per_function)

    r = engine.run(t, workers=a.workers, max_mutants=a.max_mutants,
                   executor_factory=factory, semantic=proposer, progress=tick)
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
