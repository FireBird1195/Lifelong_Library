"""A smoke test of the whole flow through the command line."""

from typer.testing import CliRunner

from lifelong.cli import app

QUOTE = "Use ROW_NUMBER() to assign one position to each row."


def run(runner, *args):
    result = runner.invoke(app, list(args))
    assert result.exit_code == 0, result.output
    return result.output.strip()


def last_word(output: str) -> str:
    return output.split()[-1]


def test_whole_flow(tmp_path, monkeypatch, edition_a, edition_b):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    assert "Library ready" in run(runner, "init")

    work = last_word(
        run(runner, "add", str(edition_a), "--title", "Window functions", "--label", "A")
    )
    run(runner, "add", str(edition_b), "--work", work, "--label", "B")
    assert "2 edition(s)" in run(runner, "works")

    edition_a_id = run(runner, "editions", work).splitlines()[0].split()[0]
    anchor = run(runner, "pin", edition_a_id, "2", QUOTE)
    opened = run(runner, "open", anchor)
    assert "file page 2" in opened
    assert "older edition" in opened

    thought = run(runner, "think", "Always add a tie breaker", "--cites", f"{anchor}:applies")
    run(runner, "revise", thought, "Always add a unique tie breaker")
    shown = run(runner, "show", thought)
    assert "v1" in shown and "v2" in shown and "applies" not in shown.split("v2")[1]

    decision = run(
        runner,
        "decide",
        "Learn SQL windows first",
        "--option",
        "SQL",
        "--option",
        "Pandas",
        "--chosen",
        "SQL",
    )
    run(runner, "review", decision, "Good call", "--outcome", "as expected")
    assert "review:" in run(runner, "show", decision)

    run(runner, "delete-work", work)
    result = runner.invoke(app, ["open", anchor])
    assert result.exit_code == 1
    assert "unavailable" in result.output


def test_bad_quote_is_a_clear_error(tmp_path, monkeypatch, edition_a):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    run(runner, "add", str(edition_a))
    work = run(runner, "works").split()[0]
    edition = run(runner, "editions", work).split()[0]
    result = runner.invoke(app, ["pin", edition, "2", "not on the page"])
    assert result.exit_code == 1
    assert "copy it exactly" in result.output


def test_backup_commands(tmp_path, monkeypatch, edition_a):
    home = tmp_path / "home"
    drive = tmp_path / "drive"
    monkeypatch.setenv("LIFELONG_HOME", str(home))
    runner = CliRunner()
    run(runner, "add", str(edition_a))
    assert "1 works" in run(runner, "backup", str(drive))
    assert "schema v" in run(runner, "backups", str(drive))
    assert "ok" in run(runner, "verify-backup", str(drive))
    assert "drill passed" in run(runner, "drill", str(drive))
    assert "last drill: passed" in run(runner, "backups", str(drive))
    assert "restored into" in run(runner, "restore", str(drive), str(tmp_path / "copy"))
    assert "database intact, 1 file(s)" in run(runner, "check")

    inside = runner.invoke(app, ["backup", str(home / "backups")])
    assert inside.exit_code == 1
    assert "outside the library" in inside.output


def test_plan_commands(tmp_path, monkeypatch, edition_a):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    sample = str(edition_a.parent / "plan-sample.json")
    assert "imported: 2 months, 3 assignments, 6 concepts" in run(runner, "plan", "import", sample)
    assert run(runner, "plan", "import", sample).startswith("reused")
    work = last_word(run(runner, "add", str(edition_a)))
    run(runner, "plan", "link", "M01-A", work)
    run(runner, "plan", "log", "M01-C03", "practice", "--result", "hard")
    month = run(runner, "plan", "month", "1")
    assert "M01-A  [linked]" in month
    assert "M01-B  [started]" in month
    assert "(1 logged)" in month
    assert "1/4" in run(runner, "plan", "progress")
    assert "M01-C03" in run(runner, "plan", "find", "group by")
    bad = runner.invoke(app, ["plan", "log", "M01-C03", "skim"])
    assert bad.exit_code == 1


def test_search_commands(tmp_path, monkeypatch, edition_a, edition_b):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    work = last_word(run(runner, "add", str(edition_a), "--label", "A"))
    run(runner, "add", str(edition_b), "--work", work, "--label", "B")
    out = run(runner, "search", "ROW_NUMBER()")
    assert out.startswith("2 page(s) from 1 work(s)")
    assert out.splitlines()[1].startswith("1. ")
    assert "file page 3  [exact]" in out
    assert "words only" in out
    assert f'3 "{QUOTE}"' in out  # a ready-to-run pin command
    assert "words only" not in run(runner, "search", "ROW_NUMBER()", "--exact")
    assert "No matches" in run(runner, "search", "zebra")
    assert "removed 0" in run(runner, "index", "--rebuild")
    empty = runner.invoke(app, ["search", "()"])
    assert empty.exit_code == 1


def test_compact_moves_an_old_library_to_large_pages_and_keeps_everything(
    tmp_path, monkeypatch, edition_a
):
    import sqlite3

    home = tmp_path / "home"
    home.mkdir()
    old = sqlite3.connect(home / "archive.sqlite")  # a library made before 16 KB pages
    old.execute("PRAGMA page_size = 4096")
    old.execute("CREATE TABLE made_before (x)")
    old.close()
    monkeypatch.setenv("LIFELONG_HOME", str(home))
    runner = CliRunner()
    run(runner, "add", str(edition_a))
    assert "lib compact" in run(runner, "check", "--quick")
    out = run(runner, "compact")
    assert out.splitlines()[-1].startswith("done: ")
    conn = sqlite3.connect(home / "archive.sqlite")
    assert conn.execute("PRAGMA page_size").fetchone()[0] == 16384
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    conn.close()
    assert "lib compact" not in run(runner, "check", "--quick")
    assert "[exact]" in run(runner, "search", "ROW_NUMBER()")
