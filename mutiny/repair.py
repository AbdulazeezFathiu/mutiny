"""The repair agent: for every confirmed survivor, the test that catches it.

A surviving mutant is a specific wrong version of the code that the suite
passes. The finding is only half useful until somebody writes the test that
fails on it, and that is the half people skip. So this module writes it.

A model drafts the test. The model is not trusted with anything else. A draft
is accepted only when it has been run and shown to do the one thing a test is
for, which is to tell the code as written apart from the code as broken:

  1. it passes against the original source, twice, in a fresh copy each time,
  2. it fails against the mutant, twice, by a test asserting something rather
     than by an import error or a hang,
  3. and the whole suite, with every accepted test added, is still green.

A draft that fails any of these is sent back with the output that proves why,
and after a few attempts the survivor is reported as not repaired. That is a
result, not a failure to hide: a mutant nobody can write a killing test for is
very often an equivalent one, and saying so is more useful than a test that
pretends.

One more thing is checked before anything runs. A test can trivially tell two
versions of a file apart by reading the file, and a test that does that is
theatre of exactly the kind this tool exists to expose. Drafts that open files,
inspect source or reach for `__file__` are rejected unread.

ACH (Meta, 2025) generates mutants and tests with a model too. The difference
here is where the trust sits: every test this produces carries its own
evidence, the two runs above, and the evidence is what is published, so a
reviewer reads a proof instead of a claim.
"""
import ast
import difflib
import hashlib
import json
import os
import re
import shlex
import textwrap
import time
from dataclasses import asdict, dataclass, field

from .execute import LocalExecutor, Run, Target, judge
from .mutate import Mutant
from .semantic import ChatEndpoint, ModelUnavailable, endpoint_settings, functions

# Which survivors to spend the model on first. A semantic mutant is a whole
# plausible wrong implementation, a dropped return value or a flipped boolean is
# a missing behaviour; a constant nudged by one is the most likely to be
# equivalent and the least likely to matter.
PRIORITY = {"semantic": 0, "return": 1, "boolop": 2, "compare": 3,
            "binop": 4, "call": 5, "constant": 6}

SYSTEM = """\
You are a careful Python test engineer. You write one small, exact unit test \
that catches a specific bug. You call the code and check what it returns. \
You never read source files and never inspect code."""

# About 6,000 tokens: what fits a small model's 8K context with room to answer.
PROMPT_CHARS = 20000

FORBIDDEN_CALLS = {"open", "exec", "eval", "compile", "__import__"}
FORBIDDEN_ATTRS = {"getsource", "getsourcelines", "getfile", "read_text",
                   "read_bytes", "spec_from_file_location", "co_code"}
FORBIDDEN_MODULES = {"inspect", "subprocess", "socket", "urllib", "requests",
                     "http", "dis", "ast", "linecache", "tokenize"}


# ---------------------------------------------------------------- findings io

def dump_findings(report, target: Target, path: str) -> dict:
    """Write the confirmed survivors, with the mutant source, to JSON.

    The mutate job and the repair job are often different processes, different
    CI jobs or different machines, and a Duo agent reads findings rather than
    reruns them. Everything needed to reproduce a survivor travels with it,
    including a hash of the file it was cut from, so a finding against code
    that has since changed is refused rather than repaired.
    """
    out = {
        "target": target.root,
        "test_command": target.test_command,
        "score": round(report.score, 4),
        "killed": len(report.killed),
        "survived": len(report.survived),
        "errored": len(report.errored),
        "flaky": len(report.flaky),
        "seconds": round(report.seconds, 2),
        "survivors": [],
    }
    for v in report.survived:
        m = v.mutant
        try:
            with open(os.path.join(target.root, m.path), encoding="utf-8") as f:
                sha = _sha(f.read())
        except OSError:
            sha = None
        out["survivors"].append({
            "id": m.id, "path": m.path, "line": m.line, "col": m.col,
            "kind": m.kind, "original": m.original, "mutated": m.mutated,
            "source": m.source, "file_sha256": sha})
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    return out


def load_findings(path: str, root: str | None = None) -> list:
    """Survivors from `dump_findings`, as mutants, minus any that are stale."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    root = root or data.get("target")
    out = []
    for s in data.get("survivors", []):
        m = Mutant(path=s["path"], line=s["line"], col=s.get("col", 0),
                   kind=s["kind"], original=s["original"],
                   mutated=s["mutated"], source=s["source"])
        if root and s.get("file_sha256"):
            try:
                with open(os.path.join(root, m.path), encoding="utf-8") as f:
                    if _sha(f.read()) != s["file_sha256"]:
                        continue
            except OSError:
                continue
        out.append(m)
    return out


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ------------------------------------------------------------- the test file

def import_name(rel: str) -> str:
    """`pkg/mod.py` -> `pkg.mod`, `src/pkg/__init__.py` -> `pkg`."""
    parts = rel[:-3].split("/") if rel.endswith(".py") else rel.split("/")
    if parts and parts[0] == "src" and len(parts) > 1:
        parts = parts[1:]
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def test_dir(root: str) -> str:
    for d in ("tests", "test", "testing"):
        if os.path.isdir(os.path.join(root, d)):
            return d
    return "tests"


def test_path_for(mutant: Mutant, root: str) -> str:
    stem = os.path.splitext(os.path.basename(mutant.path))[0]
    if stem == "__init__":
        stem = os.path.basename(os.path.dirname(mutant.path)) or "pkg"
    tag = hashlib.sha1(mutant.id.encode()).hexdigest()[:6]
    return f"{test_dir(root)}/test_mutiny_{stem}_l{mutant.line}_{tag}.py"


# The header line naming the mutant a test was proven against, so the proof can
# be run again later from the file alone (`mutiny reverify`). A comment, not a
# docstring line, so no mutant's text can be read as an escape sequence.
MUTANT_TAG = "# mutiny-mutant: "


def wrap(body: str, test_rel: str, mutant: Mutant) -> str:
    """The model's tests, between a header and a runner this module owns.

    The header makes the file importable however the suite is launched, from
    the repo root or from its own directory, and the runner makes it a script
    as well as a pytest module, so it can be verified without assuming pytest
    is installed.
    """
    depth = len(test_rel.split("/")) - 1
    up = ", ".join(['".."'] * depth) if depth else ""
    root_expr = (f"os.path.join(os.path.dirname(os.path.abspath(__file__)), {up})"
                 if depth else "os.path.dirname(os.path.abspath(__file__))")
    header = (
        f'"""Written by mutiny\'s repair agent, and verified before it was kept.\n\n'
        f"Your suite passed with this change applied to {mutant.path}:{mutant.line}:\n"
        f"    {mutant.original} -> {mutant.mutated}\n"
        f'This file fails on that change and passes on the code as written.\n"""\n'
        f"{MUTANT_TAG}{mutant.id}\n"
        f"import os as _os, sys as _sys\n"
        f"_ROOT = {root_expr.replace('os.path', '_os.path')}\n"
        f"for _p in (_ROOT, _os.path.join(_ROOT, 'src')):\n"
        f"    if _p not in _sys.path:\n"
        f"        _sys.path.insert(0, _p)\n\n")
    footer = (
        "\n\nif __name__ == \"__main__\":\n"
        "    import unittest as _ut\n"
        "    for _name, _fn in sorted(dict(globals()).items()):\n"
        "        if _name.startswith(\"test_\") and callable(_fn):\n"
        "            _fn()\n"
        "    _cases = [_v for _v in dict(globals()).values() if isinstance(_v, type)\n"
        "              and issubclass(_v, _ut.TestCase) and _v is not _ut.TestCase]\n"
        "    if _cases:\n"
        "        _r = _ut.TextTestRunner(verbosity=0).run(_ut.TestSuite(\n"
        "            _ut.defaultTestLoader.loadTestsFromTestCase(_c) for _c in _cases))\n"
        "        if not _r.wasSuccessful():\n"
        "            raise AssertionError(\"unittest reported failures\")\n"
        "    print(\"ok\")\n")
    return header + body.strip("\n") + footer


def mutant_named_in(src: str, root: str, findings: str | None = None):
    """(mutant, why) for the mutant a test file's header names, rebuilt from
    the code as it is now. `mutant` is None when the header names none
    (why starts "names no mutant") or the code no longer has it ("stale")."""
    from .mutate import generate
    mid = next((ln[len(MUTANT_TAG):].strip() for ln in src.splitlines()
                if ln.startswith(MUTANT_TAG)), None)
    legacy = None
    if mid is None:
        # Files written before the tag carry path:line and the change.
        m = re.search(r"applied to (\S+?):(\d+):\n    (.*) -> (.*)\n", src)
        if not m or "Written by mutiny" not in src:
            return None, ("names no mutant: it was not written or normalised by "
                          "mutiny verify, so nothing says what it was proven against")
        legacy = (m.group(1), int(m.group(2)), m.group(3), m.group(4))
        path = legacy[0]
    else:
        path = mid.split(":", 1)[0]
    try:
        with open(os.path.join(root, path), encoding="utf-8") as f:
            code = f.read()
        found = [g for g in generate(code, path)
                 if (g.id == mid if legacy is None else
                     (g.path, g.line, g.original, g.mutated) == legacy)]
    except (OSError, SyntaxError):
        found = []
    if not found and findings:
        found = [g for g in load_findings(findings, root) if g.id == mid]
    if len(found) == 1:
        return found[0], ""
    what = mid or "%s:%d %s -> %s" % legacy
    if found:
        return None, f"names no mutant: {what} matches {len(found)} mutants"
    return None, (f"stale: {what} is not a mutant of the code as it is now "
                  "(the code changed since the test was proven)")


def extract_code(answer: str) -> str:
    """The python block in an answer, or the answer if it is already code."""
    blocks = re.findall(r"```(?:python|py)?[ \t]*\n(.*?)```", answer, re.S)
    if blocks:
        return textwrap.dedent(max(blocks, key=len))
    if "```" in answer:
        # An opened fence the model never closed, usually a reply cut off at
        # the token limit. Take what is after it and let the parser decide.
        return textwrap.dedent(answer.split("```", 1)[1].split("\n", 1)[-1])
    return answer


def strip_path_setup(body: str) -> str:
    """Remove the model's own `sys.path` set-up; the header already does it.

    Small models copy the existing suite's `sys.path.insert(0, ...__file__...)`
    line faithfully, and `vet` would then reject the whole draft for touching
    `__file__`. The line does nothing the header does not, so it is removed
    rather than argued about.
    """
    out = []
    for line in body.splitlines():
        s = line.strip()
        if s.startswith(("sys.path.insert", "sys.path.append", "_sys.path")) \
                and "__file__" in s:
            continue
        out.append(line)
    return "\n".join(out)


def vet(body: str) -> str | None:
    """Why this draft must not be run, or None when it may be.

    A test that reads the module's file can tell an original from a mutant
    without ever calling the code, and would pass every check below. Rejected
    unread, because the verification cannot tell that test from a real one.
    """
    try:
        tree = ast.parse(body)
    except SyntaxError as e:
        return f"it is not valid Python: {e.msg} (line {e.lineno})"
    tests = [n for n in tree.body
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
             and n.name.startswith("test_")]
    cases = [n for n in tree.body if isinstance(n, ast.ClassDef)
             and any(isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and b.name.startswith("test") for b in n.body)]
    if not tests and not cases:
        return "it defines no top-level function named test_..."
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id in FORBIDDEN_CALLS:
            return f"it calls {node.func.id}(), and a test must call the code, not read it"
        if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_ATTRS:
            return f"it uses .{node.attr}, which reads source instead of running it"
        if isinstance(node, ast.Name) and node.id == "__file__":
            return "it uses __file__, and a test must not locate the code on disk"
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""])
            for n in names:
                if n.split(".")[0] in FORBIDDEN_MODULES:
                    return f"it imports {n}, which a unit test for this has no use for"
    return None


# ----------------------------------------------------------------- context

def enclosing_function(source: str, line: int):
    best = None
    try:
        nodes = functions(source)
    except SyntaxError:
        return None
    for n in nodes:
        if n.lineno <= line <= (n.end_lineno or n.lineno):
            best = n                  # sorted by position, so innermost wins
    return best


def importable(original: str, line: int) -> tuple:
    """(top-level name to import, method name or None) for the code at `line`.

    A method cannot be imported on its own; its class can. Knowing which is
    the difference between a skeleton a small model can fill in and a test
    that dies with NameError before it asserts anything.
    """
    try:
        tree = ast.parse(original)
    except SyntaxError:
        return None, None
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                and node.lineno <= line <= (node.end_lineno or node.lineno):
            if isinstance(node, ast.ClassDef):
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                            and sub.lineno <= line <= (sub.end_lineno or sub.lineno):
                        return node.name, sub.name
            return node.name, None
    return None, None


def ensure_import(body: str, module: str, name: str | None) -> str:
    """Import the code under test when the draft uses it without importing it.

    The commonest way a small model's test fails is not a wrong assertion but
    `NameError` on the very function it is testing. That is a slip with one
    right answer, so it is fixed here rather than spent as an attempt.
    """
    if not name or not module or not re.search(rf"\b{re.escape(name)}\b", body):
        return body
    if re.search(rf"^\s*(from\s+\S+\s+)?import\b[^\n]*\b{re.escape(name)}\b", body, re.M):
        return body
    if re.search(rf"^\s*(def|class)\s+{re.escape(name)}\b", body, re.M):
        return body
    return f"from {module} import {name}\n" + body


def skeleton(module: str, name: str | None, method: str | None) -> str:
    if not name:
        return (f"import {module}\n\n\ndef test_the_changed_behaviour():\n"
                f"    result = ...  # call something in {module}\n"
                f"    assert result == ...\n")
    if method:
        return (f"from {module} import {name}\n\n\n"
                f"def test_{method.strip('_')}_<the case>():\n"
                f"    obj = {name}(...)\n"
                f"    assert obj.{method}(...) == ...  # the exact value, as written\n")
    return (f"from {module} import {name}\n\n\n"
            f"def test_{name.strip('_')}_<the case>():\n"
            f"    assert {name}(...) == ...  # the exact value the code as written returns\n")


def mutant_diff(original: str, mutant: Mutant, context: int = 2) -> str:
    """The change, as small as it really is.

    Operator mutants are written back through `ast.unparse`, which reformats
    the whole file: quotes change, comments and docstrings move. A text diff
    against the original shows all of that as changed, and a small model
    reads every line of it as part of the bug ("the error message changed").
    So an operator mutant is diffed against the original *also* unparsed,
    which leaves exactly the mutation. A semantic mutant is spliced into the
    original text and is diffed against it directly.
    """
    def diff(a, b):
        return "".join(difflib.unified_diff(
            a.splitlines(keepends=True), b.splitlines(keepends=True),
            "original", "mutant", n=context))
    if mutant.kind != "semantic":
        try:
            return diff(ast.unparse(ast.parse(original)), mutant.source)
        except SyntaxError:
            pass
    return diff(original, mutant.source)


def existing_tests(root: str, rel: str, fn_name: str | None, limit: int = 2400) -> str:
    """An excerpt of the suite that already covers this module.

    Shown to the model for one reason: how the code is called. Small models
    guess an import path or a signature wrong far more often than they get the
    logic wrong, and the existing tests answer both questions.
    """
    mod = import_name(rel)
    stem = mod.split(".")[-1] if mod else ""
    best, best_hits = None, 0
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", ".venv", "venv",
                                                "node_modules", "__pycache__")]
        for f in files:
            if not f.endswith(".py") or not (f.startswith("test") or
                                             "tests" in base.split(os.sep)):
                continue
            if f.startswith("test_mutiny_"):
                continue
            p = os.path.join(base, f)
            try:
                text = open(p, encoding="utf-8").read()
            except (OSError, UnicodeDecodeError):
                continue
            hits = text.count(stem) + 3 * (text.count(fn_name) if fn_name else 0)
            if hits > best_hits:
                best, best_hits = text, hits
    if not best:
        return ""
    lines = [l for l in best.splitlines()
             if not (l.strip().startswith("sys.path") and "__file__" in l)]
    keep = set(range(min(40, len(lines))))
    if fn_name:
        for i, l in enumerate(lines):
            if fn_name in l:
                keep.update(range(max(0, i - 3), min(len(lines), i + 6)))
    out, last = [], -2
    for i in sorted(keep):
        if i != last + 1:
            out.append("# ...")
        out.append(lines[i])
        last = i
    text = "\n".join(out)
    return text[:limit]


def callers(root: str, fn_name: str, limit: int = 2, chars: int = 1400) -> str:
    """Source of up to `limit` functions in the library that call `fn_name`.

    The one-hop in-neighbourhood of the function in the library's call graph,
    built from the AST: a call by bare name or as an attribute counts as an
    edge. Used by the `graph` study condition, as an alternative to existing
    tests for showing the model how the code is used.
    """
    found = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in (".git", ".venv", "venv", "node_modules",
                                                      "__pycache__", "tests", "test", "docs"))
        for f in sorted(files):
            if not f.endswith(".py") or f.startswith("test"):
                continue
            p = os.path.join(base, f)
            try:
                text = open(p, encoding="utf-8").read()
                tree = ast.parse(text)
            except (OSError, UnicodeDecodeError, SyntaxError):
                continue
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                        or node.name == fn_name:
                    continue
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) and (
                            (isinstance(sub.func, ast.Name) and sub.func.id == fn_name) or
                            (isinstance(sub.func, ast.Attribute) and sub.func.attr == fn_name)):
                        seg = ast.get_source_segment(text, node) or ""
                        found.append((len(seg), seg))
                        break
    found.sort()                                  # the shortest callers read best
    return "\n\n".join(seg[:chars] for _, seg in found[:limit])


def build_prompt(root: str, mutant: Mutant, original: str, *,
                 context="tests") -> str:
    """`context`: "tests" (default) shows how existing tests call the module,
    "graph" shows the functions that call this one, "none" shows neither.
    The last two are study conditions, not modes anybody should run."""
    if context is True:
        context = "tests"
    elif context is False:
        context = "none"
    fn = enclosing_function(original, mutant.line)
    fn_src = ast.get_source_segment(original, fn) if fn else None
    mod = import_name(mutant.path)
    excerpt = (existing_tests(root, mutant.path, fn.name if fn else None)
               if context == "tests" else "")
    # The library's own package, not its tooling or examples.
    pkg = os.path.join(root, mutant.path.split("/")[0]) if "/" in mutant.path else root
    graph = callers(pkg, fn.name) if (context == "graph" and fn) else ""
    name, method = importable(original, mutant.line)
    parts = ["Task: write ONE new unit test. Not a fix, and not a rewrite of the "
             "function: a test that calls it.",
             f"Module `{mod}`, file {mutant.path}."]
    if fn_src:
        parts.append(f"The code as written:\n```python\n{fn_src}\n```")
    parts.append("A change that the existing test suite does NOT catch today:\n"
                 f"```diff\n{mutant_diff(original, mutant)}```")
    if mutant.kind == "semantic":
        parts.append(f"What the change does: {mutant.mutated}.")
    if excerpt:
        parts.append("How the existing tests call this module:\n"
                     f"```python\n{excerpt}\n```")
    if graph:
        parts.append("Functions in the library that call this one:\n"
                     f"```python\n{graph}\n```")
    parts.append(
        "Your test must PASS on the code as written and FAIL on the changed "
        "version.\n"
        "Rules:\n"
        "- Pick an input that reaches the changed line and makes the two "
        "versions behave differently. Work out what the code AS WRITTEN "
        "returns for it, and assert exactly that.\n"
        "- Plain functions named test_..., plain `assert`, no fixtures, no "
        "pytest. To check that something raises, use try/except.\n"
        "- The import path is already set up: do not touch sys.path. Never "
        "read files or inspect source.\n"
        "- Keep comments to a line or two. Spend the answer on the call and "
        "the assert.\n"
        "Fill in this skeleton:\n"
        f"```python\n{skeleton(mod, name, method)}```\n"
        "Reply with one ```python block containing the whole test file, and "
        "nothing else.")
    prompt = "\n\n".join(parts)
    if len(prompt) > PROMPT_CHARS and fn_src:
        # A function hundreds of lines long (tabulate's `tabulate` is one)
        # overflows a small model's context and the request is refused. Show
        # its signature and a window around the mutated line instead; prompts
        # that fit are left exactly as they are.
        lines = fn_src.splitlines()
        rel = mutant.line - fn.lineno
        lo, hi = max(1, rel - 40), min(len(lines), rel + 40)
        window = "\n".join(lines[:1] + ["    ..."] + lines[lo:hi] + ["    ..."])
        prompt = prompt.replace(fn_src, window, 1)
        if len(prompt) > PROMPT_CHARS and excerpt:
            prompt = prompt.replace(excerpt, excerpt[:1200], 1)
    return prompt


# ------------------------------------------------------------- verification

class Checker:
    """Runs one test file against the original or a mutant, in a fresh copy.

    A fresh working copy per check, not a reused one: this project's own
    history is two kinds of wrong verdict from reused directories, and a
    repair that is accepted on a stale `.pyc` is a fabricated proof.
    """

    def __init__(self, target: Target, command: str = "python3 {file}",
                 timeout: float | None = None):
        self.target = target
        self.command = command
        self.timeout = timeout or min(target.timeout, 120.0)

    def run(self, test_rel: str, test_src: str, mutant: Mutant | None = None,
            command: str | None = None) -> Run:
        t = Target(root=self.target.root,
                   test_command=shlex.split((command or self.command)
                                            .format(file=test_rel)),
                   source_globs=self.target.source_globs,
                   exclude=self.target.exclude, timeout=self.timeout)
        ex = LocalExecutor(t)
        try:
            ex.prepare()
            full = os.path.join(ex.copy, test_rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(test_src)
            if mutant is None:
                return ex.run_tests()
            return ex.with_mutant(mutant.path, mutant.source)
        finally:
            ex.cleanup()

    def suite(self, tests: dict) -> Run:
        """The project's own suite, with every accepted test added."""
        ex = LocalExecutor(self.target)
        try:
            ex.prepare()
            for rel, src in tests.items():
                full = os.path.join(ex.copy, rel)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "w", encoding="utf-8") as f:
                    f.write(src)
            return ex.run_tests()
        finally:
            ex.cleanup()


def _tail(run: Run, n: int = 1500) -> str:
    blob = (run.stdout or "") + ("\n" if run.stdout and run.stderr else "") + (run.stderr or "")
    return blob.strip()[-n:]


def kills(run: Run) -> tuple:
    """Whether a run against the mutant is a kill a reviewer should accept."""
    if run.timed_out:
        return False, "it hung on the mutant, and a test that hangs is not one to merge"
    outcome, detail = judge(run)
    if outcome == "killed":
        return True, detail
    if outcome == "errored":
        return False, f"it could not run against the mutant ({detail})"
    return False, "it passed on the changed code too, so it cannot tell them apart"


@dataclass
class Repair:
    mutant_id: str
    path: str
    line: int
    kind: str
    original: str
    mutated: str
    status: str                        # killed | not_repaired | swept
    test_path: str | None = None
    test_source: str | None = None
    attempts: int = 0
    log: list = field(default_factory=list)
    evidence: dict = field(default_factory=dict)
    killed_by: str | None = None       # for swept: the test that already does it
    also_kills: list = field(default_factory=list)
    seconds: float = 0.0
    diff: str = ""
    drafts: list = field(default_factory=list)   # every draft, and what it did


@dataclass
class RepairRun:
    model: str
    repairs: list = field(default_factory=list)
    suite_green: bool | None = None
    suite_tail: str = ""
    seconds: float = 0.0
    model_calls: int = 0

    @property
    def accepted(self):
        return [r for r in self.repairs if r.status == "killed"]

    @property
    def killed_total(self):
        return [r for r in self.repairs if r.status in ("killed", "swept")]

    def tests(self) -> dict:
        return {r.test_path: r.test_source for r in self.accepted}

    def summary(self) -> str:
        n = len(self.repairs)
        acc, swept = len(self.accepted), n - len(self.accepted) - len(
            [r for r in self.repairs if r.status == "not_repaired"])
        lines = [f"repair: {acc} new test(s) written and proven, killing "
                 f"{len(self.killed_total)} of {n} survivor(s)"
                 + (f" ({swept} by a test written for another)" if swept else "")]
        for r in self.repairs:
            if r.status == "killed":
                lines.append(f"  + {r.path}:{r.line} {r.original} -> {r.mutated}"
                             f"  =>  {r.test_path} ({r.attempts} attempt(s))")
            elif r.status == "swept":
                lines.append(f"  + {r.path}:{r.line} {r.original} -> {r.mutated}"
                             f"  =>  also caught by {r.killed_by}")
            else:
                last = r.log[-1] if r.log else "no attempt"
                lines.append(f"  - {r.path}:{r.line} {r.original} -> {r.mutated}"
                             f"  not repaired after {r.attempts}: {last}")
        if self.suite_green is True:
            lines.append("  the full suite is green with every new test added")
        elif self.suite_green is False:
            lines.append("  the full suite FAILED with the new tests added; "
                         "nothing should be published")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {"model": self.model, "suite_green": self.suite_green,
                "seconds": round(self.seconds, 2),
                "model_calls": self.model_calls,
                "repairs": [asdict(r) for r in self.repairs]}


class TestWriter:
    """Drafts tests through any OpenAI-compatible endpoint.

    `seed` is passed through to servers that honour it (llama.cpp, vLLM,
    Ollama, OpenAI), which is what makes repeated runs of an experiment
    repeatable rather than merely repeated.
    """

    def __init__(self, endpoint: ChatEndpoint, max_tokens: int = 1200,
                 temperature: float = 0.2, seed: int | None = None,
                 prefill: bool | None = None):
        self.endpoint = endpoint
        self.prefill = (os.getenv("MUTINY_LLM_PREFILL", "1") != "0"
                        if prefill is None else prefill)
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.seed = seed
        self.calls = 0
        self.tokens = {"prompt": 0, "completion": 0}

    @property
    def model(self) -> str:
        return self.endpoint.model

    def draft(self, messages: list, prefill: str | None = None) -> str:
        """One answer. `prefill` starts the assistant's reply for it.

        A small model shown a function and asked for a test tends to hand the
        function back. Starting its answer at `def test_` removes that option.
        llama.cpp and Ollama continue a trailing assistant message (llama.cpp
        echoes the prefix back, Ollama does not); an endpoint that ignores it
        answers from scratch. All three are handled: the prefix is added back
        only when the answer reads as a continuation of it.
        """
        self.calls += 1
        msgs = messages + ([{"role": "assistant", "content": prefill}]
                           if prefill and self.prefill else [])
        out = self.endpoint.chat(
            msgs, temperature=self.temperature, max_tokens=self.max_tokens,
            extra={"seed": self.seed} if self.seed is not None else None)
        u = getattr(self.endpoint, "last_usage", None) or {}
        self.tokens["prompt"] += int(u.get("prompt_tokens") or 0)
        self.tokens["completion"] += int(u.get("completion_tokens") or 0)
        if prefill and self.prefill:
            head = out.lstrip()
            fresh = head.startswith(("```", "from ", "import ", "def ", "class ", "#"))
            if not fresh:
                out = prefill + out
        return out


def writer_from_env(timeout: float = 300.0) -> TestWriter | None:
    cfg = endpoint_settings()
    if not cfg:
        return None
    return TestWriter(ChatEndpoint(timeout=timeout, **cfg))


def repair_one(mutant: Mutant, target: Target, writer, checker: Checker, *,
               attempts: int = 3, confirm: int = 1, context="tests") -> Repair:
    t0 = time.perf_counter()
    original = open(os.path.join(target.root, mutant.path), encoding="utf-8").read()
    test_rel = test_path_for(mutant, target.root)
    r = Repair(mutant_id=mutant.id, path=mutant.path, line=mutant.line,
               kind=mutant.kind, original=mutant.original,
               mutated=mutant.mutated, status="not_repaired",
               test_path=test_rel, diff=mutant_diff(original, mutant))
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": build_prompt(target.root, mutant, original,
                                                          context=context)}]

    top, _ = importable(original, mutant.line)
    mod = import_name(mutant.path)
    prefill = (f"```python\nfrom {mod} import {top}\n\n\ndef test_"
               if top else "```python\n")
    for attempt in range(1, attempts + 1):
        r.attempts = attempt
        try:
            answer = (writer.draft(messages, prefill=prefill)
                      if getattr(writer, "prefill", False) else writer.draft(messages))
        except ModelUnavailable as e:
            r.log.append(f"the model did not answer: {e}")
            break
        body = ensure_import(strip_path_setup(extract_code(answer)), mod, top)
        draft = {"attempt": attempt, "body": body, "result": None, "output": "",
                 "t": round(time.perf_counter() - t0, 2)}
        r.drafts.append(draft)
        messages.append({"role": "assistant", "content": f"```python\n{body.strip()}\n```"})

        why = vet(body)
        if why:
            draft["result"] = "rejected"
            draft["output"] = why
            lines = [l.strip() for l in body.splitlines() if l.strip()]
            talk = sum(1 for l in lines if l.startswith("#")) / max(1, len(lines))
            if "not valid Python" in why and talk > 0.5:
                # Out of budget mid-reasoning: the commonest way a small model
                # fails on code it finds hard. Say so; "follow the rules" does
                # not help it.
                draft["result"] = "truncated"
                why = "it was cut off while still reasoning in comments, before any assert"
                fb = ("Your answer was cut off before it reached an assert, because "
                      "it was almost all comments. Decide on ONE input, write at most "
                      "two comment lines, then the call and the assert.")
            else:
                fb = (f"That test was rejected before running: {why}. "
                      "Write it again, following the rules.")
            r.log.append(f"attempt {attempt}: rejected before running, {why}")
            messages.append({"role": "user", "content": fb})
            continue

        src = wrap(body, test_rel, mutant)
        on_original = [checker.run(test_rel, src) for _ in range(1 + confirm)]
        bad = next((x for x in on_original if not x.passed), None)
        if bad is not None:
            judged = judge(bad)[0]
            draft["result"] = "errored_on_original" if judged == "errored" else "failed_on_original"
            draft["output"] = _tail(bad, 800)
            if judged == "errored":
                fb = ("That test could not even run against the correct code:\n"
                      f"{_tail(bad, 1200)}\nFix the imports or the call.")
                r.log.append(f"attempt {attempt}: could not run on the original")
            else:
                fb = ("That test FAILED on the function as written, so it is wrong "
                      f"about what the function does:\n{_tail(bad, 1200)}\n"
                      "Work out step by step what the function as written returns "
                      "for your input, and assert exactly that.")
                r.log.append(f"attempt {attempt}: failed on the original")
            messages.append({"role": "user", "content": fb})
            continue

        on_mutant = [checker.run(test_rel, src, mutant) for _ in range(1 + confirm)]
        verdicts = [kills(x) for x in on_mutant]
        if not all(ok for ok, _ in verdicts):
            why = next(w for ok, w in verdicts if not ok)
            draft["result"] = "survived_mutant"
            draft["output"] = _tail(on_mutant[0], 400)
            r.log.append(f"attempt {attempt}: {why}")
            messages.append({"role": "user", "content":
                             f"That test passes on the function as written, good. "
                             f"But {why}. Choose an input that goes through the "
                             "changed line and gives a different result on the "
                             "two versions, and assert the original's result."})
            continue

        r.status = "killed"
        draft["result"] = "proven"
        r.test_source = src
        r.log.append(f"attempt {attempt}: passes on the original "
                     f"{len(on_original)}x, fails on the mutant {len(on_mutant)}x")
        r.evidence = {
            "original": {"passed": True, "runs": len(on_original),
                         "seconds": round(on_original[0].seconds, 2),
                         "output": _tail(on_original[0], 300)},
            "mutant": {"passed": False, "runs": len(on_mutant),
                       "seconds": round(on_mutant[0].seconds, 2),
                       "output": _tail(on_mutant[0], 900)},
        }
        break
    r.seconds = round(time.perf_counter() - t0, 2)
    return r


def order(mutants: list, root: str | None = None) -> list:
    """Guards first, then by kind. A survivor in a permission or validation
    check is a vulnerability that has not happened yet, so it gets the model
    before a constant nudged by one does."""
    from .gitlab import security_relevant
    sources = {}

    def guard(m):
        if root is None:
            return 1
        if m.path not in sources:
            try:
                sources[m.path] = open(os.path.join(root, m.path), encoding="utf-8").read()
            except OSError:
                sources[m.path] = None
        return 0 if security_relevant({"path": m.path, "line": m.line},
                                      sources[m.path]) else 1
    return sorted(mutants, key=lambda m: (guard(m), PRIORITY.get(m.kind, 9),
                                          m.path, m.line))


def repair_all(mutants: list, target: Target, writer, *, checker: Checker | None = None,
               max_repairs: int | None = None, attempts: int = 3, confirm: int = 1,
               sweep: bool = True, progress=None) -> RepairRun:
    """Write and prove a killing test for each survivor, most valuable first.

    `sweep`: once a test is accepted, the other survivors in the same file are
    run against it before the model is asked about them. One test that pins a
    function's behaviour often kills several of its mutants, and finding that
    out costs one run each instead of one conversation each.
    """
    t0 = time.perf_counter()
    checker = checker or Checker(target)
    run = RepairRun(model=getattr(writer, "model", "?"))
    pending = order(mutants, target.root)
    done_ids = set()
    attempted = 0
    for m in pending:
        if m.id in done_ids:
            continue
        if max_repairs is not None and attempted >= max_repairs:
            break
        attempted += 1
        if progress:
            progress(attempted, m)
        rep = repair_one(m, target, writer, checker, attempts=attempts, confirm=confirm)
        run.repairs.append(rep)
        done_ids.add(m.id)
        if rep.status != "killed" or not sweep:
            continue
        for other in pending:
            if other.id in done_ids or other.path != m.path:
                continue
            ok, _ = kills(checker.run(rep.test_path, rep.test_source, other))
            if ok:
                done_ids.add(other.id)
                rep.also_kills.append(other.id)
                run.repairs.append(Repair(
                    mutant_id=other.id, path=other.path, line=other.line,
                    kind=other.kind, original=other.original,
                    mutated=other.mutated, status="swept",
                    killed_by=rep.test_path))
    if run.accepted:
        s = checker.suite(run.tests())
        run.suite_green = s.passed
        run.suite_tail = _tail(s, 1500)
    run.model_calls = getattr(writer, "calls", 0)
    run.seconds = time.perf_counter() - t0
    return run


def write_out(run: RepairRun, out_dir: str) -> list:
    """The accepted tests as files under `out_dir`, plus repair.json."""
    os.makedirs(out_dir, exist_ok=True)
    written = []
    for rel, src in run.tests().items():
        full = os.path.join(out_dir, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(src)
        written.append(rel)
    with open(os.path.join(out_dir, "repair.json"), "w", encoding="utf-8") as f:
        json.dump(run.to_dict(), f, indent=1)
    return written
