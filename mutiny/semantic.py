"""Mutants a model writes, which is the half an AST cannot reach.

The operator mutations in `mutate.py` are the floor. They ask whether your tests
notice a boundary moving by one, and that is a real question, but it is not the
question that keeps people awake. Nobody ships `<=` where they meant `<` as often
as they ship a function that handles the empty case wrong, forgets that the list
can arrive unsorted, or rounds before it should.

So this module asks a model for the plausible wrong implementation: the version a
tired engineer would actually write and a reviewer would actually approve. The
output is a `Mutant` of exactly the shape the AST path produces, so execution,
judging, confirmation and the HTML report do not know or care where it came from.

The model is a proposer and nothing more. Everything it returns is checked
before it costs a test run:

  * it has to parse,
  * it has to be a rewrite of the function that was asked about, not prose,
    not a different function, not three functions,
  * and the module it produces has to differ from the original *as a tree*.

A rewrite that does not parse would be judged "errored" downstream after a full
run of somebody's suite, which is the most expensive way possible to learn that
a model returned markdown. A rewrite identical to the original is worse: it
survives every suite by construction, because it is the original, and it would be
published as a gap in tests that are doing their job. Neither is allowed to reach
the engine.

Failure is quiet but never invented. If the endpoint is down, or slow, or returns
something that is not JSON, that function contributes no semantic mutants and the
run continues on the AST ones. Nothing is fabricated to fill the gap, and the
reason is handed to the caller rather than swallowed, because a report that
silently drops half its mutants is telling you your tests are better than they
are.

Configuration is environment only, and the default model is Nemotron on Nebius
Token Factory, which is where this is meant to run.
"""
import ast
import json
import os
import textwrap
import urllib.error
import urllib.request

from .mutate import Mutant

# Nebius Token Factory speaks the OpenAI chat-completions protocol, so the same
# code reaches a local Ollama, a self-hosted vLLM, or anything else that does.
# The default is the endpoint and the model this is built for: pointing it
# somewhere else is one environment variable, and pointing it nowhere leaves the
# AST mutants, which is the whole tool minus this file.
DEFAULT_BASE_URL = "https://api.studio.nebius.com/v1"
DEFAULT_MODEL = "nvidia/Llama-3_3-Nemotron-Super-49B-v1"

SYSTEM = """\
You write plausible wrong implementations of Python functions, for mutation \
testing.

Given one function, return rewrites that are subtly wrong: the mistake a \
competent, tired engineer would actually make and a reviewer would actually \
approve. Off-by-one at a boundary, the empty or single-element case handled \
wrong, an early return that should not be there, a condition that is nearly \
right, state mutated when a copy was meant, ordering assumed that is not \
guaranteed.

Rules:
- Every rewrite must be valid Python and must keep the same function name and \
the same parameters. It has to be a drop-in replacement.
- Every rewrite must behave differently from the original for at least one \
input. A cosmetic change is worthless: it survives every test suite ever \
written because it is not a change.
- Do not write something obviously broken. A rewrite that raises on every input \
is caught by any test at all and teaches nobody anything.
- Do not explain, do not apologise, do not wrap code in markdown fences.

Return JSON only, in this exact shape:
{"mutants": [{"why": "<short description of the mistake>", "code": "<the \
complete rewritten function>"}]}"""


class ModelUnavailable(Exception):
    """The endpoint could not be reached, or did not answer in the protocol.

    Distinct from "the model returned something useless", which is not an error
    and is handled by discarding the candidate. This one means the run has no
    semantic mutants for reasons that have nothing to do with the code under
    test, and the caller should say so rather than report a smaller run as if
    it were a complete one.
    """


def functions(source: str) -> list:
    """Every function in the file, innermost last, in source order.

    Methods are included, because a wrong `__eq__` is exactly the shape of bug
    this is looking for. Nested functions are included too and are the reason
    the splice below respects the original column: a model returns a function at
    the left margin, and pasting that into the body of another function is a
    syntax error rather than a mutant.
    """
    tree = ast.parse(source)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append(node)
    return sorted(out, key=lambda n: (n.lineno, n.col_offset))


def _normalise(candidate: str, name: str) -> str:
    """Turn what the model sent into one function definition, or reject it.

    Decorators are deliberately dropped from the candidate and the original's
    kept by the splice. A model that forgets `@property` or `@staticmethod`
    changes the behaviour of the call site rather than the function, and that
    mutant would be reported as a hole in the tests when it is really a hole in
    the rewrite.
    """
    text = candidate.strip()
    if text.startswith("```"):
        # Instructed not to, and they do it anyway. Cheap to survive, and the
        # alternative is throwing away a usable rewrite over punctuation.
        text = text.split("\n", 1)[-1]
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    tree = ast.parse(textwrap.dedent(text))          # raises on prose
    defs = [n for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if len(defs) != 1 or len(tree.body) != 1:
        raise ValueError("expected exactly one function definition")
    if defs[0].name != name:
        raise ValueError(f"rewrote {defs[0].name!r} instead of {name!r}")
    defs[0].decorator_list = []
    return ast.unparse(defs[0])


def _splice(source: str, node, replacement: str) -> str:
    """Put the rewritten function back where the original was.

    Only the `def` line through the end of the body is replaced. Decorators sit
    above `node.lineno` and are left exactly as they were, for the reason in
    `_normalise`.
    """
    lines = source.splitlines(keepends=True)
    indent = " " * node.col_offset
    body = textwrap.indent(replacement.strip("\n"), indent)
    tail = "".join(lines[node.end_lineno:])
    return "".join(lines[:node.lineno - 1]) + body + "\n" + tail


class SemanticMutator:
    """One call per function, against any OpenAI-compatible chat endpoint."""

    def __init__(self, base_url: str, api_key: str, model: str = DEFAULT_MODEL,
                 timeout: float = 90.0, temperature: float = 0.8):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        # Not zero, unlike every other model call in this project. Three
        # rewrites of one function at temperature zero are three near-identical
        # rewrites, and near-identical mutants cost three suite runs to learn
        # one thing.
        self.temperature = temperature

    def propose(self, code: str, path: str, count: int) -> list:
        """Ask for `count` wrong versions. Returns [{"why", "code"}, ...]."""
        payload = {
            "model": self.model,
            "temperature": self.temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content":
                 f"File: {path}\nReturn at most {count} rewrites of this "
                 f"function.\n\n{code}"},
            ],
        }
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json"},
            method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                body = json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError, TimeoutError) as e:
            raise ModelUnavailable(f"{type(e).__name__}: {e}") from e
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise ModelUnavailable(f"answer was not in the protocol: {e}") from e
        try:
            data = json.loads(_strip_fence(content))
        except ValueError as e:
            # JSON mode is requested, and not every endpoint honours it. This is
            # not a crash: a model that answers in prose has simply produced no
            # mutants, same as one that is down.
            raise ModelUnavailable(f"answer was not JSON: {e}") from e
        items = data.get("mutants") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise ModelUnavailable("answer carried no 'mutants' list")
        return [i for i in items if isinstance(i, dict)]


def _strip_fence(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[-1]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t


def from_env() -> SemanticMutator | None:
    """A mutator, or None when there is no key.

    None is not a failure. Without a key this tool still does everything it
    claims except this file, and returning a mutator that quietly produces
    nothing would make a run look complete when a third of it never happened.
    """
    key = os.getenv("MUTINY_LLM_API_KEY")
    if not key:
        return None
    return SemanticMutator(
        base_url=os.getenv("MUTINY_LLM_BASE_URL", DEFAULT_BASE_URL),
        api_key=key,
        model=os.getenv("MUTINY_LLM_MODEL", DEFAULT_MODEL))


def generate_semantic(source: str, path: str = "<unknown>", *, mutator=None,
                      per_function: int = 3, max_functions: int | None = None,
                      on_skip=None) -> list:
    """Semantic mutants for every function in one file.

    `on_skip(where, why)` is called for every candidate thrown away and every
    function the model could not be asked about. Reporting is the caller's job,
    but knowing is not optional: a run that silently dropped half its mutants
    reports a better score than the suite earned.
    """
    mutator = mutator or from_env()
    note = on_skip or (lambda where, why: None)
    if mutator is None:
        note(path, "no model configured, so no semantic mutants "
                   "(set MUTINY_LLM_API_KEY)")
        return []

    try:
        original_tree = ast.dump(ast.parse(source))
    except SyntaxError as e:
        note(path, f"could not parse: {e}")
        return []

    targets = functions(source)
    if max_functions is not None:
        targets = targets[:max_functions]

    out, seen = [], {original_tree}
    for node in targets:
        code = ast.get_source_segment(source, node)
        if not code:
            note(f"{path}:{node.lineno}",
                 f"{node.name}: could not recover its source text")
            continue
        try:
            proposals = mutator.propose(code, path, per_function)
        except ModelUnavailable as e:
            # The run continues on the AST mutants. This is the whole failure
            # policy: one function short, loudly, rather than a fabricated
            # mutant or an aborted run.
            note(f"{path}:{node.lineno}", f"{node.name}: no semantic mutants ({e})")
            continue

        kept = 0
        for item in proposals:
            if kept >= per_function:
                break
            why = str(item.get("why") or "a plausible wrong implementation")
            try:
                replacement = _normalise(str(item.get("code") or ""), node.name)
            except (SyntaxError, ValueError, TypeError, RecursionError) as e:
                # A mutant that cannot be code is judged "errored" downstream,
                # after a full run of somebody's suite. That is the most
                # expensive possible way to find out the model sent prose.
                note(f"{path}:{node.lineno}",
                     f"{node.name}: a rewrite was discarded, {e}")
                continue
            mutated_source = _splice(source, node, replacement)
            try:
                tree = ast.dump(ast.parse(mutated_source))
            except SyntaxError as e:
                note(f"{path}:{node.lineno}",
                     f"{node.name}: a rewrite did not fit the file, {e}")
                continue
            if tree in seen:
                # Compared as a tree, not as text, because a rewrite that
                # differs only in whitespace, comments or quoting is the same
                # program. It survives every suite by construction and would be
                # published as a hole in tests that are doing their job.
                note(f"{path}:{node.lineno}",
                     f"{node.name}: a rewrite was identical to code already "
                     "queued, discarded before it cost a test run")
                continue
            seen.add(tree)
            out.append(Mutant(path=path, line=node.lineno, col=node.col_offset,
                              kind="semantic",
                              original=f"{node.name}() as written",
                              mutated=why.strip().rstrip(".") or
                              "a plausible wrong implementation",
                              source=mutated_source))
            kept += 1
    return out


def hook(mutator=None, *, per_function: int = 3,
         max_functions: int | None = None):
    """The callable `engine.run(semantic=...)` expects.

    Bound once per run rather than built per file, so one unreachable endpoint
    is reported per file it affected instead of being rediscovered from scratch,
    and so a test can hand the engine a proposer that never touches a network.
    """
    def proposer(source, path, note):
        return generate_semantic(source, path, mutator=mutator,
                                 per_function=per_function,
                                 max_functions=max_functions, on_skip=note)
    return proposer
