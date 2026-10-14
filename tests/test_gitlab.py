"""What GitLab and the board show: Code Quality, guards, badge, history, issue.

Hermetic. The board is started in-process on port 0 against a data directory
built here, and every route is fetched over real HTTP.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from mutiny import gitlab, repair                        # noqa: E402

_ROOTS = []

REFUNDS = '''\
def can_refund(user, order, days):
    if user.get("role") == "staff":
        return True
    if user.get("id") != order.get("customer_id"):
        return False
    return days <= 30


def label(n):
    return "token count: %d" % n
'''

FINDINGS = {
    "target": None, "score": 0.63, "killed": 36, "survived": 3, "errored": 0,
    "flaky": 0, "seconds": 4.2,
    "survivors": [
        {"id": "refunds.py:5:15:constant:False->True", "path": "refunds.py",
         "line": 5, "col": 15, "kind": "constant", "original": "False",
         "mutated": "True", "source": "...", "file_sha256": None},
        {"id": "refunds.py:10:11:constant:'token count: %d'->''", "path": "refunds.py",
         "line": 10, "col": 11, "kind": "constant", "original": "'token count: %d'",
         "mutated": "''", "source": "...", "file_sha256": None},
        {"id": "refunds.py:6:11:compare:<=-><", "path": "refunds.py", "line": 6,
         "col": 11, "kind": "compare", "original": "<=", "mutated": "<",
         "source": "...", "file_sha256": None},
    ],
}


def tree():
    d = tempfile.mkdtemp(prefix="mutiny-gl-")
    _ROOTS.append(d)
    with open(os.path.join(d, "refunds.py"), "w") as f:
        f.write(REFUNDS)
    return d


def test_code_quality_has_one_located_finding_per_survivor():
    d = tree()
    rep = gitlab.codequality(FINDINGS, d)
    assert len(rep) == 3
    for r in rep:
        assert set(r) >= {"description", "check_name", "fingerprint", "severity", "location"}
        assert r["location"]["path"] == "refunds.py"
        assert isinstance(r["location"]["lines"]["begin"], int)
    assert len({r["fingerprint"] for r in rep}) == 3, "fingerprints must be unique"
    print("PASS one Code Quality finding per survivor, each on its own line")


def test_a_guard_nobody_tests_is_critical_and_a_help_string_is_not():
    d = tree()
    rep = {r["location"]["lines"]["begin"]: r for r in gitlab.codequality(FINDINGS, d)}
    assert rep[5]["severity"] == "critical", rep[5]
    assert rep[5]["check_name"].endswith("/security")
    assert "guard" in rep[5]["description"].lower()
    # "token" appears in the mutated string, but the function is a formatter.
    assert rep[10]["severity"] == "minor", rep[10]
    print("PASS survivors in permission code are critical; a string saying 'token' is not")


def test_badge_colour_follows_the_score():
    assert "#e05d44" in gitlab.badge(0.40)
    assert "#4c1" in gitlab.badge(0.91)
    assert "91%" in gitlab.badge(0.91)
    assert "n/a" in gitlab.badge(None)
    print("PASS the badge is red when weak, green when strong")


def test_history_appends_and_notices_a_falling_score():
    d = tempfile.mkdtemp(prefix="mutiny-hist-")
    _ROOTS.append(d)
    p = os.path.join(d, "h.json")
    for s in (0.80, 0.82, 0.81):
        gitlab.append_history({**FINDINGS, "score": s}, p, ref="r")
    assert not gitlab.falling(json.load(open(p)))
    hist = gitlab.append_history({**FINDINGS, "score": 0.70}, p, ref="bad")
    assert len(hist) == 4 and gitlab.falling(hist)
    print("PASS score history grows per pipeline and flags a 5-point drop")


def test_issue_lists_what_the_agent_could_not_fix():
    repairs = {"repairs": [
        {"status": "not_repaired", "path": "refunds.py", "line": 6,
         "original": "<=", "mutated": "<"},
        {"status": "killed", "path": "refunds.py", "line": 5,
         "original": "False", "mutated": "True"}]}
    body = gitlab.issue_body(FINDINGS, repairs)
    assert "refunds.py:6" in body and "refunds.py:5" not in body.split("Survivors by file")[0]
    assert "equivalent" in body
    print("PASS the issue carries only the survivors still needing a human")


def _board(data):
    sys.path.insert(0, os.path.join(ROOT, "deploy", "service"))
    os.environ["MUTINY_BOARD_DATA"] = data
    import importlib
    import app
    importlib.reload(app)
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_the_board_serves_the_run_and_the_badge():
    data = tempfile.mkdtemp(prefix="mutiny-board-")
    _ROOTS.append(data)
    json.dump({**FINDINGS, "survivors": []}, open(os.path.join(data, "latest.json"), "w"))
    json.dump([{"score": 0.5, "ref": "a"}, {"score": 0.63, "ref": "b"}],
              open(os.path.join(data, "history.json"), "w"))
    json.dump({"repairs": [{"status": "killed", "path": "refunds.py", "line": 5,
                            "original": "False", "mutated": "True",
                            "test_path": "tests/test_mutiny_refunds_l5.py",
                            "attempts": 1, "diff": "-return False\n+return True",
                            "test_source": "def test_x():\n    assert 1",
                            "evidence": {"mutant": {"output": "AssertionError"}}}]},
              open(os.path.join(data, "repairs.json"), "w"))
    srv, base = _board(data)
    try:
        home = urllib.request.urlopen(base + "/").read().decode()
        assert "63%" in home and "tests/test_mutiny_refunds_l5.py" in home
        assert "run, not read" in home and "<svg" in home
        badge = urllib.request.urlopen(base + "/badge.svg")
        assert badge.headers["Content-Type"] == "image/svg+xml"
        assert b"63%" in badge.read()
        assert urllib.request.urlopen(base + "/healthz").read() == b"ok"
        hist = json.load(urllib.request.urlopen(base + "/api/history.json"))
        assert [h["score"] for h in hist] == [0.5, 0.63]
        try:
            urllib.request.urlopen(base + "/report")
            raise AssertionError("a missing report was served")
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        srv.shutdown()
    print("PASS the board serves the score, the proven tests, history and a badge")


def test_stage_bakes_a_run_into_a_deployable_context():
    d = tree()
    f = os.path.join(d, "findings.json")
    json.dump({**FINDINGS, "target": d}, open(f, "w"))
    env = {**os.environ, "CI_COMMIT_SHORT_SHA": "abc1234"}
    env.pop("MUTINY_BOARD_URL", None)
    out = subprocess.run(["bash", os.path.join(ROOT, "deploy", "gcp", "stage.sh"), f],
                         capture_output=True, text=True, env=env)
    assert out.returncode == 0, out.stderr
    stage = out.stdout.strip().splitlines()[-1]
    _ROOTS.append(stage)
    for p in ("app.py", "Dockerfile", "mutiny/gitlab.py", "data/latest.json",
              "data/history.json", "data/meta.json"):
        assert os.path.exists(os.path.join(stage, p)), p
    latest = json.load(open(os.path.join(stage, "data", "latest.json")))
    assert all("source" not in s for s in latest["survivors"]), "source leaked"
    hist = json.load(open(os.path.join(stage, "data", "history.json")))
    assert hist[-1]["ref"] == "abc1234"
    print("PASS deploy staging bakes the run in and strips the source")


CANCEL = '''\
def can_refund(user, order, days):
    return days <= 30


CANCEL_WINDOW_HOURS = 24


def can_cancel(user, order, hours):
    if user.get("id") != order.get("customer_id"):
        return False
    return hours < CANCEL_WINDOW_HOURS
'''


def test_a_module_constant_after_a_guard_is_not_a_guard():
    # The demo merge request appends a constant below can_refund. Walking back
    # to the previous def used to file it under can_refund, so "24 -> 23" was
    # reported as a critical untested guard.
    d = tempfile.mkdtemp(prefix="mutiny-gl-")
    _ROOTS.append(d)
    with open(os.path.join(d, "refunds.py"), "w") as f:
        f.write(CANCEL)
    def s(line, original, mutated):
        return {"id": f"refunds.py:{line}:0:constant:{original}->{mutated}",
                "path": "refunds.py", "line": line, "col": 0, "kind": "constant",
                "original": original, "mutated": mutated, "source": "...",
                "file_sha256": None}
    rep = {r["location"]["lines"]["begin"]: r for r in gitlab.codequality(
        {"survivors": [s(5, "24", "23"), s(10, "False", "True")]}, d)}
    assert rep[5]["severity"] != "critical", rep[5]
    assert not rep[5]["check_name"].endswith("/security"), rep[5]
    assert rep[10]["severity"] == "critical", rep[10]
    print("PASS a module constant is not a guard; the guard below it still is")

def _flow():
    """flows/mutiny.yml as {component: (prompt text, inputs, tools)}, read with
    the standard library: just enough structure to cross-check the prompts,
    which GitLab's schema validator does not do."""
    text = open(os.path.join(ROOT, "flows", "mutiny.yml"), encoding="utf-8").read()
    comps_text, prompts_text = text.split("\n  prompts:\n", 1)
    comps, cur, in_tools = {}, None, False
    for line in comps_text.splitlines():
        st = line.strip()
        if line.startswith("    - name: "):
            cur = comps.setdefault(st.split(": ", 1)[1], {"inputs": set(), "tools": set()})
            in_tools = False
        elif cur is None:
            continue
        elif st.startswith("prompt_id: "):
            cur["prompt"] = st.split(": ", 1)[1]
        elif st.startswith("as: "):
            cur["inputs"].add(st.split(": ", 1)[1])
        elif st.endswith(":"):
            in_tools = st == "toolset:"
        elif in_tools and st.startswith("- "):
            cur["tools"].add(st[2:])
    prompts = {}
    for block in ("\n" + prompts_text).split("\n    - prompt_id: ")[1:]:
        prompts[block.split("\n", 1)[0].strip()] = block
    return {n: (prompts[c["prompt"]], c["inputs"], c["tools"]) for n, c in comps.items()}


def test_the_flow_prompts_match_their_components():
    import re
    flow = _flow()
    assert set(flow) == {"hunt", "repair", "publish"}, set(flow)
    every_tool = set().union(*(t for _, _, t in flow.values()))
    for name, (prompt, inputs, tools) in flow.items():
        used = set(re.findall(r"{{(\w+)}}", prompt))
        assert used <= inputs, (name, used - inputs)
        # A tool the prompt tells the agent to call must be in its toolset.
        named = {t for t in every_tool | {"get_merge_request", "create_commit"}
                 if re.search(rf"\b{t}\b", prompt)}
        assert named <= tools, (name, named - tools)
    for name in ("hunt", "repair"):
        prompt = flow[name][0]
        # run_command stops a command after 120 s unless told otherwise.
        assert re.search(r"timeout \d{3,}", prompt), name
    hunt = flow["hunt"][0]
    assert "If get_merge_request fails" in hunt and "git branch --show-current" in hunt
    print("PASS the flow's prompts use only their own inputs and tools, raise "
          "run_command's timeout, and survive a get_merge_request 404")

# Runs every test_ function in the demo shop's tests without pytest, and with
# MUTINY_TRACE set records which lines of shop/refunds.py executed.
RUN_SHOP_TESTS = r"""
import importlib, os, sys
sys.path.insert(0, os.getcwd())
hit = set()
def tracer(frame, event, arg):
    if frame.f_code.co_filename.endswith(os.path.join("shop", "refunds.py")):
        hit.add(frame.f_lineno)
    return tracer
if os.getenv("MUTINY_TRACE"):
    sys.settrace(tracer)
for name in ("tests.test_shop", "tests.test_cancel"):
    mod = importlib.import_module(name)
    for k in sorted(vars(mod)):
        if k.startswith("test_"):
            getattr(mod, k)()
sys.settrace(None)
if os.getenv("MUTINY_TRACE"):
    print(sorted(hit))
"""


def test_the_demo_merge_request_is_fully_covered_and_hides_the_line_25_flip():
    # The video opens on this merge request: green, 100% line coverage, and
    # mutiny shows that line 25's `return False -> return True` (any customer
    # can cancel anyone's order) passes every test.
    import ast
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "demo_mr", os.path.join(ROOT, "scripts", "demo_mr.py"))
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    d = os.path.join(tempfile.mkdtemp(prefix="mutiny-demo-"), "shop")
    _ROOTS.append(os.path.dirname(d))
    demo.build_local(d)
    src = open(os.path.join(d, "shop", "refunds.py"), encoding="utf-8").read()
    assert src.splitlines()[24].strip() == "return False", src.splitlines()[24]
    tree = ast.parse(src)
    docstrings = {n.body[0].lineno for n in ast.walk(tree)
                  if isinstance(n, (ast.FunctionDef, ast.Module)) and n.body
                  and isinstance(n.body[0], ast.Expr)
                  and isinstance(getattr(n.body[0], "value", None), ast.Constant)}
    statements = {n.lineno for n in ast.walk(tree) if isinstance(n, ast.stmt)} - docstrings
    # Module-level lines run at import, before the tracer can see them.
    body = {ln for n in tree.body if isinstance(n, ast.FunctionDef)
            for ln in statements if n.lineno < ln <= n.end_lineno}
    out = subprocess.run([sys.executable, "-c", RUN_SHOP_TESTS], cwd=d,
                         capture_output=True, text=True,
                         env={**os.environ, "MUTINY_TRACE": "1"})
    assert out.returncode == 0, out.stderr
    hit = set(json.loads(out.stdout.strip().splitlines()[-1]))
    assert body <= hit, f"lines never run by the tests: {sorted(body - hit)}"
    findings = os.path.join(os.path.dirname(d), "findings.json")
    run = subprocess.run(
        [sys.executable, "-m", "mutiny", d, "--test",
         f"{sys.executable} -c '{RUN_SHOP_TESTS}'", "--no-docker", "--no-semantic",
         "--diff-base", "HEAD~1", "--json", findings, "--fail-under", "60"],
        cwd=ROOT, capture_output=True, text=True, timeout=600)
    assert run.returncode == 4, (run.returncode, run.stdout[-800:], run.stderr[-800:])
    data = json.load(open(findings))
    flips = [x for x in data["survivors"] if x["path"] == "shop/refunds.py"
             and x["line"] == 25 and x["original"] == "False" and x["mutated"] == "True"]
    assert flips, [(x["line"], x["original"], x["mutated"]) for x in data["survivors"]]
    assert data["score"] < 0.60, data["score"]
    print(f"PASS the demo MR runs every line of can_cancel, yet line 25 "
          f"False -> True survives (score {data['score']:.0%}, gate fails)")

def test_the_pipeline_reproves_committed_tests_before_anything_merges():
    ci = open(os.path.join(ROOT, ".gitlab-ci.yml"), encoding="utf-8").read()
    stages = ci.split("\nstages: [", 1)[1].split("]", 1)[0].split(", ")
    job = ci.split("\nmutiny:reverify:\n", 1)[1].split("\n\n", 1)[0]
    assert "stage: test" in job and "merge_request_event" in job, job
    assert '--since "$CI_MERGE_REQUEST_DIFF_BASE_SHA"' in job
    assert "allow_failure" not in job, "an unproven test must fail the pipeline"
    merge = ci.split("\nauto-merge:\n", 1)[1].split("\n\n", 1)[0]
    assert "needs:" not in merge, "auto-merge must wait for every earlier stage"
    assert stages.index("test") < stages.index("plan")
    # The hero shot needs GitLab to show the shop's coverage on the MR.
    cov = ci.split("\nshop:coverage:\n", 1)[1].split("\n\n", 1)[0]
    import re
    regex = re.search(r"coverage: '/(.+)/'", cov).group(1)
    assert re.search(regex, "TOTAL                     62      0   100%", re.M)
    # Secure on merge requests: the SAST and secret-detection templates skip
    # MR pipelines unless this is set, and branch pipelines are dropped while
    # a merge request is open.
    assert 'AST_ENABLE_MR_PIPELINES: "true"' in ci.split("\nvariables:\n", 1)[1].split("\n\n", 1)[0]
    assert "stage: plan" in merge
    # The proven test committed in docs/demo, dropped into the shop, re-proves
    # from its header alone, which is what the job runs.
    d = tempfile.mkdtemp(prefix="mutiny-rv-")
    _ROOTS.append(d)
    shop = os.path.join(d, "shop")
    shutil.copytree(os.path.join(ROOT, "examples", "shop"), shop)
    shutil.copy(os.path.join(ROOT, "docs", "demo", "test_mutiny_refunds_l11_1e0140.py"),
                os.path.join(shop, "tests"))
    run = subprocess.run([sys.executable, "-m", "mutiny", "reverify", shop],
                         cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout)["proven"] == 1
    print("PASS mutiny:reverify runs on merge requests before auto-merge, and "
          "re-proves the demo's committed test")

def test_the_demo_merge_request_targets_the_projects_default_branch():
    # It used to hard-code "master"; the provisioned project's is not known.
    import http.server
    calls = []

    class Fake(http.server.BaseHTTPRequestHandler):
        def _reply(self, body):
            raw = json.dumps(body).encode()
            self.send_response(200 if self.command == "GET" else 201)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            calls.append(("GET", self.path, {}))
            self._reply({"default_branch": "main"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(("POST", self.path, body))
            self._reply({"web_url": "http://gitlab.test/mr/1"})

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        env = {**os.environ, "MUTINY_GITLAB_TOKEN": "t", "CI_PROJECT_ID": "42",
               "MUTINY_GITLAB_API": f"http://127.0.0.1:{srv.server_port}/api/v4"}
        env.pop("MUTINY_DEMO_BASE", None)
        run = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "demo_mr.py"),
                              "--hands-off"], env=env, capture_output=True, text=True,
                             timeout=60)
    finally:
        srv.shutdown()
    assert run.returncode == 0 and run.stdout.strip() == "http://gitlab.test/mr/1", run.stderr
    commit = next(b for m, p, b in calls if p.endswith("/repository/commits"))
    mr = next(b for m, p, b in calls if p.endswith("/merge_requests"))
    assert commit["start_branch"] == "main" and mr["target_branch"] == "main"
    assert mr["labels"] == "mutiny:hands-off"
    print("PASS the demo MR opens against the project's default branch")

def test_repair_order_puts_guards_first():
    d = tree()
    from mutiny.mutate import generate
    ms = generate(REFUNDS, "refunds.py")
    first = repair.order(ms, d)[0]
    assert first.line <= 6, (first.line, first.kind)
    print("PASS the repair agent spends the model on guard code first")


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    try:
        for fn in fns:
            fn()
    finally:
        for d in _ROOTS:
            shutil.rmtree(d, ignore_errors=True)
    print(f"\nall green ({len(fns)} tests)")
