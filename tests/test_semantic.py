"""The model path, exercised against a stub that speaks its protocol.

There is no Nebius key on this machine yet, and without one this entire path
would ship never having executed: the request shape, the response parsing, the
validation that throws away a rewrite which cannot be code, and the behaviour
when the endpoint is simply down would all be unverified code going to a
deadline. Same reasoning, and the same shape of stub, as Hearth's extraction
tests and Aloud's captioner tests.

A stub cannot prove a model writes good mutants. It proves the rest: that this
code asks the right question in the right protocol, that it handles a good answer
correctly, and that it does the documented thing with every kind of bad one. When
credentials arrive, what is left to discover is the quality of the mutants, not
whether the code around them works.

Hermetic. The stub binds port 0 on loopback, so two copies of this suite can run
at once, which is exactly what a mutation tester does to it.
"""
import ast
import json
import os
import shutil
import sys
import tempfile
import textwrap
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mutiny import engine, semantic
from mutiny.execute import Target
from mutiny.semantic import (DEFAULT_MODEL, ModelUnavailable, SemanticMutator,
                             generate_semantic)

STATE = {"reply": None, "status": 200, "raw": None, "req": None, "path": None,
         "headers": None}
_ROOTS = []


class Stub(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        STATE["req"] = json.loads(body)
        # The URL and the credential are half the contract with an
        # OpenAI-compatible endpoint, and a stub that answers any POST proves
        # neither unless it writes down what it was actually sent.
        STATE["path"] = self.path
        STATE["headers"] = {k.lower(): v for k, v in self.headers.items()}
        if STATE["status"] != 200:
            self.send_response(STATE["status"])
            self.end_headers()
            self.wfile.write(b'{"error":"nope"}')
            return
        content = (STATE["raw"] if STATE["raw"] is not None
                   else json.dumps(STATE["reply"]))
        out = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


SRV = HTTPServer(("127.0.0.1", 0), Stub)
threading.Thread(target=SRV.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{SRV.server_port}"

SOURCE = textwrap.dedent('''
    """A module docstring."""


    def median(xs):
        """The middle value."""
        s = sorted(xs)
        n = len(s)
        if n % 2 == 1:
            return s[n // 2]
        return (s[n // 2 - 1] + s[n // 2]) / 2


    class Bag:

        @property
        def total(self):
            return sum(self.items)
''')

# The plausible wrong implementation this exists to produce: it forgets that the
# input may not be sorted, which is right for every sorted input anyone tests
# with and wrong the moment one is not.
WRONG_MEDIAN = textwrap.dedent('''
    def median(xs):
        n = len(xs)
        if n % 2 == 1:
            return xs[n // 2]
        return (xs[n // 2 - 1] + xs[n // 2]) / 2
''')


def configure(**over):
    STATE.update(status=over.get("status", 200), raw=over.get("raw"),
                 req=None, path=None, headers=None)
    if "reply" in over:
        STATE["reply"] = over["reply"]


def mut(**kw):
    return SemanticMutator(base_url=BASE, api_key="test-key",
                           model=kw.pop("model", "stub-nemotron"), **kw)


def skips(collect):
    return lambda where, why: collect.append((where, why))


# --------------------------------------------------------------------- shape

def test_the_request_is_shaped_the_way_the_api_expects():
    configure(reply={"mutants": [{"why": "assumes sorted input",
                                  "code": WRONG_MEDIAN}]})
    generate_semantic(SOURCE, "m.py", mutator=mut(), per_function=2,
                      max_functions=1)
    req = STATE["req"]
    assert STATE["path"] == "/chat/completions", STATE["path"]
    assert STATE["headers"]["authorization"] == "Bearer test-key"
    assert req["model"] == "stub-nemotron"
    assert req["response_format"] == {"type": "json_object"}
    assert req["messages"][0]["role"] == "system"
    # Under the key the API reads it from. A prompt filed anywhere else is a
    # model asked to do this job with no instructions at all.
    assert req["messages"][0]["content"] == semantic.SYSTEM
    user = req["messages"][1]["content"]
    # The function's own source has to arrive. Asking for a wrong version of a
    # function the model was never shown produces confident nonsense.
    assert "def median(xs):" in user, user
    assert "m.py" in user
    assert "2" in user
    print("PASS the request carries the system prompt, the function and the key")


def test_rewrites_are_asked_for_with_some_temperature():
    """Three rewrites at temperature zero are three copies of one rewrite, and
    near-identical mutants cost three full suite runs to learn one thing."""
    configure(reply={"mutants": []})
    generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1)
    assert STATE["req"]["temperature"] > 0, STATE["req"]["temperature"]
    print("PASS rewrites are sampled, not requested at temperature zero")


def test_the_default_model_is_a_nemotron():
    """The default is the intent, visible in the code rather than in a README."""
    assert "nemotron" in DEFAULT_MODEL.lower(), DEFAULT_MODEL
    assert "nebius" in semantic.DEFAULT_BASE_URL.lower(), semantic.DEFAULT_BASE_URL
    print(f"PASS the default model is {DEFAULT_MODEL} on Nebius Token Factory")


# ------------------------------------------------------------------- parsing

def test_a_rewrite_becomes_a_mutant_of_the_same_shape_as_an_ast_one():
    """Downstream must not be able to tell where a mutant came from. Execution,
    judging, confirmation and the report all key off these fields."""
    configure(reply={"mutants": [{"why": "assumes the input is already sorted",
                                  "code": WRONG_MEDIAN}]})
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1)
    assert len(out) == 1, out
    m = out[0]
    assert m.path == "m.py" and m.kind == "semantic"
    assert m.line == SOURCE.splitlines().index("def median(xs):") + 1, m.line
    assert m.col == 0
    assert "median" in m.original and "sorted" in m.mutated
    assert m.id.startswith("m.py:"), m.id
    # The source is the whole module, exactly like an AST mutant, because that
    # is what gets written into the working copy.
    tree = ast.parse(m.source)
    assert "sorted(xs)" not in m.source
    assert any(isinstance(n, ast.ClassDef) and n.name == "Bag"
               for n in tree.body), "the rest of the module was not preserved"
    print("PASS a model rewrite becomes a Mutant indistinguishable from an AST one")


def test_a_method_is_spliced_back_at_its_own_indentation():
    """A model answers at the left margin. Pasting that into a class body is a
    syntax error, not a mutant, and it would cost a suite run to find out."""
    configure(reply={"mutants": [{"why": "counts instead of summing",
                                  "code": "def total(self):\n    "
                                          "return len(self.items)\n"}]})
    out = generate_semantic(SOURCE, "m.py", mutator=mut(),
                            max_functions=None, per_function=1)
    got = [m for m in out if "len(self.items)" in m.source]
    assert got, [m.mutated for m in out]
    body = ast.parse(got[0].source)
    cls = next(n for n in body.body if isinstance(n, ast.ClassDef))
    fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef))
    # And the decorator the model forgot is still there. Losing `@property`
    # changes every call site, so that mutant would be reported as a gap in the
    # tests when it is really a gap in the rewrite.
    assert [d.id for d in fn.decorator_list] == ["property"], ast.dump(fn)
    print("PASS a method is re-indented into its class and keeps its decorator")


def test_markdown_fences_do_not_cost_a_usable_rewrite():
    configure(reply={"mutants": [{"why": "off by one",
                                  "code": "```python\n" + WRONG_MEDIAN + "```"}]})
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1)
    assert len(out) == 1, out
    print("PASS a fenced rewrite is unwrapped rather than thrown away")


# ------------------------------------------------------------------ discards

def test_a_rewrite_that_does_not_parse_is_discarded_not_run():
    """The expensive failure. An unparseable mutant is judged 'errored' after a
    full run of somebody's suite, so it costs a suite run to learn that a model
    returned prose, and it pollutes the errored count while it does it."""
    configure(reply={"mutants": [
        {"why": "prose", "code": "Sure! Here is a wrong version of median."},
        {"why": "good one", "code": WRONG_MEDIAN},
    ]})
    notes = []
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1,
                            on_skip=skips(notes))
    assert len(out) == 1, [m.mutated for m in out]
    assert any("discarded" in why for _, why in notes), notes
    print("PASS a rewrite that cannot be code never reaches the engine")


def test_a_rewrite_identical_to_the_original_is_discarded():
    """It survives every suite ever written, because it is the original. Running
    it costs a suite run and publishing it accuses tests that are working."""
    original = ast.get_source_segment(SOURCE, semantic.functions(SOURCE)[0])
    configure(reply={"mutants": [{"why": "no change at all", "code": original}]})
    notes = []
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1,
                            on_skip=skips(notes))
    assert out == [], [m.mutated for m in out]
    assert any("identical" in why for _, why in notes), notes
    print("PASS a rewrite identical to the original is not a finding")


def test_a_cosmetic_rewrite_is_discarded_too():
    """Compared as a tree, not as text. A rewrite that differs only in comments,
    whitespace or quoting is the same program, and the same non-finding."""
    cosmetic = textwrap.dedent('''
        def median(xs):
            """The middle value."""
            # tidied up a bit
            s = sorted(xs)
            n = len(s)
            if n % 2 == 1:
                return s[n // 2]
            return (s[n // 2 - 1] + s[n // 2]) / 2
    ''')
    configure(reply={"mutants": [{"why": "tidied", "code": cosmetic}]})
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1)
    assert out == [], [m.source for m in out]
    print("PASS a rewrite that only moves whitespace about is not a mutant")


def test_two_identical_rewrites_become_one_mutant():
    configure(reply={"mutants": [{"why": "unsorted", "code": WRONG_MEDIAN},
                                 {"why": "unsorted again", "code": WRONG_MEDIAN}]})
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1)
    assert len(out) == 1, [m.mutated for m in out]
    print("PASS the same rewrite twice costs one suite run, not two")


def test_a_rewrite_of_a_different_function_is_discarded():
    """A drop-in replacement or nothing. Splicing a differently named function
    over this one deletes the original and defines something nothing calls,
    which breaks the module for reasons that have nothing to do with the tests."""
    configure(reply={"mutants": [{"why": "wrong target",
                                  "code": "def mean(xs):\n    return 0\n"}]})
    notes = []
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1,
                            on_skip=skips(notes))
    assert out == [], out
    assert any("instead of" in why for _, why in notes), notes
    print("PASS a rewrite of the wrong function is discarded")


# ------------------------------------------------------------------- failure

def test_an_endpoint_that_is_down_yields_no_mutants_and_says_so():
    """Not an exception, not a fabricated mutant, and not silence. The AST
    mutants are the floor and the run continues on them."""
    configure(status=500, reply={"mutants": []})
    notes = []
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), on_skip=skips(notes))
    assert out == [], out
    assert notes and all("no semantic mutants" in why for _, why in notes), notes
    print("PASS an endpoint that is down costs the semantic mutants, not the run")


def test_an_answer_that_is_not_json_is_not_a_finding():
    configure(status=200, raw="I would rather not.")
    notes = []
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1,
                            on_skip=skips(notes))
    assert out == [], out
    assert any("not JSON" in why for _, why in notes), notes
    print("PASS a model that answers in prose produces no mutants, loudly")


def test_an_answer_missing_the_mutants_list_is_not_a_finding():
    configure(status=200, reply={"result": "ok"})
    notes = []
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1,
                            on_skip=skips(notes))
    assert out == [] and notes
    print("PASS an answer outside the agreed shape yields nothing")


def test_a_refused_connection_is_reported_as_unavailable():
    """Nothing listening at all, which is what a wrong base URL looks like."""
    m = SemanticMutator(base_url="http://127.0.0.1:1", api_key="k", timeout=5)
    try:
        m.propose("def f():\n    pass\n", "m.py", 1)
        raise AssertionError("a dead endpoint was not reported")
    except ModelUnavailable:
        pass
    print("PASS a dead endpoint raises ModelUnavailable, which callers absorb")


def test_with_no_key_there_is_no_mutator_and_no_pretending():
    for k in ("MUTINY_LLM_API_KEY", "MUTINY_LLM_BASE_URL", "MUTINY_LLM_MODEL"):
        os.environ.pop(k, None)
    assert semantic.from_env() is None
    notes = []
    out = generate_semantic(SOURCE, "m.py", on_skip=skips(notes))
    assert out == [] and any("no model configured" in why for _, why in notes)
    print("PASS without a key the semantic path is absent, not faked")


def test_the_environment_configures_it():
    os.environ.update({"MUTINY_LLM_API_KEY": "env-key",
                       "MUTINY_LLM_BASE_URL": BASE,
                       "MUTINY_LLM_MODEL": "env-model"})
    try:
        m = semantic.from_env()
        assert m is not None and m.model == "env-model" and m.base_url == BASE
        configure(reply={"mutants": []})
        generate_semantic(SOURCE, "m.py", mutator=m, max_functions=1)
        assert STATE["headers"]["authorization"] == "Bearer env-key"
    finally:
        for k in ("MUTINY_LLM_API_KEY", "MUTINY_LLM_BASE_URL",
                  "MUTINY_LLM_MODEL"):
            os.environ.pop(k, None)
    print("PASS base URL, key and model all come from the environment")


# -------------------------------------------------------------- end to end

def test_a_semantic_mutant_runs_through_the_engine_like_any_other():
    """The whole point of matching the AST path's shape, proved rather than
    asserted: a model's rewrite is executed, judged and scored by code that was
    never told a model existed.

    The fixture suite checks the median of a list that is already sorted, so a
    rewrite that forgets to sort survives it. That is a real finding of the kind
    no operator swap produces, which is the argument for this file.
    """
    d = tempfile.mkdtemp(prefix="mutiny-sem-")
    _ROOTS.append(d)
    os.makedirs(os.path.join(d, "tests"))
    open(os.path.join(d, "m.py"), "w").write(SOURCE)
    open(os.path.join(d, "tests", "t.py"), "w").write(textwrap.dedent('''
        import sys, os
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from m import median
        assert median([1, 2, 3]) == 2
        assert median([1, 2, 3, 4]) == 2.5
    '''))
    configure(reply={"mutants": [{"why": "assumes the input is already sorted",
                                  "code": WRONG_MEDIAN}]})
    t = Target(root=d, test_command=["python3", "tests/t.py"], timeout=60)
    r = engine.run(t, workers=1, limit_per_file=0,
                   semantic=semantic.hook(mut(), per_function=1,
                                          max_functions=1))
    kinds = [v.mutant.kind for v in r.verdicts]
    assert kinds == ["semantic"], kinds
    assert r.verdicts[0].outcome == "survived", r.verdicts[0].detail
    assert r.score == 0.0 and not r.flaky
    print("PASS a model's mutant is executed, judged and scored by the same "
          "pipeline as an operator swap, and this one is a real survivor")


def test_a_proposer_that_throws_does_not_take_the_run_with_it():
    d = tempfile.mkdtemp(prefix="mutiny-sem-")
    _ROOTS.append(d)
    os.makedirs(os.path.join(d, "tests"))
    open(os.path.join(d, "m.py"), "w").write("def f():\n    return 1\n")
    open(os.path.join(d, "tests", "t.py"), "w").write("assert True\n")

    def broken(source, path, note):
        raise RuntimeError("the proposer exploded")

    t = Target(root=d, test_command=["python3", "tests/t.py"], timeout=60)
    r = engine.run(t, workers=1, semantic=broken)
    assert any("the proposer exploded" in why for _, why in r.skipped), r.skipped
    assert r.verdicts, "the AST mutants were lost with it"
    print("PASS a broken proposer costs the semantic mutants and is recorded")


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    try:
        for fn in fns:
            fn()
    finally:
        for d in _ROOTS:
            shutil.rmtree(d, ignore_errors=True)
    print(f"\nall green ({len(fns)} tests)")
