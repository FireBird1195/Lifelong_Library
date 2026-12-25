"""The scale test script runs, and its numbers add up, on a tiny library."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "scale_test.py"


def load():
    spec = importlib.util.spec_from_file_location("scale_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_same_seed_writes_the_same_books():
    scale = load()
    assert scale.Books(7).page(5) == scale.Books(7).page(5)
    assert scale.Books(7).page(5) != scale.Books(8).page(5)
    assert "ROW_NUMBER()" in scale.Books(7).page(97)


def test_each_step_reports_size_and_speed(tmp_path):
    steps = load().main(["--books", "1,2", "--pages", "6", "--home", str(tmp_path / "s")])
    assert [s["books"] for s in steps] == [1, 2]
    last = steps[-1]
    assert last["pages"] == 12 and last["passages"] > 12
    assert last["database_mb"] > 0 and set(last["search_ms"]) >= {"rare word", "exact code"}
    if "page_text_mb" in last:  # only where SQLite has the dbstat table
        parts = ("page_text_mb", "passages_mb", "keyword_index_mb", "meaning_vectors_mb")
        assert sum(last[p] for p in parts) <= last["database_mb"]


def test_vectors_are_stored_and_searched_when_meaning_is_installed(tmp_path):
    pytest.importorskip("sqlite_vec")
    pytest.importorskip("numpy")
    steps = load().main(["--books", "1", "--pages", "4", "--vectors", "--home", str(tmp_path)])
    assert steps[0]["meaning_search_ms"] >= 0
