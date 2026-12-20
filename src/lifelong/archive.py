"""The archive: importing files as works, editions and renditions.

Importing is idempotent: the same bytes never become duplicate evidence, so running an
import twice is harmless. The order of steps matters:

1. Save the original file in the blob store (atomic, before the database refers to it).
2. Parse it outside any transaction (parsing is slow and may fail).
3. In ONE transaction, record the blob, work, edition, rendition and blocks, and make the
   new edition the one search uses. If anything fails, nothing is recorded.
"""

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from . import db as dbmod
from .blobs import BlobStore
from .clock import utc_now
from .ids import new_id
from .parsers import ParseResult
from .parsers.pdf import parse_pdf

PARSERS = {".pdf": ("application/pdf", parse_pdf)}


@dataclass
class Receipt:
    """What happened to one imported file."""

    path: str
    status: str  # ready | reused | partial | no_text
    work_id: str
    edition_id: str
    rendition_id: str
    sha256: str
    pages: int
    pages_without_text: list[int] = field(default_factory=list)

    def summary(self) -> str:
        line = (
            f"{self.status:8} {Path(self.path).name}: {self.pages} pages, edition {self.edition_id}"
        )
        if self.pages_without_text:
            line += f" (no text on pages {', '.join(map(str, self.pages_without_text))})"
        return line


class Library:
    """One private library: a folder holding the archive database and the blob store."""

    def __init__(self, home: Path):
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.blobs = BlobStore(self.home / "blobs")
        self.conn = dbmod.connect(self.home / "archive.sqlite")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Library":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---- importing -------------------------------------------------------------------

    def add_file(
        self,
        path: Path,
        *,
        work_id: str | None = None,
        title: str | None = None,
        author: str | None = None,
        kind: str = "book",
        label: str | None = None,
        source_url: str | None = None,
        privacy: str = "private",
    ) -> Receipt:
        path = Path(path)
        suffix = path.suffix.lower()
        if suffix not in PARSERS:
            raise ValueError(f"no parser for {suffix or 'files without an extension'} yet")
        media_type, parse = PARSERS[suffix]

        sha, size, _ = self.blobs.put(path)

        reused = self._existing_edition(sha, work_id)
        if reused is not None:
            return self._receipt_for(path, reused, status="reused")

        parsed: ParseResult = parse(self.blobs.path_for(sha))
        now = utc_now()
        with dbmod.Transaction(self.conn) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO blob (sha256, size_bytes, media_type, stored_at)"
                " VALUES (?, ?, ?, ?)",
                (sha, size, media_type, now),
            )
            if work_id is None:
                work_id = new_id("work")
                conn.execute(
                    "INSERT INTO work (id, title, author, kind, created_at) VALUES (?, ?, ?, ?, ?)",
                    (
                        work_id,
                        title or parsed.title or path.stem,
                        author or parsed.author,
                        kind,
                        now,
                    ),
                )
            elif conn.execute("SELECT 1 FROM work WHERE id = ?", (work_id,)).fetchone() is None:
                raise KeyError(f"no work with id {work_id}")

            edition_id = new_id("edition")
            conn.execute(
                "INSERT INTO edition (id, work_id, blob_sha256, label, source_url, privacy,"
                " recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (edition_id, work_id, sha, label, source_url, privacy, now),
            )
            rendition_id = self._write_rendition(conn, edition_id, parsed, now)
            conn.execute(
                "INSERT INTO active_rendition (work_id, edition_id, rendition_id, activated_at)"
                " VALUES (?, ?, ?, ?) ON CONFLICT (work_id) DO UPDATE SET"
                " edition_id = excluded.edition_id, rendition_id = excluded.rendition_id,"
                " activated_at = excluded.activated_at",
                (work_id, edition_id, rendition_id, now),
            )
        return Receipt(
            path=str(path),
            status=parsed.report.get("status", "ready"),
            work_id=work_id,
            edition_id=edition_id,
            rendition_id=rendition_id,
            sha256=sha,
            pages=parsed.report.get("pages", len(parsed.blocks)),
            pages_without_text=parsed.report.get("pages_without_text", []),
        )

    def _existing_edition(self, sha: str, work_id: str | None) -> sqlite3.Row | None:
        """Same bytes, same evidence: find an edition that already holds this file."""
        query = "SELECT * FROM live_edition WHERE blob_sha256 = ?"
        args: tuple = (sha,)
        if work_id is not None:
            query += " AND work_id = ?"
            args = (sha, work_id)
        return self.conn.execute(query + " ORDER BY recorded_at LIMIT 1", args).fetchone()

    def _receipt_for(self, path: Path, edition: sqlite3.Row, status: str) -> Receipt:
        rendition = self.latest_rendition(edition["id"])
        report = json.loads(rendition["report_json"])
        return Receipt(
            path=str(path),
            status=status,
            work_id=edition["work_id"],
            edition_id=edition["id"],
            rendition_id=rendition["id"],
            sha256=edition["blob_sha256"],
            pages=report.get("pages", 0),
            pages_without_text=report.get("pages_without_text", []),
        )

    @staticmethod
    def _write_rendition(conn, edition_id: str, parsed: ParseResult, now: str) -> str:
        payload = json.dumps(
            [b.__dict__ for b in parsed.blocks], ensure_ascii=False, sort_keys=True
        ).encode("utf-8")
        rendition_id = new_id("rendition")
        conn.execute(
            "INSERT INTO rendition (id, edition_id, parser, parser_version, options_json,"
            " output_sha256, report_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                rendition_id,
                edition_id,
                parsed.parser,
                parsed.parser_version,
                json.dumps(parsed.options, sort_keys=True),
                hashlib.sha256(payload).hexdigest(),
                json.dumps(parsed.report, sort_keys=True),
                now,
            ),
        )
        conn.executemany(
            "INSERT INTO block (rendition_id, seq, kind, text, file_page, printed_label,"
            " start_ms, end_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    rendition_id,
                    b.seq,
                    b.kind,
                    b.text,
                    b.file_page,
                    b.printed_label,
                    b.start_ms,
                    b.end_ms,
                )
                for b in parsed.blocks
            ],
        )
        return rendition_id

    # ---- reading -----------------------------------------------------------------------

    def latest_rendition(self, edition_id: str) -> sqlite3.Row:
        row = self.conn.execute(
            "SELECT * FROM rendition WHERE edition_id = ? ORDER BY created_at DESC, rowid DESC"
            " LIMIT 1",
            (edition_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"edition {edition_id} has no rendition")
        return row

    def works(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT w.id, w.title, w.author, a.edition_id AS active_edition,"
            " (SELECT count(*) FROM edition e WHERE e.work_id = w.id) AS editions"
            " FROM work w LEFT JOIN active_rendition a ON a.work_id = w.id"
            " WHERE NOT EXISTS (SELECT 1 FROM deletion d"
            "                   WHERE d.target_kind = 'work' AND d.target_id = w.id)"
            " ORDER BY w.created_at"
        ).fetchall()

    def editions(self, work_id: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM live_edition WHERE work_id = ? ORDER BY recorded_at", (work_id,)
        ).fetchall()

    # ---- deleting ----------------------------------------------------------------------

    def delete_work(self, work_id: str, reason: str = "") -> None:
        """Record a deletion. Results and old citations stop resolving immediately."""
        with dbmod.Transaction(self.conn) as conn:
            if conn.execute("SELECT 1 FROM work WHERE id = ?", (work_id,)).fetchone() is None:
                raise KeyError(f"no work with id {work_id}")
            conn.execute(
                "INSERT OR IGNORE INTO deletion (target_kind, target_id, deleted_at, reason)"
                " VALUES ('work', ?, ?, ?)",
                (work_id, utc_now(), reason),
            )
