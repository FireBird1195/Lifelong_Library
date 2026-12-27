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
import shutil
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import catalogue, quality
from . import db as dbmod
from .blobs import BlobStore
from .clock import utc_now
from .ids import new_id
from .parsers import ParseResult, UnreadableFile
from .parsers.captions import parse_captions
from .parsers.epub import parse_epub
from .parsers.mobi import parse_mobi
from .parsers.pdf import parse_pdf
from .parsers.web import parse_web

PARSERS = {
    ".pdf": ("application/pdf", parse_pdf),
    ".epub": ("application/epub+zip", parse_epub),
    ".mobi": ("application/x-mobipocket-ebook", parse_mobi),
    ".azw3": ("application/vnd.amazon.mobi8-ebook", parse_mobi),
    ".azw": ("application/vnd.amazon.ebook", parse_mobi),
    ".srt": ("application/x-subrip", parse_captions),
    ".vtt": ("text/vtt", parse_captions),
    ".html": ("text/html", parse_web),
    ".htm": ("text/html", parse_web),
}
TRANSCRIPTS = {".srt", ".vtt"}  # imported as talks unless you say otherwise
WEB_PAGES = {".html", ".htm"}  # imported as articles unless you say otherwise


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
    restricted: bool = False  # encrypted only against printing or copying; opened normally
    pages_low_quality: list[int] = field(default_factory=list)  # text looks garbled (scans)
    unit: str = "page"  # "section" for e-books, which have no fixed pages

    def summary(self) -> str:
        name = Path(self.path).name
        line = f"{self.status:8} {name}: {self.pages} {self.unit}s, edition {self.edition_id}"
        if self.pages_without_text:
            line += f" (no text on {self.unit}s {page_ranges(self.pages_without_text)}"
            if self.unit == "page":
                line += f"; to read them as images: lib ocr {self.edition_id}"
            line += ")"
        if self.pages_low_quality:
            line += (
                f" (text looks garbled on {self.unit}s {page_ranges(self.pages_low_quality)},"
                f" perhaps a poor scan: check those {self.unit}s before quoting them)"
            )
        if self.restricted:
            line += " (copy/print-restricted PDF, opened without a password)"
        return line


def page_ranges(pages: list[int]) -> str:
    """[1, 2, 3, 5, 7, 8] -> '1-3, 5, 7-8'."""
    parts, run = [], []
    for page in sorted(pages):
        if run and page != run[-1] + 1:
            parts.append(str(run[0]) if len(run) == 1 else f"{run[0]}-{run[-1]}")
            run = []
        run.append(page)
    if run:
        parts.append(str(run[0]) if len(run) == 1 else f"{run[0]}-{run[-1]}")
    return ", ".join(parts)


class NotEnoughSpace(OSError):
    """The disk does not have room for the file and its index."""


# Room needed beyond the file itself: its copy in the blob store, plus the database and
# index growth, which the scale probe measured at about 4 times the text (docs/limits.md).
SPACE_FACTOR = 2
SPACE_MARGIN = 50 * 1024 * 1024
ORPHAN_MIN_AGE_S = 3600  # an import in progress may hold an unrecorded file for a while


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
        if suffix in TRANSCRIPTS and kind == "book":
            kind = "talk"
        if suffix in WEB_PAGES and kind == "book":
            kind = "article"

        self._check_space(path)
        sha, size, new = self.blobs.put(path)

        reused = self._existing_edition(sha, work_id)
        if reused is not None:
            return self._receipt_for(path, reused, status="reused")

        try:
            parsed: ParseResult = parse(self.blobs.path_for(sha))
            parsed.report["pages_low_quality"] = [
                b.file_page or b.seq for b in parsed.blocks if quality.problem(b.text)
            ]
        except UnreadableFile as exc:
            self._forget_unrecorded(sha, new)  # a refused file leaves nothing behind
            # The parser read the stored copy, named by its hash: name the file you added.
            raise UnreadableFile(str(exc).replace(sha, path.name)) from exc
        except BaseException:
            self._forget_unrecorded(sha, new)
            raise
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
                (edition_id, work_id, sha, label, source_url or parsed.source_url, privacy, now),
            )
            rendition_id = self._write_rendition(conn, edition_id, parsed, now)
            self._record_facts(conn, work_id, edition_id, path, parsed, title, author)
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
            unit=parsed.report.get("unit", "page"),
            pages_without_text=parsed.report.get("pages_without_text", []),
            restricted=parsed.report.get("opened_with_restrictions", False),
            pages_low_quality=parsed.report["pages_low_quality"],
        )

    @staticmethod
    def _record_facts(conn, work_id, edition_id, path, parsed, title, author) -> None:
        """Say where the title, author and years came from (see catalogue.py)."""
        known = catalogue.current(conn, work_id)
        if "title" not in known:
            if title:
                catalogue.record(conn, work_id, "title", title, source="owner")
            elif parsed.title:
                catalogue.record(conn, work_id, "title", parsed.title, source="file")
            else:  # the file name is only a guess at the title
                catalogue.record(conn, work_id, "title", path.stem, source="guess")
        if "author" not in known:
            if author:
                catalogue.record(conn, work_id, "author", author, source="owner")
            elif parsed.author:
                catalogue.record(conn, work_id, "author", parsed.author, source="file")
        if parsed.published and "first_published" not in known:
            catalogue.record(conn, work_id, "first_published", parsed.published, source="file")
            known = catalogue.current(conn, work_id)
        first, this_edition = catalogue.guess_years(parsed.blocks)
        if first and "first_published" not in known:
            catalogue.record(conn, work_id, "first_published", first, source="guess")
        if this_edition:
            catalogue.record(
                conn,
                work_id,
                "edition_published",
                this_edition,
                source="guess",
                edition_id=edition_id,
            )

    def _check_space(self, path: Path) -> None:
        needed = path.stat().st_size * SPACE_FACTOR + SPACE_MARGIN
        free = shutil.disk_usage(self.home).free
        if free < needed:
            raise NotEnoughSpace(
                f"not enough free disk space: {free // 2**20} MB free, about"
                f" {needed // 2**20} MB needed to import {path.name}"
            )

    def _forget_unrecorded(self, sha: str, newly_stored: bool) -> None:
        if not newly_stored:
            return
        if self.conn.execute("SELECT 1 FROM blob WHERE sha256 = ?", (sha,)).fetchone() is None:
            self.blobs.path_for(sha).unlink(missing_ok=True)

    # ---- housekeeping ------------------------------------------------------------------

    def unrecorded_files(self, min_age_s: int = ORPHAN_MIN_AGE_S) -> list[Path]:
        """Files in the store that no record refers to, left by an import that crashed.

        Files younger than ``min_age_s`` are skipped: an import running right now copies
        its file before it records it.
        """
        recorded = {r[0] for r in self.conn.execute("SELECT sha256 FROM blob")}
        cutoff = time.time() - min_age_s
        found = [
            p
            for p in self.blobs.root.glob("??/*")
            if p.name not in recorded and p.stat().st_mtime < cutoff
        ]
        staging = self.blobs.root / "_staging"
        if staging.is_dir():
            found += [p for p in staging.iterdir() if p.stat().st_mtime < cutoff]
        return sorted(found)

    def clean(self, min_age_s: int = ORPHAN_MIN_AGE_S) -> list[Path]:
        """Remove files no record refers to. Recorded files are never touched."""
        removed = []
        for path in self.unrecorded_files(min_age_s):
            path.unlink(missing_ok=True)
            removed.append(path)
        return removed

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
            pages=report.get("pages", report.get("sections", 0)),
            unit=report.get("unit", "page"),
            pages_without_text=report.get("pages_without_text", []),
            restricted=report.get("opened_with_restrictions", False),
            pages_low_quality=report.get("pages_low_quality", []),
        )

    @staticmethod
    def _write_rendition(conn, edition_id: str, parsed: ParseResult, now: str) -> str:
        # Fields that are None are left out, so adding a field never changes the hash of
        # what an older parser made.
        payload = json.dumps(
            [{k: v for k, v in b.__dict__.items() if v is not None} for b in parsed.blocks],
            ensure_ascii=False,
            sort_keys=True,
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
            " start_ms, end_ms, region, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                    None if b.region is None else json.dumps(b.region, sort_keys=True),
                    None if b.detail is None else json.dumps(b.detail, ensure_ascii=False),
                )
                for b in parsed.blocks
            ],
        )
        return rendition_id

    def add_derived_rendition(self, edition_id: str, parsed: ParseResult) -> str:
        """Save a rendition made from an earlier one (OCR, layout) and search it from now on.

        The file and earlier renditions are untouched, so citations made on them still
        open. If the edition is the one search uses for its work, search moves to this.
        """
        now = utc_now()
        with dbmod.Transaction(self.conn) as conn:
            rendition_id = self._write_rendition(conn, edition_id, parsed, now)
            conn.execute(
                "UPDATE active_rendition SET rendition_id = ?, activated_at = ?"
                " WHERE edition_id = ?",
                (rendition_id, now, edition_id),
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
