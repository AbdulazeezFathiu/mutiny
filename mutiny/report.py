"""The run, as a page you can read.

A mutation run produces something inherently spatial: a score, a set of files,
and for each surviving mutant one specific line of source with one specific
change made to it. A terminal renders that as a scrolling list of coordinates,
which is the least useful shape it could take. You cannot see a survivor in its
context, you cannot tell whether six survivors are spread across a file or piled
into one unguarded function, and you cannot show anyone.

So the report puts each survivor back where it came from: the file's real source,
with the surviving mutations marked in place and the exact change written next to
the line. That is the view that answers the only question a reader has, which is
"should I care about this one", and it answers it without them opening an editor.

The page is a single self-contained file. No network, no CDN, no build step. It
has to open from a filesystem on a machine that has never heard of this tool,
because that is how a report gets read.
"""
import html
import os
import time
from collections import defaultdict

# Deliberately not a framework. The whole page is one file so it can be mailed,
# committed, or opened from a USB stick in five years.
CSS = """
:root{--bg:#0f1115;--panel:#161922;--line:#232837;--ink:#e8ecf5;--dim:#8892a8;
      --faint:#5b6478;--kill:#4ea373;--live:#e0603d;--warn:#d9a441;
      --mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
     font:15px/1.6 ui-sans-serif,-apple-system,"Segoe UI",Inter,sans-serif}
a{color:inherit;text-decoration:none}
header{padding:34px 40px 26px;border-bottom:1px solid var(--line)}
h1{margin:0;font-size:23px;font-weight:650;letter-spacing:-.02em}
h1 b{color:var(--live)}
.sub{color:var(--dim);margin:6px 0 0;font-size:14px}
.score{display:flex;align-items:flex-end;gap:38px;margin-top:26px;flex-wrap:wrap}
.big{font-size:62px;font-weight:700;line-height:.9;letter-spacing:-.04em}
.big small{font-size:20px;font-weight:500;color:var(--dim);margin-left:6px}
.legend{color:var(--dim);font-size:14px;max-width:56ch}
.legend b{color:var(--ink);font-weight:600}
.bar{display:flex;height:10px;border-radius:5px;overflow:hidden;margin-top:18px;
     background:var(--panel)}
.bar i{display:block;height:100%}
.bar .k{background:var(--kill)} .bar .s{background:var(--live)}
.bar .e{background:var(--faint)}
.tags{display:flex;gap:22px;margin-top:10px;font-size:13px;color:var(--dim);
      flex-wrap:wrap}
.tags span::before{content:"";display:inline-block;width:9px;height:9px;
      border-radius:2px;margin-right:7px;vertical-align:baseline}
.tags .k::before{background:var(--kill)} .tags .s::before{background:var(--live)}
.tags .e::before{background:var(--faint)} .tags .f::before{background:var(--warn)}
main{padding:30px 40px 90px;max-width:1180px}
h2{font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:var(--faint);
   margin:38px 0 14px;font-weight:600}
.file{border:1px solid var(--line);border-radius:10px;margin-bottom:14px;
      background:var(--panel);overflow:hidden}
.file>summary{cursor:pointer;padding:15px 18px;display:flex;align-items:center;
      gap:14px;list-style:none}
.file>summary::-webkit-details-marker{display:none}
.file>summary::before{content:"▸";color:var(--faint);font-size:12px}
.file[open]>summary::before{content:"▾"}
.path{font:13.5px/1.4 var(--mono)}
.pct{margin-left:auto;font:13px/1 var(--mono);color:var(--dim)}
.pill{font:11px/1 var(--mono);border-radius:999px;padding:5px 9px;
      border:1px solid var(--line);color:var(--dim)}
.pill.s{color:var(--live);border-color:#4a2a20}
.src{border-top:1px solid var(--line);overflow-x:auto}
table{border-collapse:collapse;width:100%;font:13px/1.65 var(--mono)}
td{padding:0 10px;vertical-align:top;white-space:pre}
td.n{text-align:right;color:var(--faint);user-select:none;width:1%;
     border-right:1px solid var(--line);padding-right:12px}
tr.hit{background:rgba(224,96,61,.10)}
tr.hit td.n{color:var(--live);font-weight:600}
tr.ann{background:rgba(224,96,61,.06)}
tr.ann td{padding-bottom:2px;white-space:normal}
.note{color:var(--live);font-style:normal;opacity:.95;font-size:12.5px;
      letter-spacing:.01em}
.note em{color:var(--dim);font-style:normal}
.skipped li,.equiv li{color:var(--dim);font-size:14px;margin-bottom:6px}
.skipped code,.equiv code{font:12.5px var(--mono);color:var(--ink)}
footer{color:var(--faint);font-size:13px;padding:0 40px 60px;max-width:70ch}
"""


def _pct(n, d):
    return 0 if not d else round(100 * n / d)


def render(report, target, out_path: str, title: str | None = None) -> str:
    """Write the run to a single self-contained HTML file."""
    root = target.root
    name = title or os.path.basename(os.path.abspath(root)) or "run"

    survived_by_file = defaultdict(list)
    for v in report.survived:
        survived_by_file[v.mutant.path].append(v)
    counts = defaultdict(lambda: [0, 0])          # path -> [killed, survived]
    for v in report.verdicts:
        if v.outcome == "killed":
            counts[v.mutant.path][0] += 1
        elif v.outcome == "survived":
            counts[v.mutant.path][1] += 1

    k, s, e = len(report.killed), len(report.survived), len(report.errored)
    total = max(1, k + s + e)
    parts = [
        "<!doctype html><meta charset=utf-8>",
        '<meta name=viewport content="width=device-width,initial-scale=1">',
        f"<title>Mutiny · {html.escape(name)}</title><style>{CSS}</style>",
        "<header>",
        f"<h1>Mutiny<b>.</b> {html.escape(name)}</h1>",
        f'<p class=sub>{len(report.viable)} runnable mutants, '
        f"{report.seconds:.0f}s. Every survivor was re-run before it was "
        "reported, so a flaky suite cannot manufacture a finding.</p>",
        '<div class=score>',
        f'<div class=big>{_pct(k, len(report.viable))}<small>% noticed</small></div>',
        '<div class=legend>Each mutant is one change to your source. '
        '<b>Killed</b> means a test failed, so something was checking that '
        'behaviour. <b>Survived</b> means nothing did: a change you could ship '
        'today with a green suite. Read the survivors, do not chase the number, '
        'because some of them cannot be killed by anyone.</div>',
        "</div>",
        '<div class=bar>'
        f'<i class=k style="width:{100*k/total}%"></i>'
        f'<i class=s style="width:{100*s/total}%"></i>'
        f'<i class=e style="width:{100*e/total}%"></i></div>',
        f'<div class=tags><span class=k>{k} killed</span>'
        f'<span class=s>{s} survived</span>'
        + (f"<span class=e>{e} never ran</span>" if e else "")
        + (f"<span class=f>{len(report.flaky)} flaky, not reported</span>"
           if report.flaky else "")
        + "</div>",
        "</header><main>",
    ]

    if survived_by_file:
        parts.append("<h2>What your tests would wave through</h2>")
    for path in sorted(survived_by_file, key=lambda p: -len(survived_by_file[p])):
        vs = survived_by_file[path]
        killed_n, surv_n = counts[path]
        try:
            lines = open(os.path.join(root, path), encoding="utf-8").read().splitlines()
        except OSError:
            # The source may have moved or been deleted since the run. Report
            # what is known rather than silently dropping the findings: an empty
            # file block reads as "nothing wrong here", which is the opposite of
            # what happened.
            lines = []
        by_line = defaultdict(list)
        for v in vs:
            by_line[v.mutant.line].append(v.mutant)

        parts.append(
            f"<details class=file><summary><span class=path>{html.escape(path)}</span>"
            f"<span class='pill s'>{len(vs)} survived</span>"
            f"<span class=pct>{_pct(killed_n, killed_n + surv_n)}% noticed</span>"
            "</summary><div class=src><table>")

        if not lines:
            parts.append(
                '<tr><td class=n></td><td><span class=note><em>source not '
                'available, showing the findings alone</em></span></td></tr>')
            for ln in sorted(by_line):
                for m in by_line[ln]:
                    parts.append(
                        f'<tr class=ann><td class=n>{ln}</td><td>'
                        f'<span class=note>survives: {html.escape(m.original)} '
                        f'<em>&rarr;</em> {html.escape(m.mutated)}</span>'
                        '</td></tr>')
            parts.append("</table></div></details>")
            continue

        # Only the neighbourhood of a survivor is worth showing. A whole file
        # buries three findings in four hundred lines of things that were fine.
        show = set()
        for ln in by_line:
            show.update(range(max(1, ln - 3), min(len(lines), ln + 3) + 1))
        prev = 0
        for ln in sorted(show):
            if prev and ln > prev + 1:
                parts.append('<tr><td class=n>⋯</td><td></td></tr>')
            code = html.escape(lines[ln - 1]) if ln <= len(lines) else ""
            if ln in by_line:
                # The annotation goes on its own row rather than trailing the
                # code. Source lines are already long and the mutation text runs
                # off the right edge behind a horizontal scrollbar, which hides
                # the one piece of information the reader came for.
                parts.append(f'<tr class=hit><td class=n>{ln}</td>'
                             f'<td>{code}</td></tr>')
                # Two identical-looking annotations on one line are worse than
                # one: the reader assumes a rendering bug rather than two
                # separate places. `'anyascii' -> ''` appears twice on a single
                # line of slugify because the literal occurs twice, so the
                # count is the information, not the repetition.
                seen = {}
                for m in by_line[ln]:
                    seen[(m.original, m.mutated)] = seen.get(
                        (m.original, m.mutated), 0) + 1
                for (orig, new), n in seen.items():
                    extra = (f' <em>&times;{n}, in {n} places on this line</em>'
                             if n > 1 else "")
                    parts.append(
                        '<tr class=ann><td class=n></td><td><span class=note>'
                        f'survives: {html.escape(orig)} <em>&rarr;</em> '
                        f'{html.escape(new)}{extra}</span></td></tr>')
            else:
                parts.append(f"<tr><td class=n>{ln}</td><td>{code}</td></tr>")
            prev = ln
        parts.append("</table></div></details>")

    if report.skipped:
        parts.append("<h2>Not mutated</h2><ul class=skipped>")
        for path, why in report.skipped:
            parts.append(f"<li><code>{html.escape(path)}</code> &mdash; "
                         f"{html.escape(why)}</li>")
        parts.append("</ul>")

    parts.append(
        "</main><footer>Docstrings, type annotations and modules that define no "
        "function or class are not mutated: a change that cannot alter behaviour "
        "is not a gap in your tests, and putting one here would bury the findings "
        "that are. Some survivors are still equivalent, meaning no input "
        "distinguishes them from the original, which is the known ceiling of the "
        "technique. The score is a floor, not a grade.<br><br>"
        f"Generated {time.strftime('%Y-%m-%d %H:%M')} from "
        f"<code>{html.escape(root)}</code>.</footer>")

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))
    return out_path
