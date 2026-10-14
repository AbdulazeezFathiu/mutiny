"""The repair agent, the publisher and the merge-request scope, without a model.

The model is replaced by a script of answers, so every path through the loop is
driven on purpose: a draft that is wrong about the original, a draft that cannot
tell the two versions apart, a draft that cheats by reading the source, a draft
that is right. Everything else is real. Drafts are run by the real `Checker` in
real fresh copies of a real repository, because the verification is the product
and a stubbed verification would prove nothing about it.

The forges are a local HTTP server that records what it is sent, so the GitLab
and GitHub paths are exercised call by call without a token.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mutiny import engine, publish, repair, scope
from mutiny.__main__ import main
from mutiny.execute import Target
from mutiny.mutate import Mutant

_ROOTS = []

SOURCE = textwrap.dedent('''
    def discount(total, member):
        """Members get 10% off orders of 100 or more."""
        if member and total >= 100:
            return round(total * 0.9, 2)
        return total


    def shipping(weight):
        if weight > 20:
            return 15
        return 5
''').lstrip()

SUITE = textwrap.dedent('''
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from pricing import discount, shipping
    assert discount(200, True) == 180
    assert discount(200, False) == 200
    assert shipping(5) == 5
    print("ok")
''').lstrip()

GOOD = textwrap.dedent('''
    from pricing import discount

    def test_exactly_one_hundred_is_discounted():
        assert discount(100, True) == 90.0
''')

WRONG_ABOUT_ORIGINAL = textwrap.dedent('''
    from pricing import discount

    def test_exactly_one_hundred():
        assert discount(100, True) == 100
''')

CANNOT_TELL = textwrap.dedent('''
    from pricing import discount

    def test_far_from_the_boundary():
        assert discount(500, True) == 450.0
''')

CHEATS = textwrap.dedent('''
    def test_the_source_says_greater_equal():
        assert ">=" in open("pricing.py").read()
''')


def repo():
    d = tempfile.mkdtemp(prefix="mutiny-repair-")
    _ROOTS.append(d)
    os.makedirs(os.path.join(d, "tests"))
    with open(os.path.join(d, "pricing.py"), "w") as f:
        f.write(SOURCE)
    with open(os.path.join(d, "tests", "t.py"), "w") as f:
        f.write(SUITE)
    return Target(root=d, test_command=["python3", "tests/t.py"], timeout=60)


def boundary_mutant(t):
    """`>= 100` to `> 100`: the suite only ever asks about 200, so it survives."""
    ms = engine.generate(SOURCE, "pricing.py")
    return next(m for m in ms if m.kind == "compare" and m.original == ">="
                and m.mutated == ">")


class Script:
    """A writer that answers from a list and records what it was told."""

    model = "scripted"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0
        self.seen = []

    def draft(self, messages):
        self.seen.append([dict(m) for m in messages])
        self.calls += 1
        a = self.answers[min(self.calls - 1, len(self.answers) - 1)]
        return f"```python\n{a}\n```"


# ------------------------------------------------------------------ pure parts

def test_import_names():
    assert repair.import_name("pricing.py") == "pricing"
    assert repair.import_name("pkg/sub/mod.py") == "pkg.sub.mod"
    assert repair.import_name("src/pkg/__init__.py") == "pkg"
    print("PASS module paths become import names, src/ layouts included")


def test_code_is_taken_from_the_fence():
    assert repair.extract_code("Sure!\n```python\nx = 1\n```\nDone") == "x = 1\n"
    assert repair.extract_code("x = 2") == "x = 2"
    # A reply cut off before the closing fence still yields its code.
    assert repair.extract_code("```python\ndef test_a():\n    pass").startswith("def test_a")
    print("PASS code is pulled out of fenced, bare and truncated answers")


def test_a_test_that_reads_the_source_is_rejected_unread():
    assert "open" in repair.vet(CHEATS)
    assert "inspect" in repair.vet("import inspect\ndef test_a():\n    pass\n")
    assert "__file__" in repair.vet("def test_a():\n    print(__file__)\n")
    assert "getsource" in repair.vet("import x\ndef test_a():\n    x.getsource(1)\n")
    assert "test_" in repair.vet("def helper():\n    pass\n")
    assert "valid Python" in repair.vet("def test_a(:\n")
    assert repair.vet(GOOD) is None
    print("PASS drafts that read code instead of running it never run")


def test_the_models_own_path_setup_is_removed_not_punished():
    body = ("import os, sys\nsys.path.insert(0, os.path.dirname(os.path.dirname("
            "os.path.abspath(__file__))))\n" + GOOD)
    cleaned = repair.strip_path_setup(body)
    assert "__file__" not in cleaned
    assert repair.vet(cleaned) is None
    print("PASS a copied sys.path line is stripped, not a reason to reject")


def test_the_wrapped_file_runs_as_a_script_from_anywhere():
    t = repo()
    m = boundary_mutant(t)
    src = repair.wrap(GOOD, "tests/test_x.py", m)
    path = os.path.join(t.root, "tests", "test_x.py")
    with open(path, "w") as f:
        f.write(src)
    for cwd in (t.root, os.path.join(t.root, "tests"), "/"):
        p = subprocess.run([sys.executable, path], cwd=cwd, capture_output=True,
                           text=True)
        assert p.returncode == 0 and "ok" in p.stdout, (cwd, p.stderr)
    os.remove(path)
    assert m.path in src and ">=" in src
    print("PASS a generated test imports its module from any working directory")


def test_operator_mutants_are_shown_as_the_one_line_they_change():
    t = repo()
    d = repair.mutant_diff(SOURCE, boundary_mutant(t))
    changed = [l for l in d.splitlines() if l[:1] in "+-" and l[:3] not in ("+++", "---")]
    assert changed == ["-    if member and total >= 100:",
                       "+    if member and total > 100:"], changed
    print("PASS the diff shown to the model is the mutation and nothing else")


def test_the_prompt_carries_the_function_the_change_and_the_callers():
    t = repo()
    p = repair.build_prompt(t.root, boundary_mutant(t), SOURCE)
    assert "def discount" in p and "total > 100" in p
    assert "from pricing import discount" in p
    assert "sys.path" not in p.split("How the existing tests")[-1].split("```")[1]
    print("PASS the prompt carries the function, the diff and how tests call it")


# ------------------------------------------------------------- the loop, for real

def test_a_right_first_draft_is_proven_and_kept():
    t = repo()
    m = boundary_mutant(t)
    w = Script(GOOD)
    r = repair.repair_one(m, t, w, repair.Checker(t))
    assert r.status == "killed", r.log
    assert r.attempts == 1 and w.calls == 1
    assert r.evidence["original"]["passed"] is True
    assert r.evidence["mutant"]["passed"] is False
    assert "AssertionError" in r.evidence["mutant"]["output"]
    assert r.drafts[0]["result"] == "proven"
    print("PASS a correct draft passes on the original, fails on the mutant, is kept")


def test_a_draft_wrong_about_the_original_is_sent_back_with_the_proof():
    t = repo()
    m = boundary_mutant(t)
    w = Script(WRONG_ABOUT_ORIGINAL, GOOD)
    r = repair.repair_one(m, t, w, repair.Checker(t))
    assert r.status == "killed" and r.attempts == 2, r.log
    feedback = w.seen[1][-1]["content"]
    assert "FAILED on the function as written" in feedback, feedback
    assert "AssertionError" in feedback
    assert r.drafts[0]["result"] == "failed_on_original"
    print("PASS a draft that fails on correct code is returned with its failure")


def test_a_draft_that_cannot_tell_them_apart_is_never_accepted():
    t = repo()
    m = boundary_mutant(t)
    w = Script(CANNOT_TELL)
    r = repair.repair_one(m, t, w, repair.Checker(t), attempts=2)
    assert r.status == "not_repaired" and r.attempts == 2, r.log
    assert "cannot tell them apart" in r.log[-1]
    assert r.test_source is None
    assert "different result" in w.seen[1][-1]["content"]
    print("PASS a test that passes on both versions is refused, every attempt")


def test_a_cheating_draft_never_reaches_the_checker():
    t = repo()
    m = boundary_mutant(t)

    class Refuse(repair.Checker):
        def run(self, *a, **k):
            raise AssertionError("a vetted-out draft was run")
    r = repair.repair_one(m, t, Script(CHEATS), Refuse(t), attempts=1)
    assert r.status == "not_repaired"
    assert r.drafts[0]["result"] == "rejected"
    print("PASS a draft that reads the source is never executed")


def test_a_model_that_stops_answering_ends_the_repair_quietly():
    t = repo()

    class Down:
        model, calls = "down", 0

        def draft(self, messages):
            from mutiny.semantic import ModelUnavailable
            raise ModelUnavailable("HTTP 503")
    r = repair.repair_one(boundary_mutant(t), t, Down(), repair.Checker(t))
    assert r.status == "not_repaired" and "503" in r.log[-1]
    print("PASS an endpoint that is down is a reported non-repair, not a crash")


def test_one_test_sweeps_the_survivors_it_also_kills():
    t = repo()
    ms = engine.generate(SOURCE, "pricing.py")
    boundary = boundary_mutant(t)
    hundred = next(m for m in ms if m.kind == "constant" and m.original == "100"
                   and m.mutated == "101")
    w = Script(GOOD)
    run = repair.repair_all([hundred, boundary], t, w, max_repairs=5)
    assert w.calls == 1, "the sweep should have saved a model call"
    statuses = {r.mutant_id: r.status for r in run.repairs}
    assert statuses[boundary.id] == "killed"          # compare outranks constant
    assert statuses[hundred.id] == "swept"
    assert run.suite_green is True
    assert len(run.killed_total) == 2
    print("PASS one proven test is tried on its neighbours before the model is")


def test_max_repairs_bounds_the_model_spend():
    t = repo()
    ms = [m for m in engine.generate(SOURCE, "pricing.py") if m.kind == "constant"][:4]
    w = Script(CANNOT_TELL)
    run = repair.repair_all(ms, t, w, max_repairs=1, attempts=1, sweep=False)
    assert len(run.repairs) == 1 and w.calls == 1
    print("PASS --max-repairs caps how many survivors the model is asked about")


def test_findings_round_trip_and_stale_ones_are_dropped():
    t = repo()
    rep = engine.run(t, workers=2)
    path = os.path.join(t.root, "..", os.path.basename(t.root) + "-f.json")
    _ROOTS.append(path)
    data = repair.dump_findings(rep, t, path)
    assert data["survived"] == len(rep.survived) > 0
    back = repair.load_findings(path)
    assert [m.id for m in back] == [v.mutant.id for v in rep.survived]
    assert all(m.source for m in back)
    with open(os.path.join(t.root, "pricing.py"), "a") as f:
        f.write("\n# edited after the run\n")
    assert repair.load_findings(path) == [], "a finding on changed code was kept"
    print("PASS findings survive a JSON round trip and go stale when the file moves")


# ------------------------------------------------------------------- publishing

FORGE = {"calls": [], "mode": "gitlab"}


class ForgeStub(BaseHTTPRequestHandler):
    def _reply(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _record(self):
        n = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(n)) if n else None
        FORGE["calls"].append((self.command, self.path, payload,
                               self.headers.get("Authorization")))
        return payload

    def do_GET(self):
        self._record()
        if "/git/ref/heads/" in self.path:
            return self._reply({"object": {"sha": "abc123"}})
        self._reply({}, 404)

    def do_POST(self):
        self._record()
        if self.path.endswith("/merge_requests"):
            return self._reply({"web_url": "https://gitlab.example/mr/7"})
        if self.path.endswith("/pulls"):
            return self._reply({"html_url": "https://github.example/pull/9"})
        if "/notes" in self.path or "/comments" in self.path:
            return self._reply({"id": 1, "html_url": "c"})
        self._reply({"id": "ok"})

    def do_PUT(self):
        self._record()
        self._reply({"content": {}})

    def log_message(self, *a):
        pass


def forge_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), ForgeStub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def proven_run():
    t = repo()
    return repair.repair_all([boundary_mutant(t)], t, Script(GOOD))


def test_gitlab_merge_request_is_one_commit_and_one_mr_with_the_evidence():
    run = proven_run()
    srv, base = forge_server()
    FORGE["calls"].clear()
    try:
        gl = publish.GitLab("group/proj", "glpat-x", api=base)
        url = publish.publish(run, gl, base="main", mr=12,
                              findings={"killed": 19, "survived": 14})
    finally:
        srv.shutdown()
    assert url == "https://gitlab.example/mr/7"
    methods = [(c[0], c[1]) for c in FORGE["calls"]]
    assert methods[0] == ("POST", "/projects/group%2Fproj/repository/commits"), methods
    commit = FORGE["calls"][0][2]
    assert commit["start_branch"] == "main"
    assert commit["actions"][0]["file_path"].startswith("tests/test_mutiny_pricing")
    assert "def test_exactly_one_hundred" in commit["actions"][0]["content"]
    mr = FORGE["calls"][1][2]
    assert methods[1] == ("POST", "/projects/group%2Fproj/merge_requests")
    assert mr["target_branch"] == "main" and mr["source_branch"].startswith("mutiny/")
    assert "run, not read" in mr["description"] and "**fails**" in mr["description"]
    assert methods[2] == ("POST", "/projects/group%2Fproj/merge_requests/12/notes")
    assert all(c[3] == "Bearer glpat-x" for c in FORGE["calls"])
    print("PASS GitLab: commit on a new branch, MR with evidence, note on the source MR")


def test_github_pull_request_creates_ref_files_and_pr():
    run = proven_run()
    srv, base = forge_server()
    FORGE["calls"].clear()
    try:
        gh = publish.GitHub("o/r", "ghp-x", api=base)
        url = publish.publish(run, gh, base="main")
    finally:
        srv.shutdown()
    assert url == "https://github.example/pull/9"
    seq = [(c[0], c[1].split("?")[0]) for c in FORGE["calls"]]
    assert seq[0] == ("GET", "/repos/o/r/git/ref/heads/main")
    assert seq[1] == ("POST", "/repos/o/r/git/refs")
    assert FORGE["calls"][1][2]["sha"] == "abc123"
    assert seq[2][0] == "PUT" and "/contents/tests/test_mutiny_pricing" in seq[2][1]
    assert seq[-1] == ("POST", "/repos/o/r/pulls")
    print("PASS GitHub: branch from base, one file per test, a pull request")


def test_hands_off_mode_commits_onto_the_branch_itself():
    run = proven_run()
    srv, base = forge_server()
    FORGE["calls"].clear()
    try:
        publish.publish(run, publish.GitLab("1", "t", api=base), base="feature",
                        mode="push")
    finally:
        srv.shutdown()
    assert len(FORGE["calls"]) == 1
    payload = FORGE["calls"][0][2]
    assert payload["branch"] == "feature" and "start_branch" not in payload
    print("PASS --push commits the proven tests straight onto the MR branch")


def test_dry_run_is_the_default_and_sends_nothing():
    run = proven_run()
    out = tempfile.mkdtemp(prefix="mutiny-dry-")
    _ROOTS.append(out)
    forge = publish.forge_from_env("gitlab", live=False, out_dir=out)
    assert isinstance(forge, publish.DryRun)
    where = publish.publish(run, forge, base="main")
    assert where.endswith("PR.md")
    calls = json.load(open(os.path.join(out, "calls.json")))
    assert calls["base"] == "main" and calls["files"]
    assert os.path.exists(os.path.join(out, "changes", calls["files"][0]))
    print("PASS without --live, publishing writes what it would send and sends nothing")


def test_a_live_run_without_a_token_is_refused_not_downgraded():
    keep = {k: os.environ.pop(k, None) for k in
            ("MUTINY_GITLAB_TOKEN", "GITLAB_TOKEN", "CI_PROJECT_ID")}
    try:
        try:
            publish.forge_from_env("gitlab", live=True, out_dir="/tmp/x")
            raise AssertionError("a live run with no token was accepted")
        except publish.PublishError as e:
            assert "MUTINY_GITLAB_TOKEN" in str(e)
    finally:
        for k, v in keep.items():
            if v is not None:
                os.environ[k] = v
    print("PASS a live publish with no token fails loudly")


def test_a_red_suite_is_never_published():
    run = proven_run()
    run.suite_green = False
    try:
        publish.publish(run, publish.DryRun(tempfile.mkdtemp()), base="main")
        raise AssertionError("published tests that break the suite")
    except publish.PublishError as e:
        assert "refusing" in str(e)
    print("PASS tests that break the suite are refused at publish time")


# --------------------------------------------------------------------- scope

DIFF = textwrap.dedent('''
    diff --git a/pricing.py b/pricing.py
    --- a/pricing.py
    +++ b/pricing.py
    @@ -3,1 +3,1 @@ def discount(total, member):
    -    if member and total > 100:
    +    if member and total >= 100:
    diff --git a/new.py b/new.py
    --- /dev/null
    +++ b/new.py
    @@ -0,0 +1,2 @@
    +def f():
    +    return 1
''')


def test_a_unified_diff_becomes_changed_lines():
    got = scope.parse_diff(DIFF)
    assert got == {"pricing.py": {3}, "new.py": {1, 2}}, got
    print("PASS changed lines are read from a zero-context diff")


def test_scope_keeps_whole_touched_functions_and_nothing_else():
    keep = scope.keeper({"pricing.py": {3}})
    ms = engine.generate(SOURCE, "pricing.py")
    kept = [m for m in ms if keep(m, SOURCE)]
    assert kept and all(m.line <= 5 for m in kept), [m.line for m in kept]
    assert any(m.line == 4 for m in kept), "the rest of the function was dropped"
    assert not any(m.line >= 8 for m in kept), "an untouched function was kept"
    assert keep(None, "pricing.py") and not keep(None, "other.py")
    print("PASS a merge request mutates the functions it touched, all of them")


def test_a_scoped_run_builds_only_the_mutants_it_keeps():
    # Building a mutant is a deep copy and an unparse of the whole module. On
    # tabulate (3,000 lines, 1,777 mutants) a merge request touching one
    # six-mutant function spent ~110 of its ~130 CPU-seconds building mutants
    # it then threw away. The diff scope is now applied per site, by line,
    # before anything is built.
    from mutiny import mutate
    keep = scope.keeper({"pricing.py": {3}})
    full = [m for m in mutate.generate(SOURCE, "pricing.py") if keep(m, SOURCE)]
    built = []
    real = mutate.ast.unparse
    mutate.ast.unparse = lambda tree: built.append(1) or real(tree)
    try:
        lean = mutate.generate(SOURCE, "pricing.py", want=lambda line: keep(
            Mutant(path="pricing.py", line=line, col=0, kind="", original="",
                   mutated=""), SOURCE))
    finally:
        mutate.ast.unparse = real
    assert [(m.id, m.source) for m in lean] == [(m.id, m.source) for m in full]
    assert len(built) == len(lean) < len(mutate.generate(SOURCE, "pricing.py")), built
    t = repo()
    rep = engine.run(t, workers=2, keep=keep)
    assert sorted(v.mutant.id for v in rep.verdicts) == sorted(m.id for m in full)
    print(f"PASS a scoped run builds {len(lean)} mutants, not every mutant in the file")

def test_diff_base_scopes_a_real_git_run():
    t = repo()
    git = ["git", "-C", t.root, "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(git + ["init", "-q"], check=True)
    subprocess.run(git + ["add", "."], check=True)
    subprocess.run(git + ["commit", "-qm", "base"], check=True)
    src = SOURCE.replace("return 15", "return 16")
    with open(os.path.join(t.root, "pricing.py"), "w") as f:
        f.write(src)
    subprocess.run(git + ["commit", "-qam", "change"], check=True)
    changed = scope.changed_lines(t.root, "HEAD~1")
    assert changed == {"pricing.py": {10}}, changed
    rep = engine.run(t, workers=2, keep=scope.keeper(changed))
    assert rep.viable and all(v.mutant.line >= 8 for v in rep.verdicts)
    print(f"PASS --diff-base: {len(rep.verdicts)} mutants, all in the changed function")


# ----------------------------------------------------------------------- CLI

def test_verify_proves_a_test_someone_else_wrote():
    t = repo()
    rep = engine.run(t, workers=2)
    fpath = os.path.join(t.root, "findings.json")
    repair.dump_findings(rep, t, fpath)
    ids = [v.mutant.id for v in rep.survived]
    idx = next(i for i, mid in enumerate(ids) if ":compare:>=->>" in mid)
    os.makedirs(os.path.join(t.root, "tests"), exist_ok=True)
    good = repair.wrap(GOOD, "tests/test_agent.py", rep.survived[idx].mutant)
    with open(os.path.join(t.root, "tests", "test_agent.py"), "w") as f:
        f.write(good)
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(["verify", t.root, "--findings", fpath, "--mutant", str(idx),
                     "--test-file", "tests/test_agent.py"])
    assert code == 0, out.getvalue()
    assert json.loads(out.getvalue())["proven"] is True
    with open(os.path.join(t.root, "tests", "test_agent.py"), "w") as f:
        f.write(repair.wrap(CANNOT_TELL, "tests/test_agent.py", rep.survived[idx].mutant))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(["verify", t.root, "--findings", fpath, "--mutant", str(idx),
                     "--test-file", "tests/test_agent.py"])
    assert code == 1 and json.loads(out.getvalue())["proven"] is False
    print("PASS `mutiny verify` proves a good test and refutes one that cannot tell")


def test_reverify_reproves_committed_tests_from_their_header():
    """The Duo flow's publish step is a model committing what another model
    reported. `mutiny reverify` is the deterministic check behind it: every
    test_mutiny_*.py is proven again, against the mutant its own header names,
    rebuilt from the code as it is now. It needs no findings file, because by
    the time the tests are committed the mutant is no longer a survivor."""
    import contextlib
    import io
    t = repo()
    rep = engine.run(t, workers=2)
    fpath = os.path.join(t.root, "findings.json")
    repair.dump_findings(rep, t, fpath)
    idx = next(i for i, v in enumerate(rep.survived) if ":compare:>=->>" in v.mutant.id)
    m = rep.survived[idx].mutant
    path = os.path.join(t.root, "tests", "test_mutiny_pricing_0.py")
    with open(path, "w") as f:
        f.write(GOOD)
    with contextlib.redirect_stdout(io.StringIO()):
        assert main(["verify", t.root, "--findings", fpath, "--mutant", str(idx),
                     "--test-file", "tests/test_mutiny_pricing_0.py"]) == 0
    assert repair.MUTANT_TAG + m.id in open(path).read()
    os.remove(fpath)

    def reverify(*extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["reverify", t.root, *extra])
        return code, json.loads(out.getvalue())

    code, res = reverify()
    assert code == 0 and res["proven"] == 1 and res["failed"] == 0, res
    # A model swaps in a test that cannot tell the versions apart, header intact.
    with open(path, "w") as f:
        f.write(repair.wrap(CANNOT_TELL, "tests/test_mutiny_pricing_0.py", m))
    code, res = reverify()
    assert code == 1 and res["failed"] == 1, res
    assert "passed on the changed code too" in res["tests"][0]["why"], res
    # A model commits a test mutiny never saw: no header, no proof.
    with open(path, "w") as f:
        f.write(GOOD)
    code, res = reverify()
    assert code == 1 and "names no mutant" in res["tests"][0]["why"], res
    # The code under test changed so the mutant no longer exists: stale, which
    # fails a merge request but can be allowed on the default branch.
    with open(path, "w") as f:
        f.write(repair.wrap(GOOD, "tests/test_mutiny_pricing_0.py", m))
    src = open(os.path.join(t.root, "pricing.py")).read()
    with open(os.path.join(t.root, "pricing.py"), "w") as f:
        f.write(src.replace("total >= 100", "total > 99"))
    code, res = reverify()
    assert code == 1 and res["tests"][0]["status"] == "stale", res
    code, res = reverify("--allow-stale")
    assert code == 0 and res["stale"] == 1, res
    print("PASS reverify re-proves committed tests from their header, and fails "
          "a swapped, unheadered or stale one")

def test_fail_under_gates_the_pipeline():
    t = repo()
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        low = main([t.root, "--test", "python3 tests/t.py", "--no-docker",
                    "--no-semantic", "--workers", "2", "--fail-under", "99"])
        high = main([t.root, "--test", "python3 tests/t.py", "--no-docker",
                     "--no-semantic", "--workers", "2", "--fail-under", "1"])
    assert (low, high) == (4, 0), (low, high)
    print("PASS --fail-under turns a weak score into a failing job")


def test_verify_normalises_an_agents_raw_test_file_in_place():
    """A Duo or Claude agent writes a bare pytest file, often with its own
    sys.path line. verify strips that, adds the header and runner, proves the
    result, and leaves the proven version on disk to be committed."""
    t = repo()
    rep = engine.run(t, workers=2)
    fpath = os.path.join(t.root, "findings.json")
    repair.dump_findings(rep, t, fpath)
    idx = next(i for i, v in enumerate(rep.survived) if ":compare:>=->>" in v.mutant.id)
    raw = ("import os, sys\nsys.path.insert(0, os.path.dirname(os.path.dirname("
           "os.path.abspath(__file__))))\n" + GOOD)
    path = os.path.join(t.root, "tests", "test_agent_raw.py")
    with open(path, "w") as f:
        f.write(raw)
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(["verify", t.root, "--findings", fpath, "--mutant", str(idx),
                     "--test-file", "tests/test_agent_raw.py"])
    assert code == 0, out.getvalue()
    after = open(path).read()
    assert "Written by mutiny's repair agent" in after
    assert after.count("__file__") == 1, "the agent's own path line survived"
    print("PASS verify proves an agent's raw test and normalises the file it proved")


def test_scope_in_a_subdirectory_target_uses_its_own_paths():
    outer = tempfile.mkdtemp(prefix="mutiny-outer-")
    _ROOTS.append(outer)
    t = repo()
    sub = os.path.join(outer, "examples", "shop")
    shutil.copytree(t.root, sub)
    git = ["git", "-C", outer, "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(git + ["init", "-q"], check=True)
    with open(os.path.join(outer, "top.py"), "w") as f:
        f.write("def f():\n    return 1\n")
    subprocess.run(git + ["add", "."], check=True)
    subprocess.run(git + ["commit", "-qm", "base"], check=True)
    with open(os.path.join(sub, "pricing.py"), "w") as f:
        f.write(SOURCE.replace("return 15", "return 16"))
    with open(os.path.join(outer, "top.py"), "w") as f:
        f.write("def f():\n    return 2\n")
    subprocess.run(git + ["commit", "-qam", "change"], check=True)
    changed = scope.changed_lines(sub, "HEAD~1")
    assert changed == {"pricing.py": {10}}, changed
    print("PASS --diff-base on examples/shop sees shop's paths and nothing outside it")


def test_graph_context_shows_the_callers_and_only_them():
    t = repo()
    with open(os.path.join(t.root, "checkout.py"), "w") as f:
        f.write("from pricing import discount\n\n\ndef pay(total, member):\n"
                "    return discount(total, member) + 1\n\n\ndef unrelated():\n"
                "    return 0\n")
    m = boundary_mutant(t)
    p = repair.build_prompt(t.root, m, SOURCE, context="graph")
    assert "Functions in the library that call this one" in p
    assert "def pay" in p and "def unrelated" not in p
    assert "How the existing tests" not in p
    none = repair.build_prompt(t.root, m, SOURCE, context="none")
    assert "def pay" not in none and "How the existing tests" not in none
    print("PASS the graph condition shows the call-graph in-neighbours, nothing else")


def test_prefill_is_rejoined_however_the_server_answers():
    """llama.cpp echoes a prefilled assistant turn, Ollama continues it, and
    an endpoint that ignores it starts afresh. All three must come back as
    one whole test file."""
    pre = "```python\nfrom pricing import discount\n\n\ndef test_"

    class Endpoint:
        model = "stub"

        def __init__(self, reply):
            self.reply, self.sent = reply, None

        def chat(self, messages, **kw):
            self.sent = messages
            return self.reply

    for reply in (pre + "x():\n    assert discount(100, True) == 90.0\n```",   # echoed
                  "x():\n    assert discount(100, True) == 90.0\n```",         # continued
                  "```python\nfrom pricing import discount\n\ndef test_x():\n"
                  "    assert discount(100, True) == 90.0\n```"):               # ignored
        ep = Endpoint(reply)
        w = repair.TestWriter(ep, prefill=True)
        out = w.draft([{"role": "user", "content": "q"}], prefill=pre)
        assert ep.sent[-1] == {"role": "assistant", "content": pre}
        body = repair.extract_code(out)
        assert repair.vet(body) is None, (reply, body)
        assert body.count("def test_x") == 1, body
    off = repair.TestWriter(Endpoint("x"), prefill=False)
    off.draft([{"role": "user", "content": "q"}], prefill=pre)
    assert off.endpoint.sent[-1]["role"] == "user"
    print("PASS a prefilled answer is whole whether the server echoes, continues or ignores it")


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    try:
        for fn in fns:
            fn()
    finally:
        for d in _ROOTS:
            if os.path.isdir(d):
                shutil.rmtree(d, ignore_errors=True)
            elif os.path.exists(d):
                os.remove(d)
    print(f"\nall green ({len(fns)} tests)")
