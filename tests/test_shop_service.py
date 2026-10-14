"""The shop service: what production serves, and the smoke test that guards it.

Hermetic: the service runs in-process on port 0 against a copy of the shop.
Shows the loop's last step: the merge that adds can_cancel ships a /api/cancel
rule, and a production smoke test refuses a revision whose cancel rule has
line 25's flip (any customer cancels anyone's order).
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ROOTS = []


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def serve(shop_dir, commit="abc123"):
    """Start shop_dir/app.py on a free port, with its own `shop` package."""
    for k in [k for k in sys.modules if k == "shop" or k.startswith("shop.")]:
        del sys.modules[k]
    sys.path.insert(0, shop_dir)
    os.environ["SHOP_COMMIT"] = commit
    try:
        app = _load(os.path.join(shop_dir, "app.py"), f"shop_app_{len(_ROOTS)}")
    finally:
        sys.path.remove(shop_dir)
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def merged_shop(flip_line_25=False):
    """examples/shop after the demo merge request (can_cancel + its tests)."""
    demo = _load(os.path.join(ROOT, "scripts", "demo_mr.py"), "demo_mr")
    d = os.path.join(tempfile.mkdtemp(prefix="mutiny-shop-"), "shop")
    _ROOTS.append(os.path.dirname(d))
    demo.build_local(d)
    if flip_line_25:
        p = os.path.join(d, "shop", "refunds.py")
        lines = open(p, encoding="utf-8").read().splitlines(True)
        assert lines[24].strip() == "return False"
        lines[24] = lines[24].replace("return False", "return True")
        open(p, "w", encoding="utf-8").writelines(lines)
    return d


SMOKE = _load(os.path.join(ROOT, "deploy", "gcp", "smoke_shop.py"), "smoke_shop")


def test_main_today_serves_refunds_and_no_cancel_rule():
    d = os.path.join(tempfile.mkdtemp(prefix="mutiny-shop-"), "shop")
    _ROOTS.append(os.path.dirname(d))
    shutil.copytree(os.path.join(ROOT, "examples", "shop"), d)
    srv, base = serve(d)
    try:
        assert urllib.request.urlopen(base + "/healthz").read() == b"ok"
        code, text = SMOKE.call(base, "/api/cancel", {"user": {}, "order": {}, "hours": 1})
        assert code == 404 and "not shipped" in text, (code, text)
        code, _ = SMOKE.call(base, "/api/refund", {"user": {}, "order": {}, "days": "x"})
        assert code == 400
        ok, lines = SMOKE.smoke(base, "abc123", wait=5)
        assert ok, lines
        ok, lines = SMOKE.smoke(base, "some-other-commit", wait=5)
        assert not ok and any("FAIL commit" in x for x in lines)
    finally:
        srv.shutdown()
    print("PASS production today: refunds served, cancel not shipped, commit checked")


def test_the_merge_ships_cancel_and_the_smoke_test_passes():
    srv, base = serve(merged_shop())
    try:
        ok, lines = SMOKE.smoke(base, "abc123", wait=5)
        assert ok, lines
        assert any("cancel: a customer may NOT cancel someone else's" in x for x in lines)
    finally:
        srv.shutdown()
    print("PASS after the merge, /api/cancel is live and passes the smoke test")


def test_a_revision_with_the_line_25_flip_fails_the_smoke_test():
    srv, base = serve(merged_shop(flip_line_25=True))
    try:
        ok, lines = SMOKE.smoke(base, "abc123", wait=5)
        assert not ok
        assert "FAIL cancel: a customer may NOT cancel someone else's" in "\n".join(lines)
    finally:
        srv.shutdown()
    print("PASS a revision where anyone can cancel anyone's order never gets traffic")


def test_the_pipeline_ships_only_after_mutiny_rechecks_the_merge():
    ci = open(os.path.join(ROOT, ".gitlab-ci.yml"), encoding="utf-8").read()
    job = ci.split("\ndeploy:shop:\n", 1)[1].split("\n\n", 1)[0]
    for need in ("mutiny:reverify", "mutiny:release-gate", "suites"):
        assert f'"{need}"' in job, need
    assert "name: production" in job and "deploy-shop.sh" in job
    gate = ci.split("\nmutiny:release-gate:\n", 1)[1].split("\n\n", 1)[0]
    assert '--fail-under "$MUTINY_MIN_SCORE"' in gate and "--diff-base" in gate
    assert "allow_failure" not in gate and "allow_failure" not in job
    script = open(os.path.join(ROOT, "deploy", "gcp", "deploy-shop.sh")).read()
    script = script.split("set -euo pipefail", 1)[1]
    assert script.index("--no-traffic") < script.index("smoke_shop.py") < script.index("--to-revisions")
    dockerfile = open(os.path.join(ROOT, "examples", "shop", "Dockerfile")).read()
    copies = [ln for ln in dockerfile.splitlines() if ln.startswith("COPY")]
    assert copies == ["COPY shop/ /app/shop/", "COPY app.py /app/app.py"], copies
    out = subprocess.run(["bash", "-n", os.path.join(ROOT, "deploy", "gcp", "deploy-shop.sh")],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    print("PASS deploy:shop needs reverify and the release gate, and smoke tests before traffic")


if __name__ == "__main__":
    try:
        for name, fn in sorted(globals().items()):
            if name.startswith("test_") and callable(fn):
                fn()
    finally:
        for r in _ROOTS:
            shutil.rmtree(r, ignore_errors=True)
