"""Experiment harness: can a small local model write tests that catch real gaps?

Every number in docs/paper/ comes from this file, and every step is resumable,
so a run killed halfway picks up where it stopped.

  python3 research/harness.py prepare            clone the pinned repos
  python3 research/harness.py mutate             find confirmed survivors
  python3 research/harness.py sample  --n 15     fix the survivors under study
  python3 research/harness.py repair  --seeds 0 1 2 [--condition full|nocontext]
  python3 research/harness.py analyze            tables, CIs and figures

Configuration: `--runs DIR` (for `analyze` the default is research/episodes,
the released runs, so `python3 research/harness.py analyze` regenerates
docs/paper from them alone; every other step defaults to ~/hack/mutiny-runs so
new runs never write into the released data), `--python PATH` (the
interpreter the libraries' suites run under), and the model through the same
MUTINY_LLM_* variables the tool uses. Each repair episode is one survivor, one
seed, one condition, logged as one JSON line with every draft and its verdict.
"""
import argparse
import json
import os
import random
import shlex
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from mutiny import engine, repair                       # noqa: E402
from mutiny.execute import Target                       # noqa: E402
from mutiny.semantic import ChatEndpoint, endpoint_settings  # noqa: E402

REPOS = json.load(open(os.path.join(HERE, "repos.json")))


def paths(a):
    runs = os.path.abspath(os.path.expanduser(a.runs))
    return {"runs": runs, "repos": os.path.join(runs, "repos"),
            "findings": os.path.join(runs, "findings"),
            "results": os.path.join(runs, "results")}


def target(a, name, timeout=120.0):
    cfg = REPOS[name]
    root = os.path.join(paths(a)["repos"], name)
    return Target(root=root,
                  test_command=shlex.split(cfg["test"].format(python=a.python)),
                  source_globs=cfg["only"], timeout=timeout)


def cmd_prepare(a):
    os.makedirs(paths(a)["repos"], exist_ok=True)
    for name, cfg in REPOS.items():
        d = os.path.join(paths(a)["repos"], name)
        if not os.path.isdir(d):
            subprocess.run(["git", "clone", "-q", cfg["url"], d], check=True)
        subprocess.run(["git", "-C", d, "fetch", "-q", "--depth", "1", "origin",
                        cfg["commit"]], check=False)
        subprocess.run(["git", "-C", d, "checkout", "-q", cfg["commit"]], check=True)
        print(name, subprocess.run(["git", "-C", d, "rev-parse", "HEAD"],
                                   capture_output=True, text=True).stdout.strip())


def cmd_mutate(a):
    os.makedirs(paths(a)["findings"], exist_ok=True)
    for name in a.repos or REPOS:
        out = os.path.join(paths(a)["findings"], f"{name}.json")
        if os.path.exists(out) and not a.force:
            print(f"{name}: already mutated")
            continue
        t = target(a, name)
        t0 = time.time()
        rep = engine.run(t, workers=a.workers, confirm=2)
        data = repair.dump_findings(rep, t, out)
        print(f"{name}: {len(rep.viable)} runnable, {data['killed']} killed, "
              f"{data['survived']} survived, {data['flaky']} flaky, "
              f"score {data['score']:.2%}, {time.time() - t0:.0f}s")


def cmd_sample(a):
    """Fix the survivors under study, once, with a fixed seed.

    Stratified by mutant kind, round robin in the repair agent's own priority
    order, so a repo with hundreds of constant tweaks is not studied as if
    constants were all it had.
    """
    rng = random.Random(a.sample_seed)
    sample = {}
    for name in REPOS:
        f = os.path.join(paths(a)["findings"], f"{name}.json")
        ms = repair.load_findings(f, os.path.join(paths(a)["repos"], name))
        by_kind = {}
        for m in ms:
            by_kind.setdefault(m.kind, []).append(m)
        for v in by_kind.values():
            rng.shuffle(v)
        kinds = sorted(by_kind, key=lambda k: repair.PRIORITY.get(k, 9))
        picked = []
        while len(picked) < a.n and any(by_kind.values()):
            for k in kinds:
                if by_kind[k] and len(picked) < a.n:
                    picked.append(by_kind[k].pop())
        sample[name] = [m.id for m in picked]
        print(f"{name}: {len(picked)} of {len(ms)} survivors "
              f"({', '.join(sorted({m.kind for m in picked}))})")
    with open(os.path.join(paths(a)["runs"], "sample.json"), "w") as f:
        json.dump({"seed": a.sample_seed, "n": a.n, "sample": sample}, f, indent=1)


def episodes(a):
    sample = json.load(open(os.path.join(paths(a)["runs"], "sample.json")))["sample"]
    per_repo = []
    for name in a.repos or REPOS:
        per_repo.append([(name, mid, seed) for mid in sample.get(name, [])
                         for seed in a.seeds])
    # Interleaved across libraries, so a run stopped early still covers all.
    out = [e for group in zip(*per_repo) for e in group]
    longest = max((len(g) for g in per_repo), default=0)
    out += [g[k] for g in per_repo for k in range(min(len(x) for x in per_repo), longest)
            if k < len(g)]
    i, n = (int(x) for x in a.shard.split("/"))
    return [e for k, e in enumerate(out) if k % n == i]


def cmd_repair(a):
    os.makedirs(paths(a)["results"], exist_ok=True)
    # One file per condition and shard, so parallel shards never interleave
    # their (long) lines; analysis reads every *.jsonl in the directory.
    shard_tag = a.shard.replace("/", "of")
    log = os.path.join(paths(a)["results"], f"{a.condition}.{shard_tag}.jsonl")
    done = set()
    for name in os.listdir(paths(a)["results"]):
        if not (name.startswith(a.condition + ".") and name.endswith(".jsonl")):
            continue
        for line in open(os.path.join(paths(a)["results"], name)):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            # An episode the model never answered (overflow, server down) is
            # an infrastructure failure, not a result: it is run again.
            if any("the model did not answer" in x for x in e.get("log", [])):
                continue
            done.add((e["repo"], e["mutant_id"], e["seed"]))
    cfg = endpoint_settings()
    if not cfg:
        sys.exit("set MUTINY_LLM_BASE_URL (and MUTINY_LLM_MODEL) first")
    todo = [e for e in episodes(a) if e not in done]
    print(f"{len(todo)} episode(s) to run, {len(done)} already logged")
    findings = {}
    for k, (name, mid, seed) in enumerate(todo, 1):
        if name not in findings:
            findings[name] = {m.id: m for m in repair.load_findings(
                os.path.join(paths(a)["findings"], f"{name}.json"),
                os.path.join(paths(a)["repos"], name))}
        m = findings[name].get(mid)
        if m is None:
            print(f"skip {mid}: stale")
            continue
        t = target(a, name)
        writer = repair.TestWriter(ChatEndpoint(timeout=600, **cfg),
                                   temperature=a.temperature, seed=seed,
                                   max_tokens=a.max_tokens)
        checker = repair.Checker(t, command=f"{a.python} {{file}}", timeout=60)
        t0 = time.time()
        r = repair.repair_one(m, t, writer, checker, attempts=a.attempts,
                              confirm=1, context={"full": "tests", "nocontext": "none",
                                                  "graph": "graph"}[a.condition])
        rec = {"repo": name, "mutant_id": mid, "kind": m.kind, "seed": seed,
               "condition": a.condition, "model": writer.model,
               "temperature": a.temperature, "status": r.status,
               "attempts": r.attempts, "seconds": round(time.time() - t0, 1),
               "tokens": writer.tokens, "calls": writer.calls,
               "drafts": [{"attempt": d["attempt"], "result": d["result"],
                           "t": d.get("t"), "body": d["body"],
                           "output": d["output"][-400:]} for d in r.drafts],
               "log": r.log}
        with open(log, "a") as f:
            f.write(json.dumps(rec) + "\n")
        print(f"[{k}/{len(todo)}] {name} {m.kind:<8} seed {seed}: {r.status} "
              f"in {r.attempts} attempt(s), {rec['seconds']}s", flush=True)


def cmd_analyze(a):
    from analyze import main as analyze_main            # research/analyze.py
    analyze_main(paths(a), REPOS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["prepare", "mutate", "sample", "repair", "analyze"])
    ap.add_argument("--runs", default=os.getenv("MUTINY_RUNS"))
    ap.add_argument("--python", default=os.getenv("MUTINY_PYTHON", sys.executable))
    ap.add_argument("--repos", nargs="*", default=None)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--n", type=int, default=15)
    ap.add_argument("--sample-seed", type=int, default=2026)
    ap.add_argument("--seeds", type=int, nargs="*", default=[0, 1, 2])
    ap.add_argument("--condition", default="full", choices=["full", "nocontext", "graph"])
    ap.add_argument("--attempts", type=int, default=3)
    ap.add_argument("--temperature", type=float, default=0.2)
    ap.add_argument("--max-tokens", type=int, default=1200)
    ap.add_argument("--shard", default="0/1")
    a = ap.parse_args()
    if a.runs is None:
        a.runs = (os.path.join(HERE, "episodes") if a.step == "analyze"
                  else "~/hack/mutiny-runs")
    sys.path.insert(0, HERE)
    {"prepare": cmd_prepare, "mutate": cmd_mutate, "sample": cmd_sample,
     "repair": cmd_repair, "analyze": cmd_analyze}[a.step](a)


if __name__ == "__main__":
    main()
