"""Verdicts must be right. Everything else about this tool is decoration.

Mutiny's entire claim is that your tests are lying to you. A tool that invents
survivors is worse than no tool: it sends people to write tests for holes that
do not exist, and it discredits the real findings sitting next to them.

So the suite is built around ground truth computed the slow, unimpeachable way,
with a fresh copy of the repo per mutant, which cannot be contaminated by
anything. The fast paths are then required to agree with it exactly.

Two real bugs were caught this way, and neither was visible without it:

  1. Executors were handed to threads round-robin, so two mutants could share a
     working directory and one's restore landed on top of the other's mutant.
  2. Reusing a directory at all let Python run a previous mutant's cached
     bytecode, because a mutation often changes neither the file's size nor its
     mtime beyond the filesystem's granularity.

Both produced wrong verdicts in both directions, which is exactly the failure
mode that would be invisible without a ground truth to check against.
"""
import os
import sys
import tempfile
import textwrap

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mutiny import engine
from mutiny.container import ContainerExecutor, docker_available
from mutiny.execute import LocalExecutor, Target, judge
from mutiny.mutate import generate

SOURCE = textwrap.dedent('''
    def grade(score):
        if score < 0 or score > 100:
            raise ValueError('out of range')
        if score >= 70:
            return 'pass'
        return 'fail'
''')

# Deliberately weak: it samples the middle of each branch and pins no boundary.
SUITE = textwrap.dedent('''
    import sys, os
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from grade import grade
    assert grade(85) == 'pass'
    assert grade(20) == 'fail'
''')


def build():
    d = tempfile.mkdtemp(prefix="mutiny-test-")
    os.makedirs(os.path.join(d, "tests"))
    open(os.path.join(d, "grade.py"), "w").write(SOURCE)
    open(os.path.join(d, "tests", "test_grade.py"), "w").write(SUITE)
    return Target(root=d, test_command=["python3", "tests/test_grade.py"],
                  timeout=30)


def ground_truth():
    """One fresh copy per mutant. Slow and beyond doubt."""
    out = {}
    for m in generate(SOURCE, "grade.py"):
        ex = LocalExecutor(build())
        ex.prepare()
        try:
            out[m.id] = judge(ex.with_mutant("grade.py", m.source))[0]
        finally:
            ex.cleanup()
    return out


TRUTH = ground_truth()
# Asked once. `docker info` takes seconds against a daemon that is starting, and
# asking per test turned a cheap skip into a slow one.
DOCKER = docker_available()


def test_the_weak_suite_really_does_miss_things():
    survived = [k for k, v in TRUTH.items() if v == "survived"]
    assert survived, "the fixture suite is meant to be missing boundaries"
    assert any(":constant:" in k for k in survived), "boundary values should survive"
    print(f"PASS ground truth: {len(survived)} of {len(TRUTH)} mutants survive "
          "this suite")


def test_every_worker_count_agrees_with_ground_truth():
    """Regression for both the shared-directory race and the stale bytecode.

    Each of those produced wrong verdicts in both directions, and each only
    appeared under repeated runs in a reused directory, so this repeats.
    """
    for workers in (1, 2, 4, 8):
        for attempt in range(2):
            got = {v.mutant.id: v.outcome
                   for v in engine.run(build(), workers=workers).verdicts}
            wrong = {k: (TRUTH[k], got.get(k)) for k in TRUTH
                     if got.get(k) != TRUTH[k]}
            assert not wrong, (
                f"workers={workers} attempt={attempt} disagreed with ground "
                f"truth on {len(wrong)}: {wrong}")
    print("PASS 1, 2, 4 and 8 workers all agree with ground truth, twice each")


def test_the_container_executor_agrees_with_ground_truth():
    """The sandbox path has to earn the same trust the local one did.

    A second executor is a second chance to get verdicts wrong, and an executor
    that is merely plausible is worthless: the whole reason for running mutants
    in containers is that a reused working directory silently corrupted verdicts
    twice. So the container executor is held to the same ground truth as the
    local one, computed the slow way with a fresh copy per mutant, and 1 and 2
    workers must both reproduce it exactly.

    Skipped rather than failed without Docker. This tool has to run on a laptop
    with no daemon, and a suite that goes red for the absence of something
    optional teaches people to ignore it.
    """
    if not DOCKER:
        print("SKIP no Docker daemon, container executor not exercised")
        return
    cost = ContainerExecutor.measure_overhead()
    for workers in (1, 2):
        t = build()
        r = engine.run(t, workers=workers,
                       executor_factory=lambda t=t: ContainerExecutor(t))
        got = {v.mutant.id: v.outcome for v in r.verdicts}
        wrong = {k: (TRUTH[k], got.get(k)) for k in TRUTH if got.get(k) != TRUTH[k]}
        assert not wrong, (
            f"the container executor disagreed with ground truth on "
            f"{len(wrong)} of {len(TRUTH)} at workers={workers}: {wrong}")
        assert not r.flaky, f"a container run reported flaky verdicts: {r.flaky}"
    # Said out loud, because isolation is bought not given. This is the floor
    # every mutant pays before its suite has run a line.
    print(f"PASS the container executor reproduces ground truth at 1 and 2 "
          f"workers, at {cost:.2f}s of container per mutant")


def test_a_container_starts_from_the_source_not_the_last_mutant():
    """The claim that makes containers worth their cost, tested directly.

    Both local executor bugs were the same shape: a mutant ran against state
    left behind by the one before it. Here the same file is mutated twice in a
    row through one executor, and the second run has to see the second mutant
    and nothing of the first. If a container ever inherited the previous one's
    filesystem, this is where it would show.
    """
    if not DOCKER:
        print("SKIP no Docker daemon")
        return
    t = build()
    ex = ContainerExecutor(t)
    try:
        ex.prepare()
        # The marker is printed at import rather than returned, because a
        # traceback echoes the source line that failed and not the value it
        # produced, so a returned marker never reaches the output at all.
        def tagged(tag):
            return (SOURCE.replace("'pass'", f"'{tag}'")
                    + f"\nprint('MUTANT-{tag}')\n")

        first = ex.with_mutant("grade.py", tagged("FIRST"))
        second = ex.with_mutant("grade.py", tagged("SECOND"))
        blob = second.stdout + second.stderr
        assert not first.passed and not second.passed
        assert "MUTANT-SECOND" in blob, blob[-400:]
        assert "MUTANT-FIRST" not in blob, blob[-400:]
        # And the repo itself is untouched: nothing was ever written on the host.
        assert "'pass'" in open(os.path.join(t.root, "grade.py")).read()
    finally:
        ex.cleanup()
    print("PASS each container starts from the image, carrying nothing from the "
          "mutant before it")


def test_a_failing_suite_is_refused():
    """Survivors from a suite that was already red mean nothing."""
    t = build()
    open(os.path.join(t.root, "tests", "test_grade.py"), "a").write(
        "\nassert grade(50) == 'pass'   # deliberately wrong\n")
    try:
        engine.run(t, workers=1)
        raise AssertionError("it ran against a red suite")
    except RuntimeError as e:
        assert "does not pass" in str(e)
    print("PASS a suite that is already failing is refused, not scored")


def test_a_mutant_that_cannot_run_is_not_a_kill():
    """Crediting the tests for a mutant the interpreter rejected flatters them
    for something they never did."""
    from mutiny.execute import Run
    outcome, _ = judge(Run(False, 0.1, 1, stdout="", stderr="SyntaxError: bad"))
    assert outcome == "errored", outcome
    outcome, _ = judge(Run(False, 0.1, 1, stdout="AssertionError", stderr=""))
    assert outcome == "killed", outcome
    print("PASS an unrunnable mutant is errored, not killed")


def test_a_hanging_suite_is_a_kill_not_a_survivor():
    from mutiny.execute import Run
    outcome, why = judge(Run(False, 300.0, -1, timed_out=True))
    assert outcome == "killed" and "hung" in why
    print("PASS a suite that hangs counts as having failed")


def test_the_score_ignores_mutants_that_never_ran():
    r = engine.Report(target="x", baseline_seconds=1.0)

    class M:
        path = "a.py"
    r.verdicts = [
        engine.Verdict(M(), "killed", 0.1),
        engine.Verdict(M(), "survived", 0.1),
        engine.Verdict(M(), "errored", 0.1),
        engine.Verdict(M(), "errored", 0.1),
    ]
    assert r.score == 0.5, r.score
    print("PASS errored mutants are excluded from the score")


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
    print(f"\nall green ({len(fns)} tests)")
