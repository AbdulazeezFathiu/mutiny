"""Open the demo merge request on GitLab: a feature written the way a coding
assistant writes it, with a test that passes and checks almost nothing.

    MUTINY_GITLAB_TOKEN=... CI_PROJECT_ID=<id> python3 scripts/demo_mr.py [--hands-off]

It adds `can_cancel` to examples/shop/shop/refunds.py and a test that only
checks the return type, on a new branch, and opens a merge request. The
pipeline then shows the survivors on the diff (Code Quality), the Duo flow or
the repair job commits the proven tests, and the next pipeline clears the gate.
`--hands-off` adds the `mutiny:hands-off` label, so it merges itself once green.
Run it once per take; each run uses a fresh branch name.
"""
import os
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

TEST = '''from shop.refunds import can_cancel


def test_customer_can_cancel_recent_order():
    assert can_cancel({"id": 1}, {"customer_id": 1, "shipped": False}, 2)


def test_cancel_returns_a_bool():
    assert isinstance(can_cancel({"id": 2}, {"customer_id": 1, "shipped": True}, 50), bool)
'''


def main():
    token = os.getenv("MUTINY_GITLAB_TOKEN")
    project = os.getenv("CI_PROJECT_ID") or os.getenv("MUTINY_GITLAB_PROJECT")
    api = os.getenv("MUTINY_GITLAB_API", "https://gitlab.com/api/v4")
    base = os.getenv("MUTINY_DEMO_BASE", "master")
    if not token or not project:
        sys.exit(__doc__)
    gl = GitLab(project, token, api)
    path = "examples/shop/shop/refunds.py"
    here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), path)
    current = open(here, encoding="utf-8").read()
    branch = f"feature/cancel-orders-{int(time.time())}"
    try:
        gl.call("POST", f"/projects/{gl.project}/repository/commits", {
            "branch": branch, "start_branch": base,
            "commit_message": "Add order cancellation rules\n\nWith tests.",
            "actions": [
                {"action": "update", "file_path": path, "content": current + FEATURE},
                {"action": "create", "file_path": "examples/shop/tests/test_cancel.py",
                 "content": TEST},
            ]})
        labels = "mutiny:hands-off" if "--hands-off" in sys.argv else ""
        mr = gl.call("POST", f"/projects/{gl.project}/merge_requests", {
            "source_branch": branch, "target_branch": base,
            "title": "Add order cancellation rules",
            "description": "Customers can cancel their own unshipped orders within "
                           "24 hours; staff can always cancel. Tests included, all "
                           "green, full coverage of the new function.",
            "labels": labels, "remove_source_branch": True})
    except PublishError as e:
        sys.exit(f"could not open the demo merge request: {e}")
    print(mr.get("web_url"))


if __name__ == "__main__":
    main()
