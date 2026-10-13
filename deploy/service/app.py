"""mutiny board: the live page for a project's mutation score.

Served on Google Cloud Run. Each pipeline on the default branch bakes its run
(findings, repairs, the HTML report, and the score history) into `data/` and
redeploys, so the page always shows the last run on main and how the score has
moved. Standard library only, so the image is small and starts in well under a
second.

  /                  the board
  /report            the full mutiny HTML report of the last run
  /badge.svg         a mutation-score badge for a README
  /api/latest.json   the last run's findings summary
  /api/history.json  score per pipeline
  /api/repairs.json  tests the repair agent wrote, with their evidence
  /healthz           liveness
"""
import html
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.getenv("MUTINY_BOARD_DATA", os.path.join(HERE, "data"))
sys.path.insert(0, HERE)


def load(name, default):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f) if name.endswith(".json") else f.read()
    except (OSError, ValueError):
        return default


def badge(score):
    try:
        from mutiny.gitlab import badge as make
    except ImportError:                       # the image ships only this file
        def make(score, label="mutation score"):
            text = "n/a" if score is None else f"{round(score * 100)}%"
            return (f'<svg xmlns="http://www.w3.org/2000/svg" width="140" height="20">'
                    f'<rect width="140" height="20" fill="#555"/>'
                    f'<text x="70" y="14" fill="#fff" text-anchor="middle" '
                    f'font-family="Verdana" font-size="11">{label}: {text}</text></svg>')
    return make(score)


def spark(history, w=560, h=120):
    pts = [p for p in history if p.get("score") is not None][-60:]
    if len(pts) < 2:
        return "<p class=dim>The score history starts with the next pipeline.</p>"
    lo, hi = 0.0, 1.0
    step = w / (len(pts) - 1)
    xy = [(i * step, h - (p["score"] - lo) / (hi - lo) * h) for i, p in enumerate(pts)]
    path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(xy))
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3"><title>{html.escape(str(p.get("ref", "")))}: '
                   f'{p["score"]:.0%}</title></circle>' for (x, y), p in zip(xy, pts))
    return (f'<svg viewBox="-6 -6 {w + 12} {h + 12}" width="100%" role="img" '
            f'aria-label="mutation score per pipeline"><path d="M0,{h * 0.25:.0f} H{w}" '
            f'class=grid /><path d="{path}" class=line />{dots}</svg>')


def page():
    latest = load("latest.json", {})
    history = load("history.json", [])
    repairs = load("repairs.json", {})
    meta = load("meta.json", {})
    score = latest.get("score")
    killed, survived = latest.get("killed", 0), latest.get("survived", 0)
    proven = [r for r in repairs.get("repairs", []) if r.get("status") == "killed"]
    swept = [r for r in repairs.get("repairs", []) if r.get("status") == "swept"]
    rows = "".join(
        f"<tr><td><code>{html.escape(r['path'])}:{r['line']}</code></td>"
        f"<td><code>{html.escape(str(r['original']))}</code> &rarr; "
        f"<code>{html.escape(str(r['mutated']))}</code></td>"
        f"<td><code>{html.escape(r.get('test_path') or r.get('killed_by') or '')}</code></td>"
        f"<td class=ok>passes</td><td class=bad>fails</td></tr>"
        for r in proven + swept)
    tests = "".join(
        f"<details><summary><code>{html.escape(r['test_path'])}</code>, "
        f"{r.get('attempts', '?')} attempt(s)</summary>"
        f"<p>The change the suite passed:</p><pre>{html.escape(r.get('diff', ''))}</pre>"
        f"<p>The test:</p><pre>{html.escape((r.get('test_source') or '').split('_sys.path.insert(0, _p)')[-1].split('if __name__')[0].strip())}</pre>"
        f"<p>What it says on the broken code:</p><pre>{html.escape(r.get('evidence', {}).get('mutant', {}).get('output', ''))}</pre>"
        f"</details>" for r in proven)
    project = html.escape(meta.get("project", "this project"))
    link = meta.get("pipeline_url")
    ref = html.escape(meta.get("ref", ""))
    return f"""<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>mutiny board: {project}</title>
<style>
body{{font:16px/1.5 system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem;color:#1b1b1f}}
h1{{font-size:1.6rem;margin:.2rem 0}} .dim{{color:#666}} code{{font-size:.9em}}
.big{{font-size:3.2rem;font-weight:700;line-height:1}} .row{{display:flex;gap:2rem;flex-wrap:wrap;align-items:flex-end}}
table{{border-collapse:collapse;width:100%;margin:1rem 0}} td,th{{border-bottom:1px solid #e3e3e8;padding:.4rem;text-align:left;vertical-align:top}}
.ok{{color:#1a7f37}} .bad{{color:#cf222e;font-weight:600}} pre{{background:#f6f8fa;padding:.6rem;overflow:auto;font-size:.85em}}
svg .line{{fill:none;stroke:#6e40c9;stroke-width:2}} svg circle{{fill:#6e40c9}} svg .grid{{stroke:#ddd;stroke-dasharray:4}}
details{{margin:.5rem 0}} summary{{cursor:pointer}}
</style></head><body>
<p class=dim>mutiny board &middot; {project} {('&middot; ' + ref) if ref else ''}</p>
<h1>Your pipeline is green. Here is what your tests would not notice.</h1>
<div class=row>
 <div><div class=big>{'n/a' if score is None else f'{score:.0%}'}</div><div class=dim>mutation score, last run on main</div></div>
 <div><div class=big>{survived}</div><div class=dim>changes the suite passes</div></div>
 <div><div class=big>{len(proven)}</div><div class=dim>tests the agent wrote and proved</div></div>
</div>
<p>Mutiny broke this code {killed + survived} ways. The suite caught {killed}.
Every test below was <b>run, not read</b>: it passes on the code as written and fails
on the change, twice each, in a fresh copy of the repository.
{f'<a href="{html.escape(link)}">Pipeline</a> &middot; ' if link else ''}<a href="/report">full report</a>
&middot; <a href="/api/latest.json">json</a></p>
<h2>Score per pipeline</h2>{spark(history)}
<h2>Gaps closed by the repair agent</h2>
{('<table><tr><th>where</th><th>the change the suite missed</th><th>new test</th><th>your code</th><th>the change</th></tr>' + rows + '</table>') if rows else '<p class=dim>No repairs in the last run.</p>'}
{tests}
<p class=dim>Badge: <code>![mutation score](https://&lt;this host&gt;/badge.svg)</code> &middot;
mutiny is MIT licensed.</p>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "mutiny-board"

    def _send(self, code, body, ctype):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache" if "svg" in ctype else "max-age=60")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/":
            return self._send(200, page(), "text/html; charset=utf-8")
        if p == "/healthz":
            return self._send(200, "ok", "text/plain")
        if p == "/badge.svg":
            return self._send(200, badge(load("latest.json", {}).get("score")),
                              "image/svg+xml")
        if p == "/report":
            rep = load("report.html", None)
            return (self._send(200, rep, "text/html; charset=utf-8") if rep
                    else self._send(404, "no report yet", "text/plain"))
        api = {"/api/latest.json": "latest.json", "/api/history.json": "history.json",
               "/api/repairs.json": "repairs.json"}
        if p in api:
            return self._send(200, json.dumps(load(api[p], {} if "history" not in p else [])),
                              "application/json")
        self._send(404, "not found", "text/plain")

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))


def main():
    port = int(os.getenv("PORT", "8080"))
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"mutiny board on :{port}, data from {DATA}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
