"""Opening the archive database and keeping its schema up to date.

The schema lives in numbered SQL files under ``migrations/``. Each runs once, inside a
transaction, and is recorded in ``schema_migrations``. To change the schema, add a new
file; never edit one that has already run on a real archive.
"""

import sqlite3
from importlib import resources
from pathlib import Path

from .clock import utc_now

MIN_SQLITE = (3, 37, 0)  # STRICT tables need 3.37


def connect(path: Path | str) -> sqlite3.Connection:
    """Open (or create) an archive database with the settings this app relies on."""
    if sqlite3.sqlite_version_info < MIN_SQLITE:
        raise RuntimeError(
            f"SQLite {sqlite3.sqlite_version} is too old; need {'.'.join(map(str, MIN_SQLITE))}+"
        )
    # isolation_level=None: we open transactions ourselves with BEGIN, so nothing is implicit.
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")  # readers never block the writer
        conn.execute("PRAGMA synchronous = FULL")  # survive power loss after COMMIT
    _require_fts5(conn)
    migrate(conn)
    return conn


def _require_fts5(conn: sqlite3.Connection) -> None:
    try:
        conn.execute("CREATE VIRTUAL TABLE temp.fts5_probe USING fts5(x)")
        conn.execute("DROP TABLE temp.fts5_probe")
    except sqlite3.OperationalError as exc:  # pragma: no cover - depends on the platform
        raise RuntimeError("this SQLite build lacks FTS5, which search needs") from exc


def _migration_files() -> list[tuple[int, str, str]]:
    folder = resources.files("lifelong") / "migrations"
    found = []
    for item in folder.iterdir():
        if item.name.endswith(".sql"):
            number = int(item.name.split("_", 1)[0])
            found.append((number, item.name, item.read_text(encoding="utf-8")))
    return sorted(found)


def migrate(conn: sqlite3.Connection) -> list[str]:
    """Apply every migration that has not run yet. Returns the names it applied."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL) STRICT"
    )
    done = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
    applied = []
    for number, name, sql in _migration_files():
        if number in done:
            continue
        rebuild = REBUILD_MARK in sql.splitlines()[0]
        if rebuild:  # these pragmas are ignored inside a transaction, so set them first
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.execute("PRAGMA legacy_alter_table = ON")
        conn.execute("BEGIN IMMEDIATE")
        try:
            for statement in _split_sql(sql):
                conn.execute(statement)
            if rebuild and (broken := conn.execute("PRAGMA foreign_key_check").fetchall()):
                raise RuntimeError(f"{name} would break {len(broken)} reference(s); not applied")
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (number, name, utc_now()),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            if rebuild:
                conn.execute("PRAGMA legacy_alter_table = OFF")
                conn.execute("PRAGMA foreign_keys = ON")
        applied.append(name)
    return applied


# A migration that rebuilds a table (SQLite cannot change a constraint in place) starts
# with this line. It runs with foreign keys off, as SQLite's own procedure says, and
# every reference is checked before it commits.
REBUILD_MARK = "-- pragma: foreign_keys=off"


def _split_sql(script: str) -> list[str]:
    """Split a migration into statements, keeping CREATE TRIGGER ... END blocks whole."""
    statements, buffer = [], []
    for line in script.splitlines():
        buffer.append(line)
        candidate = "\n".join(buffer).strip()
        if candidate and sqlite3.complete_statement(candidate):
            statements.append(candidate)
            buffer = []
    leftover = "\n".join(buffer).strip()
    if leftover and not all(
        part.strip().startswith("--") or not part.strip() for part in leftover.splitlines()
    ):
        raise ValueError(f"incomplete SQL statement at end of migration: {leftover[:80]!r}")
    return statements


class Transaction:
    """``with Transaction(conn):`` runs a block atomically: all of it commits, or none of it."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def __enter__(self) -> sqlite3.Connection:
        self.conn.execute("BEGIN IMMEDIATE")
        return self.conn

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.conn.execute("ROLLBACK" if exc_type else "COMMIT")
        return False
