"""The study's analysis (research/analyze.py): the numbers the paper and the
submission quote. Hermetic, synthetic episodes, standard library only."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "research"))
sys.path.insert(0, ROOT)

import analyze                                           # noqa: E402


def draft(result, attempt=1):
    return {"result": result, "attempt": attempt, "body": "assert f(1) == 1"}


def episode(mutant, status, drafts, seed=0):
    return {"condition": "full", "repo": "lib", "mutant_id": mutant, "seed": seed,
            "status": status, "drafts": drafts, "attempts": len(drafts),
            "kind": "compare", "seconds": 1.0, "tokens": {"prompt": 1, "completion": 1}}


def test_bootstrap_ignores_resamples_with_no_observations():
    # Mutants with no green draft give a resample with no rate (NaN). Sorting
    # a list holding NaN has no defined order, which is why Python 3.12 and
    # 3.14 printed different intervals for the same data.
    clusters = {k: [] for k in "abcdef"}
    clusters.update(y=[1, 1, 0], z=[0, 0, 1, 0], w=[1], v=[0, 1])
    point, lo, hi = analyze.boot(clusters, analyze.rate, n=400)
    assert point == 0.5
    # One of the 400 resamples has no rate. With it sorted in, the lower bound
    # came out as 0.3; over the 399 that have a rate it is 2/7.
    assert abs(lo - 2 / 7) < 1e-12 and hi == 1.0, (lo, hi)
    print("PASS the bootstrap skips resamples with no rate instead of sorting NaN")


def test_theatre_rate_is_split_by_whether_the_survivor_was_ever_killed():
    eps = [
        # killable: one green draft caught it, one green draft did not
        episode("m1", "killed", [draft("survived_mutant"), draft("proven", 2)]),
        # never killed: two green drafts, both caught nothing, by construction
        episode("m2", "not_repaired", [draft("survived_mutant"), draft("survived_mutant", 2)]),
        episode("m3", "not_repaired", [draft("failed_on_original")]),
    ]
    s = analyze.summarise(eps)[("full", "all")]
    assert s["killable_lower_bound"] == 1
    assert s["green_killable"] == [1, 2] and s["theatre_killable"][0] == 0.5
    assert s["green_never_killed"] == [2, 2] and s["theatre_never_killed"][0] == 1.0
    assert abs(s["theatre"][0] - 3 / 4) < 1e-9
    assert s["repaired_killable"][0] == 1.0
    print("PASS the theatre rate is reported on killable and never-killed survivors apart")


def test_the_equivalence_audit_reweighs_the_never_killed_survivors():
    eps = [
        episode("m1", "killed", [draft("survived_mutant"), draft("proven", 2)]),
        episode("m2", "not_repaired", [draft("survived_mutant"), draft("survived_mutant", 2)]),
        episode("m3", "not_repaired", [draft("survived_mutant")]),
        episode("m4", "not_repaired", [draft("survived_mutant")]),
    ]
    equiv = {("lib", "m2"): ("killable", False),     # a plain test kills it
             ("lib", "m3"): ("killable", True),      # only with a stub
             ("lib", "m4"): ("equivalent", False)}
    s = analyze.summarise(eps, equiv)[("full", "all")]
    # not equivalent: m1, m2, m3; green drafts 1+2+1 caught nothing, of 2+2+1
    assert s["mutants_nonequiv"] == 3 and s["green_nonequiv"] == [4, 5]
    # default configuration also drops m3
    assert s["mutants_default"] == 2 and s["green_default"] == [3, 4]
    assert abs(s["repaired_nonequiv"][0] - 1 / 3) < 1e-9
    # without a complete audit, no audited numbers are claimed
    partial = analyze.summarise(eps, {("lib", "m2"): ("killable", False)})[("full", "all")]
    assert "theatre_nonequiv" not in partial
    print("PASS the equivalence audit drops equivalent survivors and, separately, "
          "kills that need setup")

def test_energy_counts_mutants_per_function():
    import energy
    src = ("LIMIT = 3\n\n\ndef small(x):\n    return x > 1\n\n\n"
           "def big(x, y):\n    if x and y:\n        return x + y\n    return x - LIMIT\n")
    fns = {name: n for name, _, _, n in energy.mutants_per_function(src, "m.py")}
    assert set(fns) == {"small", "big"}, fns
    assert fns["small"] > 0 and fns["big"] > 0, fns
    from mutiny.mutate import generate
    # module-level mutants (LIMIT) belong to no function
    assert sum(fns.values()) < len(generate(src, "m.py"))
    print("PASS the energy script attributes mutants to the function they sit in")

if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
    print(f"\nall green ({len(fns)} tests)")
