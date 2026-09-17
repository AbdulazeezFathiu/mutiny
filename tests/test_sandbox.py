"""The sandbox executor, proved on a machine with no daemon.

The other half of what makes this a sandbox submission. `container.py` is the
executor the whole project argues for, and on a laptop with no Docker every line
of it is unexecuted code: the build, the flags a mutant runs under, the trick
that puts the mutant on stdin so nothing is ever written on the host, the
refcount that stops one worker deleting the image the others are using, and the
forced removal of a container whose run timed out. `tests/test_correctness.py`
holds it to ground truth when a daemon is there and prints SKIP when it is not,
and SKIP is what it prints on this machine and in any CI without a daemon.

So the binary is replaced rather than the module. `ContainerExecutor` already
takes the path to the docker client, because the interface was always meant to
be substitutable, and the stand-in here implements just enough of it to be
honest: build copies the context and keeps it, run starts from that copy and
throws it away afterwards, and `rm -f` kills a run in flight. Every argument the
real client would receive is recorded, and the verdicts the executor produces
are held to the same ground truth the local one is.

What this cannot prove is that Docker behaves as described. What it does prove
is that this code asks it for the right things in the right order, which is the
part that can be wrong here.
"""
import os
import shutil
import stat
import sys
import tempfile
import textwrap

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mutiny import engine
from mutiny.container import ContainerExecutor, docker_available
from mutiny.execute import LocalExecutor, Target, judge
from mutiny.mutate import generate

_ROOTS = []

# A client that behaves like the real one in the ways this code depends on: an
# image is a frozen copy of the context, a container is a throwaway copy of the
# image, and nothing a container does can reach the host tree.
FAKE_DOCKER = '''#!/usr/bin/env python3
import os, shutil, signal, subprocess, sys, tempfile

LOG = os.environ["FAKE_DOCKER_LOG"]
STORE = os.environ["FAKE_DOCKER_STORE"]
argv = sys.argv[1:]

with open(LOG, "a") as f:
    f.write("\\t".join(argv) + "\\n")

def image_dir(tag):
    return os.path.join(STORE, tag.replace("/", "_").replace(":", "_"))

if not argv:
    sys.exit(1)
verb = argv[0]

if verb == "info":
    sys.exit(int(os.environ.get("FAKE_DOCKER_INFO_RC", "0")))

if verb == "build":
    tag = argv[argv.index("-t") + 1]
    ctx = argv[-1]
    dest = image_dir(tag)
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(os.path.join(ctx, "repo"), dest)
    shutil.copy(os.path.join(ctx, "Dockerfile"), dest + ".Dockerfile")
    print("sha256:" + "0" * 12)
    sys.exit(0)

if verb == "rmi":
    for tag in argv[1:]:
        if tag.startswith("-"):
            continue
        shutil.rmtree(image_dir(tag), ignore_errors=True)
    sys.exit(0)

if verb == "rm":
    for name in argv[1:]:
        if name.startswith("-"):
            continue
        pidfile = os.path.join(STORE, name + ".pid")
        try:
            with open(pidfile) as f:
                os.killpg(int(f.read()), signal.SIGKILL)
        except (OSError, ValueError):
            pass
    sys.exit(0)

if verb == "run":
    i, name, interactive = 1, None, False
    while i < len(argv):
        a = argv[i]
        if a in ("--rm",):
            i += 1
        elif a == "-i":
            interactive = True
            i += 1
        elif a in ("--name", "--network", "-w", "--memory", "--memory-swap"):
            if a == "--name":
                name = argv[i + 1]
            i += 2
        else:
            break
    tag, rest = argv[i], argv[i + 1:]
    work = tempfile.mkdtemp(prefix="fake-container-")
    src = image_dir(tag)
    if os.path.isdir(src):
        shutil.rmtree(work)
        shutil.copytree(src, work)
    # An image nobody built here is a base image a real client would pull, and
    # it carries no repo. `measure_overhead` runs exactly that.
    try:
        if interactive:
            # `sh -c 'cat > "$0" && exec "$@"' <path> <command...>`: the mutant
            # arrives on stdin and the container writes it into its own copy.
            target, command = rest[3], rest[4:]
            data = sys.stdin.read()
            with open(os.path.join(work, target), "w") as f:
                f.write(data)
        else:
            command = rest
        try:
            os.setpgid(0, 0)
        except OSError:
            pass                      # already a session leader, which is fine
        if name:
            with open(os.path.join(STORE, name + ".pid"), "w") as f:
                f.write(str(os.getpgid(0)))
        p = subprocess.run(command, cwd=work)
        sys.exit(p.returncode)
    finally:
        shutil.rmtree(work, ignore_errors=True)

sys.exit(0)
'''

SOURCE = textwrap.dedent('''
    def grade(score):
        if score < 0 or score > 100:
            raise ValueError('out of range')
        if score >= 70:
            return 'pass'
        return 'fail'
''')

SUITE = textwrap.dedent('''
    import sys, os
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from grade import grade
    assert grade(85) == 'pass'
    assert grade(20) == 'fail'
''')


def client():
    """A docker client on disk, plus the log of everything it was asked."""
    d = tempfile.mkdtemp(prefix=f"mutiny-fakedocker-{os.getpid()}-")
    _ROOTS.append(d)
    path = os.path.join(d, "docker")
    with open(path, "w") as f:
        f.write(FAKE_DOCKER)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    store = os.path.join(d, "store")
    os.makedirs(store)
    log = os.path.join(d, "calls.log")
    open(log, "w").close()
    os.environ["FAKE_DOCKER_LOG"] = log
    os.environ["FAKE_DOCKER_STORE"] = store
    return path, log


def calls(log):
    return [line.split("\t") for line in open(log).read().splitlines() if line]


def build_repo(suite=SUITE, source=SOURCE):
    d = tempfile.mkdtemp(prefix=f"mutiny-sandbox-{os.getpid()}-")
    _ROOTS.append(d)
    os.makedirs(os.path.join(d, "tests"))
    open(os.path.join(d, "grade.py"), "w").write(source)
    open(os.path.join(d, "tests", "test_grade.py"), "w").write(suite)
    return Target(root=d, test_command=["python3", "tests/test_grade.py"],
                  timeout=60)


def ground_truth(target):
    """One fresh local copy per mutant. Slow, and beyond doubt."""
    out = {}
    for m in generate(SOURCE, "grade.py"):
        ex = LocalExecutor(target)
        ex.prepare()
        try:
            out[m.id] = judge(ex.with_mutant("grade.py", m.source))[0]
        finally:
            ex.cleanup()
    return out


# ------------------------------------------------------------------- verdicts

def test_the_sandbox_executor_reaches_the_same_verdicts_as_ground_truth():
    """A second executor is a second chance to get every verdict wrong, and the
    whole argument for this one is that the local path silently corrupted
    verdicts twice. Without a daemon this comparison is skipped, which means the
    sandbox path ships on the strength of the comment above it."""
    docker, _ = client()
    t = build_repo()
    truth = ground_truth(t)
    for workers in (1, 2):
        r = engine.run(t, workers=workers,
                       executor_factory=lambda: ContainerExecutor(t, docker=docker))
        got = {v.mutant.id: v.outcome for v in r.verdicts}
        wrong = {k: (truth[k], got.get(k)) for k in truth if got.get(k) != truth[k]}
        assert not wrong, f"workers={workers} disagreed on {len(wrong)}: {wrong}"
        assert not r.flaky, r.flaky
    assert any(v == "survived" for v in truth.values()), "the fixture proves nothing"
    print(f"PASS the sandbox executor reproduces all {len(truth)} verdicts at "
          "1 and 2 workers")


def test_each_container_starts_from_the_image_and_not_the_last_mutant():
    """Both local executor bugs were the same shape: a mutant ran against what
    the one before it left behind. The claim for containers is that the shape
    cannot exist, and a claim is not a test."""
    docker, _ = client()
    t = build_repo()
    ex = ContainerExecutor(t, docker=docker)
    try:
        ex.prepare()
        tagged = lambda tag: SOURCE.replace("'pass'", f"'{tag}'") + \
            f"\nprint('MUTANT-{tag}')\n"
        first = ex.with_mutant("grade.py", tagged("FIRST"))
        second = ex.with_mutant("grade.py", tagged("SECOND"))
        blob = second.stdout + second.stderr
        assert not first.passed and not second.passed
        assert "MUTANT-SECOND" in blob, blob[-400:]
        assert "MUTANT-FIRST" not in blob, blob[-400:]
    finally:
        ex.cleanup()
    print("PASS each container starts from the image, carrying nothing forward")


def test_the_mutant_never_touches_the_repository_being_tested():
    """The local executor writes the mutant into a copy and restores it
    afterwards, and a restore that lands in the wrong place is bug one. Here
    there is no host side write at all, which is the property worth pinning: if
    a refactor ever reintroduced one, every verdict would depend on the order the
    pool happened to run in."""
    docker, log = client()
    t = build_repo()
    ex = ContainerExecutor(t, docker=docker)
    try:
        ex.prepare()
        ex.with_mutant("grade.py", "def grade(score):\n    return 'always'\n")
    finally:
        ex.cleanup()
    assert "'pass'" in open(os.path.join(t.root, "grade.py")).read()
    run = [c for c in calls(log) if c[0] == "run"][0]
    # On stdin, written by the container into its own filesystem. The command is
    # the contract: change it and the mutant silently never arrives, every suite
    # passes, and every mutant is published as a finding.
    assert "-i" in run, run
    assert 'cat > "$0" && exec "$@"' in run, run
    assert run[run.index('cat > "$0" && exec "$@"') + 1] == "grade.py", run
    print("PASS the mutant arrives on stdin and the repository is never written to")


# ---------------------------------------------------------------------- flags

def test_a_mutant_runs_with_no_network_unless_someone_asks_for_one():
    """A suite that reaches the internet turns one flaky call into a fabricated
    finding, and mutation testing multiplies that by the number of mutants."""
    docker, log = client()
    t = build_repo()
    ex = ContainerExecutor(t, docker=docker)
    try:
        ex.prepare()
        ex.run_tests()
    finally:
        ex.cleanup()
    run = [c for c in calls(log) if c[0] == "run"][0]
    assert run[run.index("--network") + 1] == "none", run
    print("PASS mutants run with the network off by default")


def test_no_memory_limit_is_set_unless_someone_asks():
    """A container killed by the OOM killer exits non-zero and is
    indistinguishable from a test that failed, so a limit set too low would
    manufacture kills and flatter every suite this is pointed at."""
    docker, log = client()
    t = build_repo()
    ex = ContainerExecutor(t, docker=docker)
    try:
        ex.prepare()
        ex.run_tests()
    finally:
        ex.cleanup()
    run = [c for c in calls(log) if c[0] == "run"][0]
    assert "--memory" not in run, run
    ex2 = ContainerExecutor(t, docker=docker, memory="512m")
    try:
        ex2.prepare()
        ex2.run_tests()
    finally:
        ex2.cleanup()
    run2 = [c for c in calls(log) if c[0] == "run"][-1]
    assert run2[run2.index("--memory") + 1] == "512m", run2
    assert run2[run2.index("--memory-swap") + 1] == "512m", run2
    print("PASS memory is unlimited unless asked for, and swap follows it")


def test_the_baseline_is_taken_in_the_same_place_the_mutants_run():
    """A baseline taken on the host and mutants taken in a container compares a
    suite against itself under two different environments, and every difference
    between them is scored as though a mutant had caused it."""
    docker, log = client()
    t = build_repo()
    r = engine.run(t, workers=1, max_mutants=1,
                   executor_factory=lambda: ContainerExecutor(t, docker=docker))
    assert r.verdicts
    runs = [c for c in calls(log) if c[0] == "run"]
    assert runs, "nothing ran in a container"
    assert any("-i" not in c for c in runs), "the baseline never ran in a container"
    print("PASS the baseline runs in a container, like the mutants it is compared to")


def test_dependencies_are_installed_into_the_image_not_per_mutant():
    """Installing per mutant would put a pip resolve and a network round trip in
    front of every one of a thousand runs, and would make the verdicts depend on
    what PyPI served that minute. Installing never is worse: every mutant fails
    to import the library under test, every verdict is "errored", and the report
    says nothing at all about a suite that was fine."""
    docker, _ = client()
    t = build_repo()
    open(os.path.join(t.root, "requirements.txt"), "w").write("pytest\n")
    ex = ContainerExecutor(t, docker=docker)
    try:
        ex.prepare()
        tag = ex.image
    finally:
        ex.cleanup()
    body = open(os.path.join(os.environ["FAKE_DOCKER_STORE"],
                             tag.replace("/", "_").replace(":", "_")
                             + ".Dockerfile")).read()
    assert "requirements.txt" in body and "pip install" in body, body
    # And it is the image that installs them, so the cost is paid once for the
    # whole run rather than once per mutant.
    assert body.index("pip install") < body.index("COPY repo/ /repo/"), body

    plain = build_repo()
    ex2 = ContainerExecutor(plain, docker=docker, install=False)
    try:
        ex2.prepare()
        tag2 = ex2.image
    finally:
        ex2.cleanup()
    body2 = open(os.path.join(os.environ["FAKE_DOCKER_STORE"],
                              tag2.replace("/", "_").replace(":", "_")
                              + ".Dockerfile")).read()
    assert "pip install" not in body2, body2
    print("PASS dependencies are baked into the image once, and can be declined")


def test_the_cost_of_a_container_is_measured_rather_than_claimed():
    """The number the README quotes. A measurement that reports zero, or raises
    on the runs that worked, is a claim about the price of isolation that nobody
    can check, in a project whose argument is that unchecked claims are what
    test suites are made of."""
    docker, log = client()
    cost = ContainerExecutor.measure_overhead(docker=docker, samples=2)
    assert cost > 0, cost
    runs = [c for c in calls(log) if c[0] == "run"]
    assert len(runs) == 2, runs
    assert runs[0][runs[0].index("--network") + 1] == "none", runs[0]
    # A client that cannot start a container has not measured anything, and
    # returning a number anyway would be an invented price.
    os.environ["FAKE_DOCKER_INFO_RC"] = "1"
    try:
        ContainerExecutor.measure_overhead(docker="definitely-not-docker",
                                           samples=1)
        raise AssertionError("it measured something with no client at all")
    except (RuntimeError, OSError):
        pass
    finally:
        os.environ.pop("FAKE_DOCKER_INFO_RC", None)
    print(f"PASS container overhead is measured, {cost * 1000:.0f}ms per mutant "
          "against the stand-in")


# ---------------------------------------------------------------- the lifecycle

def test_one_image_is_built_for_the_pool_and_removed_once_at_the_end():
    """Building per executor repeats an identical build once per worker and
    leaves one image per worker on the disk, which filled a 12GB disk during
    development. Removing it on the first cleanup is the opposite failure: the
    image is pulled out from under the workers still running."""
    docker, log = client()
    t = build_repo()
    pool = [ContainerExecutor(t, docker=docker) for _ in range(4)]
    for ex in pool:
        ex.prepare()
    assert len([c for c in calls(log) if c[0] == "build"]) == 1, calls(log)
    for ex in pool[:-1]:
        ex.cleanup()
    assert not [c for c in calls(log) if c[0] == "rmi"], "the image went early"
    # And the last executor out can still run, which is the failure the refcount
    # exists to prevent.
    assert pool[-1].run_tests().passed
    pool[-1].cleanup()
    assert len([c for c in calls(log) if c[0] == "rmi"]) == 1, calls(log)
    print("PASS the image is built once, shared, and removed by the last one out")


def test_a_run_that_times_out_does_not_leave_its_container_behind():
    """`--rm` deletes a container that exits, and a container that never exits
    never does. An orphan holds the image open, so cleanup cannot remove it
    either, and a thousand mutant run leaves a thousand of them."""
    docker, log = client()
    t = build_repo(suite="import time\ntime.sleep(600)\n")
    t.timeout = 3
    ex = ContainerExecutor(t, docker=docker)
    try:
        ex.prepare()
        run = ex.run_tests()
    finally:
        ex.cleanup()
    assert run.timed_out, run
    started = [c for c in calls(log) if c[0] == "run"][0]
    removed = [c for c in calls(log) if c[0] == "rm"]
    assert removed, "a timed out container was never removed"
    # By name, and by the name that was actually used. A removal aimed at
    # anything else leaves the container running and reports success.
    assert removed[0][-1] == started[started.index("--name") + 1], (removed, started)
    print("PASS a timed out run force removes the container it started")


def test_a_client_with_no_daemon_is_not_mistaken_for_a_working_one():
    """`docker` on PATH proves nothing: Docker Desktop ships the client and the
    daemon separately, and a client with no daemon fails several seconds into
    the first run rather than at the start of it. Answering yes here means every
    mutant errors and the report blames the code under test."""
    docker, _ = client()
    assert docker_available(docker) is True
    os.environ["FAKE_DOCKER_INFO_RC"] = "1"
    try:
        assert docker_available(docker) is False
    finally:
        os.environ.pop("FAKE_DOCKER_INFO_RC", None)
    assert docker_available("definitely-not-a-real-docker-binary") is False
    print("PASS a client without a daemon is reported as unavailable")


def test_the_image_says_not_to_write_bytecode():
    """The second local executor bug was Python running a previous mutant's
    cached bytecode. A fresh container cannot inherit one, but a suite that
    forks inside a container can still race itself, and the line costs nothing."""
    docker, _ = client()
    t = build_repo()
    ex = ContainerExecutor(t, docker=docker)
    try:
        ex.prepare()
        image_file = os.path.join(os.environ["FAKE_DOCKER_STORE"],
                                  ex.image.replace("/", "_").replace(":", "_")
                                  + ".Dockerfile")
        body = open(image_file).read()
    finally:
        ex.cleanup()
    assert "PYTHONDONTWRITEBYTECODE=1" in body, body
    assert "WORKDIR /repo" in body, body
    print("PASS the image the mutants run in writes no bytecode")


def test_the_cost_of_isolation_is_counted_rather_than_assumed():
    """A tool that says isolation is free is doing what it accuses test suites
    of. The overhead is per mutant and it is reported, so nobody has to guess."""
    docker, _ = client()
    t = build_repo()
    ex = ContainerExecutor(t, docker=docker)
    try:
        ex.prepare()
        assert ex.average_container_seconds == 0.0
        ex.run_tests()
        ex.run_tests()
        assert ex.containers == 2, ex.containers
        assert ex.average_container_seconds > 0, ex.average_container_seconds
    finally:
        ex.cleanup()
    print("PASS every container is counted and its cost is reported")


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    try:
        for fn in fns:
            fn()
    finally:
        for d in _ROOTS:
            shutil.rmtree(d, ignore_errors=True)
    print(f"\nall green ({len(fns)} tests)")
