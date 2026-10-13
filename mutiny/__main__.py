"""mutiny <repo> --test "<command>" [--only path] [--workers N] [--max N]
          [--diff-base REF] [--json PATH] [--repair [--pr gitlab|github]]
mutiny repair <repo> --findings PATH [--pr gitlab|github [--live]]
mutiny verify <repo> --findings PATH --mutant N --test-file PATH
mutiny reverify <repo> [--since REF] [--allow-stale]

`--repair` turns findings into fixes: for every confirmed survivor the repair
agent drafts a test, proves it passes on the code as written and fails on the
mutant, and (with `--pr`) opens a pull or merge request carrying that proof.
`verify` is the same proof on its own, for a test somebody else wrote, which is
how a GitLab Duo agent or any other coding agent hands its work to mutiny to be
checked rather than trusted. `reverify` runs that proof again on every
committed test_mutiny_*.py, against the mutant its header names, so a pipeline
can refuse a test an agent committed on its own say-so.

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


def _repair_args(ap):
    g = ap.add_argument_group("repair")
    g.add_argument("--max-repairs", type=int, default=10,
                   help="survivors to spend the model on, most valuable first")
    g.add_argument("--repair-attempts", type=int, default=3)
    g.add_argument("--repair-command", default="python3 {file}",
                   help="how to run one generated test file; {file} is its path")
    g.add_argument("--out", default="mutiny-out",
                   help="where the proven tests, repair.json and PR.md go")
    g.add_argument("--pr", choices=["gitlab", "github"], default=None,
                   help="open a merge/pull request with the proven tests. A dry "
                        "run (files and description written to --out, nothing "
                        "sent) unless --live is also given")
    g.add_argument("--live", action="store_true",
                   help="really call the forge API. Needs a token")
    g.add_argument("--base", default=os.getenv("CI_MERGE_REQUEST_SOURCE_BRANCH_NAME")
                   or os.getenv("CI_DEFAULT_BRANCH") or "main",
                   help="branch the tests are proposed against")
    g.add_argument("--mr", type=int, default=(int(os.environ["CI_MERGE_REQUEST_IID"])
                   if os.getenv("CI_MERGE_REQUEST_IID", "").isdigit() else None),
                   help="also comment the evidence on this merge/pull request")
    g.add_argument("--push", action="store_true",
                   help="hands-off: commit the tests onto --base instead of "
                        "opening a separate change")


def _do_repair(a, t, survivors, findings=None) -> int:
    from . import repair, publish
    writer = repair.writer_from_env()
    if writer is None:
        sys.stderr.write("repair needs a model: set MUTINY_LLM_BASE_URL (Ollama, "
                         "llama.cpp) or MUTINY_LLM_API_KEY\n")
        return 2
    sys.stderr.write(f"repair: {len(survivors)} survivor(s), model {writer.model}\n")

    def tick(i, m):
        sys.stderr.write(f"  repairing {i}: {m.path}:{m.line} "
                         f"{m.original} -> {m.mutated}\n")
    checker = repair.Checker(t, command=a.repair_command)
    run = repair.repair_all(survivors, t, writer, checker=checker,
                            max_repairs=a.max_repairs,
                            attempts=a.repair_attempts, progress=tick)
    repair.write_out(run, a.out)
    print(run.summary())
    if a.pr or run.accepted:
        try:
            forge = publish.forge_from_env(a.pr, a.live, a.out)
            where = publish.publish(run, forge, base=a.base, findings=findings,
                                    mr=a.mr, mode="push" if a.push else "change")
        except publish.PublishError as e:
            sys.stderr.write(f"publish: {e}\n")
            return 3
        if where:
            print(f"\n{'opened' if forge.kind != 'dry-run' else 'dry run, wrote'}: {where}")
    return 0


def repair_main(argv) -> int:
    from . import repair
    ap = argparse.ArgumentParser(prog="mutiny repair")
    ap.add_argument("repo")
    ap.add_argument("--findings", required=True, help="JSON from `mutiny --json`")
    ap.add_argument("--test", default=None, help="the suite command; defaults to "
                    "the one recorded in the findings")
    ap.add_argument("--timeout", type=float, default=120.0)
    _repair_args(ap)
    a = ap.parse_args(argv)
    import json
    findings = json.load(open(a.findings, encoding="utf-8"))
    cmd = shlex.split(a.test) if a.test else findings["test_command"]
    t = Target(root=os.path.abspath(a.repo), test_command=cmd, timeout=a.timeout)
    survivors = repair.load_findings(a.findings, t.root)
    stale = len(findings.get("survivors", [])) - len(survivors)
    if stale:
        sys.stderr.write(f"repair: {stale} finding(s) skipped, their file has "
                         "changed since they were found\n")
    return _do_repair(a, t, survivors, findings)


def _body(src: str) -> str:
    """The test functions of a file, without mutiny's header and runner or an
    agent's own sys.path setup."""
    from . import repair
    marker = "_sys.path.insert(0, _p)"
    return (src.split(marker, 1)[-1].split('\n\nif __name__ == "__main__":')[0]
            if marker in src else repair.strip_path_setup(src))


def _prove(root: str, test_rel: str, src: str, m, command: str, timeout: float,
           test_command=None) -> dict:
    """Run one test file on the code as written and on the mutant, twice
    each, each in a fresh copy. Proven only if it passes on one and fails on
    the other every time."""
    from . import repair
    t = Target(root=root, test_command=test_command or ["true"], timeout=timeout)
    checker = repair.Checker(t, command=command)
    orig = [checker.run(test_rel, src) for _ in range(2)]
    mut = [checker.run(test_rel, src, m) for _ in range(2)]
    verdicts = [repair.kills(r) for r in mut]
    proven = all(r.passed for r in orig) and all(ok for ok, _ in verdicts)
    why = ("passes on the code as written and fails on the mutant, twice each"
           if proven else
           "fails on the code as written" if not all(r.passed for r in orig)
           else next(w for ok, w in verdicts if not ok))
    return {"proven": proven, "why": why, "mutant": m.id,
            "original_output": repair._tail(orig[0], 400),
            "mutant_output": repair._tail(mut[0], 800)}


def verify_main(argv) -> int:
    """Prove or refute one test against one survivor. Exit 0 only on proof."""
    import json
    from . import repair
    ap = argparse.ArgumentParser(prog="mutiny verify")
    ap.add_argument("repo")
    ap.add_argument("--findings", required=True)
    ap.add_argument("--mutant", required=True,
                    help="index into the findings' survivors, or a mutant id")
    ap.add_argument("--test-file", required=True,
                    help="path of the test, relative to the repo")
    ap.add_argument("--command", default="python3 {file}")
    ap.add_argument("--timeout", type=float, default=120.0)
    a = ap.parse_args(argv)
    root = os.path.abspath(a.repo)
    data = json.load(open(a.findings, encoding="utf-8"))
    survivors = repair.load_findings(a.findings, root)
    m = (survivors[int(a.mutant)] if a.mutant.isdigit() and int(a.mutant) < len(survivors)
         else next((s for s in survivors if s.id == a.mutant), None))
    if m is None:
        print(json.dumps({"proven": False, "why": "no such survivor, or its file "
                          "has changed since it was found"}))
        return 2
    path = os.path.join(root, a.test_file)
    src = open(path, encoding="utf-8").read()
    body = _body(src)
    why = repair.vet(body)
    if why:
        print(json.dumps({"proven": False, "why": f"rejected unread: {why}"}))
        return 1
    # An agent's test, normalised in place: the header that makes it importable
    # from anywhere and names the mutant it is proven against, and the runner
    # that makes it a script. The file that is proven is the file that gets
    # committed, and its header is what `reverify` proves it against again.
    wrapped = repair.wrap(body, a.test_file, m)
    if wrapped != src:
        src = wrapped
        with open(path, "w", encoding="utf-8") as f:
            f.write(src)
    res = _prove(root, a.test_file, src, m, a.command, a.timeout, data["test_command"])
    print(json.dumps(res, indent=1))
    return 0 if res["proven"] else 1


def reverify_main(argv) -> int:
    """Prove every committed test_mutiny_*.py again, from its own header.

    For a pipeline: the Duo flow's publish step commits what its repair step
    reported as proven, and this is the check that does not take either
    model's word for it. Exit 1 if any test is not proven now.
    """
    import glob
    import json
    import subprocess
    from . import repair
    ap = argparse.ArgumentParser(prog="mutiny reverify")
    ap.add_argument("repo")
    ap.add_argument("--tests", default="**/test_mutiny_*.py",
                    help="glob of the tests to re-prove, relative to the repo")
    ap.add_argument("--since", metavar="REF", default=None,
                    help="only tests added or changed since this git ref, e.g. "
                         "the merge request's diff base")
    ap.add_argument("--findings", default=None,
                    help="where to find model-written (semantic) mutants, "
                         "which cannot be rebuilt from the code")
    ap.add_argument("--allow-stale", action="store_true",
                    help="pass tests whose mutant no longer exists because the "
                         "code changed since they were proven")
    ap.add_argument("--command", default="python3 {file}")
    ap.add_argument("--timeout", type=float, default=120.0)
    a = ap.parse_args(argv)
    root = os.path.abspath(a.repo)
    files = sorted(os.path.relpath(p, root) for p in
                   glob.glob(os.path.join(root, a.tests), recursive=True))
    if a.since:
        changed = subprocess.run(
            ["git", "-C", root, "diff", "--relative", "--name-only",
             "--diff-filter=AM", a.since], capture_output=True, text=True,
            check=True).stdout.split()
        files = [f for f in files if f in changed]
    results = []
    for rel in files:
        src = open(os.path.join(root, rel), encoding="utf-8").read()
        m, why = repair.mutant_named_in(src, root, a.findings)
        if m is None:
            results.append({"file": rel, "status": "stale" if why.startswith("stale")
                            else "failed", "why": why})
        elif repair.vet(_body(src)):
            results.append({"file": rel, "status": "failed", "mutant": m.id,
                            "why": "rejected unread: " + repair.vet(_body(src))})
        else:
            res = _prove(root, rel, src, m, a.command, a.timeout)
            results.append({"file": rel, "status": "proven" if res["proven"] else "failed",
                            **{k: res[k] for k in ("mutant", "why", "mutant_output")}})
        r = results[-1]
        sys.stderr.write(f"{r['status']:>7}  {rel}  {r.get('mutant', '')}\n")
    count = {k: sum(r["status"] == k for r in results) for k in ("proven", "failed", "stale")}
    print(json.dumps({**count, "tests": results}, indent=1))
    ok = count["failed"] == 0 and (a.allow_stale or count["stale"] == 0)
    sys.stderr.write(f"reverify: {count['proven']} proven, {count['failed']} failed, "
                     f"{count['stale']} stale -> {'ok' if ok else 'FAIL'}\n")
    return 0 if ok else 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "repair":
        return repair_main(argv[1:])
    if argv and argv[0] == "verify":
        return verify_main(argv[1:])
    if argv and argv[0] == "reverify":
        return reverify_main(argv[1:])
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
    ap.add_argument("--diff-base", metavar="REF", default=None,
                    help="only mutate functions changed since this git ref, "
                         "e.g. origin/main on a merge request")
    ap.add_argument("--json", metavar="PATH", dest="json_out",
                    help="write the confirmed survivors, with their source, "
                         "for `mutiny repair` or an agent to pick up")
    ap.add_argument("--repair", action="store_true",
                    help="write and prove a killing test for each survivor")
    ap.add_argument("--fail-under", type=float, default=None, metavar="PCT",
                    help="exit 4 when the mutation score is below this, so a "
                         "pipeline can gate a merge on it")
    _repair_args(ap)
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
            note = ("--semantic needs a model: MUTINY_LLM_BASE_URL for a local "
                    "server (Ollama, llama.cpp), or MUTINY_LLM_API_KEY for a "
                    "hosted one. Running the operator mutants alone.\n"
                    if a.semantic else
                    "semantic mutants: off, no MUTINY_LLM_BASE_URL or "
                    "MUTINY_LLM_API_KEY set\n")
            sys.stderr.write(note)
        else:
            sys.stderr.write(f"semantic mutants: yes, {m.model} via "
                             f"{m.base_url}\n")
            proposer = semantic.hook(m, per_function=a.per_function)

    keep = None
    if a.diff_base:
        from . import scope
        changed = scope.changed_lines(t.root, a.diff_base)
        sys.stderr.write(f"scope: {sum(len(v) for v in changed.values())} changed "
                         f"line(s) in {len(changed)} file(s) since {a.diff_base}\n")
        keep = scope.keeper(changed)

    r = engine.run(t, workers=a.workers, max_mutants=a.max_mutants,
                   executor_factory=factory, semantic=proposer, progress=tick,
                   keep=keep)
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

    findings = None
    if a.json_out:
        from .repair import dump_findings
        findings = dump_findings(r, t, a.json_out)
        print(f"\nwrote {a.json_out}")
    if a.html:
        from .report import render
        render(r, t, a.html)
        print(f"\nwrote {a.html}")
    code = 0
    if a.repair and r.survived:
        print()
        code = _do_repair(a, t, [v.mutant for v in r.survived], findings
                          or {"killed": len(r.killed), "survived": len(r.survived)})
    if a.fail_under is not None and r.viable and r.score * 100 < a.fail_under:
        print(f"\nmutation score {r.score * 100:.0f}% is under the "
              f"{a.fail_under:.0f}% this pipeline requires")
        return code or 4
    return code


if __name__ == "__main__":
    sys.exit(main())
