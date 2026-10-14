"""shop service: the demo shop's order rules behind a small HTTP API.

This is the production the pipeline ships to. Every merge to the default
branch that passes mutiny's checks (the suites, `mutiny:reverify`, and the
score gate on what the merge changed) is deployed to Google Cloud Run, smoke
tested on a no-traffic revision, and only then given traffic. So a merge
request that adds a rule, say `can_cancel`, and the proven tests Duo committed
for it, is live a few minutes after it merges, with no human in between.

Standard library only. The rules live in `shop/`; this file only serves them.

  GET  /              what is live: the commit and the rules it serves
  GET  /healthz       liveness
  GET  /version       {"commit": ..., "rules": [...]}
  POST /api/quote     {"items": [[price, qty, kg], ...], "member": bool} -> {"total": ...}
  POST /api/refund    {"user": {...}, "order": {...}, "days": n}  -> {"allowed": bool}
  POST /api/cancel    {"user": {...}, "order": {...}, "hours": n} -> {"allowed": bool}
                      (404 until a merge ships `shop.refunds.can_cancel`)
"""
import html
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from shop import pricing, refunds                         # noqa: E402

# route -> (function name in shop.refunds, the time argument's key). A rule is
# served only once the code for it has shipped.
RULES = {
    "refund": ("can_refund", "days"),
    "cancel": ("can_cancel", "hours"),
}
MAX_BODY = 16 * 1024


def commit():
    return os.getenv("SHOP_COMMIT", "local")


def live_rules():
    return sorted(r for r, (fn, _) in RULES.items() if callable(getattr(refunds, fn, None)))


def decide(rule, body):
    """Run one rule on a request body. Raises ValueError on a malformed body."""
    fn_name, when = RULES[rule]
    fn = getattr(refunds, fn_name)
    user, order, t = body.get("user"), body.get("order"), body.get(when)
    if not isinstance(user, dict) or not isinstance(order, dict):
        raise ValueError("user and order must be objects")
    if isinstance(t, bool) or not isinstance(t, (int, float)):
        raise ValueError(f"{when} must be a number")
    return {"rule": rule, "allowed": bool(fn(user, order, t))}


def quote(body):
    items = body.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("items must be a non-empty list of [price, qty, kg]")
    rows = []
    for it in items:
        if (not isinstance(it, list) or len(it) != 3
                or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in it)):
            raise ValueError("each item is [price, qty, kg], numbers")
        rows.append(tuple(it))
    return {"total": pricing.order_total(rows, member=bool(body.get("member")))}


def page():
    rules = "".join(f"<li><code>POST /api/{html.escape(r)}</code></li>" for r in live_rules())
    return f"""<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>shop</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:640px;margin:2rem auto;padding:0 1rem}}
code{{font-size:.9em}} .dim{{color:#666}}</style></head><body>
<h1>shop</h1>
<p>The demo shop's order rules, deployed by its GitLab pipeline after mutiny's
checks passed. Live commit <code>{html.escape(commit()[:12])}</code>.</p>
<ul><li><code>POST /api/quote</code></li>{rules}</ul>
<p class=dim>Every rule here shipped with tests that mutiny proved can fail.</p>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "shop"

    def _send(self, code, body, ctype="application/json"):
        if not isinstance(body, (str, bytes)):
            body = json.dumps(body)
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/":
            return self._send(200, page(), "text/html; charset=utf-8")
        if p == "/healthz":
            return self._send(200, "ok", "text/plain")
        if p == "/version":
            return self._send(200, {"commit": commit(), "rules": live_rules()})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        p = self.path.split("?")[0]
        name = p[len("/api/"):] if p.startswith("/api/") else None
        if name != "quote" and name not in RULES:
            return self._send(404, {"error": "not found"})
        if name in RULES and name not in live_rules():
            return self._send(404, {"error": f"{name} has not shipped"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._send(413, {"error": "body too large"})
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("body must be a JSON object")
            out = quote(body) if name == "quote" else decide(name, body)
        except ValueError as e:              # json.JSONDecodeError is a ValueError
            return self._send(400, {"error": str(e)})
        self._send(200, out)

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))


def main():
    port = int(os.getenv("PORT", "8080"))
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"shop on :{port}, commit {commit()}, rules {live_rules()}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
