"""What the model endpoint does on its bad days, proved without an account.

`tests/test_semantic.py` points the real code at a stub that behaves, and proves
the protocol, the splice and the validation. This file is the other half: the
answers a real endpoint gives when it is busy, when the key is wrong, when the
model refuses, when it thinks out loud instead of answering, and when the
connection dies halfway through the body.

That half matters more than it looks. Nebius is where this is meant to run, the
default model is a reasoning model, and a mutation run is one request per
function as fast as the files can be read, which is the exact traffic shape that
earns a 429. None of those paths can be exercised without a key, so without a
stub they would ship having never executed once. Two of them used to raise an
exception `semantic.py` does not catch, which took a whole file's semantic
mutants out of the run and then reported the smaller run as a complete one.

Hermetic and fast. The stub binds port 0 on loopback so parallel copies of this
suite cannot collide, the backoff clock is injected rather than waited out, and
the one test that has to wait for something real waits a fraction of a second.
"""
import json
import os
import shutil
import sys
import tempfile
import textwrap
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mutiny import engine, semantic
from mutiny.__main__ import main
from mutiny.execute import Target
from mutiny.semantic import SemanticMutator, generate_semantic

STATE = {"script": [], "calls": 0, "delay": 0.0}
_ROOTS = []


class Stub(BaseHTTPRequestHandler):
    """Answers from a script, one entry per call, the last one repeating.

    A script rather than a single canned reply, because the behaviours worth
    proving are sequences: rate limited then fine, dead then dead then dead.
    """

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        STATE["calls"] += 1
        if STATE["delay"]:
            time.sleep(STATE["delay"])
        script = STATE["script"]
        step = script[min(STATE["calls"] - 1, len(script) - 1)]
        status = step.get("status", 200)

        if step.get("truncate"):
            # A body that promises more than it delivers, which is what a
            # connection dropped mid-answer looks like from the client side.
            self.send_response(200)
            self.send_header("Content-Length", "400")
            self.end_headers()
            self.wfile.write(b'{"choices": [{"mess')
            self.close_connection = True
            return

        if status != 200:
            self.send_response(status)
            if step.get("retry_after") is not None:
                self.send_header("Retry-After", str(step["retry_after"]))
            self.end_headers()
            self.wfile.write(b'{"error": {"message": "nope"}}')
            return

        if "body" in step:
            out = json.dumps(step["body"]).encode()
        else:
            content = step.get("content")
            if content is None and "content" not in step:
                content = json.dumps({"mutants": step.get("mutants", [])})
            out = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass

    def handle_one_request(self):
        # A client that gives up on a slow answer leaves this thread writing
        # into a closed socket. That is the behaviour under test, not a fault.
        try:
            super().handle_one_request()
        except OSError:
            self.close_connection = True


SRV = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
SRV.daemon_threads = True
threading.Thread(target=SRV.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{SRV.server_port}"

SOURCE = textwrap.dedent('''
    def median(xs):
        s = sorted(xs)
        n = len(s)
        if n % 2 == 1:
            return s[n // 2]
        return (s[n // 2 - 1] + s[n // 2]) / 2


    def first(xs):
        return xs[0]


    def last(xs):
        return xs[-1]


    def total(xs):
        return sum(xs)


    def biggest(xs):
        return max(xs)
''')

WRONG_MEDIAN = ("def median(xs):\n"
                "    n = len(xs)\n"
                "    if n % 2 == 1:\n"
                "        return xs[n // 2]\n"
                "    return (xs[n // 2 - 1] + xs[n // 2]) / 2\n")

GOOD_MUTANT = {"why": "assumes the input is already sorted",
               "code": WRONG_MEDIAN}


def script(*steps, delay=0.0):
    STATE.update(script=list(steps) or [{}], calls=0, delay=delay)


class Clock:
    """A stand-in for `time.sleep` that writes down what it was asked for.

    Proving a backoff by waiting for it puts the endpoint's own retry budget
    into the runtime of this suite, which is how a test everybody skips gets
    written.
    """

    def __init__(self):
        self.waits = []

    def __call__(self, seconds):
        self.waits.append(seconds)


def mut(**kw):
    kw.setdefault("timeout", 5.0)
    return SemanticMutator(base_url=kw.pop("base_url", BASE),
                           api_key=kw.pop("api_key", "test-key"),
                           model="stub-nemotron", **kw)


def skips(collect):
    return lambda where, why: collect.append((where, why))


def repo(source, test_body):
    d = tempfile.mkdtemp(prefix=f"mutiny-ep-{os.getpid()}-")
    _ROOTS.append(d)
    os.makedirs(os.path.join(d, "tests"))
    open(os.path.join(d, "m.py"), "w").write(source)
    open(os.path.join(d, "tests", "t.py"), "w").write(test_body)
    return Target(root=d, test_command=["python3", "tests/t.py"], timeout=60)


# ---------------------------------------------------------------- rate limits

def test_a_rate_limit_costs_a_moment_rather_than_the_whole_run():
    """A 429 is the endpoint asking to be asked again, not a model that is
    down. Treating it as down would throw away every semantic mutant in a repo
    over a queue that was one second long, and the report would show a smaller
    run as if it were a complete one."""
    script({"status": 429, "retry_after": 2}, {"mutants": [GOOD_MUTANT]})
    clock = Clock()
    out = generate_semantic(SOURCE, "m.py", mutator=mut(sleep=clock),
                            max_functions=1)
    assert len(out) == 1, out
    assert STATE["calls"] == 2, STATE["calls"]
    assert clock.waits == [2.0], clock.waits
    print("PASS a rate limit is waited out and the mutant still arrives")


def test_the_wait_is_the_one_the_endpoint_asked_for_but_not_longer_than_the_cap():
    """Retry-After is legitimately minutes on a busy endpoint. Obeying it
    literally stalls every remaining file in the repo behind one queue, and
    ignoring it hammers an endpoint that has just said not to."""
    script({"status": 429, "retry_after": 600}, {"mutants": []})
    clock = Clock()
    generate_semantic(SOURCE, "m.py", mutator=mut(sleep=clock, max_backoff=20.0),
                      max_functions=1)
    assert clock.waits == [20.0], clock.waits
    print("PASS the backoff honours Retry-After up to a cap and no further")


def test_a_rate_limit_with_no_header_still_backs_off():
    """Not every endpoint sends Retry-After. Retrying immediately is the same
    request that was just refused, and three of those look like an attack."""
    script({"status": 429}, {"status": 429}, {"mutants": [GOOD_MUTANT]})
    clock = Clock()
    out = generate_semantic(SOURCE, "m.py", mutator=mut(sleep=clock),
                            max_functions=1)
    assert len(out) == 1, out
    assert clock.waits == [1.0, 2.0], clock.waits
    print("PASS a rate limit with no header backs off, and the backoff grows")


def test_a_rate_limit_that_never_clears_yields_no_mutants_and_says_which():
    """The failure has to name itself. "no semantic mutants" over a rate limit
    reads as a broken tool, and the fix is a smaller --workers or a wait, which
    nobody tries unless the report says 429."""
    script({"status": 429, "retry_after": 0})
    notes = []
    m = mut(sleep=Clock())
    out = generate_semantic(SOURCE, "m.py", mutator=m, max_functions=1,
                            on_skip=skips(notes))
    assert out == [], out
    assert any("429" in why for _, why in notes), notes
    # Asked once, then the two retries it is allowed, and not once more.
    assert STATE["calls"] == 3, STATE["calls"]
    print("PASS a rate limit that never clears is reported as a rate limit")


def test_a_server_error_is_retried_and_a_client_error_is_not():
    """A 500 is the endpoint having a bad second and a 4xx is the request being
    wrong, and the two deserve opposite treatment. Retrying a 400 spends the
    run's time proving what the first answer said, and giving up on a 500 loses
    a file's mutants to a blip. The boundary is the whole rule, so it is pinned
    at the boundary rather than in the middle."""
    script({"status": 503}, {"status": 500}, {"mutants": [GOOD_MUTANT]})
    clock = Clock()
    out = generate_semantic(SOURCE, "m.py", mutator=mut(sleep=clock),
                            max_functions=1)
    assert len(out) == 1, out
    assert STATE["calls"] == 3, STATE["calls"]

    script({"status": 404})
    generate_semantic(SOURCE, "m.py", mutator=mut(sleep=clock), max_functions=1)
    assert STATE["calls"] == 1, STATE["calls"]
    print("PASS a 5xx is waited out, a 4xx is taken at its word")


def test_retries_can_be_switched_off():
    """The knob exists for a run that would rather lose a function's mutants
    than wait, and a floor that quietly still retries is a budget nobody set."""
    script({"status": 429, "retry_after": 0})
    clock = Clock()
    generate_semantic(SOURCE, "m.py", mutator=mut(sleep=clock, retries=0),
                      max_functions=1)
    assert STATE["calls"] == 1, STATE["calls"]
    assert clock.waits == [], clock.waits
    print("PASS retries=0 asks once and waits for nothing")


# ------------------------------------------------------------------ giving up

def test_a_rejected_key_is_not_retried():
    """401 will be 401 again in one second. Retrying it spends the run's time
    proving what the first answer already said."""
    script({"status": 401})
    clock = Clock()
    notes = []
    generate_semantic(SOURCE, "m.py", mutator=mut(sleep=clock), max_functions=1,
                      on_skip=skips(notes))
    assert STATE["calls"] == 1, STATE["calls"]
    assert clock.waits == [], clock.waits
    assert any("401" in why for _, why in notes), notes
    print("PASS a rejected key is reported once, not retried three times")


def test_a_dead_endpoint_is_discovered_once_and_not_once_per_function():
    """The expensive failure, and the one a judge would actually hit. The
    mutator is bound once per run, so a wrong base URL used to be rediscovered
    once per function: a repo of two hundred functions with a ninety second
    timeout waits five hours to produce the report it would have produced in
    one, and every one of those waits is a full timeout."""
    script({"status": 401})
    notes = []
    m = mut(give_up_after=3)
    out = generate_semantic(SOURCE, "m.py", mutator=m, on_skip=skips(notes))
    assert out == [], out
    assert len(semantic.functions(SOURCE)) == 5, "the fixture needs spare functions"
    assert STATE["calls"] == 3, STATE["calls"]
    assert m.unavailable, "the endpoint was never written off"
    assert any("the rest of this file was not offered" in why
               for _, why in notes), notes
    print("PASS a dead endpoint is asked three times, not once per function")


def test_an_endpoint_that_recovers_is_not_written_off():
    """The breaker asks whether the endpoint is there, not whether calls fail.
    Counting failures without resetting on a success would abandon the model
    part way through a repo because three functions in a row were unlucky."""
    script({"status": 401}, {"status": 401}, {"mutants": [GOOD_MUTANT]},
           {"status": 401}, {"status": 401}, {"mutants": []})
    m = mut(give_up_after=3)
    generate_semantic(SOURCE, "m.py", mutator=m)
    assert m.unavailable is None, m.unavailable
    assert STATE["calls"] == 5, STATE["calls"]
    print("PASS a success resets the count, so a busy endpoint is not written off")


# --------------------------------------------------------- answers that are not

def test_a_reply_that_is_all_reasoning_and_no_answer_is_not_a_crash():
    """The default model is a reasoning model, and one that spends its budget
    thinking returns `content` null with the thinking filed elsewhere. That
    reached `.strip()` on None and raised an AttributeError this module does not
    catch, so the exception left `generate_semantic` entirely and took every
    remaining function in the file with it, in a run that still printed a score."""
    script({"content": None})
    notes = []
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1,
                            on_skip=skips(notes))
    assert out == [], out
    assert any("no content" in why for _, why in notes), notes
    print("PASS a reasoning-only reply costs one function, not the file")


def test_a_refusal_is_not_a_crash_either():
    """An empty string is what a refusal looks like on this protocol."""
    script({"content": ""})
    notes = []
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1,
                            on_skip=skips(notes))
    assert out == [] and notes
    print("PASS a refusal produces no mutants and no traceback")


def test_a_model_that_thinks_out_loud_still_produces_its_mutants():
    """JSON mode is asked for, and a reasoning model still writes a <think>
    block in front of the object. Parsing the whole string fails on the first
    `<`, so every semantic mutant in the file would be lost to punctuation that
    was never part of the answer."""
    script({"content": "<think>The median sorts first. A tired engineer would "
                       "forget.</think>\n"
                       + json.dumps({"mutants": [GOOD_MUTANT]})})
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1)
    assert len(out) == 1, out
    assert "sorted(xs)" not in out[0].source
    print("PASS a reasoning preamble is stepped over rather than fatal")


def test_the_answer_wins_over_the_model_thinking_about_the_answer():
    """The reason the thinking is cut off rather than merely scanned past.

    A model that reasons out loud drafts its answer inside the `<think>` block,
    so the first object in the reply is a sketch: the wrong mutant, half a
    mutant, or an empty list the model then changed its mind about. Taking the
    first object that parses would publish the draft and discard the answer, and
    nothing about the result would look wrong.
    """
    decoy = json.dumps({"mutants": [{"why": "draft", "code": "def median(xs):\n"
                                                             "    return 0\n"}]})
    script({"content": f"<think>Maybe {decoy} no, better:</think>\n"
                       + json.dumps({"mutants": [GOOD_MUTANT]})})
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1)
    assert len(out) == 1, out
    assert "return 0" not in out[0].source, out[0].source
    assert out[0].mutated == "assumes the input is already sorted", out[0].mutated
    print("PASS the answer after the thinking wins over the draft inside it")


def test_an_object_with_a_word_after_it_is_still_read():
    """Scanned rather than sliced between the first and last brace. A model that
    signs off after the object, or mentions a brace while thinking, defeats a
    slice, and both are ordinary things for a model to write."""
    script({"content": 'Here you go {not json} ' + json.dumps({"mutants": [GOOD_MUTANT]})
                       + ' hope that helps'})
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1)
    assert len(out) == 1, out
    print("PASS the object is found in an answer that is not only the object")


def test_prose_with_no_object_in_it_is_still_no_finding():
    """The other side of the extraction above. Reaching into an answer for an
    object must not turn into inventing one, because a fabricated mutant is
    published as a hole in tests that are doing their job."""
    script({"content": "I would rather not write wrong code."})
    notes = []
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1,
                            on_skip=skips(notes))
    assert out == [], out
    assert any("not JSON" in why for _, why in notes), notes
    print("PASS an answer with no object in it yields nothing, not a guess")


def test_an_answer_that_stops_halfway_is_not_a_crash():
    """A body shorter than its Content-Length is a connection dropped mid
    answer, which is ordinary on a long generation. It raises IncompleteRead,
    which is neither an OSError nor a ValueError, so it escaped this module and
    took the file's remaining functions with it."""
    script({"truncate": True})
    notes = []
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1,
                            on_skip=skips(notes))
    assert out == [], out
    assert any("IncompleteRead" in why for _, why in notes), notes
    print("PASS a half delivered answer is absorbed like any other failure")


def test_an_answer_with_no_choices_is_not_a_crash():
    script({"body": {"choices": []}})
    notes = []
    out = generate_semantic(SOURCE, "m.py", mutator=mut(), max_functions=1,
                            on_skip=skips(notes))
    assert out == [] and any("protocol" in why for _, why in notes), notes
    print("PASS an answer with no choices in it is absorbed")


def test_a_slow_endpoint_costs_its_function_and_is_asked_only_once():
    """A timeout is a model too slow for the budget, and it will be too slow
    again. Retrying one spends three timeouts to learn what one said, which on a
    real ninety second budget is four and a half minutes per function."""
    script({"mutants": [GOOD_MUTANT]}, delay=0.6)
    notes = []
    out = generate_semantic(SOURCE, "m.py", mutator=mut(timeout=0.2),
                            max_functions=1, on_skip=skips(notes))
    assert out == [], out
    assert STATE["calls"] == 1, STATE["calls"]
    assert any("no semantic mutants" in why for _, why in notes), notes
    print("PASS a slow endpoint times out once and the run carries on")


# ------------------------------------------------------------------ the score

def test_a_no_op_rewrite_never_reaches_the_score():
    """The worst answer a model can give, because it is not an error. A rewrite
    identical to the original survives every suite ever written by construction,
    and published it accuses tests that are working. Counted, it also drags the
    score down by a mutant that was never a mutant, so the number the report
    prints would be wrong rather than merely incomplete.

    Proved at the score rather than in the list, because the list is where it was
    already filtered and the score is what a reader believes.
    """
    t = repo("def median(xs):\n    return sorted(xs)[len(xs) // 2]\n",
             "import sys, os\n"
             "sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n"
             "from m import median\n"
             "assert median([3, 1, 2]) == 2\n")
    identical = "def median(xs):\n    return sorted(xs)[len(xs) // 2]\n"
    script({"mutants": [{"why": "no change at all", "code": identical},
                        {"why": "prose", "code": "Sure, here you go."},
                        {"why": "forgets to sort",
                         "code": "def median(xs):\n    return xs[len(xs) // 2]\n"}]})
    r = engine.run(t, workers=1, limit_per_file=0,
                   semantic=semantic.hook(mut(), per_function=3))
    assert len(r.verdicts) == 1, [v.mutant.mutated for v in r.verdicts]
    assert r.verdicts[0].outcome == "killed", r.verdicts[0].detail
    assert r.score == 1.0, r.score
    assert len(r.skipped) == 2, r.skipped
    print("PASS a no-op and a non-parsing rewrite are discarded before the score")


def test_a_run_against_a_rate_limited_endpoint_is_still_a_run():
    """End to end, on the day the account is over its quota. The AST mutants are
    the floor and they still have to be executed, judged and scored, and the
    absence of the semantic half has to be in the report rather than in nobody's
    memory."""
    t = repo("def big(n):\n    return n > 10\n",
             "import sys, os\n"
             "sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n"
             "from m import big\n"
             "assert big(11) and not big(10)\n")
    script({"status": 429, "retry_after": 0})
    r = engine.run(t, workers=1, semantic=semantic.hook(mut(sleep=Clock())))
    assert r.verdicts, "the AST mutants were lost with the semantic ones"
    assert all(v.mutant.kind != "semantic" for v in r.verdicts)
    assert any("429" in why for _, why in r.skipped), r.skipped
    # Filed against the function that was lost, not merely the file. A report
    # that says a file is short of mutants without saying where is a line
    # nobody can act on, and the engine keeps the proposer's location for
    # exactly that reason.
    assert any(where.startswith("m.py:") for where, _ in r.skipped), r.skipped
    print("PASS a rate limited run still reports the mutants it could run")


# ---------------------------------------------------------------- the wiring

def test_the_command_line_flag_actually_reaches_the_model():
    """`--semantic` is the whole feature from a user's side, and everything
    between the flag and the request was untested: the environment read, the
    proposer binding, and the decision to run without one. A typo anywhere in
    that chain turns the flag into a no-op that prints a run and mentions no
    model, which looks exactly like a repo the model had nothing to say about.
    """
    import contextlib
    import io

    t = repo("def big(n):\n    return n > 10\n",
             "import sys, os\n"
             "sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n"
             "from m import big\n"
             "assert big(11)\n")
    script({"mutants": [{"why": "off by one at the boundary",
                         "code": "def big(n):\n    return n >= 10\n"}]})
    keep = {k: os.environ.get(k) for k in
            ("MUTINY_LLM_API_KEY", "MUTINY_LLM_BASE_URL", "MUTINY_LLM_MODEL")}
    os.environ.update({"MUTINY_LLM_API_KEY": "cli-key",
                       "MUTINY_LLM_BASE_URL": BASE,
                       "MUTINY_LLM_MODEL": "stub-nemotron"})
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([t.root, "--test", "python3 tests/t.py", "--semantic",
                         "--workers", "1", "--only", "m.py"])
    finally:
        for k, v in keep.items():
            os.environ.pop(k, None) if v is None else os.environ.update({k: v})
    assert code == 0, code
    assert STATE["calls"] == 1, STATE["calls"]
    # The run says which model it used. A run that quietly used none reports a
    # score for half the mutants it claimed.
    assert "stub-nemotron" in err.getvalue(), err.getvalue()
    assert "off by one at the boundary" in out.getvalue(), out.getvalue()
    print("PASS --semantic reaches the endpoint and its mutant reaches the report")


def test_the_flag_without_a_key_is_refused_out_loud_and_the_run_continues():
    """Silently running the AST mutants alone would report a smaller run as a
    complete one, and the user who asked for semantic mutants would read a score
    that never involved a model."""
    import contextlib
    import io

    t = repo("def big(n):\n    return n > 10\n",
             "import sys, os\n"
             "sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n"
             "from m import big\n"
             "assert big(11)\n")
    keep = os.environ.pop("MUTINY_LLM_API_KEY", None)
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([t.root, "--test", "python3 tests/t.py", "--semantic",
                         "--workers", "1", "--only", "m.py"])
    finally:
        if keep is not None:
            os.environ["MUTINY_LLM_API_KEY"] = keep
    assert code == 0, code
    assert "MUTINY_LLM_API_KEY" in err.getvalue(), err.getvalue()
    assert "runnable mutants" in out.getvalue(), out.getvalue()
    print("PASS --semantic without a key says so and runs the operator mutants")


def _cli(args, env=None):
    """Run the CLI with a scratch environment, and hand back what it said."""
    import contextlib
    import io

    watched = ("MUTINY_LLM_API_KEY", "MUTINY_LLM_BASE_URL",
               "MUTINY_LLM_MODEL", "DOCKER_HOST")
    keep = {k: os.environ.get(k) for k in watched}
    for k in watched:
        os.environ.pop(k, None)
    os.environ.update(env or {})
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(args)
    finally:
        for k, v in keep.items():
            os.environ.pop(k, None) if v is None else os.environ.update({k: v})
    return code, out.getvalue(), err.getvalue()


def _repo_and_script():
    t = repo("def big(n):\n    return n > 10\n",
             "import sys, os\n"
             "sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n"
             "from m import big\n"
             "assert big(11)\n")
    script({"mutants": [{"why": "off by one at the boundary",
                         "code": "def big(n):\n    return n >= 10\n"}]})
    return t


def test_a_configured_key_is_used_without_being_asked():
    """The model half is what makes this more than an operator swapper, and it
    used to wait behind a flag. Somebody with a key configured, running the
    command in the README, got the lesser tool and a score that read as though
    it covered both halves."""
    t = _repo_and_script()
    code, out, err = _cli([t.root, "--test", "python3 tests/t.py",
                           "--workers", "1", "--only", "m.py", "--no-docker"],
                          env={"MUTINY_LLM_API_KEY": "cli-key",
                               "MUTINY_LLM_BASE_URL": BASE,
                               "MUTINY_LLM_MODEL": "stub-nemotron"})
    assert code == 0, code
    assert STATE["calls"] == 1, "a configured key was ignored"
    assert "stub-nemotron" in err, err
    assert "off by one at the boundary" in out, out
    print("PASS a configured key is used without --semantic being typed")


def test_no_semantic_declines_a_key_that_is_there():
    """The opt-out has to be real. A laptop run that must not spend money or
    leave the machine is a legitimate thing to ask for."""
    t = _repo_and_script()
    before = STATE["calls"]
    code, out, err = _cli([t.root, "--test", "python3 tests/t.py",
                           "--workers", "1", "--only", "m.py",
                           "--no-docker", "--no-semantic"],
                          env={"MUTINY_LLM_API_KEY": "cli-key",
                               "MUTINY_LLM_BASE_URL": BASE,
                               "MUTINY_LLM_MODEL": "stub-nemotron"})
    assert code == 0, code
    assert STATE["calls"] == before, "--no-semantic still called the model"
    assert "runnable mutants" in out, out
    print("PASS --no-semantic declines a key that is present")


def test_every_run_says_where_the_mutants_executed():
    """Containers and local working copies do not produce equally trustworthy
    verdicts, and the difference is invisible in the score. A run that does not
    say which one it got invites the number to be trusted more than it earned."""
    t = _repo_and_script()
    code, out, err = _cli([t.root, "--test", "python3 tests/t.py",
                           "--workers", "1", "--only", "m.py",
                           "--no-semantic"])
    assert code == 0, code
    assert "containers:" in err, err
    print(f"PASS every run says where it executed: {err.strip().splitlines()[0]!r}")


def test_a_remote_daemon_asked_for_is_never_quietly_swapped_for_the_laptop():
    """This is the one that matters for running on rented infrastructure.

    Somebody points this at a machine they are paying for, the connection is
    refused, and the mutants run on the laptop instead. The score comes back,
    nothing says anything, and the thousand-mutant run they were billed for
    never happened. Asking for isolation and silently not getting it is the
    failure this whole executor exists to prevent."""
    t = _repo_and_script()
    code, out, err = _cli([t.root, "--test", "python3 tests/t.py",
                           "--workers", "1", "--only", "m.py", "--no-semantic",
                           "--docker", "--docker-host",
                           "tcp://unreachable.invalid:2375"])
    assert code == 2, f"it fell back instead of refusing (exit {code})"
    assert "unreachable.invalid" in err, err
    assert "runnable mutants" not in out, "it ran anyway"
    print("PASS a remote daemon that is not there is refused, not swapped out")


def test_the_remote_host_reaches_the_docker_calls():
    """`--docker-host` is worth nothing if it does not reach the subprocesses,
    and it would look identical from the outside: a local run, reported as
    though it had happened on the rented machine."""
    from mutiny import container

    keep = os.environ.pop("DOCKER_HOST", None)
    try:
        os.environ["DOCKER_HOST"] = "tcp://unreachable.invalid:2375"
        assert container.docker_available() is False, \
            "an unreachable host reported a daemon"
    finally:
        os.environ.pop("DOCKER_HOST", None)
        if keep is not None:
            os.environ["DOCKER_HOST"] = keep
    print("PASS the remote host reaches the docker calls")


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    try:
        for fn in fns:
            fn()
    finally:
        for d in _ROOTS:
            shutil.rmtree(d, ignore_errors=True)
    print(f"\nall green ({len(fns)} tests)")
