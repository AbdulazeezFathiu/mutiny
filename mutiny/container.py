"""One throwaway container per mutant.

This is the executor the whole project argues for, and the argument is about
correctness rather than speed.

Two bugs in the local executor produced wrong verdicts, and both came from
reusing a working directory:

  1. Executors were handed to threads round-robin, so two mutants could share a
     copy and one's restore landed on top of the other's mutant.
  2. Even one thread was not safe. Python decides a cached `.pyc` is still good
     from the source's size and mtime, and a mutation frequently changes
     neither, so the interpreter ran the *previous* mutant's bytecode and the
     verdict belonged to a different mutant entirely.

Against ground truth computed with a fresh copy per mutant, a reused directory
got verdicts wrong in both directions: mutants reported killed that nothing
catches, and mutants reported survived that every run catches. For a tool whose
entire claim is that your tests are lying to you, inventing findings is the one
unrecoverable bug.

`LocalExecutor` now defends against both, with a latch on `prepare` and a
bytecode purge before every run. Those defences work, and they are also exactly
the kind of thing that has to keep working: they are two lines standing between
this tool and reporting fabricated holes in everybody's tests, and the second
one was written only because the first was not enough.

A container removes the class of bug rather than defending against it. The
filesystem a mutant runs in is created when the container starts and destroyed
when it exits, so there is no previous mutant to inherit state from, no restore
step that can land in the wrong place, and no cache that can outlive the source
it was compiled from. That is why this belongs on sandbox infrastructure, and
it is the same reason a Token Factory Sandbox is the right home for it: the
isolation is the product, not the parallelism.

The cost is real and is not hidden. A container is started and torn down per
mutant, and `measure_overhead` times exactly that so a report can say what it
cost instead of claiming it is free. Measured on this machine, an Apple M2 Pro
running Docker Desktop with `python:3.12-slim`: about 0.2s of container
lifecycle per mutant, on top of whatever the suite itself takes. For a suite
that takes a second that is 20% overhead, and for the thousand-mutant runs this
tool is built for it buys verdicts that cannot be contaminated.
"""
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid

from .execute import Run, Target

DEFAULT_IMAGE = "python:3.12-slim"

# One image per (repo, base image), built once and shared by every executor in
# the pool. Building per executor would repeat an identical build eight times
# for an eight worker run and leave eight identical images on a disk that, on
# the machine this was written on, had 12GB free.
_IMAGES = {}
_IMAGE_LOCK = threading.Lock()


def docker_available(docker: str = "docker") -> bool:
    """Whether there is a daemon to talk to, not merely a client installed.

    `docker` being on PATH proves nothing: Docker Desktop ships the client and
    the daemon separately, and a client with no daemon fails several seconds
    into the first run rather than immediately. Tests gate on this so a machine
    without Docker skips cleanly instead of failing a suite for the absence of
    something optional.
    """
    try:
        return subprocess.run([docker, "info"], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class ContainerExecutor:
    """Runs each mutant in its own container, built from an image of the repo.

    Same interface as `LocalExecutor`: prepare, run_tests, with_mutant, read,
    cleanup. The engine takes an `executor_factory` and never asks which one it
    got, which is what makes this a drop in rather than a fork of the pipeline.
    """

    name = "container"

    def __init__(self, target: Target, image: str = DEFAULT_IMAGE,
                 docker: str = "docker", network: str = "none",
                 memory: str | None = None, install: bool = True):
        self.target = target
        self.base_image = image
        self.docker = docker
        # A suite that reaches the internet is a flakiness source, and mutation
        # testing multiplies it by the number of mutants: one flaky network call
        # in a thousand runs is a fabricated finding. Off by default, and
        # loopback still works, so a suite with its own local stub server is
        # unaffected.
        self.network = network
        # No default memory limit, deliberately. A container killed by the OOM
        # killer exits non-zero and looks exactly like a test that failed, so a
        # limit set too low would manufacture kills and quietly flatter every
        # suite this is pointed at. Opt in, knowing what your suite needs.
        self.memory = memory
        self.install = install
        self._key = None
        self._prepared = False
        # Kept so a run can report what the isolation cost rather than implying
        # it was free.
        self.containers = 0
        self.container_seconds = 0.0

    # ------------------------------------------------------------------ image

    def _dockerfile(self, ctx: str) -> str:
        lines = [
            f"FROM {self.base_image}",
            # Belt and braces. A fresh container cannot inherit stale bytecode
            # by construction, but writing none also keeps the suite from
            # racing itself if it forks, and costs nothing.
            "ENV PYTHONDONTWRITEBYTECODE=1",
            "ENV PYTHONUNBUFFERED=1",
            "WORKDIR /repo",
        ]
        req = os.path.join(ctx, "repo", "requirements.txt")
        if self.install and os.path.exists(req):
            # Dependencies are installed once into the image, not once per
            # mutant. Doing it per mutant would put a pip resolve and a network
            # round trip in front of every one of a thousand runs, and would
            # make the verdicts depend on what PyPI served that minute.
            lines += ["COPY repo/requirements.txt /repo/requirements.txt",
                      "RUN pip install --no-cache-dir -r requirements.txt"]
        lines.append("COPY repo/ /repo/")
        return "\n".join(lines) + "\n"

    def _build(self) -> str:
        tag = f"mutiny-{uuid.uuid4().hex[:12]}:run"
        ctx = tempfile.mkdtemp(prefix="mutiny-ctx-")
        try:
            shutil.copytree(
                self.target.root, os.path.join(ctx, "repo"),
                ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc",
                                              ".venv", "venv", "node_modules",
                                              ".pytest_cache"))
            with open(os.path.join(ctx, "Dockerfile"), "w") as f:
                f.write(self._dockerfile(ctx))
            p = subprocess.run([self.docker, "build", "-q", "-t", tag, ctx],
                               capture_output=True, text=True, timeout=900)
            if p.returncode != 0:
                raise RuntimeError(
                    "could not build the image the mutants run in:\n"
                    + (p.stderr or p.stdout)[-2000:])
        finally:
            # The context is a whole second copy of the repo. Leaving it behind
            # per run filled a 12GB disk during development.
            shutil.rmtree(ctx, ignore_errors=True)
        return tag

    def prepare(self):
        """Build the image once. Idempotent, and shared across the pool.

        `LocalExecutor.prepare` needs a latch because `run_tests` calls it again
        on every run, and without the latch a fresh copy of the repo lands on
        top of the mutant just written and every suite passes. That failure
        cannot exist here: preparing builds an image and nothing else, and the
        mutant is written inside a container that is created after it.
        """
        if self._prepared:
            return
        key = (os.path.abspath(self.target.root), self.base_image, self.install)
        with _IMAGE_LOCK:
            entry = _IMAGES.get(key)
            if entry is None:
                tag = self._build()
                _IMAGES[key] = [tag, 1]
            else:
                entry[1] += 1
        self._key = key
        self._prepared = True

    @property
    def image(self) -> str:
        self.prepare()
        with _IMAGE_LOCK:
            return _IMAGES[self._key][0]

    # -------------------------------------------------------------- execution

    def _docker_run(self, mutant_path: str | None, source: str | None) -> Run:
        """One container, one verdict, then it is gone.

        `--rm` is not enough on its own: if this process is killed, or the run
        times out, the client goes away and the container does not. So the
        container is named and force removed on every path out of here,
        including the timeout path. An orphaned container holds the image and
        its layers open, so cleanup cannot remove them either, and a thousand
        mutant run leaves a thousand of them.
        """
        name = f"mutiny-{uuid.uuid4().hex[:12]}"
        cmd = [self.docker, "run", "--rm", "--name", name,
               "--network", self.network, "-w", "/repo"]
        if self.memory:
            cmd += ["--memory", self.memory, "--memory-swap", self.memory]
        if mutant_path is not None:
            # The mutant arrives on stdin and is written by the container
            # itself, so there is no host side file to restore afterwards and
            # therefore no restore that can land on the wrong mutant. That was
            # bug one in the local executor, and here it has nowhere to happen.
            cmd += ["-i", self.image, "sh", "-c", 'cat > "$0" && exec "$@"',
                    mutant_path] + list(self.target.test_command)
        else:
            cmd += [self.image] + list(self.target.test_command)

        t0 = time.perf_counter()
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, start_new_session=True)
        try:
            out, err = proc.communicate(input=source if mutant_path else None,
                                        timeout=self.target.timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            self._force_remove(name)
            try:
                out, err = proc.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = "", ""
            timed_out = True
        finally:
            seconds = time.perf_counter() - t0
            self.containers += 1
            self.container_seconds += seconds

        if timed_out:
            return Run(False, seconds, -1, (out or "")[-4000:],
                       (err or "")[-4000:], timed_out=True)
        return Run(proc.returncode == 0, seconds, proc.returncode,
                   (out or "")[-4000:], (err or "")[-4000:])

    def _force_remove(self, name: str) -> None:
        subprocess.run([self.docker, "rm", "-f", name],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=60, check=False)

    def run_tests(self) -> Run:
        """The baseline: the repo as written, in the same environment mutants
        get. Taking the baseline anywhere else would compare a suite against
        itself under different conditions, and any difference in the two would
        be scored as if the mutants had caused it."""
        self.prepare()
        return self._docker_run(None, None)

    def with_mutant(self, rel_path: str, source: str) -> Run:
        self.prepare()
        return self._docker_run(rel_path, source)

    def read(self, rel_path: str) -> str:
        # From the host, like the local executor. The image was built from this
        # tree, so reading it here and mutating it there describe the same file,
        # and reading through a container would cost one more container per
        # source file to learn nothing new.
        return open(os.path.join(self.target.root, rel_path),
                    encoding="utf-8").read()

    def cleanup(self):
        """Release this executor's claim on the image, and delete it at zero.

        Refcounted because the pool shares one image and the engine cleans up
        every executor in it. Deleting on the first cleanup would pull the image
        out from under the workers still running, and deleting on none would
        leave a 150MB+ image per run on the disk.
        """
        if not self._prepared:
            return
        self._prepared = False
        with _IMAGE_LOCK:
            entry = _IMAGES.get(self._key)
            if entry is None:
                return
            entry[1] -= 1
            if entry[1] > 0:
                return
            tag = _IMAGES.pop(self._key)[0]
        subprocess.run([self.docker, "rmi", "-f", tag],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=120, check=False)

    # ------------------------------------------------------------------- cost

    @property
    def average_container_seconds(self) -> float:
        return (self.container_seconds / self.containers) if self.containers else 0.0

    @classmethod
    def measure_overhead(cls, image: str = DEFAULT_IMAGE, docker: str = "docker",
                         samples: int = 3) -> float:
        """Seconds of container lifecycle per mutant, measured not assumed.

        A run that starts a container per mutant is paying for it, and a tool
        that says isolation is free is doing the same thing it accuses test
        suites of. This times a container that does nothing, so the number is
        the floor: what every mutant costs before its suite has run a line.
        """
        best = []
        for _ in range(max(1, samples)):
            t0 = time.perf_counter()
            p = subprocess.run(
                [docker, "run", "--rm", "--network", "none", image,
                 "python3", "-c", "pass"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
            if p.returncode != 0:
                raise RuntimeError("could not start a container to measure")
            best.append(time.perf_counter() - t0)
        return sum(best) / len(best)
