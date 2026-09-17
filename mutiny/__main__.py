"""mutiny <repo> --test "<command>" [--only path] [--workers N] [--max N]

Two things change what this is rather than how fast it runs, and both are on
whenever they can be.

Containers put every mutant in its own filesystem, which is the only way to be
certain a verdict belongs to the mutant it is filed under: reusing a working
copy produced verdicts that were wrong in both directions, and for a tool whose
entire claim is that your tests are lying to you, inventing findings is the one
unrecoverable bug. Semantic mutants ask a model for the plausible wrong
implementation a tired engineer would actually write, rather than a flipped
operator, which is the half an AST cannot reach.

Neither is a flag you have to remember. If a Docker daemon is reachable the
mutants run in containers, and if a key is configured the model proposes
alongside the AST. `--no-docker` and `--no-semantic` opt out, and every run says
on stderr which of the two it actually got, because the failure worth
preventing is believing you ran the careful version when you did not.

`--docker-host` points the executor at a daemon somewhere else, which is how
this runs on real sandbox infrastructure rather than on a laptop. The isolation
is the product and the parallelism is the point: a thousand-mutant run wants a
thousand disposable filesystems, and that is a rented machine's job. Set it to a
Nebius AI Cloud instance and the mutants execute there.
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
    ap.add_argument("--docker", action="store_true", default=None,
                    help="run each mutant in its own container, so no mutant "
                         "can inherit anything from the one before it. On by "
                         "default whenever a daemon is reachable.")
    ap.add_argument("--image", default=container.DEFAULT_IMAGE,
                    help="base image the mutants run in")
    ap.add_argument("--network", default="none",
                    help="container network. 'none' by default: a suite that "
                         "reaches the internet turns one flaky call into a "
                         "fabricated finding")
    ap.add_argument("--semantic", action="store_true", default=None,
                    help="ask a model for plausible wrong implementations. On "
                         "by default whenever MUTINY_LLM_API_KEY is set.")
    ap.add_argument("--no-semantic", dest="semantic", action="store_false",
                    help="operator mutants only, even with a key configured")
    ap.add_argument("--no-docker", dest="docker", action="store_false",
                    help="run in local working copies even with a daemon up")
    ap.add_argument("--docker-host", metavar="URL", default=None,
                    help="a Docker daemon elsewhere, e.g. "
                         "ssh://user@host or tcp://host:2375. Point it at a "
                         "Nebius AI Cloud instance to run the mutants there.")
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

    if a.docker_host:
        # Inherited by every docker subprocess below, which is the whole of
        # what makes this run somewhere else. Set before availability is
        # checked, or the check interrogates the wrong daemon and a remote run
        # silently falls back to the laptop.
        os.environ["DOCKER_HOST"] = a.docker_host

    where = os.environ.get("DOCKER_HOST") or "this machine"
    factory = None
    if a.docker is None:
        # Unasked: take the careful path when it is available, and say which
        # one was taken either way. Quietly getting isolation is safe; quietly
        # not getting it is how a verdict ends up trusted more than it deserves.
        a.docker = container.docker_available()
        sys.stderr.write(
            f"containers: {'yes, on ' + where if a.docker else 'no daemon reachable, running in local working copies'}\n")
    if a.docker:
        if not container.docker_available():
            # Refused rather than quietly falling back to the local executor.
            # Asking for isolation and silently not getting it is how a verdict
            # ends up trusted more than it deserves.
            sys.stderr.write(f"no Docker daemon at {where}: start it, point "
                             f"--docker-host somewhere that has one, or pass "
                             f"--no-docker to run in local working copies\n")
            return 2
        factory = lambda: container.ContainerExecutor(
            t, image=a.image, network=a.network)

    proposer = None
    if a.semantic is not False:
        m = semantic.from_env()
        if m is None:
            # Not an error when it was never asked for, and not a silence when
            # it was: an operator who typed --semantic and got AST mutants has
            # to be told, or they will read the score as covering both.
            note = ("--semantic needs MUTINY_LLM_API_KEY, and MUTINY_LLM_BASE_URL "
                    "for anything but Nebius. Running the operator mutants alone.\n"
                    if a.semantic else
                    "semantic mutants: off, no MUTINY_LLM_API_KEY set\n")
            sys.stderr.write(note)
        else:
            sys.stderr.write(f"semantic mutants: yes, {m.model} via "
                             f"{m.base_url}\n")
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
