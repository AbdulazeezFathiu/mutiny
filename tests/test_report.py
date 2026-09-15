"""The HTML report.

The report renders somebody else's source code into a web page, which is a
shape with an obvious hazard: a repository is allowed to contain anything,
including a line that looks like markup. A report that a browser executes, or
that silently swallows half a file because of an unclosed tag, is worse than no
report, because the reader has no way to tell.
"""
import os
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


def write_target(source: str):
    d = tempfile.mkdtemp(prefix="mutiny-report-")
    open(os.path.join(d, "m.py"), "w").write(source)
    return Target(root=d, test_command=["true"])


def out():
    return os.path.join(tempfile.mkdtemp(prefix="mutiny-out-"), "r.html")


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


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
    print(f"\nall green ({len(fns)} tests)")
