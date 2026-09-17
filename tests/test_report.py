"""The HTML report.

The report renders somebody else's source code into a web page, which is a
shape with an obvious hazard: a repository is allowed to contain anything,
including a line that looks like markup. A report that a browser executes, or
that silently swallows half a file because of an unclosed tag, is worse than no
report, because the reader has no way to tell.
"""
import os
import shutil
import sys
import tempfile
import textwrap

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mutiny.execute import Target, Verdict
from mutiny.mutate import Mutant
from mutiny.report import render
from mutiny import engine


def fake_report(path="m.py", survived=(), killed=0, skipped=()):
    r = engine.Report(target="t", baseline_seconds=0.1)
    r.seconds = 1.0
    for line, orig, new in survived:
        r.verdicts.append(Verdict(
            Mutant(path=path, line=line, col=0, kind="constant",
                   original=orig, mutated=new), "survived", 0.1))
    for _ in range(killed):
        r.verdicts.append(Verdict(
            Mutant(path=path, line=1, col=0, kind="constant",
                   original="1", mutated="2"), "killed", 0.1))
    r.skipped = list(skipped)
    return r


# Written down so they can be removed. Left behind, this suite leaks two
# directories per test, and under mutation it is run once per mutant: a few
# hundred mutants of `report.py` had filled the machine's temp directory with
# ten thousand of them. A tool with a section about filling a 12GB disk should
# not be the thing filling it.
_ROOTS = []


def write_target(source: str):
    d = tempfile.mkdtemp(prefix=f"mutiny-report-{os.getpid()}-")
    _ROOTS.append(d)
    open(os.path.join(d, "m.py"), "w").write(source)
    return Target(root=d, test_command=["true"])


def out():
    d = tempfile.mkdtemp(prefix=f"mutiny-out-{os.getpid()}-")
    _ROOTS.append(d)
    return os.path.join(d, "r.html")


def test_source_that_looks_like_markup_is_escaped():
    """A repository may contain anything. A page that executes it is a hole,
    and one that renders it as markup loses the rest of the file."""
    t = write_target('BANNER = "<script>alert(1)</script>"\nX = 1\n')
    p = render(fake_report(survived=[(1, '"<script>"', "''")], killed=3), t, out())
    page = open(p).read()
    assert "<script>alert(1)</script>" not in page, "source was rendered as live markup"
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    print("PASS source that looks like markup is escaped, not executed")


def test_a_mutation_containing_markup_is_escaped():
    t = write_target("X = 1\n")
    p = render(fake_report(survived=[(1, "<b>1</b>", "<i>2</i>")]), t, out())
    page = open(p).read()
    assert "<b>1</b>" not in page and "&lt;b&gt;1&lt;/b&gt;" in page
    print("PASS a mutation containing markup is escaped")


def test_the_page_is_self_contained():
    """It has to open from a filesystem on a machine that has never heard of
    this tool. Anything fetched at render time is a page that breaks offline,
    or later, or behind a proxy."""
    t = write_target("X = 1\nY = 2\n")
    page = open(render(fake_report(survived=[(1, "1", "2")], killed=5), t, out())).read()
    for bad in ("http://", "https://", "//cdn", "<script", "src="):
        assert bad not in page.lower(), f"page references something external: {bad}"
    print("PASS the page is self contained, no network and no script")


def test_identical_annotations_on_one_line_are_grouped():
    """Two identical rows read as a rendering bug rather than two places."""
    t = write_target("name = 'fast' if mode == 'fast' else 'slow'\n")
    page = open(render(fake_report(
        survived=[(1, "'fast'", "''"), (1, "'fast'", "''")]), t, out())).read()
    assert page.count("survives:") == 1, "identical annotations were not grouped"
    assert "2 places" in page
    print("PASS identical annotations on one line are grouped with a count")


def test_only_the_neighbourhood_of_a_survivor_is_shown():
    """A whole file buries three findings in four hundred lines that were fine."""
    t = write_target("\n".join(f"line_{i} = {i}" for i in range(1, 201)) + "\n")
    page = open(render(fake_report(survived=[(100, "100", "101")]), t, out())).read()
    assert "line_100" in page and "line_98" in page
    assert "line_5" not in page and "line_190" not in page
    print("PASS only the lines around a survivor are shown")


def test_a_clean_run_still_produces_a_page():
    """Nothing survived is the good outcome and must not render as a broken page."""
    t = write_target("X = 1\n")
    page = open(render(fake_report(killed=12), t, out())).read()
    assert "100" in page and "12 killed" in page
    assert "wave through" not in page, "it offered findings when there were none"
    print("PASS a run with no survivors renders cleanly")


def test_skipped_files_are_named_with_their_reason():
    """A tool that drops a file without saying so under-reports the thing it
    exists to find."""
    t = write_target("X = 1\n")
    page = open(render(fake_report(
        killed=1, skipped=[("tables.py", "defines no function or class")]), t, out())).read()
    assert "tables.py" in page and "defines no function or class" in page
    print("PASS skipped files are named in the report with the reason")


def test_a_file_that_cannot_be_read_does_not_break_the_page():
    """The source may have moved since the run. Report what is known."""
    t = write_target("X = 1\n")
    page = open(render(fake_report(path="gone.py",
                                   survived=[(3, "1", "2")]), t, out())).read()
    assert "gone.py" in page and "survives:" in page
    print("PASS a missing source file still reports its survivors")


# --------------------------------------------------------------------------
# The numbers on the page
# --------------------------------------------------------------------------

def multi_file_report(files):
    """A report over several files. `files` is {path: (killed, [survivors])}."""
    r = engine.Report(target="t", baseline_seconds=0.1)
    r.seconds = 1.0
    for path, (killed, survivors) in files.items():
        for line, orig, new in survivors:
            r.verdicts.append(Verdict(
                Mutant(path=path, line=line, col=0, kind="constant",
                       original=orig, mutated=new), "survived", 0.1))
        for _ in range(killed):
            r.verdicts.append(Verdict(
                Mutant(path=path, line=1, col=0, kind="constant",
                       original="1", mutated="2"), "killed", 0.1))
    return r


def test_the_headline_number_is_the_score():
    """The one thing every reader takes away, and nothing checked it.

    The page is the deliverable: a number a team acts on, mailed to people who
    will never run the tool. Computing it from the wrong pair, or the wrong way
    round, prints a confident percentage that has no relationship to the run,
    and the terminal summary it is supposed to mirror would still be right, so
    nobody comparing the two casually would notice.
    """
    t = write_target("X = 1\n")
    page = open(render(fake_report(survived=[(1, "1", "2")], killed=3),
                       t, out())).read()
    assert "<div class=big>75<small>" in page, page[page.find("class=big"):][:80]
    assert "3 killed" in page and "1 survived" in page
    print("PASS the headline percentage is the kill share of the runnable mutants")


def test_a_page_with_nothing_runnable_says_zero_rather_than_dividing_by_it():
    """An empty run is a real outcome: every mutant errored, or the globs
    matched nothing. The page has to render, and it must not invent a number."""
    t = write_target("X = 1\n")
    page = open(render(fake_report(), t, out())).read()
    assert "<div class=big>0<small>" in page, page[page.find("class=big"):][:80]
    print("PASS a report with nothing runnable prints zero, not a crash")


def test_each_file_carries_its_own_score_and_its_own_count():
    """Which file is the problem is the second question every reader asks, and
    it is answered by two counters that nothing was checking. Counting a kill
    as a survivor, or dividing by the wrong total, sends a team to rewrite the
    tests around the file that was fine."""
    t = write_target("X = 1\nY = 2\n")
    r = multi_file_report({"good.py": (3, [(1, "1", "2")]),
                           "bad.py": (0, [(1, "1", "2"), (2, "2", "3")])})
    page = open(render(r, t, out())).read()
    good = page[page.index("good.py"):]
    bad = page[page.index("bad.py"):]
    assert "1 survived" in good[:200] and "75% noticed" in good[:300], good[:300]
    assert "2 survived" in bad[:200] and "0% noticed" in bad[:300], bad[:300]
    # And the worst file comes first, because a reader stops after the first one.
    assert page.index("bad.py") < page.index("good.py")
    print("PASS every file reports its own survivors and its own percentage")


def test_a_lone_survivor_is_not_labelled_as_a_count():
    """A count of one, written as "in 1 places", is the kind of wrong
    that makes a reader distrust every other number on the page. The count only
    means anything above one."""
    t = write_target("name = 'fast'\n")
    page = open(render(fake_report(survived=[(1, "'fast'", "''")]),
                       t, out())).read()
    assert "places" not in page, "a single survivor was given a count"
    assert "&times;" not in page
    print("PASS one survivor on a line is reported without a count")


# --------------------------------------------------------------------------
# What the page shows around a finding
# --------------------------------------------------------------------------

def test_the_window_around_a_survivor_is_exactly_three_lines_either_side():
    """Enough to read the finding in context and no more. Widened, the findings
    drown in the file they came from, which is the failure the window exists to
    prevent and which nothing here would have caught: the old test asked only
    that a nearby line was present and a distant one was not."""
    t = write_target("\n".join(f"line_{i} = {i}" for i in range(1, 201)) + "\n")
    page = open(render(fake_report(survived=[(100, "100", "101")]),
                       t, out())).read()
    for i in (97, 98, 99, 100, 101, 102, 103):
        assert f"line_{i} " in page, f"line {i} should be in the window"
    for i in (96, 104):
        assert f"line_{i} " not in page, f"line {i} should not be in the window"
    print("PASS the window is three lines either side of the finding")


def test_the_window_stops_at_both_ends_of_the_file():
    """A finding in the first or last few lines is the ordinary case, not the
    edge case: imports and returns are where mutations land. Running off the top
    numbers a row zero and renders the end of the file under it, and running off
    the bottom prints blank numbered rows for lines that do not exist. Both look
    like the report is broken, which costs the findings next to them."""
    t = write_target("\n".join(f"line_{i} = {i}" for i in range(1, 7)) + "\n")
    page = open(render(fake_report(survived=[(2, "2", "3"), (5, "5", "6")]),
                       t, out())).read()
    assert "<td class=n>0</td>" not in page, "a line numbered zero was rendered"
    assert "<td class=n>7</td>" not in page, "a line past the end was rendered"
    # Every real line is there, including the last one, which is where an
    # off-by-one in the upper bound shows up as an empty row.
    for i in range(1, 7):
        assert f"line_{i} " in page, i
    print("PASS the window clamps to the first and last lines of the file")


def test_a_jump_between_findings_is_marked_and_a_run_of_them_is_not():
    """Without the marker the page reads as one continuous stretch of source
    and the reader draws conclusions about code that is not on the page. With
    it on every line it is noise, and noise on a page of findings is the thing
    that stops the findings being read."""
    t = write_target("\n".join(f"line_{i} = {i}" for i in range(1, 201)) + "\n")
    far = open(render(fake_report(survived=[(20, "20", "21"), (100, "100", "101")]),
                      t, out())).read()
    assert far.count("\u22ef") == 1, far.count("\u22ef")
    near = open(render(fake_report(survived=[(100, "100", "101")]),
                       t, out())).read()
    assert near.count("\u22ef") == 0, near.count("\u22ef")
    print("PASS a gap in the source is marked once, and contiguous lines are not")


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    try:
        for fn in fns:
            fn()
    finally:
        for d in _ROOTS:
            shutil.rmtree(d, ignore_errors=True)
    print(f"\nall green ({len(fns)} tests)")
