"""Measure what a mutiny run costs on this machine: whole package vs one function.

  python3 research/energy.py --repo DIR --test "python -m pytest -q -x" \
      --only 'pkg/*.py' --file pkg/__init__.py [--workers 6] [--skip-full] \
      [--tdp 120] --out docs/energy.json

Two runs of the same target. `full` mutates every function. `scoped` makes a
one-line change inside the function with the median number of mutants, commits
it in a scratch git copy, and runs mutiny with --diff-base HEAD~1, which is what
a merge request pipeline does.

Energy. If the package energy counter (RAPL, /sys/class/powercap) is readable,
its delta is reported as measured. It usually needs root; then the measured
quantity is CPU time (user + system, of mutiny and every suite it ran), and
energy is estimated as CPU-seconds x (CPU TDP / hardware threads), which
says so in the output. The machine, the TDP used and the thread count are
recorded with the numbers.
"""
import argparse
import ast
import json
import os
import platform
import resource
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from mutiny.mutate import generate                      # noqa: E402
from mutiny.scope import function_spans                 # noqa: E402

RAPL = "/sys/class/powercap/intel-rapl:0/energy_uj"


def rapl_uj():
    try:
        with open(RAPL) as f:
            return int(f.read())
    except (OSError, ValueError):
        return None


def cpu_model():
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def mutants_per_function(source: str, path: str) -> list:
    """[(name, first line, last line, mutants)] for every function in a file."""
    tree = ast.parse(source)
    names = {n.lineno: n.name for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    ms = generate(source, path)
    out = []
    for a, b in function_spans(source):
        if a in names:
            out.append((names[a], a, b, sum(a <= m.line <= b for m in ms)))
    return out


def measure(cmd: list, cwd: str) -> dict:
    r0 = resource.getrusage(resource.RUSAGE_CHILDREN)
    e0, t0 = rapl_uj(), time.time()
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    wall = time.time() - t0
    e1 = rapl_uj()
    r1 = resource.getrusage(resource.RUSAGE_CHILDREN)
    cpu = (r1.ru_utime - r0.ru_utime) + (r1.ru_stime - r0.ru_stime)
    summary = next((ln.strip() for ln in p.stdout.splitlines() if "runnable mutants" in ln), "")
    return {"command": shlex.join(cmd), "exit": p.returncode, "wall_s": round(wall, 1),
            "cpu_s": round(cpu, 1), "summary": summary,
            "rapl_wh": (round((e1 - e0) / 3.6e9, 4) if e0 is not None and e1 is not None
                        and e1 >= e0 else None)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--test", required=True)
    ap.add_argument("--only", action="append", required=True)
    ap.add_argument("--file", required=True, help="file whose median function is changed")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--tdp", type=float, default=120.0,
                    help="CPU package TDP in watts, for the CPU-time estimate")
    ap.add_argument("--threads", type=int, default=os.cpu_count())
    ap.add_argument("--skip-full", action="store_true")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    repo = os.path.abspath(a.repo)
    base = [sys.executable, "-m", "mutiny"]
    common = ["--test", a.test, "--no-docker", "--no-semantic", "--workers", str(a.workers)]
    for g in a.only:
        common += ["--only", g]
    w_per_thread = a.tdp / a.threads
    result = {"machine": {"cpu": cpu_model(), "threads": a.threads, "tdp_w": a.tdp,
                          "w_per_busy_thread": round(w_per_thread, 2),
                          "rapl_readable": rapl_uj() is not None},
              "runs": {}}

    root = os.path.dirname(HERE)
    if not a.skip_full:
        result["runs"]["full"] = measure(base + [repo] + common, root)

    source = open(os.path.join(repo, a.file), encoding="utf-8").read()
    fns = mutants_per_function(source, a.file)
    counts = [n for *_, n in fns if n]
    med = statistics.median_low(counts)
    name, first, last, n = next(f for f in fns if f[3] == med)
    result["functions"] = {"count": len(counts), "median_mutants": med,
                           "p90_mutants": sorted(counts)[int(0.9 * (len(counts) - 1))],
                           "file_mutants": sum(counts), "changed": name}
    scratch = tempfile.mkdtemp(prefix="mutiny-energy-")
    try:
        copy = os.path.join(scratch, "repo")
        shutil.copytree(repo, copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        env = {**os.environ, "GIT_AUTHOR_NAME": "m", "GIT_AUTHOR_EMAIL": "m@m",
               "GIT_COMMITTER_NAME": "m", "GIT_COMMITTER_EMAIL": "m@m"}

        def git(*args):
            subprocess.run(["git", "-C", copy, *args], check=True, env=env,
                           capture_output=True)
        git("init", "-q")
        git("add", "-A")
        git("commit", "-q", "-m", "base")
        lines = source.splitlines(keepends=True)
        # A comment on the function's first body line: a real diff inside the
        # function that changes no behaviour, so the scoped run is the median
        # function's mutants and nothing else.
        body = lines[first]                              # 0-based: line first+1
        indent = body[:len(body) - len(body.lstrip())]
        lines.insert(first, f"{indent}# changed in this merge request\n")
        with open(os.path.join(copy, a.file), "w", encoding="utf-8") as f:
            f.writelines(lines)
        git("commit", "-q", "-am", f"touch {name}")
        result["runs"]["scoped"] = measure(base + [copy] + common + ["--diff-base", "HEAD~1"], root)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)

    for r in result["runs"].values():
        r["estimated_wh"] = round(r["cpu_s"] * w_per_thread / 3600, 4)
    if "full" in result["runs"]:
        f, s = result["runs"]["full"], result["runs"]["scoped"]
        result["ratio_cpu"] = round(f["cpu_s"] / max(s["cpu_s"], 1e-9), 1)
    text = json.dumps(result, indent=1)
    print(text)
    if a.out:
        with open(a.out, "w") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    main()
