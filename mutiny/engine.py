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
from .mutate import generate


@dataclass
class Report:
    target: str
    baseline_seconds: float
    verdicts: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    seconds: float = 0.0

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
        return "\n".join(lines)


def run(target: Target, *, limit_per_file: int | None = None,
        max_mutants: int | None = None, workers: int = 4,
        executor_factory=None, progress=None) -> Report:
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
        try:
            found = generate(src, rel, limit=limit_per_file)
        except SyntaxError as e:
            report.skipped.append((rel, f"could not parse: {e}"))
            continue
        mutants.extend(found)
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

    report.seconds = time.perf_counter() - t0
    return report
