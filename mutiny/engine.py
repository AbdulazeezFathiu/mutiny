"""Baseline, mutate, execute, judge, report.

Order is not negotiable. The baseline comes first because survivors from a suite
that was already failing mean nothing, and the report comes last because a
surviving mutant is only a finding once you know the suite was green without it.

Parallelism is the reason this is worth building on sandbox infrastructure at
all. A mutant is an independent, throwaway, isolated run of someone's whole test
suite, and there may be thousands. That is the exact shape of workload that
ephemeral sandboxes exist for, and it is why the local executor here is a
development convenience rather than the destination: one machine runs these one
at a time, and the interface is identical either way.
"""
import concurrent.futures as cf
import os
import queue
import threading
import time
from dataclasses import dataclass, field

from .execute import LocalExecutor, Target, Verdict, judge
from .mutate import Mutant, generate, is_data_module


def _note(report, rel):
    """Somewhere for a proposer to record what it threw away.

    Discards are not noise. A model that returns prose for half a file, or the
    same rewrite three times, produces a smaller run, and a smaller run that
    does not say so looks like a cleaner one.
    """
    def note(where, why):
        report.skipped.append((where or rel, why))
    return note


@dataclass
class Report:
    target: str
    baseline_seconds: float
    verdicts: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    seconds: float = 0.0
    flaky: list = field(default_factory=list)   # mutants whose verdict moved

    @property
    def killed(self):
        return [v for v in self.verdicts if v.outcome == "killed"]

    @property
    def survived(self):
        return [v for v in self.verdicts if v.outcome == "survived"]

    @property
    def errored(self):
        return [v for v in self.verdicts if v.outcome == "errored"]

    @property
    def viable(self):
        """Mutants that actually ran. Errored ones say nothing about the tests,
        so including them in the score would flatter or punish a suite for
        something it was never shown."""
        return self.killed + self.survived

    @property
    def score(self) -> float:
        """The share of real, runnable breakages the suite noticed."""
        return len(self.killed) / len(self.viable) if self.viable else 0.0

    @property
    def theatre(self) -> float:
        return 1.0 - self.score

    def by_file(self) -> dict:
        out = {}
        for v in self.survived:
            out.setdefault(v.mutant.path, []).append(v)
        return dict(sorted(out.items(), key=lambda kv: -len(kv[1])))

    def summary(self) -> str:
        if not self.viable:
            return "No mutant ran. Nothing can be said about this suite."
        lines = [
            f"{len(self.viable)} runnable mutants in {self.seconds:.1f}s",
            f"  {len(self.killed)} killed, {len(self.survived)} survived"
            + (f", {len(self.errored)} never ran" if self.errored else ""),
            "",
            f"  {self.score * 100:.0f}% of breakages were noticed.",
        ]
        if self.survived:
            lines.append(f"  {self.theatre * 100:.0f}% were not. Those are "
                         "changes you could ship today with a green suite.")
        if self.flaky:
            lines += [
                "",
                f"  {len(self.flaky)} mutant(s) gave a different answer when run "
                "again, so",
                "  this suite is not deterministic. Those are not reported as "
                "findings.",
                "  A suite that changes its mind is a bug worth more than "
                "anything below.",
            ]
        return "\n".join(lines)


def run(target: Target, *, limit_per_file: int | None = None,
        max_mutants: int | None = None, workers: int = 4,
        executor_factory=None, progress=None, confirm: int = 1,
        semantic=None, keep=None) -> Report:
    """`confirm` re-runs each apparent survivor that many extra times.

    Survivors are the findings, and there are far fewer of them than kills, so
    confirming only survivors costs little. It matters because a flaky suite
    manufactures survivors: a test that fails for its own reasons on one run and
    not the next will report a mutant as caught or missed at random, and a tool
    that publishes those has done worse than nothing.

    A mutant that survives once and is killed on a re-run is not a finding. It
    is evidence that the suite is not deterministic, which is reported
    separately and more loudly, because it is the bigger problem.

    `keep(mutant, source)` narrows the run, and is how a merge request is
    tested on what it changed rather than on the whole repository (see
    `scope.py`). It is asked before a mutant costs anything, including before
    a model is asked to write one.
    """
    t0 = time.perf_counter()
    make = executor_factory or (lambda: LocalExecutor(target))

    primary = make()
    base = primary.run_tests()
    if not base.passed:
        primary.cleanup()
        raise RuntimeError(
            "the suite does not pass before anything is broken, so nothing it "
            "misses afterwards would mean anything:\n"
            + (base.stderr or base.stdout)[-1200:])

    report = Report(target=target.root, baseline_seconds=base.seconds)

    mutants = []
    for rel in target.sources():
        try:
            src = primary.read(rel)
        except (OSError, UnicodeDecodeError) as e:
            report.skipped.append((rel, f"could not read: {e}"))
            continue
        if is_data_module(src):
            # Recorded, not silently dropped. A tool that skips a file without
            # saying so under-reports the thing it exists to find.
            report.skipped.append(
                (rel, "defines no function or class, so it is data not code"))
            continue
        if keep is not None and not keep(None, rel):
            continue
        want = None
        if keep is not None:
            # The scope only looks at the path and the line, so it can be asked
            # per site before a mutant is built rather than after.
            def want(line, rel=rel, src=src):
                return keep(Mutant(path=rel, line=line, col=0, kind="",
                                   original="", mutated=""), src)
        try:
            found = generate(src, rel, limit=limit_per_file, want=want)
        except SyntaxError as e:
            report.skipped.append((rel, f"could not parse: {e}"))
            continue
        if keep is not None:
            found = [m for m in found if keep(m, src)]
        mutants.extend(found)
        if semantic is not None:
            # A model proposes, this pipeline disposes. Semantic mutants arrive
            # in the same shape as the AST ones and are executed, judged,
            # confirmed and reported by the same code, which is the only reason
            # a model is allowed anywhere near a verdict.
            try:
                proposed = semantic(src, rel, _note(report, rel))
                if keep is not None:
                    proposed = [m for m in proposed if keep(m, src)]
                mutants.extend(proposed)
            except Exception as e:
                # A proposer that throws must not take the run with it. The AST
                # mutants are the floor and they are still worth reporting, but
                # the absence is recorded: a run that quietly lost its semantic
                # half reports a better score than the suite earned.
                report.skipped.append(
                    (rel, f"semantic mutants failed: {type(e).__name__}: {e}"))
    if max_mutants:
        mutants = mutants[:max_mutants]

    # Each executor owns a copy of the repo, and a mutant writes into the tree
    # it runs in. So an executor may be used by exactly one thread at a time.
    #
    # The first version assigned mutants to executors round-robin and trusted
    # the pool to line up, which it does not: a slow run lets the next mutant
    # for the same executor start while the first is still going, and one task's
    # restore lands on top of the other's mutant. The result was survivors that
    # were not survivors. Verified by hand: two mutants the suite kills every
    # time when run serially were reported as survived.
    #
    # For a tool whose whole claim is that your tests are lying to you, inventing
    # findings is the one unrecoverable bug. Executors are now checked out of a
    # queue, so possession is exclusive by construction rather than by hoping.
    pool = [primary] + [make() for _ in range(max(0, workers - 1))]
    for ex in pool:
        ex.prepare()
    available = queue.Queue()
    for ex in pool:
        available.put(ex)

    done = 0
    lock = threading.Lock()

    def work(mutant):
        ex = available.get()
        try:
            run_ = ex.with_mutant(mutant.path, mutant.source)
        finally:
            available.put(ex)
        outcome, detail = judge(run_)
        return Verdict(mutant, outcome, run_.seconds, detail)

    try:
        with cf.ThreadPoolExecutor(max_workers=len(pool)) as tp:
            futures = [tp.submit(work, m) for m in mutants]
            for fut in cf.as_completed(futures):
                report.verdicts.append(fut.result())
                with lock:
                    done += 1
                    if progress:
                        progress(done, len(mutants))
    finally:
        for ex in pool:
            ex.cleanup()

    # Confirm the findings before publishing them.
    if confirm > 0 and report.survived:
        survivors = list(report.survived)
        # No `or [make()]` fallback: the branch above guarantees at least one
        # survivor and the pool always holds at least the primary, so the list
        # can never come out empty. A fallback that cannot fire is a mutation
        # site no test can ever reach.
        pool2 = [make() for _ in range(min(len(pool), len(survivors)))]
        for ex in pool2:
            ex.prepare()
        avail2 = queue.Queue()
        for ex in pool2:
            avail2.put(ex)

        def recheck(verdict):
            outcomes = set()
            for _ in range(confirm):
                ex = avail2.get()
                try:
                    r = ex.with_mutant(verdict.mutant.path, verdict.mutant.source)
                finally:
                    avail2.put(ex)
                outcomes.add(judge(r)[0])
            return verdict, outcomes

        try:
            with cf.ThreadPoolExecutor(max_workers=len(pool2)) as tp:
                for fut in cf.as_completed([tp.submit(recheck, v) for v in survivors]):
                    verdict, outcomes = fut.result()
                    if outcomes != {"survived"}:
                        verdict.outcome = "flaky"
                        verdict.detail = ("the suite gave a different answer on a "
                                          f"re-run: {sorted(outcomes | {'survived'})}")
                        report.flaky.append(verdict)
        finally:
            for ex in pool2:
                ex.cleanup()

    report.seconds = time.perf_counter() - t0
    return report
