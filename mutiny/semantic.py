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

Failure is also bounded. A rate limit is retried, because one call per function
as fast as files can be read is exactly the traffic that earns one and losing a
whole repo's semantic mutants to a queue a second long would be absurd. A
rejected key or a URL nobody is listening at is not retried and, after a few of
them in a row, is not asked again at all: rediscovering the same dead endpoint
once per function is how a run spends five hours to produce the same report it
would have produced in one.

Configuration is environment only. The default is Gemma 4 on your own machine
through Ollama, on CPU, because a tool that reads your source should not need to
send it anywhere: `MUTINY_LLM_BASE_URL` points it at any other OpenAI-compatible
endpoint (llama.cpp, vLLM, Vertex AI, Nebius Token Factory) and
`MUTINY_LLM_MODEL` picks the model.
"""
import ast
import http.client
import json
import os
import textwrap
import time
import urllib.error
import urllib.request

from .mutate import Mutant

# Everything here speaks the OpenAI chat-completions protocol, so the same code
# reaches a local Ollama or llama.cpp server, a self-hosted vLLM, Vertex AI's
# OpenAI-compatible endpoint, or a hosted API. The default is Gemma 4 E2B under
# Ollama on the machine running the suite: small enough for a CPU, and private
# by construction. Pointing it somewhere else is one environment variable, and
# pointing it nowhere leaves the AST mutants, which is the whole tool minus this
# file.
DEFAULT_BASE_URL = "http://localhost:11434/v1"
DEFAULT_MODEL = "gemma4:e2b"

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


class ChatEndpoint:
    """One OpenAI-compatible chat endpoint, and how it fails in the real world.

    Shared by the two things in this project that talk to a model: the mutator
    below, which proposes wrong implementations, and the repair agent in
    `repair.py`, which writes the test that catches one. Both want the same
    transport and the same failure policy, and neither should have its own.

    Three things here exist because of how this fails in the real world rather
    than how it works when it works.

    `retries` applies only to the two answers that mean "come back in a moment",
    429 and 5xx. A refused connection is a wrong base URL and a timeout is a
    model too slow for the budget, and retrying either buys nothing while
    spending the run's time once per function in the repo.

    `give_up_after` is the other half of the same thought. The client is bound
    once per run, so a rejected key or an endpoint that is not there would
    otherwise be rediscovered once per function: a repo with two hundred
    functions and a ninety second timeout waits five hours to learn the same
    thing two hundred times. After this many transport failures in a row it
    stops asking, and says why.

    `sleep` is injectable so a test can prove the backoff honours `Retry-After`
    without waiting out a real one.
    """

    def __init__(self, base_url: str, api_key: str, model: str = DEFAULT_MODEL,
                 timeout: float = 90.0, temperature: float = 0.8,
                 retries: int = 2, give_up_after: int = 3,
                 max_backoff: float = 20.0, sleep=time.sleep):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        # Not zero, unlike every other model call in this project. Three
        # rewrites of one function at temperature zero are three near-identical
        # rewrites, and near-identical mutants cost three suite runs to learn
        # one thing.
        self.temperature = temperature
        self.retries = retries
        self.give_up_after = give_up_after
        self.max_backoff = max_backoff
        self.sleep = sleep
        self._consecutive = 0
        self._dead = None

    @property
    def unavailable(self) -> str | None:
        """Why this mutator has stopped asking, or None while it is still
        worth asking. The caller uses it to abandon a file's remaining
        functions in one note instead of one note each."""
        return self._dead

    def _fail(self, reason: str):
        """Record a transport failure and raise it.

        Counted, because the interesting question is not whether one call
        failed but whether the endpoint is there at all. A success resets the
        count, so an endpoint that is merely busy never trips the breaker.
        """
        self._consecutive += 1
        if self._consecutive >= self.give_up_after and self._dead is None:
            self._dead = reason
        raise ModelUnavailable(reason)

    def _post(self, payload: dict) -> dict:
        """One request, with backoff on the answers that invite one."""
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json"},
            method="POST")
        wait = 1.0
        for attempt in range(max(0, self.retries) + 1):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    body = json.loads(r.read().decode("utf-8"))
                self._consecutive = 0
                return body
            except urllib.error.HTTPError as e:
                # 429 is not an error in the sense the rest of this file means
                # it. It is the endpoint asking to be asked again, and a
                # mutation run is exactly the shape of traffic that earns one:
                # one call per function, as fast as the files can be read.
                # Treating it as "the model is down" would throw away every
                # semantic mutant in a repo over a queue that was a second long.
                retryable = e.code == 429 or e.code >= 500
                if retryable and attempt < self.retries:
                    self.sleep(self._backoff(e.headers, wait))
                    wait *= 2
                    continue
                self._fail(f"HTTP {e.code} {e.reason}"
                           + (", rate limited and still rate limited after "
                              f"{self.retries} retries" if e.code == 429 else ""))
            except (urllib.error.URLError, OSError, http.client.HTTPException,
                    ValueError) as e:
                # `HTTPException` covers a body that stops halfway, which is
                # what a dropped connection mid-answer looks like and which
                # used to escape this file entirely.
                self._fail(f"{type(e).__name__}: {e}")
        raise AssertionError("unreachable")            # pragma: no cover

    def _backoff(self, headers, fallback: float) -> float:
        """How long to wait, preferring what the endpoint asked for.

        Capped, because `Retry-After` can legitimately be minutes and a
        mutation run would rather have no semantic mutants for one function
        than stall every remaining file behind one queue.
        """
        raw = headers.get("Retry-After") if headers else None
        try:
            asked = float(raw)
        except (TypeError, ValueError):
            asked = fallback
        return max(0.0, min(asked, self.max_backoff))

    def chat(self, messages: list, *, json_mode: bool = False,
             temperature: float | None = None, max_tokens: int | None = None,
             extra: dict | None = None) -> str:
        """Send one conversation, return the text of the answer.

        The same refusal and empty-answer handling as the mutator: an answer
        with no content is the endpoint failing to answer, not an answer.
        """
        if self._dead is not None:
            raise ModelUnavailable(
                f"not asking again this run, the endpoint failed "
                f"{self.give_up_after} times in a row ({self._dead})")
        payload = {"model": self.model,
                   "temperature": self.temperature if temperature is None
                   else temperature,
                   "messages": messages}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if max_tokens:
            payload["max_tokens"] = max_tokens
        payload.update(extra or {})
        body = self._post(payload)
        self.last_usage = body.get("usage") if isinstance(body, dict) else None
        try:
            message = body["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as e:
            self._fail(f"answer was not in the protocol: {e}")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise ModelUnavailable(
                "the answer carried no content, which is a refusal or a reply "
                "that was all reasoning and no answer")
        return content


class SemanticMutator(ChatEndpoint):
    """One call per function: the plausible wrong implementations of it."""

    def propose(self, code: str, path: str, count: int) -> list:
        """Ask for `count` wrong versions. Returns [{"why", "code"}, ...]."""
        if self._dead is not None:
            raise ModelUnavailable(
                f"not asking again this run, the endpoint failed "
                f"{self.give_up_after} times in a row ({self._dead})")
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
        body = self._post(payload)
        try:
            message = body["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as e:
            self._fail(f"answer was not in the protocol: {e}")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            # A refusal comes back as an empty string, and a reasoning model
            # that spends its whole budget thinking comes back with `content`
            # null and the thinking somewhere else. Both used to reach `.strip()`
            # on None and take the file's semantic mutants out of the run with
            # an AttributeError nothing catches.
            raise ModelUnavailable(
                "the answer carried no content, which is a refusal or a reply "
                "that was all reasoning and no answer")
        try:
            data = _extract_json(content)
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


def _extract_json(content: str) -> dict:
    """The object the model meant, allowing for how models actually answer.

    JSON mode is asked for and most endpoints honour it, but reasoning models
    (Gemma 4 with thinking on, Nemotron, Qwen) are another matter: left to itself it writes its thinking first, in a
    `<think>` block, and the object after it. Parsing the whole string then
    fails on the first `<` and every semantic mutant in the file is lost to
    punctuation that was never part of the answer.

    This is extraction and not repair. Nothing is invented and nothing is
    patched up: if there is no object in there the caller is told so, and the
    file goes through on its AST mutants.
    """
    t = _strip_fence(content)
    if t.startswith("<think>"):
        t = t.split("</think>", 1)[-1].strip() if "</think>" in t else t
    try:
        return json.loads(t)
    except ValueError:
        pass
    # Scanned rather than sliced from the first brace to the last. Thinking
    # that mentions a brace, or a trailing word after the object, defeats a
    # slice, and both are ordinary things for a model to write.
    dec = json.JSONDecoder()
    for i, ch in enumerate(t):
        if ch != "{":
            continue
        try:
            obj, _ = dec.raw_decode(t[i:])
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    raise ValueError("no JSON object anywhere in the answer")


def endpoint_settings() -> dict | None:
    """Where the model is, from the environment, or None when nowhere.

    A key alone means a hosted endpoint at the default URL. A base URL alone
    means a local server, which wants no key: Ollama and llama.cpp accept any
    bearer token, so "local" is sent rather than nothing.
    """
    key = os.getenv("MUTINY_LLM_API_KEY")
    base = os.getenv("MUTINY_LLM_BASE_URL")
    if not key and not base:
        return None
    return {"base_url": base or DEFAULT_BASE_URL,
            "api_key": key or "local",
            "model": os.getenv("MUTINY_LLM_MODEL", DEFAULT_MODEL)}


def from_env() -> SemanticMutator | None:
    """A mutator, or None when no model is configured.

    None is not a failure. Without a model this tool still does everything it
    claims except this file, and returning a mutator that quietly produces
    nothing would make a run look complete when a third of it never happened.
    """
    cfg = endpoint_settings()
    return SemanticMutator(**cfg) if cfg else None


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
            if getattr(mutator, "unavailable", None):
                # The endpoint has failed enough times in a row that the rest of
                # this file would be the same wait for the same answer. Said
                # once and abandoned, rather than repeated per function until
                # the timeout budget is spent on a URL nobody is listening at.
                note(path, "the rest of this file was not offered to the model, "
                           f"because {mutator.unavailable}")
                break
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
