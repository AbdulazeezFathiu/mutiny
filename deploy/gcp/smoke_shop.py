"""Smoke test the shop service: is it up, is it the commit we shipped, and do
its permission rules still say no where they must?

    python3 deploy/gcp/smoke_shop.py <url> [expected-commit]

Exit 0 when every probe passes, 1 otherwise, printing one line per probe.
`deploy-shop.sh` runs it against the new revision before that revision gets
any traffic; `monitor:shop` runs it against the live URL after the deploy and
on the daily schedule. Standard library only.

The probes are the business rules a reviewer would care about most: a
customer may not refund or cancel someone else's order. They are not a test
suite; they are the last check that what reached production still refuses.
"""
import json
import sys
import time
import urllib.error
import urllib.request


def call(base, path, body=None, timeout=20):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base.rstrip("/") + path, data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def allowed(base, rule, user, order, t):
    key = {"refund": "days", "cancel": "hours"}[rule]
    code, text = call(base, f"/api/{rule}", {"user": user, "order": order, key: t})
    if code != 200:
        raise AssertionError(f"/api/{rule} returned {code}: {text[:200]}")
    return json.loads(text)["allowed"]


def probes(rules):
    staff, alice, bob = {"role": "staff", "id": 9}, {"id": 1}, {"id": 2}
    mine = {"customer_id": 1, "shipped": False}
    yield "refund: staff may refund any order", ("refund", staff, mine, 90), True
    yield "refund: a customer may refund their own order", ("refund", alice, mine, 3), True
    yield "refund: a customer may NOT refund someone else's", ("refund", bob, mine, 3), False
    yield "refund: not after the 30-day window", ("refund", alice, mine, 31), False
    if "cancel" in rules:
        shipped = {"customer_id": 1, "shipped": True}
        yield "cancel: a customer may cancel their own unshipped order", ("cancel", alice, mine, 2), True
        yield "cancel: a customer may NOT cancel someone else's", ("cancel", bob, mine, 2), False
        yield "cancel: not once it has shipped", ("cancel", alice, shipped, 2), False
        yield "cancel: not after 24 hours", ("cancel", alice, mine, 24), False
        yield "cancel: staff may cancel any order", ("cancel", staff, shipped, 99), True


def smoke(base, expect_commit=None, wait=60.0):
    """Returns (ok, lines)."""
    lines, ok = [], True
    deadline = time.time() + wait
    while True:                    # a fresh revision can take a moment to answer
        try:
            code, text = call(base, "/healthz", timeout=10)
        except OSError as e:
            code, text = 0, str(e)
        if code == 200 and text == "ok" or time.time() > deadline:
            break
        time.sleep(3)
    if code != 200 or text != "ok":
        return False, [f"FAIL /healthz: {code} {text[:120]}"]
    lines.append("ok   /healthz")
    version = json.loads(call(base, "/version")[1])
    if expect_commit and version.get("commit") != expect_commit:
        ok = False
        lines.append(f"FAIL commit {version.get('commit')!r}, expected {expect_commit!r}")
    else:
        lines.append(f"ok   commit {version.get('commit')}, rules {version.get('rules')}")
    for name, (rule, user, order, t), want in probes(version.get("rules", [])):
        try:
            got = allowed(base, rule, user, order, t)
        except (AssertionError, OSError, ValueError, KeyError) as e:
            ok = False
            lines.append(f"FAIL {name}: {e}")
            continue
        good = got is want
        ok = ok and good
        lines.append(f"{'ok  ' if good else 'FAIL'} {name}"
                     + ("" if good else f" (got allowed={got})"))
    code, text = call(base, "/api/quote", {"items": [[50, 2, 1.0]], "member": True})
    good = code == 200 and json.loads(text).get("total") == 95
    ok = ok and good
    lines.append(f"{'ok  ' if good else 'FAIL'} quote: member order of 100 plus shipping is 95")
    return ok, lines


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        sys.exit(__doc__)
    ok, lines = smoke(argv[0], argv[1] if len(argv) > 1 else None)
    print("\n".join(lines))
    print(f"shop smoke test: {'passed' if ok else 'FAILED'} on {argv[0]}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
