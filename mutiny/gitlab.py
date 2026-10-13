"""What GitLab shows a reviewer: Code Quality findings, a score badge, issues.

Everything here turns a findings file (`mutiny --json`) into one of the formats
GitLab already knows how to display, so the result of a run lands where a
reviewer is already looking instead of in a log nobody opens:

  * a Code Quality report, which GitLab renders inline on the merge request
    diff, one finding per surviving mutant, on the line it changed;
  * a security tag on survivors in code that guards something (auth, tokens,
    permissions, validation, escaping), because an untested security check is
    a vulnerability that has not happened yet;
  * an SVG badge and a score history, for the dashboard the deploy job serves;
  * an issue for what the repair agent could not fix, so a human picks it up.

  python3 -m mutiny.gitlab codequality findings.json gl-code-quality.json
  python3 -m mutiny.gitlab badge findings.json badge.svg
  python3 -m mutiny.gitlab history findings.json history.json --ref "$CI_COMMIT_SHORT_SHA"
  python3 -m mutiny.gitlab issue findings.json [repair.json] [--history h.json] [--live]
"""
import ast
import hashlib
import json
import os
import re
import sys
import time

# Names that mark code whose job is to say no. A survivor there means the
# suite would not notice the check being weakened or removed.
SECURITY_WORDS = re.compile(
    r"auth|login|passw|token|secret|permission|deny|\bacl|admin|"
    r"verify|validat|sanitiz|escape|csrf|xss|signature|crypt|"
    r"session|cookie|is_safe|safe_|\bcan_|has_perm|allowed|owner", re.I)


def security_relevant(survivor: dict, source: str | None = None) -> bool:
    """True when the mutated line sits in code that guards something.

    Judged by the file and the enclosing function's name, never by the text of
    the mutated constant: a help string that mentions "token" is not a check.
    """
    if SECURITY_WORDS.search(str(survivor.get("path", ""))):
        return True
    if source:
        # The enclosing def is the best cheap signal of what the code is for.
        # Enclosing, not preceding: a module constant written below a guard
        # belongs to no function, and is not a guard.
        head = enclosing_def(source, survivor.get("line", 0))
        return bool(head and SECURITY_WORDS.search(head))
    return False


def enclosing_def(source: str, line: int) -> str | None:
    """The `def`/`class` line of the innermost block holding `line`, or None
    at module level."""
    lines = source.splitlines()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        tree = None
    if tree is not None:
        best = None
        for node in ast.walk(tree):
            if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                    and node.lineno <= line <= (node.end_lineno or node.lineno)
                    and (best is None or node.lineno > best.lineno)):
                best = node
        return lines[best.lineno - 1].strip() if best else None
    # Unparseable: walk back to the nearest def, stopping at any other
    # statement that starts in column 0.
    for i in range(min(line, len(lines)) - 1, -1, -1):
        raw = lines[i]
        s = raw.lstrip()
        if s.startswith(("def ", "async def ", "class ")):
            return s
        if raw and raw[0] not in " \t#@)]}":
            return None
    return None


def codequality(findings: dict, root: str | None = None) -> list:
    """GitLab Code Quality (CodeClimate subset) issues, one per survivor."""
    root = root or findings.get("target") or "."
    out, sources = [], {}
    for s in findings.get("survivors", []):
        path = s["path"]
        if path not in sources:
            try:
                sources[path] = open(os.path.join(root, path), encoding="utf-8").read()
            except OSError:
                sources[path] = None
        sec = security_relevant(s, sources[path])
        what = (f"{s['original']} -> {s['mutated']}" if s["kind"] != "semantic"
                else s["mutated"])
        out.append({
            "description": (("Untested guard (permission, auth or validation code): " if sec else
                             "No test notices this change: ") + what
                            + ". The suite passes with it applied."),
            "check_name": f"mutiny/{s['kind']}" + ("/security" if sec else ""),
            "fingerprint": hashlib.sha256(s["id"].encode()).hexdigest()[:32],
            "severity": "critical" if sec else ("major" if s["kind"] in
                                                ("semantic", "return", "boolop")
                                                else "minor"),
            "location": {"path": path, "lines": {"begin": int(s["line"])}},
        })
    return out


def badge(score: float | None, label: str = "mutation score") -> str:
    """A shields-style SVG, coloured by how much of the suite is real."""
    if score is None:
        text, colour = "n/a", "#9f9f9f"
    else:
        pct = round(score * 100)
        text = f"{pct}%"
        colour = ("#e05d44" if pct < 60 else "#dfb317" if pct < 75
                  else "#a4a61d" if pct < 85 else "#4c1")
    lw, rw = 6 * len(label) + 10, 7 * len(text) + 10
    w = lw + rw
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="20" '
            f'role="img" aria-label="{label}: {text}"><title>{label}: {text}</title>'
            f'<rect width="{lw}" height="20" fill="#555"/>'
            f'<rect x="{lw}" width="{rw}" height="20" fill="{colour}"/>'
            f'<g fill="#fff" text-anchor="middle" font-family="Verdana,DejaVu Sans,sans-serif" '
            f'font-size="11"><text x="{lw / 2}" y="14">{label}</text>'
            f'<text x="{lw + rw / 2}" y="14">{text}</text></g></svg>')


def append_history(findings: dict, path: str, ref: str = "", keep: int = 200) -> list:
    hist = []
    if os.path.exists(path):
        try:
            hist = json.load(open(path, encoding="utf-8"))
        except ValueError:
            hist = []
    hist.append({"t": int(time.time()), "ref": ref, "score": findings.get("score"),
                 "killed": findings.get("killed"), "survived": findings.get("survived"),
                 "seconds": findings.get("seconds")})
    hist = hist[-keep:]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(hist, f, indent=1)
    return hist


def falling(hist: list, drop: float = 0.05) -> bool:
    """True when the latest score is `drop` below the best of the last ten."""
    scores = [h["score"] for h in hist[-10:] if h.get("score") is not None]
    return len(scores) >= 2 and scores[-1] < max(scores[:-1]) - drop


def issue_body(findings: dict, repairs: dict | None = None, hist: list | None = None) -> str:
    lines = [f"Mutiny's scheduled run scored **{findings.get('score', 0):.0%}**: "
             f"{findings.get('survived', 0)} change(s) to this code pass the suite."]
    if hist and falling(hist):
        prev = max(h["score"] for h in hist[-10:-1] if h.get("score") is not None)
        lines.append(f"\nThat is down from {prev:.0%}. Tests are not keeping up "
                     "with the code.")
    if repairs:
        missed = [r for r in repairs.get("repairs", []) if r["status"] == "not_repaired"]
        if missed:
            lines.append("\nThe repair agent could not write a killing test for "
                         "these. Each is either a real gap that needs a human or "
                         "an equivalent mutant that can be ignored:\n")
            lines += [f"- [ ] `{r['path']}:{r['line']}` `{r['original']}` -> "
                      f"`{r['mutated']}`" for r in missed]
    by_file = {}
    for s in findings.get("survivors", []):
        by_file.setdefault(s["path"], []).append(s)
    lines.append("\nSurvivors by file:\n")
    for p, ss in sorted(by_file.items(), key=lambda kv: -len(kv[1])):
        lines.append(f"- `{p}`: {len(ss)}")
    return "\n".join(lines)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2 or (len(argv) < 3 and argv[0] != "issue"):
        print(__doc__)
        return 2
    cmd, src = argv[0], argv[1]
    dst = argv[2] if len(argv) > 2 else ""
    findings = json.load(open(src, encoding="utf-8"))
    if cmd == "codequality":
        root = argv[3] if len(argv) > 3 else None
        rep = codequality(findings, root)
        json.dump(rep, open(dst, "w", encoding="utf-8"), indent=1)
        sec = sum(1 for r in rep if r["check_name"].endswith("/security"))
        print(f"{len(rep)} finding(s), {sec} in security-relevant code -> {dst}")
    elif cmd == "badge":
        open(dst, "w", encoding="utf-8").write(badge(findings.get("score")))
    elif cmd == "history":
        ref = argv[argv.index("--ref") + 1] if "--ref" in argv else ""
        hist = append_history(findings, dst, ref)
        print(f"{len(hist)} point(s); falling: {falling(hist)}")
    elif cmd == "issue":
        from .publish import DryRun, forge_from_env
        repairs = (json.load(open(dst, encoding="utf-8"))
                   if dst.endswith(".json") and os.path.exists(dst) else None)
        hist = None
        if "--history" in argv:
            hp = argv[argv.index("--history") + 1]
            hist = json.load(open(hp, encoding="utf-8")) if os.path.exists(hp) else None
        body = issue_body(findings, repairs, hist)
        title = (f"mutiny: {findings.get('survived', 0)} untested change(s), "
                 f"score {findings.get('score', 0):.0%}")
        forge = forge_from_env("gitlab", "--live" in argv, "mutiny-out")
        if isinstance(forge, DryRun):
            os.makedirs("mutiny-out", exist_ok=True)
            open("mutiny-out/ISSUE.md", "w", encoding="utf-8").write(f"# {title}\n\n{body}\n")
            print("dry run, wrote mutiny-out/ISSUE.md")
        else:
            print(forge.issue(title, body))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
