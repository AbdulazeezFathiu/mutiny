"""Open the demo merge request on GitLab: a feature written the way a coding
assistant writes it, with a test that passes and checks almost nothing.

    MUTINY_GITLAB_TOKEN=... CI_PROJECT_ID=<id> python3 scripts/demo_mr.py [--hands-off]
    python3 scripts/demo_mr.py --local DIR      # rehearse it offline, no token

It adds `can_cancel` to examples/shop/shop/refunds.py and tests that pass and
execute every line of it (100% line coverage) while checking almost nothing,
on a new branch, and opens a merge request against the project's default
branch (or MUTINY_DEMO_BASE). The survivor the demo is about is line 25,
`return False -> return True`: any customer can cancel anyone's order, and
every test still passes. The pipeline shows the survivors on the diff (Code
Quality), the Duo flow commits the proven tests, mutiny:reverify re-proves
them, and the next pipeline clears the gate. `--hands-off` adds the
`mutiny:hands-off` label, so it merges itself once green. Run it once per
take; each run uses a fresh branch name.

`--local DIR` builds the same merge request as two commits in a fresh git
repository holding a copy of examples/shop, so the whole demo can be
rehearsed on a laptop:

    python3 -m mutiny DIR --test "python3 -m pytest -q -x" --no-docker \\
        --diff-base HEAD~1 --json findings.json --fail-under 60
"""
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mutiny.publish import GitLab, PublishError          # noqa: E402

FEATURE = '''

CANCEL_WINDOW_HOURS = 24


def can_cancel(user, order, hours_since_purchase):
    """Customers may cancel their own unshipped order within a day. Staff always may."""
    if user.get("role") == "staff":
        return True
    if order.get("shipped"):
        return False
    if user.get("id") != order.get("customer_id"):
        return False
    return hours_since_purchase < CANCEL_WINDOW_HOURS
'''

# Every line of can_cancel runs, so coverage reports 100%. Two of the four
# tests check only that something came back.
TEST = '''from shop.refunds import can_cancel


def test_customer_can_cancel_recent_order():
    assert can_cancel({"id": 1}, {"customer_id": 1, "shipped": False}, 2)


def test_staff_can_cancel():
    assert can_cancel({"role": "staff"}, {}, 99) is not None


def test_cancel_returns_a_bool():
    assert isinstance(can_cancel({"id": 2}, {"customer_id": 1, "shipped": True}, 50), bool)


def test_cancel_other_customers_order_returns_a_bool():
    assert isinstance(can_cancel({"id": 2}, {"customer_id": 1, "shipped": False}, 2), bool)
'''

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOP = os.path.join(ROOT, "examples", "shop")
TITLE = "Add order cancellation rules"


def build_local(dest: str) -> str:
    """The demo merge request as two commits in a new git repo at `dest`:
    examples/shop as it is, then the feature and its tests."""
    if os.path.exists(dest):
        sys.exit(f"{dest} exists; pick a new directory")
    shutil.copytree(SHOP, dest, ignore=shutil.ignore_patterns(
        "__pycache__", ".coverage", ".pytest_cache"))
    env = {**os.environ, "GIT_AUTHOR_NAME": "demo", "GIT_AUTHOR_EMAIL": "demo@example.com",
           "GIT_COMMITTER_NAME": "demo", "GIT_COMMITTER_EMAIL": "demo@example.com"}

    def git(*args):
        subprocess.run(["git", "-C", dest, *args], check=True, env=env,
                       capture_output=True)
    git("init", "-q")
    git("add", "-A")
    git("commit", "-q", "-m", "shop")
    with open(os.path.join(dest, "shop", "refunds.py"), "a", encoding="utf-8") as f:
        f.write(FEATURE)
    with open(os.path.join(dest, "tests", "test_cancel.py"), "w", encoding="utf-8") as f:
        f.write(TEST)
    git("add", "-A")
    git("commit", "-q", "-m", TITLE)
    return dest


def main():
    if "--local" in sys.argv:
        i = sys.argv.index("--local")
        if i + 1 >= len(sys.argv):
            sys.exit(__doc__)
        print(build_local(sys.argv[i + 1]))
        return
    token = os.getenv("MUTINY_GITLAB_TOKEN")
    project = os.getenv("CI_PROJECT_ID") or os.getenv("MUTINY_GITLAB_PROJECT")
    api = os.getenv("MUTINY_GITLAB_API", "https://gitlab.com/api/v4")
    if not token or not project:
        sys.exit(__doc__)
    gl = GitLab(project, token, api)
    path = "examples/shop/shop/refunds.py"
    current = open(os.path.join(ROOT, path), encoding="utf-8").read()
    branch = f"feature/cancel-orders-{int(time.time())}"
    try:
        base = (os.getenv("MUTINY_DEMO_BASE")
                or gl.call("GET", f"/projects/{gl.project}")["default_branch"])
        gl.call("POST", f"/projects/{gl.project}/repository/commits", {
            "branch": branch, "start_branch": base,
            "commit_message": f"{TITLE}\n\nWith tests.",
            "actions": [
                {"action": "update", "file_path": path, "content": current + FEATURE},
                {"action": "create", "file_path": "examples/shop/tests/test_cancel.py",
                 "content": TEST},
            ]})
        labels = "mutiny:hands-off" if "--hands-off" in sys.argv else ""
        mr = gl.call("POST", f"/projects/{gl.project}/merge_requests", {
            "source_branch": branch, "target_branch": base,
            "title": TITLE,
            "description": "Customers can cancel their own unshipped orders within "
                           "24 hours; staff can always cancel. Tests included, all "
                           "green, full coverage of the new function.",
            "labels": labels, "remove_source_branch": True})
    except PublishError as e:
        sys.exit(f"could not open the demo merge request: {e}")
    print(mr.get("web_url"))


if __name__ == "__main__":
    main()
