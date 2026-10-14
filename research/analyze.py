"""Turn results/*.jsonl into the tables and figures in docs/paper/.

Every episode is one surviving mutant, one seed, one condition. The unit of
resampling for confidence intervals is the mutant (cluster bootstrap over
mutants, seeds kept together), because seeds of the same mutant are not
independent draws.

Definitions, all from execution, none from a model's say-so:

  repaired      a draft passed on the original twice and failed on the mutant
                twice, in fresh copies
  first-try     repaired by the first draft (what a no-feedback agent gets)
  theatre rate  among drafts that passed on the original, the share that also
                passed on the mutant: tests a "run it and see it is green"
                check would accept, which test nothing the mutant changed
  killable      some draft, under any seed or condition, killed the mutant;
                a lower bound on the mutants that are not equivalent

The theatre rate over all survivors mixes two populations. On a survivor no
draft ever killed, every green draft caught nothing by construction, and many
of those survivors may be equivalent mutants no test can kill. So the theatre
rate is also reported on killable survivors alone (the honest number) and on
never-killed ones (the confounded one). Killable is chosen by outcome, so
rates on it are optimistic; research/equivalence.json is the independent check.
When it is present, the theatre and repair rates are also reported on the
survivors it does not label equivalent, and on the stricter set a test can
separate in the library's default configuration through ordinary calls.
"""
import json
import os
import random
from collections import Counter, defaultdict

OUTCOMES = ["truncated", "rejected", "errored_on_original", "failed_on_original",
            "survived_mutant", "proven"]
LABELS = {"truncated": "cut off mid-reasoning", "rejected": "rejected unread",
          "errored_on_original": "could not run",
          "failed_on_original": "wrong about the code",
          "survived_mutant": "passes, catches nothing", "proven": "proven"}


INFRA = "the model did not answer"


def load(results_dir, report=None):
    """Episodes, minus infrastructure failures (the model never answered).

    Those are retried by the harness, so a later line for the same episode
    may exist; either way they are not a measurement of the model, and how
    many were dropped is reported rather than hidden.
    """
    eps, infra = [], 0
    for name in sorted(os.listdir(results_dir)):
        if name.endswith(".jsonl"):
            for line in open(os.path.join(results_dir, name)):
                line = line.strip()
                if not line:
                    continue
                e = json.loads(line)
                if any(INFRA in x for x in e.get("log", [])):
                    infra += 1
                    continue
                eps.append(e)
    seen, out = set(), []
    for e in reversed(eps):                 # keep the latest of any duplicate
        k = (e["condition"], e["repo"], e["mutant_id"], e["seed"])
        if k not in seen:
            seen.add(k)
            out.append(e)
    if report is not None:
        report["infra_failures_dropped"] = infra
        report["duplicates_dropped"] = len(eps) - len(out)
    return list(reversed(out))


def theatre_kind(body):
    """Why a draft that passed on the original caught nothing, from its AST.

      no assertion         nothing in it can fail
      tests its own code   it never calls anything it imported
      does not separate    it calls the code, but on input where the original
                           and the mutant agree (or asserts something both do)
    """
    import ast
    try:
        tree = ast.parse(body)
    except SyntaxError:
        return "unparseable"
    asserts = any(isinstance(n, ast.Assert) for n in ast.walk(tree)) or any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        and n.func.attr.startswith("assert") for n in ast.walk(tree))
    if not asserts:
        return "no assertion"
    imported = set()
    for n in tree.body:
        if isinstance(n, ast.ImportFrom):
            imported |= {a.asname or a.name for a in n.names}
        elif isinstance(n, ast.Import):
            imported |= {(a.asname or a.name).split(".")[0] for a in n.names}
    calls = False
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            f = n.func
            while isinstance(f, ast.Attribute):
                f = f.value
            if isinstance(f, ast.Name) and f.id in imported:
                calls = True
                break
    return "does not separate" if calls else "tests its own code"


def boot(values_by_cluster, stat, n=2000, seed=7):
    """Percentile CI of `stat` over clusters resampled with replacement."""
    keys = list(values_by_cluster)
    if not keys:
        return (float("nan"),) * 3
    rng = random.Random(seed)
    point = stat([v for k in keys for v in values_by_cluster[k]])
    sims = []
    for _ in range(n):
        pick = [rng.choice(keys) for _ in keys]
        vals = [v for k in pick for v in values_by_cluster[k]]
        sims.append(stat(vals))
    # A resample of only clusters with no observations has no rate (NaN).
    # Left in, NaN makes the sort order undefined, and Python 3.12 and 3.14
    # gave different intervals from the same data. Percentiles are taken over
    # the resamples that have a rate.
    sims = sorted(x for x in sims if x == x)
    if not sims:
        return point, float("nan"), float("nan")
    m = len(sims)
    return point, sims[int(0.025 * m)], sims[int(0.975 * m) - 1]


def rate(vals):
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else float("nan")


def load_equivalence(path):
    """{(repo, mutant_id): (verdict, needs_setup)} from research/equivalence.json."""
    if not path or not os.path.exists(path):
        return {}
    doc = json.load(open(path))
    return {(m["repo"], m["mutant_id"]): (m["verdict"], bool(m.get("needs_setup")))
            for m in doc["mutants"]}


def summarise(eps, equiv=None):
    """{(condition, repo or 'all'): metrics}"""
    equiv = equiv or {}
    out = {}
    groups = defaultdict(list)
    for e in eps:
        groups[(e["condition"], e["repo"])].append(e)
        groups[(e["condition"], "all")].append(e)
    killable = defaultdict(bool)
    for e in eps:
        killable[(e["repo"], e["mutant_id"])] |= e["status"] == "killed"
    for key, es in sorted(groups.items()):
        by_m = defaultdict(list)
        for e in es:
            by_m[(e["repo"], e["mutant_id"])].append(e)

        def per(f):
            return {k: [f(e) for e in v] for k, v in by_m.items()}
        repaired = boot(per(lambda e: e["status"] == "killed"), rate)
        first = boot(per(lambda e: bool(e["drafts"]) and e["drafts"][0]["result"] == "proven"), rate)

        def theatre_vals(e):
            passing = [d for d in e["drafts"] if d["result"] in ("proven", "survived_mutant")]
            return [d["result"] == "survived_mutant" for d in passing]
        green = {k: [x for e in v for x in theatre_vals(e)] for k, v in by_m.items()}
        th = boot(green, rate)
        green_k = {k: v for k, v in green.items() if killable[k]}
        green_nk = {k: v for k, v in green.items() if not killable[k]}
        th_k = boot(green_k, rate)
        th_nk = boot(green_nk, rate)
        repaired_k = boot({k: v for k, v in per(lambda e: e["status"] == "killed").items()
                           if killable[k]}, rate)
        # With the equivalence audit: a survivor some draft killed is not
        # equivalent; the audit labels the rest. `default` drops kills that
        # needed a stub, a changed module setting or a private helper.
        nonequiv = {k for k in by_m if killable[k]
                    or equiv.get(k, ("unknown", False))[0] == "killable"}
        default = {k for k in nonequiv if killable[k] or not equiv[k][1]}
        audited = bool(equiv) and all(killable[k] or k in equiv for k in by_m)
        eq_metrics = {}
        if audited:
            for name, keep in (("nonequiv", nonequiv), ("default", default)):
                g = {k: v for k, v in green.items() if k in keep}
                eq_metrics[f"theatre_{name}"] = boot(g, rate)
                eq_metrics[f"green_{name}"] = [sum(sum(v) for v in g.values()),
                                               sum(len(v) for v in g.values())]
                eq_metrics[f"repaired_{name}"] = boot(
                    {k: v for k, v in per(lambda e: e["status"] == "killed").items()
                     if k in keep}, rate)
                eq_metrics[f"mutants_{name}"] = len(keep)

        def first_green(e):
            for d in e["drafts"]:
                if d["result"] in ("proven", "survived_mutant"):
                    return d["result"] == "survived_mutant"
            return None
        weak = boot(per(first_green), rate)
        seeds = defaultdict(list)
        for e in es:
            seeds[e["seed"]].append(e["status"] == "killed")
        per_seed = [rate(v) for _, v in sorted(seeds.items())]
        mean = sum(per_seed) / len(per_seed)
        sd = (sum((x - mean) ** 2 for x in per_seed) / (len(per_seed) - 1)) ** 0.5 \
            if len(per_seed) > 1 else 0.0
        kill_n = sum(1 for m in by_m if killable[m])
        drafts = Counter(d["result"] for e in es for d in e["drafts"])
        theatre_kinds = Counter(theatre_kind(d["body"]) for e in es for d in e["drafts"]
                                if d["result"] == "survived_mutant")
        by_attempt = defaultdict(Counter)
        for e in es:
            for d in e["drafts"]:
                by_attempt[d["attempt"]][d["result"]] += 1
        secs = sorted(e["seconds"] for e in es)
        toks = [e["tokens"]["prompt"] + e["tokens"]["completion"] for e in es if e.get("tokens")]
        repaired_eps = [e for e in es if e["status"] == "killed"]
        out[key] = {
            "episodes": len(es), "mutants": len(by_m), "seeds": len(seeds),
            "repaired": repaired, "first_try": first, "theatre": th,
            "theatre_killable": th_k, "theatre_never_killed": th_nk,
            "green_killable": [sum(sum(v) for v in green_k.values()),
                               sum(len(v) for v in green_k.values())],
            "green_never_killed": [sum(sum(v) for v in green_nk.values()),
                                   sum(len(v) for v in green_nk.values())],
            "repaired_killable": repaired_k,
            **eq_metrics,
            "weak_check_false_accept": weak,
            "per_seed": per_seed, "seed_mean": mean, "seed_sd": sd,
            "killable_lower_bound": kill_n,
            "repaired_of_killable": (sum(e["status"] == "killed" for e in es
                                         if killable[(e["repo"], e["mutant_id"])])
                                     / max(1, sum(1 for e in es
                                                  if killable[(e["repo"], e["mutant_id"])]))),
            "drafts": dict(drafts), "theatre_kinds": dict(theatre_kinds),
            "by_attempt": {k: dict(v) for k, v in by_attempt.items()},
            "median_seconds": secs[len(secs) // 2] if secs else None,
            "mean_tokens": sum(toks) / len(toks) if toks else None,
            "mean_attempts_when_repaired": (sum(e["attempts"] for e in repaired_eps)
                                            / len(repaired_eps)) if repaired_eps else None,
            "by_kind": {k: rate([e["status"] == "killed" for e in es if e["kind"] == k])
                        for k in sorted({e["kind"] for e in es})},
        }
    return out


def pct(x):
    return "n/a" if x != x else f"{x * 100:.0f}%"


def ci(t):
    return f"{pct(t[0])} [{pct(t[1])}, {pct(t[2])}]"


def tables(summary, mutation, repos):
    lines = ["## Mutation runs (pinned commits, confirm=2)", "",
             "| library | commit | runnable | killed | survived | flaky | score | wall s |",
             "|---|---|---|---|---|---|---|---|"]
    for name, m in mutation.items():
        lines.append(f"| {name} | `{repos[name]['commit'][:10]}` | {m['killed'] + m['survived']} | "
                     f"{m['killed']} | {m['survived']} | {m['flaky']} | {m['score']:.1%} | "
                     f"{m['seconds']:.0f} |")
    for cond in sorted({k[0] for k in summary}):
        lines += ["", f"## Repair, condition `{cond}`", "",
                  "| library | mutants x seeds | repaired [95% CI] | first draft | "
                  "theatre rate | weak-check false accept | per-seed | median s/episode |",
                  "|---|---|---|---|---|---|---|---|"]
        for (c, repo), s in sorted(summary.items(), key=lambda kv: (kv[0][1] == "all", kv[0][1])):
            if c != cond:
                continue
            lines.append(
                f"| {'**all**' if repo == 'all' else repo} | {s['mutants']} x {s['seeds']} | "
                f"{ci(s['repaired'])} | {ci(s['first_try'])} | {ci(s['theatre'])} | "
                f"{ci(s['weak_check_false_accept'])} | "
                f"{', '.join(pct(x) for x in s['per_seed'])} | {s['median_seconds']} |")
        alls = summary.get((cond, "all"))
        if alls:
            lines += ["", "Draft outcomes by attempt (all libraries):", "",
                      "| attempt | " + " | ".join(LABELS[o] for o in OUTCOMES) + " |",
                      "|---|" + "---|" * len(OUTCOMES)]
            for att, c in sorted(alls["by_attempt"].items()):
                lines.append(f"| {att} | " + " | ".join(str(c.get(o, 0)) for o in OUTCOMES) + " |")
            tk = alls["theatre_kinds"]
            lines += ["", "Why drafts that passed on the original caught nothing: " + (
                ", ".join(f"{k} {v}" for k, v in sorted(tk.items(), key=lambda kv: -kv[1]))
                or "none")]
            gk, gn = alls["green_killable"], alls["green_never_killed"]
            lines += ["", "Theatre rate split by whether any draft ever killed the "
                      "survivor (killable is chosen by outcome, so treat it as "
                      "optimistic):", "",
                      "| survivors | mutants | green drafts that caught nothing | rate [95% CI] |",
                      "|---|---|---|---|",
                      f"| killable | {alls['killable_lower_bound']} | {gk[0]} of {gk[1]} | "
                      f"{ci(alls['theatre_killable'])} |",
                      f"| never killed (may be equivalent) | "
                      f"{alls['mutants'] - alls['killable_lower_bound']} | {gn[0]} of {gn[1]} | "
                      f"{ci(alls['theatre_never_killed'])} |",
                      "", f"Repaired, killable survivors only: {ci(alls['repaired_killable'])}."]
            if "theatre_nonequiv" in alls:
                lines += ["", "With the equivalence audit (research/equivalence.json): every "
                          "survivor no draft killed was given to a stronger agent to kill, "
                          "and each kill was proven by mutiny verify.", "",
                          "| survivors | mutants | green drafts that caught nothing | "
                          "theatre rate [95% CI] | repaired [95% CI] |",
                          "|---|---|---|---|---|"]
                for name, label in (("nonequiv", "not equivalent"),
                                    ("default", "not equivalent, default configuration")):
                    g = alls[f"green_{name}"]
                    lines.append(f"| {label} | {alls[f'mutants_{name}']} | {g[0]} of {g[1]} | "
                                 f"{ci(alls[f'theatre_{name}'])} | {ci(alls[f'repaired_{name}'])} |")
            lines += ["", "Repair rate by mutant kind: " + ", ".join(
                f"{k} {pct(v)}" for k, v in alls["by_kind"].items()),
                f"Mutants killable by some draft (lower bound on non-equivalent): "
                f"{alls['killable_lower_bound']} of {alls['mutants']}; repair rate on "
                f"those: {pct(alls['repaired_of_killable'])}.",
                f"Mean attempts when repaired: {alls['mean_attempts_when_repaired']}; "
                f"mean tokens per episode: {alls['mean_tokens']}."]
    return "\n".join(lines) + "\n"


def figures(summary, out_dir):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed, skipping figures")
        return []
    made = []
    conds = sorted({k[0] for k in summary})
    repos = sorted({k[1] for k in summary if k[1] != "all"}) + ["all"]
    # Figure 1: repair rate vs first-draft rate per library, 95% CIs.
    fig, ax = plt.subplots(figsize=(7, 3.4))
    width = 0.38
    for i, (metric, label, colour) in enumerate([
            ("first_try", "first draft only", "#eb6834"),
            ("repaired", "with execution feedback (3 drafts)", "#2a78d6")]):
        xs, ys, lo, hi = [], [], [], []
        for j, r in enumerate(repos):
            s = summary.get(("full", r))
            if not s:
                continue
            p, a, b = s[metric]
            xs.append(j + (i - 0.5) * width)
            ys.append(p)
            lo.append(p - a)
            hi.append(b - p)
        ax.bar(xs, ys, width, yerr=[lo, hi], capsize=3, label=label, color=colour,
               edgecolor="white", linewidth=2, error_kw={"elinewidth": 1, "ecolor": "#444"})
    ax.set_xticks(range(len(repos)))
    ax.set_xticklabels(repos, fontsize=8)
    ax.set_ylabel("survivors killed by a proven test")
    ax.set_ylim(0, 1)
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.legend(fontsize=8, frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    p = os.path.join(out_dir, "fig1_repair_rate.png")
    fig.savefig(p, dpi=160)
    made.append(p)
    plt.close(fig)
    # Figure 2: what drafts do, by attempt (all libraries, full condition).
    s = summary.get(("full", "all"))
    if s:
        fig, ax = plt.subplots(figsize=(7, 3.0))
        # Validated categorical palette (dataviz skill reference instance),
        # fixed slot order: proven first.
        colours = {"proven": "#2a78d6", "survived_mutant": "#eb6834",
                   "failed_on_original": "#1baf7a", "errored_on_original": "#eda100",
                   "rejected": "#e87ba4", "truncated": "#008300"}
        atts = sorted(s["by_attempt"])
        left = [0] * len(atts)
        for o in OUTCOMES:
            vals = []
            for a in atts:
                c = s["by_attempt"][a]
                vals.append(c.get(o, 0) / max(1, sum(c.values())))
            ax.barh([f"draft {a}" for a in atts], vals, left=left, color=colours[o],
                    label=LABELS[o], edgecolor="white", linewidth=2)
            left = [l + v for l, v in zip(left, vals)]
        ax.invert_yaxis()
        ax.set_xlim(0, 1)
        ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
        ax.legend(fontsize=7, ncol=3, frameon=False, loc="upper center",
                  bbox_to_anchor=(0.5, -0.18))
        ax.spines[["top", "right"]].set_visible(False)
        fig.tight_layout()
        p = os.path.join(out_dir, "fig2_draft_outcomes.png")
        fig.savefig(p, dpi=160)
        made.append(p)
        plt.close(fig)
    if s and s.get("theatre_kinds"):
        tk = sorted(s["theatre_kinds"].items(), key=lambda kv: kv[1])
        fig, ax = plt.subplots(figsize=(6, 1.2 + 0.4 * len(tk)))
        ax.barh([k for k, _ in tk], [v for _, v in tk], color="#2a78d6", height=0.5)
        for y, (_, v) in enumerate(tk):
            ax.text(v, y, f" {v}", va="center", fontsize=8, color="#333")
        ax.set_xlabel("drafts that passed on the original and caught nothing")
        ax.spines[["top", "right"]].set_visible(False)
        fig.tight_layout()
        p = os.path.join(out_dir, "fig4_theatre_kinds.png")
        fig.savefig(p, dpi=160)
        made.append(p)
        plt.close(fig)
    if len(conds) > 1:
        fig, ax = plt.subplots(figsize=(5, 3))
        for k, c in enumerate(conds):
            s = summary.get((c, "all"))
            if s:
                p, a, b = s["repaired"]
                ax.errorbar([k], [p], yerr=[[p - a], [b - p]], fmt="o", capsize=4,
                            color="#3d5a80")
        ax.set_xticks(range(len(conds)))
        ax.set_xticklabels(conds)
        ax.set_ylim(0, 1)
        ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
        ax.set_ylabel("repaired")
        ax.spines[["top", "right"]].set_visible(False)
        fig.tight_layout()
        p = os.path.join(out_dir, "fig3_context_ablation.png")
        fig.savefig(p, dpi=160)
        made.append(p)
        plt.close(fig)
    return made


def main(paths, repos):
    out_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "docs", "paper")
    os.makedirs(out_dir, exist_ok=True)
    mutation = {}
    light = os.path.join(paths.get("runs", ""), "survivors.json")
    light = json.load(open(light)) if os.path.exists(light) else {}
    for name in repos:
        f = os.path.join(paths["findings"], f"{name}.json")
        d = json.load(open(f)) if os.path.exists(f) else light.get(name)
        if d:
            mutation[name] = {k: d[k] for k in ("killed", "survived", "errored", "flaky",
                                                "score", "seconds")}
    dropped = {}
    eps = load(paths["results"], dropped) if os.path.isdir(paths["results"]) else []
    equiv = load_equivalence(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          "equivalence.json"))
    summary = summarise(eps, equiv)
    md = tables(summary, mutation, repos)
    per = Counter((e["condition"], e["seed"]) for e in eps)
    md += ("\nEpisodes per condition and seed: " + ", ".join(
        f"{c} seed {sd}: {n}" for (c, sd), n in sorted(per.items())) + ".\n")
    md += (f"\nEpisodes analysed: {len(eps)}. Dropped: "
           f"{dropped.get('infra_failures_dropped', 0)} where the model never "
           f"answered (re-run by the harness), "
           f"{dropped.get('duplicates_dropped', 0)} duplicates.\n")
    with open(os.path.join(out_dir, "RESULTS.md"), "w") as f:
        f.write("# Results (generated by research/analyze.py, do not edit)\n\n" + md)
    with open(os.path.join(out_dir, "summary.json"), "w") as f:
        json.dump({"mutation": mutation,
                   "repair": {f"{c}/{r}": v for (c, r), v in summary.items()}}, f, indent=1)
    made = figures(summary, out_dir)
    print(md)
    print("figures:", ", ".join(made) if made else "none")
