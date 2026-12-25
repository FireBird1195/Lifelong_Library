"""Repeatable scale test: grow a synthetic library and measure its size and speed.

Books are invented: 300 pages each of about 2,000 characters, words drawn from a made-up
vocabulary with a realistic frequency curve (a few words very common, most rare). The
same seed gives the same library, so two runs differ only in the code and the machine.
Run from the repository root:

    uv run python scripts/scale_test.py --books 10,100
    uv run python scripts/scale_test.py --books 10,100 --vectors   # with meaning vectors

Each step adds books up to the count given and prints one JSON line: database size,
where the space goes, how long importing and indexing took, and search times (median of
five runs) for rare and common words, phrases and a word that is not there. With
``--vectors``, every passage also gets a random vector stored as meaning search stores
real ones, and meaning search time is measured. The library goes to a temporary folder
unless ``--home`` names one; it is deleted afterwards unless ``--keep``.
"""

import argparse
import hashlib
import itertools
import json
import platform
import random
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

from lifelong import db as dbmod
from lifelong import search
from lifelong.archive import Library
from lifelong.ids import new_id
from lifelong.parsers import ParsedBlock, ParseResult

CHARS_PER_PAGE = 2000
# Any question vector will do for timing meaning search: every stored vector is compared.
QUESTION = b"\x00\x00\x80\x3f" + bytes(4 * 1023)  # float32: 1.0, then zeros
WORDS_PER_LINE = 11
SYLLABLES = ["ka", "ri", "to", "men", "sa", "lo", "vi", "dra", "pe", "nu"]
SYLLABLES += ["sho", "ta", "bel", "quo", "zi", "ar", "on", "ex", "ul", "im"]


class Books:
    """Invented page text, the same for the same seed."""

    def __init__(self, seed: int = 7, vocabulary: int = 30_000):
        rng = random.Random(seed)
        words: set[str] = set()
        while len(words) < vocabulary:
            words.add("".join(rng.choice(SYLLABLES) for _ in range(rng.randint(1, 4))))
        self.words = sorted(words)
        rng.shuffle(self.words)
        # Zipf's law: the n-th most common word appears about 1/n as often as the first.
        self.cumulative = list(itertools.accumulate(1 / n**1.07 for n in range(1, vocabulary + 1)))
        self.rng = rng

    def page(self, number: int) -> str:
        drawn = self.rng.choices(self.words, cum_weights=self.cumulative, k=330)
        lines = [
            " ".join(drawn[i : i + WORDS_PER_LINE]) for i in range(0, len(drawn), WORDS_PER_LINE)
        ]
        if number % 97 == 0:  # code with punctuation, for the exact-spelling search
            lines.insert(3, "Use ROW_NUMBER() OVER (PARTITION BY team) for ranks.")
        return "\n".join(lines)[:CHARS_PER_PAGE] + "\n"


def add_book(lib: Library, books: Books, n: int, pages: int) -> None:
    blocks = [
        ParsedBlock(seq=p + 1, kind="page", text=books.page(n * pages + p), file_page=p + 1)
        for p in range(pages)
    ]
    parsed = ParseResult(
        parser="synthetic",
        parser_version="1",
        options={},
        blocks=blocks,
        report={"pages": pages, "status": "ready"},
    )
    sha = hashlib.sha256(f"synthetic book {n}".encode()).hexdigest()
    now = "2026-01-01T00:00:00Z"
    with dbmod.Transaction(lib.conn) as c:
        c.execute(
            "INSERT INTO blob (sha256, size_bytes, media_type, stored_at) VALUES (?, ?, ?, ?)",
            (sha, 1, "application/pdf", now),
        )
        work = new_id("work")
        c.execute(
            "INSERT INTO work (id, title, author, kind, created_at) VALUES (?, ?, ?, ?, ?)",
            (work, f"Synthetic book {n}", None, "book", now),
        )
        edition = new_id("edition")
        c.execute(
            "INSERT INTO edition (id, work_id, blob_sha256, label, source_url, privacy,"
            " recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (edition, work, sha, None, None, "private", now),
        )
        rendition = Library._write_rendition(c, edition, parsed, now)
        c.execute(
            "INSERT INTO active_rendition (work_id, edition_id, rendition_id, activated_at)"
            " VALUES (?, ?, ?, ?)",
            (work, edition, rendition, now),
        )


def add_vectors(conn: sqlite3.Connection, seed: int) -> int:
    """A random unit vector for each passage without one, stored as meaning search does."""
    import numpy as np

    from lifelong import meaning

    rng = np.random.default_rng(seed)
    todo = conn.execute(
        "SELECT DISTINCT p.text_sha256 FROM passage_span p WHERE NOT EXISTS"
        " (SELECT 1 FROM embedding e WHERE e.text_sha256 = p.text_sha256)"
    ).fetchall()
    with dbmod.Transaction(conn):
        for (sha,) in todo:
            v = rng.standard_normal(meaning.DIMS).astype(np.float32)
            v /= np.linalg.norm(v)
            conn.execute(
                "INSERT INTO embedding (model, text_sha256, vector) VALUES (?, ?, ?)",
                ("random@1", sha, meaning.to_int8(v.tobytes())),
            )
    return len(todo)


def space(conn: sqlite3.Connection, home: Path) -> dict:
    """File size, and where it goes when this SQLite can say (the dbstat table)."""
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    size = sum(f.stat().st_size for f in home.glob("archive.sqlite*"))
    found = {"database_mb": round(size / 1e6, 1)}
    groups = {
        "page_text": ("block", "sqlite_autoindex_block_1"),
        "passages": ("passage_span", "passage_by_rendition", "passage_by_text"),
        "keyword_index": (
            "passage_fts_data",
            "passage_fts_idx",
            "passage_fts_docsize",
            "passage_fts_config",
        ),
        "meaning_vectors": ("embedding", "embedding_once"),
    }
    try:
        rows = dict(conn.execute("SELECT name, sum(pgsize) FROM dbstat GROUP BY name"))
    except sqlite3.OperationalError:
        return found  # this SQLite was built without dbstat
    for group, names in groups.items():
        found[f"{group}_mb"] = round(sum(rows.get(n, 0) for n in names) / 1e6, 1)
    return found


def timed(run, repeats: int = 5) -> float:
    times = []
    for _ in range(repeats):
        start = time.perf_counter()
        run()
        times.append((time.perf_counter() - start) * 1000)
    return round(statistics.median(times), 1)


def main(argv: list[str] | None = None) -> list[dict]:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--books", default="10,100", help="library sizes to measure, in books")
    parser.add_argument("--pages", type=int, default=300, help="pages per book")
    parser.add_argument("--vectors", action="store_true", help="add meaning vectors too")
    parser.add_argument("--home", type=Path, help="where to build it (default: a temp folder)")
    parser.add_argument("--keep", action="store_true", help="keep the library afterwards")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args(argv)
    steps = sorted(int(n) for n in args.books.split(","))

    home = args.home or Path(tempfile.mkdtemp(prefix="lifelong-scale-"))
    books = Books(args.seed)
    rare, common = books.words[20_000], books.words[1]
    queries = {
        "common word": common,
        "word in the middle": books.words[300],
        "rare word": rare,
        "two words": f"{books.words[10]} {books.words[300]}",
        "three words": f"{books.words[5]} {books.words[40]} {books.words[900]}",
        "exact code": "ROW_NUMBER()",
        "phrase": "PARTITION BY team",
        "not there": "zzzznotaword",
    }
    print(
        json.dumps(
            {
                "machine": platform.platform(),
                "python": platform.python_version(),
                "sqlite": sqlite3.sqlite_version,
                "page_size": dbmod.PAGE_SIZE,
            }
        ),
        flush=True,
    )
    results = []
    try:
        with Library(home) as lib:
            made = 0
            for target in steps:
                start = time.perf_counter()
                while made < target:
                    add_book(lib, books, made, args.pages)
                    made += 1
                imported = time.perf_counter() - start
                start = time.perf_counter()
                search.sync(lib.conn)
                indexed = time.perf_counter() - start
                text = lib.conn.execute("SELECT sum(length(CAST(text AS BLOB))) FROM block")
                text_mb = text.fetchone()[0] / 1e6
                step = {
                    "books": made,
                    "pages": made * args.pages,
                    "passages": lib.conn.execute("SELECT count(*) FROM passage_span").fetchone()[0],
                    "text_mb": round(text_mb, 1),
                    "import_s": round(imported, 1),
                    "index_s": round(indexed, 1),
                }
                if args.vectors:
                    from lifelong import meaning

                    start = time.perf_counter()
                    add_vectors(lib.conn, args.seed + made)
                    step["vectors_s"] = round(time.perf_counter() - start, 1)
                    # Any question will do: every stored vector is compared with it.
                    step["meaning_search_ms"] = timed(
                        lambda: meaning.nearest(lib.conn, QUESTION, "random@1", 50)
                    )
                step.update(space(lib.conn, home))
                step["database_per_text"] = round(step["database_mb"] / text_mb, 2)
                step["search_ms"] = {
                    name: timed(lambda q=q: search.search(lib.conn, q))
                    for name, q in queries.items()
                }
                print(json.dumps(step), flush=True)
                results.append(step)
    finally:
        if not args.keep and not args.home:
            shutil.rmtree(home, ignore_errors=True)
    return results


if __name__ == "__main__":
    main(sys.argv[1:])
