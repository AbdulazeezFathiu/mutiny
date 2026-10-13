"""The fast half of the suite: everything that can be checked without a suite.

`test_correctness.py` is the unimpeachable one. It computes ground truth by
running a real test suite in a fresh copy of a real repo, once per mutant, which
is why it takes tens of seconds and why it cannot be the only suite here. Mutiny
was pointed at itself, and every one of the three hundred mutants of its own
source cost a full run of that file. At that price you check the verdicts and
nothing else.

So this file covers the parts that are pure: the AST transformations, the
classification in `judge`, the scoring in `Report`, and the engine's
orchestration driven by a fake executor that runs no tests at all. It is
hermetic, it needs no network, it writes only to temp directories it creates,
and it runs in a few seconds rather than tens. That makes it something to run on
every keystroke, and it is what made mutation testing this project against
itself affordable enough to do at all.

It is not a replacement for the slow suite. The slow one proves the verdicts are
right. This one proves everything that produces them behaves as documented.
"""
import ast
import os
import shutil
import sys
import tempfile
import textwrap
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mutiny import engine
from mutiny.execute import LocalExecutor, Run, Target, judge
from mutiny.mutate import count_sites, generate, is_data_module

# One function with a boundary, a boolean operator, arithmetic, a returned value
# and two docstrings. Small enough to reason about every mutant it produces by
# hand, which is the only way these assertions stay honest.
SAMPLE = textwrap.dedent('''
    """Module docstring."""


    def price(qty, unit):
        """A docstring is not behaviour, so breaking one is not a finding."""
        tier = 'retail'
        if qty > 10 and unit >= 5:
            return qty * unit - 1
        return None
''')

# The three vocabularies this tool advertises. Hardcoded rather than read back
# out of `mutate.COMPARE_SWAPS` and `_opname`, because a test that asks the code
# what it does and then checks it did that agrees with any bug it contains.
EXPECTED_COMPARE = {
    ("<", "<="), ("<", ">"), ("<=", "<"), ("<=", ">="),
    (">", ">="), (">", "<"), (">=", ">"), (">=", "<="),
    ("==", "!="), ("!=", "=="), ("is", "is not"), ("is not", "is"),
    ("in", "not in"), ("not in", "in"),
}
EXPECTED_BINOP = {("+", "-"), ("-", "+"), ("*", "/"), ("/", "*"),
                  ("//", "/"), ("%", "*")}
EXPECTED_BOOLOP = {("and", "or"), ("or", "and")}

EVERY_OPERATOR = textwrap.dedent('''
    def each(a, b, c):
        if a < b and a <= c or a > b:
            return 1
        if a >= b and a == c and a != b:
            return 2
        if a is b and a is not c:
            return 3
        if a in b and a not in c:
            return 4
        return a + b - c * a / b // c % a
''')


def _sample_mutants():
    return generate(SAMPLE, "price.py")


# --------------------------------------------------------------------------
# mutate.py: the mutants themselves
# --------------------------------------------------------------------------

def test_docstrings_are_never_broken():
    """Blanking a docstring changes no behaviour, so every one of them would
    survive every suite ever written. On a well commented file they swamp the
    real findings and drag the score down for nothing, which is how you get a
    29% that means nothing. The exclusion works by reading each scope's `body`,
    so this is also the guard on that lookup: if it stops finding docstrings,
    they all come back as mutants and the report fills up with noise."""
    wanted = ["Module docstring.",
              "A docstring is not behaviour, so breaking one is not a finding."]
    for m in _sample_mutants():
        tree = ast.parse(m.source)
        got = [ast.get_docstring(n) for n in ast.walk(tree)
               if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))]
        for text in wanted:
            assert text in got, f"{m.describe()} damaged a docstring: {got}"
    print(f"PASS no mutant touches a docstring ({len(_sample_mutants())} checked)")


def test_every_mutant_reports_the_change_it_actually_made():
    """A mutant whose description does not match its source is the worst thing
    this tool can emit. The report is a list of changes we claim your tests
    would wave through, and someone will read `line 41 > to >=` and go looking.
    If the source we ran said something else, we sent them to the wrong place
    and the finding is a lie. So: exactly one line differs from the original,
    it is the line we named, and it contains what we said we changed it to."""
    original = ast.unparse(ast.parse(SAMPLE)).splitlines()
    for m in _sample_mutants():
        mutated = m.source.splitlines()
        assert len(mutated) == len(original), m.describe()
        differing = [i for i in range(len(original))
                     if original[i] != mutated[i]]
        assert len(differing) == 1, (
            f"{m.describe()} changed {len(differing)} lines, not one")
        i = differing[0]

        # The line number in the report points into the file the user wrote,
        # not into our unparsed copy, so check it against the real source.
        reported = SAMPLE.splitlines()[m.line - 1]
        assert original[i].strip() in reported.strip(), (
            f"{m.describe()} names line {m.line}, which reads {reported!r}, "
            f"but the change landed on {original[i]!r}")

        if m.kind == "return":
            assert mutated[i].strip() == "return None", m.describe()
            assert original[i].strip() != "return None", (
                f"{m.describe()} replaced None with None, which no test can "
                "ever kill")
            # There is no operator to quote here, so the description is the
            # only record of what happened to that line.
            assert m.original and m.mutated == "None", m
        else:
            # Both halves have to say something. An empty one passes an `in`
            # check against any line at all, so a description that has quietly
            # lost what it changed would otherwise look correct here.
            assert m.original and m.mutated, m
            assert m.mutated in mutated[i], (
                f"{m.describe()} claims {m.mutated!r} but the line reads "
                f"{mutated[i]!r}")
            assert m.original in original[i], (
                f"{m.describe()} claims it changed {m.original!r} but the "
                f"original line reads {original[i]!r}")

        # The kinds are the vocabulary the report is grouped and filtered by,
        # so an unnamed one puts a finding in a bucket nobody looks in.
        assert m.kind in ("compare", "binop", "boolop", "constant", "return"), m

        # `changed > >=` is not a sentence, and with operators on both sides it
        # is not even unambiguous. The report is read by a person deciding
        # whether to go and look at that line.
        assert m.describe().startswith(f"price.py:{m.line} "), m.describe()
        assert f"changed {m.original} to {m.mutated}" in m.describe(), m.describe()
    print("PASS every mutant's description matches the source that was run")


def test_every_operator_the_tool_claims_is_offered_and_named_correctly():
    """The swap tables are the entire promise of the operator half of this tool.
    If `%` is never mutated, every modulo in your codebase is unexamined and the
    score says nothing about it, silently. And if the symbols are wrong, the
    finding points at a change that was never made: the report says `< to <=`
    while the code that ran said something else, which sends someone to the
    wrong line of their own file.

    The expected symbols are written out here rather than read back from the
    tool, because a test that asks the code what it does and then checks it did
    that will agree with any bug the code contains."""
    by_kind = {"compare": set(), "binop": set(), "boolop": set()}
    for m in generate(EVERY_OPERATOR, "each.py"):
        if m.kind in by_kind:
            assert m.original and m.mutated, m
            by_kind[m.kind].add((m.original, m.mutated))
            line = m.source.splitlines()[m.line - 2]   # the module starts blank
            assert m.mutated in line, (
                f"{m.describe()} but the line reads {line!r}")
    missing = ((EXPECTED_COMPARE - by_kind["compare"])
               | (EXPECTED_BINOP - by_kind["binop"])
               | (EXPECTED_BOOLOP - by_kind["boolop"]))
    assert not missing, f"operators never offered or misnamed: {sorted(missing)}"
    print(f"PASS all {len(EXPECTED_COMPARE) + len(EXPECTED_BINOP) + len(EXPECTED_BOOLOP)} "
          "operator swaps are offered under the right names")


def test_no_two_mutants_share_an_identity():
    """Two mutants with the same id are two findings reported as one, and the
    same change counted twice in the score. Both happen here without care.
    Emitting the same mutant twice was real: the candidates for the constant 1
    are 2, 0 and 0, so every literal 1 in a file produced a duplicate. And ids
    without a column collide whenever one line holds two identical sites, which
    `p.stdout[-4000:], p.stderr[-4000:]` in this project's own executor does."""
    ids = [m.id for m in _sample_mutants()]
    assert len(ids) == len(set(ids)), (
        "duplicate ids: "
        + str(sorted({i for i in ids if ids.count(i) > 1})))

    two_sites_one_line = generate("x = a[-4000:] + b[-4000:]\n", "x.py")
    ids = [m.id for m in two_sites_one_line]
    assert len(ids) == len(set(ids)), (
        "two distinct sites on one line collided: " + str(ids))

    sources = [m.source for m in _sample_mutants()]
    assert len(sources) == len(set(sources)), "the same mutant was emitted twice"

    # An id is not just unique, it locates the mutant. It is the key a cached
    # or precomputed verdict is looked up by, and it is what a person pastes
    # into a search to find the line being talked about, so the position and
    # the change both have to survive into it intact.
    for m in _sample_mutants():
        where, line, col, rest = m.id.split(":", 3)
        assert (where, int(line), int(col)) == (m.path, m.line, m.col), m.id
        assert rest == f"{m.kind}:{m.original}->{m.mutated}", m.id
    # Including when the caller did not say which file it was: an id that opens
    # with an empty path is an identity nobody can look up.
    assert all(m.path for m in generate("x = 1\n")), "a mutant with no file"
    print(f"PASS every mutant is distinct in id and in source ({len(ids)} ids)")


def test_generate_offers_exactly_the_sites_it_counted():
    """`count_sites` is what the engine would use to plan a run and to show a
    total. If it disagrees with what `generate` emits, progress is wrong and a
    budgeted run silently drops mutants off the end."""
    assert count_sites(SAMPLE) == len(_sample_mutants())
    assert len(generate(SAMPLE, "price.py", limit=3)) == 3
    assert len(generate(SAMPLE, "price.py", limit=10_000)) == count_sites(SAMPLE)
    print(f"PASS generate emits exactly the {count_sites(SAMPLE)} sites counted, "
          "and honours a limit")


def test_a_return_of_none_is_not_mutated_into_itself():
    """`return None` mutated to `return None` is a mutant no test can ever kill,
    because it is not a change. Emitting it manufactures a permanent survivor:
    a finding that tells the user to go and write a test for nothing."""
    for m in generate("def f():\n    return None\n", "f.py"):
        assert m.kind != "return", m.describe()
    assert any(m.kind == "return"
               for m in generate("def f():\n    return 7\n", "f.py")), \
        "a returned value should still be droppable"
    print("PASS returning None is not offered as a mutation of itself")


def test_boundaries_are_offered_for_every_number():
    """Off by one is the error this catches and the reason constants are
    mutated at all. A test that samples the middle of a range never notices the
    edge moving, so both neighbours and zero have to be tried."""
    numbers = generate("x = 10\n", "x.py")
    assert {m.mutated for m in numbers} == {"11", "9", "0"}, numbers
    flags = generate("x = True\n", "x.py")
    assert {m.mutated for m in flags} == {"False"}, flags
    # Both are the same kind, and the kind is what the report groups by, so a
    # flipped boolean that lands in an unnamed bucket is a finding nobody sees.
    for m in numbers + flags:
        assert m.kind == "constant", m
        assert m.original and m.mutated, m
    print("PASS numbers are mutated to both neighbours and to zero")


def test_a_mutant_never_drags_its_whole_file_into_a_repr():
    """Every mutant carries a full copy of the mutated file. That field is kept
    out of the repr on purpose: a report, a log line or a traceback that prints
    a list of mutants would otherwise dump the entire source of the project
    several hundred times."""
    m = _sample_mutants()[0]
    assert "def price" not in repr(m), repr(m)[:200]
    assert m.source, "the source itself must still be there"
    print("PASS a mutant's repr is a description, not a copy of the file")


def test_a_module_that_is_only_data_is_recognised_as_data():
    """The half of this check nothing was exercising.

    A file with no callable in it is a table, and mutating one asks whether the
    tests cover every value in a lookup table. wcwidth ships generated Unicode
    tables and they produced 22,918 of its 25,849 mutants: a three hour run to
    report that nobody tests every codepoint in the East Asian Width database.

    Only the false answer was pinned, which is the answer the check gives when
    it does nothing at all. Returning something falsy here is silent, costs
    hours, and buries the mutants that were worth reading under thousands that
    were not.
    """
    assert is_data_module("WIDTHS = {'a': 1}\nNAMES = ['x', 'y']\n") is True
    assert is_data_module("X = 1\n") is True
    assert is_data_module("def f():\n    return 1\n") is False
    assert is_data_module("class C:\n    pass\n") is False
    # Broken source is not data, because it is not anything: the caller parses it
    # next and reports the syntax error, which is more use than silence.
    assert is_data_module("def (\n") is False
    print("PASS a module with no callable in it is data, and one with a callable is not")


def test_constants_inside_an_annotation_are_never_mutated():
    """Annotations are not executed, so a mutation inside one cannot change
    behaviour and survives every suite ever written. Against python-slugify,
    nine of twenty four survivors were strings inside `Literal[...]`, dragging a
    93% score to 89% and, worse, sitting in the report next to the real
    findings: a reader who checks two survivors and finds both meaningless stops
    reading the rest.

    Every form is covered here because they are found by different code and only
    one of them had a test: an annotated assignment, a parameter, a return type
    and a bare alias.
    """
    source = textwrap.dedent("""
        from typing import Literal, Optional
        Mode = Literal['fast', 'slow']
        MAX: Literal[10] = 10

        def run(mode: Literal['fast'] = 'fast',
                retries: Optional[3] = None) -> Literal['ok']:
            return 'ok'
    """)
    # By position, because the same literal appears both inside an annotation
    # and beside it, and only one of the two is code.
    sites = {(m.line, m.col, m.original) for m in generate(source, "m.py")
             if m.kind == "constant"}
    assert sites == {
        (4, 19, "10"),        # `MAX: Literal[10] = 10`, the value, not the type
        (6, 32, "'fast'"),    # the default, which the function really returns
        (8, 11, "'ok'"),      # the returned value
    }, sites
    print("PASS constants in annotations, aliases and return types are left alone")


def test_every_alias_the_exclusion_claims_to_cover_is_covered():
    """A list of seven names, of which one was exercised. A name dropped from it
    in a refactor comes back as a file's worth of unkillable survivors, and the
    only symptom is a score that quietly got worse."""
    for name in ("Literal", "Annotated", "Optional", "Union", "Final",
                 "ClassVar", "TypeAlias"):
        source = f"from typing import {name}\nAlias = {name}['keep-me', 7]\n"
        changed = {m.original for m in generate(source, "m.py")}
        assert changed == set(), f"{name}[...] was mutated: {changed}"
    # And the same shape that is not an annotation still is mutated, because the
    # exclusion is meant to be narrow.
    assert {m.original for m in generate("Alias = Lookup['keep-me', 7]\n", "m.py")}
    print("PASS all seven annotation aliases are honoured, and nothing else is")


# --------------------------------------------------------------------------
# execute.py: what a run proves, and what the executor leaves behind
# --------------------------------------------------------------------------

def test_the_test_suite_is_never_itself_mutated():
    """Mutating the tests instead of the source is the failure that would make
    every number this tool prints a fabrication: break an assertion and the
    suite goes green, so the mutant `survives` and we report a hole that is
    really our own doing. `latest_config.py` was being dropped as well, because
    the old check asked whether `test_` appeared anywhere in the path, and
    silently skipping a real source file under-reports what your tests miss."""
    d = tempfile.mkdtemp(prefix="mutiny-sources-")
    try:
        for rel in ["pkg/mod.py", "pkg/latest_config.py", "pkg/test_helper.py",
                    "tests/test_mod.py", "pkg/tests/test_deep.py",
                    "conftest.py", "setup.py", ".venv/lib/x.py", "build/y.py"]:
            p = os.path.join(d, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").write("x = 1\n")
        got = Target(root=d, test_command=["true"]).sources()
        assert got == ["pkg/latest_config.py", "pkg/mod.py"], got
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("PASS tests, fixtures and virtualenvs are excluded, real sources are not")


def test_a_hang_is_a_kill_not_a_survivor():
    """A suite that hangs has not passed. Calling it a survivor invents a hole
    that is not there, and hangs are common under mutation: a mutated loop
    condition is the usual way a suite stops terminating."""
    outcome, why = judge(Run(False, 300.0, -1, timed_out=True))
    assert outcome == "killed", outcome
    assert "hung" in why, why
    # A timeout with a zero return code must still be a kill. The timeout flag
    # decides, not the exit status of a process that never finished.
    assert judge(Run(True, 300.0, 0, timed_out=True))[0] == "killed"
    print("PASS a suite that hangs counts as having failed")


def test_a_mutant_that_never_ran_is_not_a_kill():
    """Three outcomes, three meanings. A passing suite is the finding. A failing
    suite is a kill. A mutant the interpreter refused is neither: the tests were
    never given the chance to notice it, so crediting them would flatter them
    for work they did not do, and counting it against them would punish them for
    the same. It is excluded from the score entirely."""
    assert judge(Run(True, 0.1, 0, stdout="ok"))[0] == "survived"
    assert judge(Run(False, 0.1, 1, stdout="AssertionError: 3 != 4"))[0] == "killed"
    for marker in ("SyntaxError: invalid syntax",
                   "IndentationError: unexpected indent",
                   "ImportError: cannot import name",
                   "ModuleNotFoundError: no module named x",
                   "NameError: name 'x' is not defined"):
        assert judge(Run(False, 0.1, 1, stderr=marker))[0] == "errored", marker
        assert judge(Run(False, 0.1, 1, stdout=marker))[0] == "errored", marker
    # A passing suite stays a finding even when the noise looks alarming. Only a
    # failure is ever inspected for a reason, because a suite that passed ran.
    assert judge(Run(True, 0.1, 0, stdout="SyntaxError in a fixture"))[0] == "survived"
    # And a failure with no recognisable reason is still a failure. Mutants
    # routinely make code raise TypeError at runtime, `return None` followed by
    # arithmetic being the common one, and a suite that stops on that has
    # noticed the breakage. Anything short of a reason to think the mutant
    # never ran is a kill, and the list of those reasons is a closed list.
    assert judge(Run(False, 0.1, 1, stderr="TypeError: unsupported operand"))[0] == "killed"
    assert judge(Run(False, 0.1, 1, stdout="1 failed, 3 passed"))[0] == "killed"
    print("PASS killed, survived and errored are told apart correctly")


def test_a_test_that_did_its_job_is_a_kill_whatever_the_output_says():
    """The three outcomes are told apart by looking for exception names in the
    output, and that reading is too literal on its own. A traceback echoes the
    source line that failed, so a test about import handling, or any assertion
    whose own text mentions one of those names, produced a kill that was filed
    as a mutant that never ran and dropped out of the score entirely.

    This was measured, on this project's own suite: one real kill per module was
    going missing. An assertion failure means a test ran, looked at the result
    and judged it, which is the definition of a kill whatever else is printed
    alongside it."""
    echoed = ("tests/test_loader.py:12: in test_missing_module\n"
              "    with pytest.raises(ImportError):\n"
              "E   AssertionError: DID NOT RAISE\n")
    outcome, why = judge(Run(False, 0.2, 1, stdout=echoed))
    assert outcome == "killed", (outcome, why)
    # And the reverse still holds: an import that genuinely failed, with no test
    # having judged anything, is still not a kill.
    broken = "ImportError: cannot import name 'grade' from 'grade'\n"
    assert judge(Run(False, 0.2, 1, stderr=broken))[0] == "errored"
    print("PASS a suite that failed an assertion counts as a kill, not an error")


def test_every_verdict_says_why():
    """The reason is not decoration. An errored mutant is dropped from the
    score, so the user has to be able to see which of the five reasons it was,
    otherwise a project whose whole suite errors out looks identical to one
    with no mutants at all."""
    assert "ImportError" in judge(Run(False, 0.1, 1, stderr="ImportError: x"))[1]
    assert "SyntaxError" in judge(Run(False, 0.1, 1, stderr="SyntaxError: x"))[1]
    for run in (Run(True, 0.1, 0), Run(False, 0.1, 1), Run(False, 1.0, -1, timed_out=True)):
        assert judge(run)[1].strip(), f"no reason given for {run}"
    print("PASS every verdict comes with the reason it was reached")


def _fixture_repo():
    d = tempfile.mkdtemp(prefix="mutiny-repo-")
    open(os.path.join(d, "calc.py"), "w").write("def add(a, b):\n    return a + b\n")
    return d


def test_a_mutant_is_put_back_even_when_the_run_times_out():
    """A mutant left in the working copy poisons every verdict after it, and
    silently: the next mutant runs against two broken files and whatever it
    tells you is about neither of them. A hang is exactly when a restore is
    most likely to be skipped, so that is the path worth pinning."""
    d = _fixture_repo()
    ex = LocalExecutor(Target(root=d, test_command=["python3", "-c",
                                                    "import time; time.sleep(30)"],
                              timeout=0.5))
    try:
        ex.prepare()
        run = ex.with_mutant("calc.py", "def add(a, b):\n    return a - b\n")
        assert run.timed_out, run
        # A run that was killed must not claim it passed, whatever else reads
        # it, and the duration reported for it has to be the duration.
        assert not run.passed, run
        assert 0 < run.seconds < 30, run.seconds
        left = open(os.path.join(ex.copy, "calc.py")).read()
        assert "a + b" in left, f"the mutant was left behind: {left!r}"
    finally:
        ex.cleanup()
        shutil.rmtree(d, ignore_errors=True)
    print("PASS a mutant is restored even when the suite has to be killed")


def test_cached_bytecode_never_survives_into_the_next_run():
    """Python decides a .pyc is still good from the source's mtime and size, and
    a mutation often changes neither: `> 100` becoming `> 101` is the same
    length and successive writes land inside the filesystem's timestamp
    granularity. The interpreter then runs the previous mutant's compiled code
    and the verdict belongs to a different mutant entirely. This was measured,
    not theorised: two verdicts in twenty were wrong, in both directions."""
    d = _fixture_repo()
    ex = LocalExecutor(Target(root=d, test_command=["python3", "-c", "pass"],
                              timeout=30))
    try:
        ex.prepare()
        stale = os.path.join(ex.copy, "__pycache__")
        os.makedirs(stale, exist_ok=True)
        open(os.path.join(stale, "calc.cpython-311.pyc"), "wb").write(b"stale")
        run = ex.run_tests()
        assert run.passed, run
        assert not os.path.exists(stale), "a previous mutant's bytecode survived"
        left = [dirs for _, dirs, _ in os.walk(ex.copy) if "__pycache__" in dirs]
        assert not left, left
    finally:
        ex.cleanup()
        shutil.rmtree(d, ignore_errors=True)
    print("PASS stale bytecode is purged before every run")


def test_the_suite_actually_runs_against_the_mutated_file():
    """The premise of the entire tool, and the one thing nothing else checks.

    If the mutant is not in the working copy at the moment the suite runs, every
    suite passes, every mutant is reported as a survivor, and Mutiny tells every
    project on earth that its tests catch nothing. It is silent, because a
    ground truth computed with the same executor agrees with it perfectly: both
    halves are wrong in the same direction.

    One line does it. `_prepared` exists so the repo is copied once per worker,
    and `run_tests` calls `prepare` again on every run. Stop that flag latching
    and the second copy overwrites the mutant with the original between writing
    it and running the suite.

    So the fixture suite here reads the source it is run against and fails
    unless the mutation is in it, which no amount of restoring or re-copying can
    fake."""
    d = _fixture_repo()
    check = ("import sys; "
             "sys.exit(0 if 'a - b' in open('calc.py').read() else 1)")
    ex = LocalExecutor(Target(root=d, test_command=["python3", "-c", check],
                              timeout=30))
    try:
        ex.prepare()
        assert not ex.run_tests().passed, "the fixture suite is set up wrong"
        run = ex.with_mutant("calc.py", "def add(a, b):\n    return a - b\n")
        assert run.passed, "the suite ran against the original, not the mutant"
        assert not ex.run_tests().passed, "the mutant was left behind"
    finally:
        ex.cleanup()
        shutil.rmtree(d, ignore_errors=True)
    print("PASS the mutated file is what the suite is actually run against")


def test_the_default_timeout_lets_a_suite_finish():
    """A zero timeout kills every run the instant it starts, and a killed run
    counts as a kill, so every mutant comes back killed and the tool reports a
    flawless score for a suite it never actually ran. That is the most flattering
    lie this tool could tell, and it is one character away."""
    t = Target(root=".", test_command=["python3", "-c", "pass"])
    assert t.timeout > 0, t.timeout
    d = _fixture_repo()
    ex = LocalExecutor(Target(root=d, test_command=["python3", "-c", "pass"]))
    try:
        ex.prepare()
        run = ex.run_tests()
        assert run.passed and not run.timed_out, run
    finally:
        ex.cleanup()
        shutil.rmtree(d, ignore_errors=True)
    print("PASS the default timeout is long enough to run a suite at all")


def test_is_finding_agrees_with_the_verdict():
    """The public way to ask whether a verdict is something to act on. Nothing
    inside the engine uses it yet, which is exactly why it is worth pinning: an
    inverted or blanked version would hand anyone building on this API the kills
    as findings and hide the real ones."""
    from mutiny.execute import Verdict
    assert Verdict(None, "survived", 0.1).is_finding
    for outcome in ("killed", "errored", "flaky"):
        assert not Verdict(None, outcome, 0.1).is_finding, outcome
    print("PASS a verdict is a finding only when the mutant survived")


def test_captured_output_is_capped():
    """Every verdict holds the tail of the suite's output, and there are
    thousands of verdicts in a run. An uncapped capture means a chatty suite
    that prints a megabyte per run is held in memory once per mutant, so a big
    repo takes the tool down rather than reporting on it. The tail is the half
    worth keeping: tracebacks and failure counts land at the end."""
    d = _fixture_repo()
    # Both streams, because a suite that floods stderr with warnings is at
    # least as common as one that floods stdout, and both are stored.
    noisy = ("import sys; print('x' * 200_000); "
             "print('y' * 200_000, file=sys.stderr)")
    ex = LocalExecutor(Target(root=d, test_command=["python3", "-c", noisy],
                              timeout=30))
    try:
        ex.prepare()
        run = ex.run_tests()
        assert run.passed, run
        assert 0 < run.seconds < 30, run.seconds
        assert 0 < len(run.stdout) <= 4000, len(run.stdout)
        assert 0 < len(run.stderr) <= 4000, len(run.stderr)
        assert run.stdout.rstrip().endswith("x"), "the tail is what was kept"
        assert run.stderr.rstrip().endswith("y"), "the tail is what was kept"
    finally:
        ex.cleanup()
        shutil.rmtree(d, ignore_errors=True)
    print("PASS a suite's output is capped before it is stored per mutant")


def test_a_working_copy_is_not_the_whole_repository():
    """One copy per worker, and on a real project `.git` is most of what is on
    disk. Copying it eight times before a run starts is minutes of I/O for
    something no test command needs. Compiled bytecode must not come across
    either: it is the stale `.pyc` problem arriving before the first mutant."""
    d = _fixture_repo()
    bulk = [".git/objects", "__pycache__", ".venv/lib", "venv/lib",
            "node_modules/left-pad", ".pytest_cache/v"]
    for rel in bulk:
        os.makedirs(os.path.join(d, rel))
        open(os.path.join(d, rel, "payload"), "w").write("weight")
    open(os.path.join(d, "calc.pyc"), "wb").write(b"stale")
    ex = LocalExecutor(Target(root=d, test_command=["true"], timeout=30))
    try:
        ex.prepare()
        assert os.path.exists(os.path.join(ex.copy, "calc.py"))
        assert not os.path.exists(os.path.join(ex.copy, "calc.pyc"))
        for rel in bulk:
            assert not os.path.exists(os.path.join(ex.copy, rel.split("/")[0])), rel
    finally:
        ex.cleanup()
        shutil.rmtree(d, ignore_errors=True)
    print("PASS a working copy carries the source, not the git history")


def test_cleanup_removes_the_working_copy_and_can_be_repeated():
    """Nothing was checking that cleanup cleans anything up.

    One working copy per worker, one run per mutant, thousands of mutants: a
    cleanup that quietly does nothing leaves a copy of the repository behind per
    executor per run, which filled a 12GB disk during development and is the
    reason the container executor counts its own images.

    It also has to be survivable. Cleanup runs in a `finally` after every pool,
    so an exception raised because a directory has already gone would take down
    a run that had finished all its work, and the verdicts would be lost at the
    last step.
    """
    d = _fixture_repo()
    ex = LocalExecutor(Target(root=d, test_command=["true"], timeout=30))
    try:
        ex.prepare()
        workdir = ex.workdir
        assert os.path.exists(os.path.join(ex.copy, "calc.py"))
        ex.cleanup()
        assert not os.path.exists(workdir), "the working copy was left on disk"
        # Cleaning up twice, and cleaning up something that has already been
        # removed from underneath, are both ordinary and neither is an error.
        ex.cleanup()
        # And the executor is usable again afterwards, which is the other half
        # of the latch: a prepare that thinks it has already run leaves the copy
        # empty and every suite after it fails for reasons of our own making.
        ex.prepare()
        assert os.path.exists(os.path.join(ex.copy, "calc.py")), \
            "an executor could not be prepared again after cleanup"
    finally:
        ex.cleanup()
        shutil.rmtree(d, ignore_errors=True)
    print("PASS cleanup removes the working copy, twice over, and leaves the "
          "executor usable")


def test_mutants_are_generated_from_the_pristine_source():
    """Mutants are cut from the repo the user pointed at, never from the working
    copy a previous mutant was written into. If generation ever read the copy, a
    single failed restore would mutate a mutant and every finding after it would
    be about code the user does not have."""
    d = _fixture_repo()
    ex = LocalExecutor(Target(root=d, test_command=["python3", "-c", "pass"],
                              timeout=30))
    try:
        ex.prepare()
        ex.with_mutant("calc.py", "def add(a, b):\n    return a - b\n")
        assert "a + b" in ex.read("calc.py")
        assert "a + b" in open(os.path.join(d, "calc.py")).read(), \
            "the user's own repo was written to"
    finally:
        ex.cleanup()
        shutil.rmtree(d, ignore_errors=True)
    print("PASS mutants come from the original repo, which is never written to")


# --------------------------------------------------------------------------
# engine.py: orchestration, driven by an executor that runs nothing
# --------------------------------------------------------------------------

class _World:
    """Shared state for the fake executors of one engine run.

    The point of faking the executor is that the engine's own rules, the
    baseline guard, the exclusive working copies, confirmation and scoring, are
    decisions made before any test ever runs. Checking them against a real suite
    costs seconds per mutant and buys nothing, so they are checked here in
    milliseconds against a scripted answer.
    """

    def __init__(self, source, decide, baseline=None):
        self.source = source
        self.decide = decide
        self.baseline = baseline or Run(True, 0.01, 0)
        self.made = []
        self.overlaps = []
        self.seen = {}
        self.lock = threading.Lock()

    def factory(self):
        return lambda: _FakeExecutor(self)

    def nth(self, source):
        with self.lock:
            self.seen[source] = self.seen.get(source, 0) + 1
            return self.seen[source]


class _FakeExecutor:
    def __init__(self, world):
        self.world = world
        self.busy = False
        self.cleaned = False
        self.prepared = False
        world.made.append(self)

    def prepare(self):
        self.prepared = True

    def read(self, rel_path):
        if isinstance(self.world.source, Exception):
            raise self.world.source
        return self.world.source

    def run_tests(self):
        return self.world.baseline

    def with_mutant(self, rel_path, source):
        # An executor owns one working copy, so two mutants inside it at once
        # means one of them ran against the other's code. The sleep widens the
        # window so a broken hand-off is caught rather than being a coin flip.
        if self.busy:
            self.world.overlaps.append(source)
        self.busy = True
        try:
            time.sleep(0.002)
            return self.world.decide(source, self.world.nth(source))
        finally:
            self.busy = False

    def cleanup(self):
        self.cleaned = True


KILLED = Run(False, 0.01, 1, stdout="AssertionError")
SURVIVED = Run(True, 0.01, 0)

CALC = "def add(a, b):\n    if a > 0:\n        return a + b\n    return b\n"


# The engine reads its target from disk, so these tests need a real directory
# even though no test is ever run in it. They are removed at the end rather than
# per test, because a leaked temp tree per engine test becomes thousands of them
# once this file is itself being mutation tested.
_ROOTS = []


def _target():
    d = tempfile.mkdtemp(prefix="mutiny-engine-")
    _ROOTS.append(d)
    open(os.path.join(d, "calc.py"), "w").write(CALC)
    return Target(root=d, test_command=["true"], timeout=30)


def test_a_red_baseline_is_refused_before_anything_is_mutated():
    """Survivors from a suite that was already failing mean nothing: the tests
    were not passing, so of course breaking the code did not change that. The
    refusal has to come first, before a single mutant is run, or the tool
    charges thousands of sandbox runs for a report it must then throw away."""
    # On stdout only, which is where pytest puts its failure summary. The
    # refusal has to carry that back: a user told nothing but "it fails" has to
    # go and reproduce by hand what we already had in front of us.
    w = _World(CALC, lambda src, n: KILLED,
               baseline=Run(False, 0.01, 1, stdout="2 failed in test_thing.py"))
    try:
        engine.run(_target(), workers=2, executor_factory=w.factory())
        raise AssertionError("a red suite was scored instead of refused")
    except RuntimeError as e:
        assert "does not pass" in str(e), str(e)
        assert "2 failed in test_thing.py" in str(e), str(e)
    assert w.seen == {}, "mutants were run against a suite that was already red"
    print("PASS a suite that is already failing is refused, not scored")


def test_a_survivor_that_changes_its_mind_is_flaky_not_a_finding():
    """A flaky suite manufactures findings. A test that fails for its own
    reasons on one run and not the next reports mutants as caught or missed at
    random, and publishing those is worse than publishing nothing. So a survivor
    that does not survive a re-run is not a finding, it is evidence the suite is
    not deterministic, and it is kept out of the score as well as out of the
    report."""
    def decide(src, n):
        # Only one mutant is unstable, and only on its first run. Every other
        # mutant is killed every time, so the score below is entirely decided by
        # what the engine does with the unstable one.
        return SURVIVED if ("a - b" in src and n == 1) else KILLED

    w = _World(CALC, decide)
    r = engine.run(_target(), workers=1, executor_factory=w.factory(), confirm=2)
    assert len(r.flaky) == 1, "a survivor that flipped on re-run was published"
    assert not r.survived, [v.mutant.describe() for v in r.survived]
    assert all(v.outcome == "flaky" for v in r.flaky)
    assert all(v not in r.viable for v in r.flaky), "flaky mutants skewed the score"
    assert r.score == 1.0, r.score
    assert "not deterministic" in r.summary()
    print(f"PASS {len(r.flaky)} survivors that flipped on a re-run were "
          "reported as flakiness, not as findings")


def test_a_survivor_that_holds_up_is_reported():
    """The other half of the same rule. Confirmation must not quietly discard
    real findings, which is what a confirmation that re-runs the wrong mutant,
    or compares against the wrong outcome, would do."""
    w = _World(CALC, lambda src, n: SURVIVED if "a - b" in src else KILLED)
    r = engine.run(_target(), workers=2, executor_factory=w.factory(), confirm=2)
    assert len(r.survived) == 1, [v.mutant.describe() for v in r.survived]
    assert not r.flaky
    assert r.survived[0].mutant.mutated == "-"
    assert w.seen["def add(a, b):\n    if a > 0:\n        return a - b\n    return b"] == 3, \
        "the survivor should have been run once and confirmed twice"
    assert 0.0 < r.score < 1.0, r.score
    print("PASS a survivor that survives its re-runs stays a finding")


def test_two_mutants_never_share_a_working_copy():
    """The bug this file exists to keep dead. Executors were handed to threads
    round-robin, so a slow run let the next mutant for the same executor start
    while the first was still going, and one task's restore landed on top of the
    other's mutant. It reported survivors that were not survivors, which for
    this tool is the one unrecoverable failure. Possession has to be exclusive
    by construction, not by hoping the pool lines up."""
    source = "def f(a, b):\n" + "".join(
        f"    x{i} = a + {i} - b\n" for i in range(12)) + "    return x0\n"
    w = _World(source, lambda src, n: KILLED)
    r = engine.run(_target(), workers=8, executor_factory=w.factory())
    assert len(r.verdicts) == len(generate(source, "calc.py")), len(r.verdicts)
    assert not w.overlaps, f"{len(w.overlaps)} mutants shared a working copy"
    assert all(e.cleaned for e in w.made), "a working copy was left on disk"
    print(f"PASS {len(r.verdicts)} mutants across 8 workers, none sharing a copy")


def test_workers_means_that_many_working_copies():
    """Each worker is a full copy of the repo, and on sandbox infrastructure it
    is a machine someone is paying for. Asking for five and quietly making six,
    or one, is both a billing surprise and a silent loss of the parallelism the
    user asked for."""
    for workers in (1, 3, 5):
        w = _World(CALC, lambda src, n: KILLED)
        engine.run(_target(), workers=workers, executor_factory=w.factory())
        assert len(w.made) == workers, f"{workers} asked for, {len(w.made)} made"
        assert all(e.prepared and e.cleaned for e in w.made)
    print("PASS the pool is exactly as large as the caller asked for")


def test_the_score_ignores_mutants_that_never_ran():
    """A mutant that would not import says nothing about the tests. Counting it
    as killed flatters them, counting it as survived punishes them, and either
    way the headline number stops meaning what it claims to mean."""
    r = engine.Report(target="x", baseline_seconds=1.0)

    class M:
        path = "a.py"
    r.verdicts = [
        engine.Verdict(M(), "killed", 0.1),
        engine.Verdict(M(), "survived", 0.1),
        engine.Verdict(M(), "errored", 0.1),
        engine.Verdict(M(), "errored", 0.1),
    ]
    assert r.score == 0.5, r.score
    assert len(r.viable) == 2, r.viable
    # The two halves of the headline are complements. They are printed next to
    # each other as "60% were noticed" and "40% were not", so if they ever stop
    # adding up the report contradicts itself in public.
    assert abs(r.theatre - 0.5) < 1e-9, r.theatre
    assert "50% of breakages were noticed" in r.summary()
    print("PASS errored mutants are excluded from the score")


def test_the_summary_states_the_numbers_it_found():
    """This is the whole product as far as anyone at a terminal is concerned.
    The headline percentage is the number people will quote, so it has to be the
    share of runnable breakages that were noticed and not a near miss: off by
    one percent is the difference between a report and a rumour. The counts have
    to be labelled, because `62 24 1` tells nobody anything, and the count of
    mutants that never ran has to be there, since it is the reason the totals do
    not add up the way a reader expects."""
    r = engine.Report(target="x", baseline_seconds=1.0, seconds=12.0)

    class M:
        path = "a.py"
    # Both ways round, because rounding hides small errors in one direction at
    # a time. A percentage computed one point out of true still prints the
    # right answer when the share is under a half, so 40/60 pins one line and
    # 60/40 pins the other, and between them neither can drift unnoticed.
    r.verdicts = ([engine.Verdict(M(), "killed", 0.1) for _ in range(2)]
                  + [engine.Verdict(M(), "survived", 0.1) for _ in range(3)]
                  + [engine.Verdict(M(), "errored", 0.1) for _ in range(2)])
    out = r.summary()
    assert "40% of breakages were noticed" in out, out
    assert "60% were not" in out, out
    assert "5 runnable mutants" in out, out
    assert "2 killed, 3 survived" in out, out
    assert "2 never ran" in out, out
    assert len(out.splitlines()) > 1, "the summary is a report, not one long line"

    r.verdicts = ([engine.Verdict(M(), "killed", 0.1) for _ in range(3)]
                  + [engine.Verdict(M(), "survived", 0.1) for _ in range(2)])
    out = r.summary()
    assert "60% of breakages were noticed" in out, out
    assert "40% were not" in out, out
    assert "never ran" not in out, "nothing errored, so nothing should be said"
    print("PASS the summary reports the counts and the share, correctly labelled")


def test_a_report_with_nothing_runnable_refuses_to_give_a_number():
    """Zero viable mutants is not a score of zero. Printing 0% would tell the
    user their tests catch nothing, when what actually happened is that we never
    managed to run anything at them."""
    r = engine.Report(target="x", baseline_seconds=1.0)
    assert r.score == 0.0
    assert "Nothing can be said" in r.summary()
    assert "%" not in r.summary()
    print("PASS an empty run says nothing rather than reporting 0%")


def test_the_report_groups_survivors_by_file_worst_first():
    """The report is read top down and acted on top down, so the file with the
    most unnoticed breakages has to come first. Kills must not appear at all:
    they are the good news and they outnumber the findings many times over."""
    r = engine.Report(target="x", baseline_seconds=1.0)

    class M:
        def __init__(self, path):
            self.path = path
    r.verdicts = [
        engine.Verdict(M("b.py"), "survived", 0.1),
        engine.Verdict(M("a.py"), "survived", 0.1),
        engine.Verdict(M("a.py"), "survived", 0.1),
        engine.Verdict(M("c.py"), "killed", 0.1),
    ]
    grouped = r.by_file()
    assert list(grouped) == ["a.py", "b.py"], list(grouped)
    assert len(grouped["a.py"]) == 2
    print("PASS survivors are grouped by file, worst first, with no kills")


def test_a_file_that_cannot_be_used_is_skipped_not_fatal():
    """One unreadable or unparsable file must not take the run down with it.
    Real repos contain templates, generated stubs and Python 2 leftovers, and a
    tool that dies on the first one never reports on the other four hundred."""
    w = _World("def broken(:\n", lambda src, n: KILLED)
    r = engine.run(_target(), workers=1, executor_factory=w.factory())
    assert r.skipped and "could not parse" in r.skipped[0][1], r.skipped
    assert not r.verdicts

    w = _World(OSError("permission denied"), lambda src, n: KILLED)
    r = engine.run(_target(), workers=1, executor_factory=w.factory())
    assert r.skipped and "could not read" in r.skipped[0][1], r.skipped
    print("PASS a file that will not parse or read is skipped, and named")


def test_progress_counts_every_mutant_once():
    """The only feedback during a run that can take hours. A count that skips,
    repeats or overshoots its total is how a user decides the tool has hung and
    kills it."""
    seen = []
    w = _World(CALC, lambda src, n: KILLED)
    r = engine.run(_target(), workers=4, executor_factory=w.factory(),
                   progress=lambda done, total: seen.append((done, total)))
    n = len(r.verdicts)
    assert [d for d, _ in seen] == list(range(1, n + 1)), seen
    assert {t for _, t in seen} == {n}, seen
    print(f"PASS progress reported {n} of {n}, once each, in order")


def test_findings_are_confirmed_even_when_nobody_asks():
    """The README promises that every apparent survivor is re-run before it is
    published, and the command line has no flag to ask for it. So the default
    has to be confirmation, not trust: a caller that passes nothing must still
    get findings that were checked twice, or the one guard against a flaky
    suite manufacturing findings is off for everyone who uses the tool."""
    w = _World(CALC, lambda src, n: SURVIVED if n == 1 else KILLED)
    r = engine.run(_target(), workers=2, executor_factory=w.factory())
    assert not r.survived, "an unconfirmed survivor was published as a finding"
    assert r.flaky, "nothing was re-run, so the flakiness went unnoticed"
    # The run also has to report how long it took, and it is printed. Anything
    # that is not a plausible elapsed time is a bug the user sees first.
    assert 0 < r.seconds < 300, r.seconds
    print("PASS survivors are confirmed by default, with no flag to remember")


def test_confirmation_can_be_turned_off_without_losing_the_findings():
    """`confirm=0` means do not re-run, and it exists for the case where a suite
    is known to be deterministic and every extra run costs a sandbox. What it
    must not do is quietly decide that a survivor nobody re-ran is a survivor
    nobody can trust: zero re-runs produce no contradicting evidence, so the
    findings stand as findings."""
    w = _World(CALC, lambda src, n: SURVIVED if "a - b" in src else KILLED)
    r = engine.run(_target(), workers=2, executor_factory=w.factory(), confirm=0)
    assert len(r.survived) == 1, [v.outcome for v in r.verdicts]
    assert not r.flaky, "a survivor was called flaky without being re-run"
    assert w.seen["def add(a, b):\n    if a > 0:\n        return a - b\n    return b"] == 1
    print("PASS confirmation can be switched off without discarding findings")


def test_a_budget_is_honoured():
    """`--max` exists because a first run on a large repo is otherwise open
    ended. If the cap leaks, the user who asked for fifty mutants to see whether
    this is worth it gets four thousand test suite runs instead."""
    w = _World(CALC, lambda src, n: KILLED)
    r = engine.run(_target(), workers=2, executor_factory=w.factory(),
                   max_mutants=3)
    assert len(r.verdicts) == 3, len(r.verdicts)
    print("PASS a capped run stops at the cap")


def test_a_hung_suite_and_everything_it_spawned_are_reaped():
    """A timeout must leave nothing running.

    `subprocess.run(timeout=...)` kills the process it started and nothing below
    it, so a suite that spawns workers leaves them orphaned, and a run killed
    from outside orphans the suite itself. That is not hypothetical: a
    test_conformance.py was found still running an hour after its parent had
    gone, holding 600MB inside a working copy that had already been deleted.

    Across thousands of mutants, a few percent hanging is enough to exhaust a
    machine, which then kills the run, which orphans more.
    """
    import subprocess as sp

    # The marker carries this process's pid, because `pgrep` searches the whole
    # machine. A fixed marker is shared by every copy of this suite running at
    # once, and mutation testing runs eight at once by design: one copy counts
    # another copy's probes, the count moves for reasons that have nothing to do
    # with the code under test, and the mutant that happened to be applied is
    # filed as flaky. This tool reports a suite that changes its mind more
    # loudly than any finding, so its own suite doing it is the worst possible
    # advertisement, and it was doing it. Reproduced by starting eight copies a
    # second apart: three of the eight failed here.
    marker = f"mutiny-orphan-probe-{os.getpid()}"

    def sleepers():
        # pgrep directly, not through `bash -c "pgrep ... | wc -l"`: that bash
        # carries the marker in its own command line, so on a pgrep that does
        # not skip its parent shell the probe counted itself and the test
        # failed on a clean machine.
        out = sp.run(["pgrep", "-f", marker],
                     capture_output=True, text=True).stdout
        return len(out.split())

    d = tempfile.mkdtemp(prefix="mutiny-unit-")
    os.makedirs(os.path.join(d, "tests"))
    open(os.path.join(d, "m.py"), "w").write("VALUE = 1\n")
    # The suite spawns a child and then hangs. The child is what the old
    # implementation left behind.
    open(os.path.join(d, "tests", "t.py"), "w").write(textwrap.dedent(f"""
        import subprocess, sys, time
        subprocess.Popen([sys.executable, '-c',
            'import time  # {marker}\\ntime.sleep(600)'])
        time.sleep(600)
    """))

    before = sleepers()
    assert before == 0, f"{before} probe(s) of this run's own were already alive"
    ex = LocalExecutor(Target(root=d, test_command=["python3", "tests/t.py"],
                              timeout=4))
    ex.prepare()
    t0 = time.time()
    run = ex.run_tests()
    elapsed = time.time() - t0
    ex.cleanup()

    assert run.timed_out, "a suite that never returns must be reported as timed out"
    # The bound is the kill ladder's own worst case with room to spare, not a
    # guess at how fast the machine is. TERM then up to five seconds, KILL then
    # up to five more, then ten for the pipes: twenty four seconds after a four
    # second timeout, all of it by design. A tighter bound fails a run that
    # behaved exactly as documented, which is a test that manufactures its own
    # flakiness, on a machine already running eight copies of this suite.
    assert elapsed < 45, f"the timeout was not enforced at all: {elapsed:.1f}s"
    # Waited for rather than sampled once. A signalled process does not vanish
    # the instant the signal is sent, and on a machine running eight copies of
    # this suite it can still be dying a second later. Sampling once turned that
    # into a verdict that moved between runs, which for this tool is worse than
    # a failure: it is the tool accusing a suite of exactly what its own suite
    # was doing. The property is that nothing is left running, not that nothing
    # is running one second later.
    deadline = time.time() + 30
    while (after := sleepers()) and time.time() < deadline:
        time.sleep(0.25)
    assert after == 0, f"{after} process(es) were orphaned"
    print(f"PASS a hung suite is reaped in {elapsed:.1f}s with nothing left running")


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    try:
        for fn in fns:
            fn()
    finally:
        for d in _ROOTS:
            shutil.rmtree(d, ignore_errors=True)
    print(f"\nall green ({len(fns)} tests)")
