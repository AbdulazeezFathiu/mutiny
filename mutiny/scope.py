"""Test what a merge request changed, not the whole repository.

A full mutation run of a real project costs one suite run per mutant, which is
minutes to hours. A merge request touches a handful of functions. Mutating only
the functions the diff touched makes the run proportional to the change instead
of to the codebase, which is what makes it affordable on every merge request,
and is most of the energy a CI job like this would otherwise burn.

Whole functions rather than changed lines: a change to one line of a function
can break a branch three lines away, and the test that should catch it is a
test of the function, not of the line.
"""
import ast
import re
import subprocess


def changed_lines(root: str, base: str) -> dict:
    """{path: set(line numbers)} added or modified since `base`, Python only.

    `--relative` makes the paths relative to `root` and drops changes outside
    it, so a target in a subdirectory of the repository (examples/shop) is
    scoped to its own files under the names the engine uses for them.
    """
    out = subprocess.run(
        ["git", "-C", root, "diff", "--relative", "--unified=0", "--no-color",
         "--diff-filter=AM", f"{base}", "--", "*.py"],
        capture_output=True, text=True, check=True).stdout
    return parse_diff(out)


def parse_diff(text: str) -> dict:
    changed, path = {}, None
    for line in text.splitlines():
        if line.startswith("+++ "):
            p = line[4:].strip()
            path = p[2:] if p.startswith("b/") else (None if p == "/dev/null" else p)
            continue
        m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", line)
        if m and path:
            start, count = int(m.group(1)), int(m.group(2) or 1)
            if count:
                changed.setdefault(path, set()).update(range(start, start + count))
    return changed


def function_spans(source: str) -> list:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    return [(n.lineno, n.end_lineno or n.lineno) for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def keeper(changed: dict):
    """The `keep` callable `engine.run` takes, built from `changed_lines`.

    A mutant is kept when it sits in a function the diff touched, or on a
    changed line outside any function (module level code that runs on import).
    """
    spans_cache = {}

    def keep(mutant, src_or_rel):
        if mutant is None:                       # file level: is it in the diff?
            return src_or_rel in changed
        lines = changed.get(mutant.path)
        if not lines:
            return False
        if mutant.path not in spans_cache:
            spans_cache[mutant.path] = function_spans(src_or_rel)
        spans = spans_cache[mutant.path]
        touched = [(a, b) for a, b in spans if any(a <= ln <= b for ln in lines)]
        if any(a <= mutant.line <= b for a, b in touched):
            return True
        inside_any = any(a <= mutant.line <= b for a, b in spans)
        return not inside_any and mutant.line in lines
    return keep
