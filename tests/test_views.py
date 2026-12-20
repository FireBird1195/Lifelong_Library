"""Side-by-side layout: sources next to each other, in plain ASCII that fits the window."""

from pathlib import Path

from typer.testing import CliRunner

from lifelong import views
from lifelong.cli import app
from lifelong.search import Hit

CORPUS = Path(__file__).parent / "fixtures" / "corpus"


def hit(rank, work_id):
    return Hit(rank, True, -1.0, work_id, work_id, "ed", None, 1, None, 1, "s", None)


def test_one_column_per_work_in_rank_order():
    hits = [hit(1, "a"), hit(2, "a"), hit(3, "b"), hit(4, "c"), hit(5, "d")]
    assert [h.work_id for h in views.best_per_work(hits)] == ["a", "b", "c"]
    assert [h.rank for h in views.best_per_work(hits, max_works=2)] == [1, 3]


def test_columns_fit_the_width_and_line_up():
    left, right = ("Left book, page 1", "short"), ("Right book, page 8", "word " * 40)
    rows = views.side_by_side([left, right], width=60)
    assert all(len(row) <= 60 for row in rows)
    assert len({row.index(" | ") for row in rows if " | " in row}) == 1  # one straight divider
    assert rows[0].startswith("Left book") and "Right book" in rows[0]
    assert all(row.isascii() for row in rows)  # survives Windows PowerShell 5.1


def test_narrow_windows_stack_instead():
    rows = views.side_by_side([("A", "one two"), ("B", "three four")], width=40)
    assert " | " not in "\n".join(rows)
    assert rows.index("B") > rows.index("A")


def test_excerpt_keeps_whole_lines_around_the_quote():
    page = "\n".join(f"line {i} " + "x" * 30 for i in range(20))
    text = views.excerpt(page, "line 10 ", chars=120)
    assert text.startswith("...") and text.endswith("...")
    assert "line 10 " in text and "line 9 " in text
    assert views.excerpt(page, "not there") is None


def test_side_by_side_search(tmp_path, monkeypatch):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("COLUMNS", "110")
    runner = CliRunner()
    for pdf in sorted(CORPUS.glob("*.pdf")):
        assert runner.invoke(app, ["add", str(pdf)]).exit_code == 0
    out = runner.invoke(app, ["search", "longer hours", "--side-by-side"]).output
    assert "2 works, side by side" in out and "does not pick a winner" in out
    header = next(line for line in out.splitlines() if line.startswith("[1]"))
    assert "Income First" in header and " | [2] Deciding Well" in header
    assert out.count("pin: lib pin") == 2
    single = runner.invoke(app, ["search", "premortem", "--side-by-side"]).output
    assert "nothing to compare" in single
