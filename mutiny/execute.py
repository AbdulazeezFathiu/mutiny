"""Running a suite against broken code, and deciding what that proves.

The vocabulary matters because the whole report depends on it.

  killed     the suite failed. Something was checking the behaviour we broke.
  survived   the suite passed. Nothing was. This is the finding.
  errored    the mutant would not even import or parse. Not a finding; a mutant
             that cannot run tells you nothing about the tests.
  timed out  counted as killed. A suite that hangs is not a suite that passes,
             and treating a hang as a survivor would report a fabricated hole.

A baseline run comes first and is not optional. Reporting survivors from a suite
that was already failing is meaningless: the tests were never passing, so of
course breaking the code did not change that.
"""
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field


@dataclass
class Target:
    root: str
    test_command: list          # e.g. ["python3", "-m", "pytest", "-x", "-q"]
    source_globs: list = field(default_factory=lambda: ["**/*.py"])
    exclude: list = field(default_factory=lambda: [
        "tests/", "test_", ".venv/", "venv/", "build/", "dist/", ".git/",
        "conftest.py", "setup.py",
    ])
    timeout: float = 300.0

    def excluded(self, rel: str) -> bool:
        """Whether this path is one we must not mutate.

        Asking whether the pattern appears anywhere in the path was too eager.
        `latest_config.py` contains `test_`, so a real source file was dropped
        without a word, and a tool that quietly skips a file under-reports
        exactly what it exists to find. A directory pattern now has to match a
        whole path component, and a file pattern the file's own name.
        """
        parts = rel.split(os.sep)
        name = parts[-1]
        for x in self.exclude:
            if x.endswith("/"):
                if x.rstrip("/") in parts[:-1]:
                    return True
            elif x.endswith(".py"):
                if name == x:
                    return True
            elif name.startswith(x):
                return True
        return False

    def sources(self) -> list:
        import glob
        found = []
        for pattern in self.source_globs:
            for p in glob.glob(os.path.join(self.root, pattern), recursive=True):
                rel = os.path.relpath(p, self.root)
                if self.excluded(rel):
                    continue
                if os.path.isfile(p):
                    found.append(rel)
        return sorted(set(found))


@dataclass
class Run:
    passed: bool
    seconds: float
    returncode: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False


class LocalExecutor:
    """Runs mutants in throwaway copies of the repo on this machine.

    Deliberately the same interface a sandbox executor will implement. The
    engine should not know or care whether a mutant ran in a temp directory here
    or a microVM somewhere else, which is what makes the local path a real
    development tool rather than a stub to be thrown away.
    """

    name = "local"

    def __init__(self, target: Target, workdir: str | None = None):
        # The working directory is claimed lazily, in prepare, not here.
        # Constructing an executor used to create one immediately, so a pool
        # built larger than the work needed, or a run aborted before it started,
        # left directories behind that nothing would ever clean up. They
        # accumulated one per executor per aborted run across a sprint.
        self.target = target
        self._workdir = workdir
        self._prepared = False

    @property
    def workdir(self) -> str:
        if self._workdir is None:
            self._workdir = tempfile.mkdtemp(prefix="mutiny-")
        return self._workdir

    @property
    def copy(self) -> str:
        return os.path.join(self.workdir, "repo")

    def prepare(self):
        if self._prepared:
            return
        if os.path.exists(self.copy):
            shutil.rmtree(self.copy)
        shutil.copytree(
            self.target.root, self.copy,
            ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc",
                                          ".venv", "venv", "node_modules",
                                          ".pytest_cache"))
        self._prepared = True

    def _purge_bytecode(self):
        """Python decides a .pyc is still good from the source's mtime and size.

        A mutation often changes neither: `> 100` becoming `> 101` is the same
        length, and successive writes land inside the filesystem's timestamp
        granularity. So the interpreter can run the *previous* mutant's compiled
        bytecode and the verdict belongs to a different mutant entirely.

        This is not theoretical. Against ground truth computed with a fresh copy
        per mutant, a reused directory got two verdicts of twenty wrong, in both
        directions: mutants reported killed that nothing catches, and mutants
        reported survived that every run catches.
        """
        for root, dirs, _ in os.walk(self.copy):
            for d in list(dirs):
                if d == "__pycache__":
                    shutil.rmtree(os.path.join(root, d), ignore_errors=True)
                    dirs.remove(d)

    def run_tests(self) -> Run:
        """Run the suite in its own process group, and leave nothing behind.

        `subprocess.run(timeout=...)` kills the process it started and nothing
        below it, so a suite that spawns workers leaves them orphaned, and a
        run that is killed from outside orphans the suite itself. One
        `test_conformance.py` was found still running an hour after its parent
        had gone, holding 600MB in a working copy that had already been deleted.

        Starting a new session puts the suite and everything it spawns in one
        process group, so the whole tree can be signalled at once.
        """
        self.prepare()
        self._purge_bytecode()
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        t0 = time.perf_counter()
        proc = subprocess.Popen(
            self.target.test_command, cwd=self.copy, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True)
        try:
            out, err = proc.communicate(timeout=self.target.timeout)
        except subprocess.TimeoutExpired:
            self._kill_tree(proc)
            try:
                out, err = proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                out, err = "", ""
            return Run(False, time.perf_counter() - t0, -1,
                       out[-4000:], err[-4000:], timed_out=True)
        return Run(proc.returncode == 0, time.perf_counter() - t0,
                   proc.returncode, out[-4000:], err[-4000:])

    @staticmethod
    def _kill_tree(proc) -> None:
        """Signal the whole group, then insist.

        TERM first so a suite gets the chance to tidy up, KILL shortly after
        because a hung suite is exactly the case that will ignore TERM.
        """
        import signal
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(os.getpgid(proc.pid), sig)
            except (ProcessLookupError, PermissionError):
                return
            try:
                proc.wait(timeout=5)
                return
            except subprocess.TimeoutExpired:
                continue

    def with_mutant(self, rel_path: str, source: str) -> Run:
        """Apply one mutant, run, and put the file back."""
        self.prepare()
        full = os.path.join(self.copy, rel_path)
        original = open(full, encoding="utf-8").read()
        try:
            with open(full, "w", encoding="utf-8") as f:
                f.write(source)
            return self.run_tests()
        finally:
            with open(full, "w", encoding="utf-8") as f:
                f.write(original)

    def read(self, rel_path: str) -> str:
        return open(os.path.join(self.target.root, rel_path), encoding="utf-8").read()

    def cleanup(self):
        # Nothing to remove if nothing was ever claimed, and asking for
        # `self.workdir` here would create the very directory being deleted.
        if self._workdir is not None:
            shutil.rmtree(self._workdir, ignore_errors=True)
            self._workdir = None
        self._prepared = False


@dataclass
class Verdict:
    mutant: object
    outcome: str            # killed | survived | errored
    seconds: float
    detail: str = ""

    @property
    def is_finding(self) -> bool:
        return self.outcome == "survived"


def judge(run: Run) -> tuple:
    if run.timed_out:
        # A suite that hangs has not passed. Counting this as a survivor would
        # invent a hole that is not there.
        return "killed", "the suite hung, which is a failure not a pass"
    if run.passed:
        return "survived", "every test still passed"
    blob = (run.stdout + run.stderr)
    # An assertion failure means a test ran, looked at the result and judged it,
    # and that is a kill whatever else the output happens to mention. Checking
    # the markers first was wrong: a traceback echoes the source line that
    # failed, so any test *about* import errors, and there are plenty in real
    # suites, had its kill quietly reclassified as a mutant that never ran and
    # dropped out of the score. Found by running this tool against itself, where
    # one kill per module was going missing exactly this way.
    if "AssertionError" not in blob:
        for marker in ("SyntaxError", "IndentationError", "ImportError",
                       "ModuleNotFoundError", "NameError: name"):
            if marker in blob:
                # The mutant never ran as code, so the suite was never given the
                # chance to notice it. Reporting this as a kill would flatter the
                # tests for something they did not do.
                return "errored", f"the mutant would not run ({marker})"
    return "killed", "the suite failed"
