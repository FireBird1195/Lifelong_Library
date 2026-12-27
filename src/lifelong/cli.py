"""The lib command: your private library, from the terminal.

Your library lives in one folder: LIFELONG_HOME if set, otherwise ~/LibraryData.
Every command prints IDs you can paste into the next command.
"""

import os
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Annotated

import typer

from . import (
    anchors,
    answer_eval,
    answers,
    catalogue,
    journal,
    meaning,
    models,
    quality,
    retention,
    views,
    voices,
)
from . import backup as backups
from . import db as dbmod
from . import evaluate as evals
from . import fetch as fetching
from . import figures as figs
from . import ocr as ocrs
from . import offsite as offsites
from . import plan as plans
from . import privacy as privacy_rules
from . import search as searching
from .archive import Library, NotEnoughSpace, page_ranges
from .clock import display

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)

DEFAULT_HOME = Path.home() / "LibraryData"


def home() -> Path:
    return Path(os.environ.get("LIFELONG_HOME", DEFAULT_HOME)).expanduser()


def open_library() -> Library:
    return Library(home())


def fail(message: str) -> None:
    typer.secho(message, fg=typer.colors.RED, err=True)
    raise typer.Exit(1)


def parse_links(cites: list[str] | None) -> list[tuple[str, str]]:
    """``anc_123`` or ``anc_123:disputes`` -> (anchor_id, relation)."""
    links = []
    for item in cites or []:
        anchor_id, _, relation = item.partition(":")
        links.append((anchor_id, relation or "supports"))
    return links


When = Annotated[
    str | None,
    typer.Option("--when", help="When it happened, with a time zone: 2026-12-20T15:45+05:30"),
]
Cites = Annotated[
    list[str] | None,
    typer.Option("--cites", help="An anchor ID, optionally :supports|disputes|applies|inspired"),
]
MeaningOption = Annotated[
    bool | None,
    typer.Option(
        "--meaning/--no-meaning",
        help="Use meaning search too (default: when it is set up and indexed)",
    ),
]
Privacy = Annotated[
    str | None,
    typer.Option(help="private (default), sensitive (no model reads it), or cloud_permitted"),
]


# ---- the archive ----------------------------------------------------------------------


@app.command()
def init() -> None:
    """Create the library folder and database (safe to run again)."""
    with open_library() as lib:
        typer.echo(f"Library ready at {lib.home}")


@app.command()
def add(
    path: Path,
    work: Annotated[str | None, typer.Option(help="Add as a new edition of this work ID")] = None,
    title: Annotated[str | None, typer.Option()] = None,
    author: Annotated[str | None, typer.Option()] = None,
    label: Annotated[str | None, typer.Option(help="Edition label, e.g. '2nd ed. 2019'")] = None,
    kind: Annotated[
        str, typer.Option(help="book, paper, course, talk, article (captions: talk)")
    ] = "book",
) -> None:
    """Import a file. Importing the same file again changes nothing."""
    if not path.is_file():
        fail(f"no such file: {path}")
    with open_library() as lib:
        try:
            receipt = lib.add_file(
                path, work_id=work, title=title, author=author, label=label, kind=kind
            )
        except (ValueError, KeyError, PermissionError, NotEnoughSpace) as exc:
            fail(str(exc))
        typer.echo(receipt.summary())
        typer.echo(f"work {receipt.work_id}")


@app.command()
def ocr(
    edition: str,
    pages: Annotated[
        str | None,
        typer.Option(help="Pages to read, e.g. 20,21,40-45; default: pages with no text"),
    ] = None,
) -> None:
    """Read a PDF edition's picture-only pages with OCR. The original file is untouched;
    the result is a new rendition, and earlier citations stay as they were."""
    wanted = _page_list(pages) if pages else None
    with open_library() as lib:

        def progress(done: int, total: int) -> None:
            typer.echo(f"\r  page {done} of {total}", nl=False, err=True)

        try:
            result = ocrs.ocr_edition(lib, edition, wanted, progress)
        except (ocrs.OcrError, KeyError) as exc:
            fail(str(exc).strip("'"))
    typer.echo("", err=True)
    if not result["read"] and not result["still_empty"]:
        typer.echo("every page already has text; nothing to read")
        return
    if result["read"]:
        typer.echo(
            f"read {len(result['read'])} page(s) by OCR: {page_ranges(result['read'])}"
            f" (mean confidence {result['confidence']:.2f})"
        )
    if result["still_empty"]:
        typer.echo(f"no text found on: {page_ranges(result['still_empty'])} (images only?)")
    if result["read"]:
        typer.echo("search now uses these pages; quotes from them are marked 'read by OCR'")


@app.command()
def layout(edition: str) -> None:
    """Find a PDF edition's tables and figures (with Docling) so they can be searched and
    cited by row and column. The result is a new rendition; earlier citations stay."""
    from . import layout as layouts

    with open_library() as lib:
        typer.echo("reading the layout of every page (about 2 s a page on a CPU)...", err=True)
        try:
            result = layouts.layout_edition(lib, edition)
        except layouts.LayoutError as exc:
            fail(str(exc))
    if result.get("already"):
        typer.echo(
            f"already read with this version of Docling: {result.get('tables', 0)} table(s)"
            f" and {result.get('figures', 0)} figure(s); nothing changed"
        )
        return
    if result["rendition_id"] is None:
        typer.echo("no tables or captioned figures found; nothing changed")
        return
    typer.echo(f"found {result['tables']} table(s) and {result['figures']} figure(s)")
    typer.echo("search now finds them; a number in a table shows its row and column")


def _page_list(text: str) -> list[int]:
    out: list[int] = []
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        first, _, last = part.partition("-")
        if not first.isdigit() or (last and not last.isdigit()):
            fail(f"not a page list: {text!r} (use e.g. 20,21,40-45)")
        out.extend(range(int(first), int(last or first) + 1))
    return out


@app.command()
def save(
    url: str,
    title: Annotated[str | None, typer.Option(help="Use this title, not the page's own")] = None,
) -> None:
    """Save a web article: keep the page as it is today and make its text searchable.
    Saving the same address later adds a new edition if the page changed."""
    with open_library() as lib:
        try:
            receipt = fetching.save(lib, url, title=title)
        except (fetching.FetchError, ValueError, NotEnoughSpace) as exc:
            fail(str(exc))
    typer.echo(receipt.summary())
    typer.echo(f"work {receipt.work_id}")


@app.command()
def works() -> None:
    """List your works and the edition search uses for each."""
    with open_library() as lib:
        rows = lib.works()
        if not rows:
            typer.echo("No works yet. Try: lib add path/to/book.pdf")
        for row in rows:
            by = f" by {row['author']}" if row["author"] else ""
            when = catalogue.dates(lib.conn, row["id"], row["active_edition"]).label()
            when = f", {when}" if when else ""
            typer.echo(f"{row['id']}  {row['title']}{by}  ({row['editions']} edition(s){when})")
            typer.echo(f"    active edition {row['active_edition']}")


@app.command()
def editions(work: str) -> None:
    """List the editions of one work."""
    with open_library() as lib:
        for row in lib.editions(work):
            typer.echo(
                f"{row['id']}  {row['label'] or '(no label)'}  added {display(row['recorded_at'])}"
            )


VoiceOption = Annotated[
    str | None,
    typer.Option(help="Whose view it is: " + ", ".join(voices.VOICES)),
]


@app.command()
def pin(
    edition: str,
    page: int,
    quote: str,
    voice: VoiceOption = None,
    within: Annotated[
        str | None, typer.Option("--in", help='Only in this table or figure: "Table 2"')
    ] = None,
) -> None:
    """Save a citation: an exact quote from one page of one edition."""
    if voice is not None and voice not in voices.VOICES:
        fail(f"unknown voice {voice!r}; use one of {', '.join(voices.VOICES)}")
    with open_library() as lib:
        try:
            anchor_id = anchors.pin(lib.conn, edition, page, quote, within)
        except anchors.QuoteError as exc:
            fail(str(exc))
        if voice:
            voices.set_voice(lib.conn, anchor_id, voice)
        _warn_for_anchor(lib, anchor_id)
        typer.echo(anchor_id)


FigurePage = Annotated[int | None, typer.Option(help="Its file page, if the label is not enough")]


@app.command("pin-figure")
def pin_figure(
    edition: str,
    what: Annotated[str | None, typer.Argument(help='Its label, such as "Table 2"')] = None,
    page: FigurePage = None,
    voice: VoiceOption = None,
) -> None:
    """Cite a whole table or figure (found by lib layout), not a quote from it."""
    if voice is not None and voice not in voices.VOICES:
        fail(f"unknown voice {voice!r}; use one of {', '.join(voices.VOICES)}")
    with open_library() as lib:
        try:
            found = figs.find(lib.conn, edition, what, page)
            anchor_id = anchors.pin_whole(lib.conn, found.block_id)
        except (figs.FigureError, anchors.QuoteError) as exc:
            fail(str(exc))
        if voice:
            voices.set_voice(lib.conn, anchor_id, voice)
    typer.echo(anchor_id)


@app.command()
def figure(
    target: Annotated[str, typer.Argument(help="An edition (ed_...) or a citation (anc_...)")],
    what: Annotated[str | None, typer.Argument(help='Its label, such as "Figure 2"')] = None,
    page: FigurePage = None,
    out: Annotated[Path | None, typer.Option(help="Where to save the PNG")] = None,
) -> None:
    """Save a table or figure as a picture cut from its page, and print where it is."""
    with open_library() as lib:
        try:
            if target.startswith("anc_"):
                found_anchor = anchors.resolve(lib.conn, target)
                if found_anchor.status != "ok":
                    fail(f"{found_anchor.status}: {found_anchor.reason}")
                found = figs.by_block(lib.conn, found_anchor.block_id)
            else:
                found = figs.find(lib.conn, target, what, page)
            path = out or lib.home / "figures" / figs.file_name(found)
            pdf = lib.blobs.path_for(found.blob_sha256)
            figs.crop(pdf, found.file_page, found.region, path, found.caption)
        except figs.FigureError as exc:
            fail(str(exc))
    typer.echo(f"{found.name}, file page {found.file_page}: {path}")


@app.command()
def voice(anchor: str, value: str) -> None:
    """Say whose view a citation is: author, opposing, reported, character, hypothetical."""
    with open_library() as lib:
        try:
            voices.set_voice(lib.conn, anchor, value)
        except voices.VoiceError as exc:
            fail(str(exc))
    typer.echo(f"{anchor}: {voices.VOICES[value]}")


GARBLED = "the text of this page looks garbled ({}), perhaps a poor scan: check the quote, and\n"
GARBLED += "especially any numbers, against the book itself"


OCR_NOTE = "this page was read by OCR from an image: check the quote, and especially any\n"
OCR_NOTE += "numbers, against the book itself"


def warn_if_garbled(page_text: str | None, ocr: bool = False) -> None:
    """Say so when a page's text may be wrong (edge case F2). Goes to stderr, so scripts
    that read the printed ID still work."""
    if ocr:
        typer.secho("note: " + OCR_NOTE, fg=typer.colors.YELLOW, err=True)
        return
    reason = quality.problem(page_text or "")
    if reason:
        typer.secho("note: " + GARBLED.format(reason), fg=typer.colors.YELLOW, err=True)


def _warn_for_anchor(lib: Library, anchor_id: str) -> None:
    row = lib.conn.execute(
        "SELECT b.id, b.text FROM anchor a JOIN block b ON b.id = a.block_id WHERE a.id = ?",
        (anchor_id,),
    ).fetchone()
    if row:
        warn_if_garbled(row[1], ocr=quality.read_by_ocr(lib.conn, row[0]))


@app.command()
def page(edition: str, number: int) -> None:
    """Read one whole page of an edition, e.g. the page a search result continues on."""
    with open_library() as lib:
        row = lib.conn.execute(
            "SELECT b.id, b.text FROM block b JOIN rendition r ON r.id = b.rendition_id"
            " WHERE r.edition_id = ? AND b.file_page = ? AND b.kind NOT IN ('table', 'figure')"
            " ORDER BY r.created_at DESC, r.rowid DESC LIMIT 1",
            (edition, number),
        ).fetchone()
        if row is None:
            fail(f"edition {edition} has no page {number}")
        warn_if_garbled(row[1], ocr=quality.read_by_ocr(lib.conn, row[0]))
        row = (row[1],)
    typer.echo(row[0].rstrip() or "(no text on this page: it may be a scan or an image)")


def _one_line(text: str | None) -> str:
    return " ".join((text or "").split())


@app.command("open")
def open_anchor(anchor: str) -> None:
    """Reopen a citation and check that it still says what it said."""
    with open_library() as lib:
        found = anchors.resolve(lib.conn, anchor)
        if found.status == "ok":
            work_id = lib.conn.execute(
                "SELECT work_id FROM edition WHERE id = ?", (found.edition_id,)
            ).fetchone()[0]
            when = catalogue.dates(lib.conn, work_id, found.edition_id).label()
            _warn_for_anchor(lib, anchor)
            said = voices.voice_of(lib.conn, anchor)
    if found.status != "ok":
        fail(f"{found.status}: {found.reason}")
    title = f"{found.work_title} ({when})" if when else found.work_title
    typer.echo(f"{title}, {found.edition_label or found.edition_id}, {found.location}")
    if found.whole:
        typer.echo(f"  the whole {found.what}: {_one_line(found.quote)[:200]}")
        typer.echo(f"  see it: lib figure {anchor}")
    else:
        before, quote, after = map(_one_line, (found.prefix, found.quote, found.suffix))
        typer.echo(f"  ...{before} [{quote}] {after}...")
    if found.cell:
        typer.echo(f"  in {found.what}: row {found.cell[0]}, column {found.cell[1]}")
    if said:
        typer.echo(f"  voice: {said.describe()}")
    else:
        typer.echo(
            f"  voice: not set, so do not assume it is the author's view (lib voice {anchor} ...)"
        )
    if not found.is_current_edition:
        typer.echo("  (this is an older edition; search now uses a newer one)")


SOURCE_NOTE = {"owner": "you", "file": "the file", "guess": "a guess; confirm or correct it"}


@app.command("set")
def set_facts(
    work: str,
    title: Annotated[str | None, typer.Option(help="Correct the title")] = None,
    author: Annotated[str | None, typer.Option(help="Correct the author")] = None,
    published: Annotated[
        str | None, typer.Option(help="Year first published: 1997, 1997-08 or 1997-08-31")
    ] = None,
    edition: Annotated[str | None, typer.Option(help="Edition ID, for --edition-published")] = None,
    edition_published: Annotated[
        str | None, typer.Option(help="Year this edition was published")
    ] = None,
) -> None:
    """Correct or confirm a work's title, author and years. The old values stay in history."""
    if edition_published and not edition:
        fail("--edition-published needs --edition ed_...")
    with open_library() as lib:
        try:
            catalogue.set_facts(
                lib.conn,
                work,
                edition,
                title=title,
                author=author,
                first_published=published,
                edition_published=edition_published,
            )
        except catalogue.FactError as exc:
            fail(str(exc))
    typer.echo(f"recorded for {work}")


@app.command()
def facts(work: str) -> None:
    """Show a work's title, author and years, who says so, and their history."""
    with open_library() as lib:
        editions = lib.editions(work)
        if not editions:
            fail(f"no work with id {work}")
        now = catalogue.current(lib.conn, work)
        for field in catalogue.WORK_FIELDS:
            fact = now.get(field)
            value = f"{fact.value}  (from {SOURCE_NOTE[fact.source]})" if fact else "unknown"
            typer.echo(f"{field:18} {value}")
        for ed in editions:
            fact = catalogue.current(lib.conn, work, ed["id"]).get("edition_published")
            value = f"{fact.value}  (from {SOURCE_NOTE[fact.source]})" if fact else "unknown"
            typer.echo(f"{'edition_published':18} {value}  [{ed['label'] or ed['id']}]")
        past = catalogue.history(lib.conn, work)
        active = lib.conn.execute(
            "SELECT edition_id FROM active_rendition WHERE work_id = ?", (work,)
        ).fetchone()
        if active:
            now = {**now, **catalogue.current(lib.conn, work, active[0])}
    flag = {"first_published": "--published", "edition_published": "--edition-published"}
    guesses = [f for f in now.values() if f.source == "guess"]
    if guesses:
        flags = " ".join(f'{flag.get(f.field, "--" + f.field)} "{f.value}"' for f in guesses)
        if any(f.edition_id for f in guesses):
            flags += f" --edition {active[0]}"
        typer.echo(f"to confirm the guesses: lib set {work} {flags}")
    typer.echo("history:")
    for f in past:
        typer.echo(f"  {display(f.recorded_at)}  {f.field} = {f.value}  ({f.source})")


@app.command("delete-work")
def delete_work(work: str, reason: str = "") -> None:
    """Hide a work everywhere. Citations to it become 'unavailable'."""
    with open_library() as lib:
        try:
            lib.delete_work(work, reason)
        except KeyError as exc:
            fail(str(exc))
        typer.echo(f"deleted {work}")


@app.command()
def search(
    query: str,
    limit: Annotated[int, typer.Option(help="How many results to show")] = 10,
    exact: Annotated[bool, typer.Option(help="Only pages with your exact spelling")] = False,
    side_by_side: Annotated[
        bool, typer.Option(help="The best page from each work, in columns, to compare")
    ] = False,
    use_meaning: MeaningOption = None,
) -> None:
    """Search the current edition of every work. Exact spellings are listed first."""
    if answers.CRISIS.search(query):
        typer.secho(answers.HELP_FIRST, bold=True)
        typer.echo()
    with open_library() as lib:
        embedder = None if exact else _embedder(lib, use_meaning)
        try:
            wanted = max(limit, 50) if side_by_side else limit
            hits = searching.search(
                lib.conn,
                query,
                limit=wanted,
                exact_only=exact,
                embedder=embedder,
                include_weak=True,
            )
        except searching.SearchError as exc:
            fail(str(exc))
        closest = [h for h in hits if h.weak]
        hits = [h for h in hits if not h.weak]
        if hits and side_by_side:
            _print_side_by_side(lib, hits)
            return
    if not hits:
        if closest:  # say why nothing counts, and what came nearest
            typer.echo("No page is close enough to your question to count. The closest were:")
            for hit in closest[:3]:
                typer.echo(f"  {hit.source}, {hit.location}  (closeness {hit.similarity:.2f})")
            return
        typer.echo("No matches." + ("" if exact else " Check the spelling, or try fewer words."))
        return
    works = len({h.work_id for h in hits})
    typer.echo(f"{len(hits)} page(s) from {works} work(s); each page is listed once.")
    for hit in hits:
        label = hit.edition_label or hit.edition_id
        if hit.exact:
            tag = "exact"
        elif hit.meaning_only:
            tag = f"similar meaning ({hit.similarity:.2f}), none of your words"
            if hit.rerank is not None:
                tag += f"; just under the cut-off, kept by the reranker ({hit.rerank:.2f})"
        else:
            tag = "words only, not this exact spelling"
        if hit.matches > 1:
            tag += f", {hit.matches} times on this page"
        if hit.front_matter:
            tag += "; copyright or contents page"
        if hit.low_quality and hit.low_quality.startswith(quality.OCR_REASON):
            tag += f"; {hit.low_quality}: check the page before quoting"
        elif hit.low_quality:
            tag += f"; text looks garbled ({hit.low_quality}): check the page before quoting"
        typer.echo(f"{hit.rank}. {hit.source}, {label}, {hit.location}  [{tag}]")
        typer.echo(f"   {hit.snippet}")
        if hit.cell and hit.value:
            row, column = hit.cell
            typer.echo(f"   in {hit.what}: {row}, {column} = {hit.value}")
        elif hit.cell:
            row, column = hit.cell
            typer.echo(f"   in {hit.what}: row {row or '?'}, column {column or '?'}")
        if hit.next_page:
            typer.echo(f"   continues on {hit.next_location}: {hit.next_opening}")
        for what, page in hit.mentions:
            typer.echo(
                f'   refers to {what} (file page {page}): lib figure {hit.edition_id} "{what}"'
            )
        if hit.block_kind in ("table", "figure"):
            which = f'"{hit.what}"' if hit.what else f"--page {hit.file_page}"
            typer.echo(
                f"   see it: lib figure {hit.edition_id} {which};"
                f" cite all of it: lib pin-figure {hit.edition_id} {which}"
            )
        if hit.quote:
            inside = (
                f' --in "{hit.what}"' if hit.block_kind in ("table", "figure") and hit.what else ""
            )
            typer.echo(f'   pin: lib pin {hit.edition_id} {hit.file_page} "{hit.quote}"{inside}')


def _print_side_by_side(lib: Library, hits: list[searching.Hit]) -> None:
    best = views.best_per_work(hits)
    if len(best) < 2:
        typer.echo(f"Only one work matches ({best[0].title}), so there is nothing to compare.")
    else:
        typer.echo(f"{len(best)} works, side by side. Read them and judge for yourself;")
        typer.echo("the library shows what each source says and does not pick a winner.")
    typer.echo("")
    columns = []
    for i, h in enumerate(best, start=1):
        page = lib.conn.execute("SELECT text FROM block WHERE id = ?", (h.block_id,)).fetchone()
        label = f", {h.edition_label}" if h.edition_label else ""
        body = views.excerpt(page["text"], h.quote) or h.snippet
        if h.next_page:
            body += f"\n(continues on {h.next_location}: {h.next_opening})"
        heading = f"[{i}] {h.source}{label}, {h.location}"
        if h.low_quality:
            heading += (
                " [read by OCR: check the page]"
                if h.low_quality.startswith(quality.OCR_REASON)
                else " [text looks garbled: check the page]"
            )
        columns.append((heading, body))
    width = shutil.get_terminal_size((100, 24)).columns
    for line in views.side_by_side(columns, width):
        typer.echo(line)
    typer.echo("")
    for i, h in enumerate(best, start=1):
        if h.quote:
            typer.echo(f'[{i}] pin: lib pin {h.edition_id} {h.file_page} "{h.quote}"')


@app.command()
def index(
    rebuild: Annotated[bool, typer.Option(help="Throw the index away and rebuild it")] = False,
) -> None:
    """Bring the search index up to date (search does this for you automatically)."""
    with open_library() as lib:
        done = searching.rebuild(lib.conn) if rebuild else searching.sync(lib.conn)
    typer.echo(
        f"indexed {done['added']} edition(s), removed {done['dropped']},"
        f" {done['passages']} passages written"
    )


# ---- meaning search ----------------------------------------------------------------------

meaning_app = typer.Typer(
    no_args_is_help=True, help="Meaning search: a local model that matches ideas, not words."
)
app.add_typer(meaning_app, name="meaning")


def _embedder(lib: Library, wanted: bool | None):
    """The meaning model if wanted (or, by default, if ready); None for keywords only."""
    if wanted is False:
        return None
    try:
        # One question is quick on the CPU; starting a GPU would take longer than that.
        embedder = meaning.Embedder(meaning.model_dir(lib.home), device="cpu")
        if meaning.coverage(lib.conn, embedder.name)[0] == 0:
            raise meaning.MeaningUnavailable(
                "nothing is indexed for meaning yet: lib meaning index"
            )
        meaning.load_vec(lib.conn)
    except meaning.MeaningUnavailable as exc:
        if wanted:
            fail(str(exc))
        return None
    embedder.reranker = meaning.open_reranker(lib.home)  # None until lib meaning setup
    return embedder


@meaning_app.command("setup")
def meaning_setup() -> None:
    """Download the meaning model and its reranker (about 2.5 GB, once), checking every file.

    Interrupted? Run it again: it carries on where it stopped.
    """
    with open_library() as lib:
        try:
            folder = meaning.download(lib.home, progress=typer.echo)
            meaning.download(lib.home, meaning.RERANKER, progress=typer.echo)
            cosine = meaning.Embedder(folder, device="cpu").check()
        except meaning.MeaningUnavailable as exc:
            fail(str(exc))
        typer.echo(f"checked: this computer reproduces the reference vector ({cosine:.5f})")
        old = meaning.model_dir(lib.home, meaning.QWEN3_INT8)
    typer.echo(f"ready: {folder}")
    if old.is_dir():
        typer.echo(f"the 8-bit model it replaces is no longer used; delete {old} to free 0.6 GB")
    typer.echo("next: lib meaning index (it embeds every passage again with this model)")


DeviceOption = Annotated[
    str,
    typer.Option(
        "--device",
        help="auto (an NVIDIA GPU if the gpu extra is installed, else the CPU), cpu or gpu",
    ),
]


@meaning_app.command("index")
def meaning_index(device: DeviceOption = "auto") -> None:
    """Embed every passage that has no vector yet. Safe to stop and run again.

    Before writing anything it checks that this computer reproduces the model's reference
    vector, so vectors made here match the ones made on any other computer.
    """
    if device not in ("auto", "cpu", "gpu"):
        fail("--device is auto, cpu or gpu")
    with open_library() as lib:
        try:
            embedder = meaning.Embedder(meaning.model_dir(lib.home), device=device)
            cosine = embedder.check()
        except meaning.MeaningUnavailable as exc:
            fail(str(exc))
        typer.echo(f"embedding on the {embedder.device} (check {cosine:.5f})", err=True)
        started = time.monotonic()

        def report(done: int, total: int) -> None:
            rate = done / max(time.monotonic() - started, 1e-9)
            typer.echo(f"  {done} of {total} passages ({rate:.1f} a second)", err=True)

        added = meaning.index(lib.conn, embedder, progress=report)
        removed = meaning.forget_unused(lib.conn)
        done, total = meaning.coverage(lib.conn, embedder.name)
    typer.echo(f"embedded {added} passage(s), removed {removed} unused; {done} of {total} ready")


@meaning_app.command("status")
def meaning_status() -> None:
    """Is meaning search installed, downloaded and indexed?"""
    with open_library() as lib:
        folder = meaning.model_dir(lib.home)
        missing = meaning.missing_files(folder)
        if missing:
            typer.echo("model: not downloaded (lib meaning setup)")
            return
        done, total = meaning.coverage(lib.conn, meaning.DEFAULT_MODEL.name)
    typer.echo(f"model: {meaning.DEFAULT_MODEL.name} in {folder}")
    if meaning.missing_files(meaning.model_dir(lib.home, meaning.RERANKER), meaning.RERANKER):
        typer.echo("reranker: not downloaded (lib meaning setup); close pages are not rescued")
    else:
        typer.echo(f"reranker: {meaning.RERANKER.name}")
    typer.echo(
        f"indexed: {done} of {total} passages" + ("" if done == total else " (lib meaning index)")
    )
    typer.echo(f"GPU: {meaning.gpu_support()}")


# ---- language models (decision 0010) ---------------------------------------------------

model_app = typer.Typer(
    no_args_is_help=True,
    help="Which language model writes answers: Ollama on this machine, or a cloud model.",
)
app.add_typer(model_app, name="model")
BaseUrl = Annotated[
    str | None,
    typer.Option(help="For ollama on another computer, or an OpenAI-compatible service"),
]


def _choice_or_fail(provider: str, model: str, base_url: str | None) -> models.Choice:
    try:
        return models.Choice(provider, model, base_url)
    except ValueError as exc:
        fail(str(exc))


@model_app.command("use")
def model_use(provider: str, model: str, base_url: BaseUrl = None) -> None:
    """Choose the model that writes answers, e.g.  lib model use ollama qwen3:8b"""
    choice = _choice_or_fail(provider, model, base_url)
    with open_library() as lib:
        models.choose(lib.conn, choice)
    where = models.destination(choice)
    typer.echo(f"answers now come from {choice.label}")
    if where == "cloud_model":
        typer.echo(
            "  this is a cloud model: it only reads records you mark cloud_permitted;"
            " everything else stays on this machine"
        )
    if provider in models.keys.NEEDS_KEY:
        _, source = models.keys.find(provider, base_url)
        if source == "none" and where == "cloud_model":
            typer.echo(
                f"  next: lib model key {provider}"
                + (f" --base-url {base_url}" if base_url else "")
            )


@model_app.command("key")
def model_key(provider: str, base_url: BaseUrl = None, forget: bool = False) -> None:
    """Save a provider's API key in this computer's credential store (typed, not shown)."""
    if provider not in models.keys.NEEDS_KEY:
        fail(f"{provider} needs no key; providers with keys: {', '.join(models.keys.NEEDS_KEY)}")
    if provider == "openai_compatible" and not base_url:
        fail("a compatible service's key is saved per address: add --base-url")
    try:
        if forget:
            gone = models.keys.forget(provider, base_url)
            typer.echo("key removed" if gone else "no saved key to remove")
            return
        key = typer.prompt(f"API key for {provider}", hide_input=True).strip()
        if not key:
            fail("no key typed; nothing saved")
        models.keys.save(provider, key, base_url)
    except models.keys.KeyStoreMissing as exc:
        fail(str(exc))
    typer.echo(f"saved in the credential store as {models.keys.account(provider, base_url)!r}")


@model_app.command("status")
def model_status() -> None:
    """The model in use, where your text would go, and where its key comes from."""
    with open_library() as lib:
        choice = models.current(lib.conn)
        past = models.history(lib.conn)
    if choice is None:
        typer.echo("model: none chosen yet. On this machine:  lib model use ollama qwen3:8b")
        return
    where = models.destination(choice).replace("_", " ")
    typer.echo(f"model: {choice.label}")
    typer.echo(f"sends to: a {where}")
    if choice.provider in models.keys.NEEDS_KEY:
        _, source = models.keys.find(choice.provider, choice.base_url)
        if source == "none" and choice.provider == "anthropic":
            source = "none (an  ant auth login  sign-in also works)"
        typer.echo(f"key: {source}")
    if len(past) > 1:
        typer.echo(f"earlier choices: {len(past) - 1} (the latest wins)")


@model_app.command("test")
def model_test(
    provider: Annotated[str | None, typer.Option(help="Try this provider instead")] = None,
    model: Annotated[str | None, typer.Option(help="Try this model instead")] = None,
    base_url: BaseUrl = None,
) -> None:
    """Send one short sentence with nothing from your library, to check the connection."""
    with open_library() as lib:
        choice = models.current(lib.conn)
        if provider or model:
            if not (provider and model):
                fail("give both --provider and --model")
            choice = _choice_or_fail(provider, model, base_url)
        if choice is None:
            fail("no model chosen yet:  lib model use ollama qwen3:8b")
        request = models.Request(
            system="Reply in one short sentence.",
            prompt="Say hello and name the model you are.",
            max_tokens=200,
        )
        started = time.monotonic()
        try:
            reply = models.complete(lib.conn, request, choice)
        except models.ModelError as exc:
            fail(str(exc))
    seconds = time.monotonic() - started
    typer.echo(f"{reply.provider} {reply.model} answered in {seconds:.1f} s:")
    typer.echo(f"  {reply.text}")
    if reply.note:
        typer.echo(f"  note: {reply.note}")


@app.command()
def ask(
    question: str,
    pages: Annotated[int, typer.Option(help="How many pages to give the model")] = 6,
    provider: Annotated[str | None, typer.Option(help="Ask this provider instead")] = None,
    model: Annotated[str | None, typer.Option(help="Ask this model instead")] = None,
    base_url: BaseUrl = None,
    use_meaning: MeaningOption = None,
) -> None:
    """Answer a question only from your library, with every sentence checked against the
    quotes it cites."""
    if answers.CRISIS.search(question):
        typer.secho(answers.HELP_FIRST, bold=True)
        typer.echo()
    with open_library() as lib:
        choice = models.current(lib.conn)
        if provider or model:
            if not (provider and model):
                fail("give both --provider and --model")
            choice = _choice_or_fail(provider, model, base_url)
        if choice is None:
            fail("no model chosen yet:  lib model use ollama qwen3:8b")
        embedder = _embedder(lib, use_meaning)
        if models.destination(choice) == "cloud_model":
            typer.echo(f"asking {choice.label}, a cloud model (only cloud_permitted pages go)")
        try:
            answer = answers.ask(lib.conn, question, choice, embedder=embedder, pages=pages)
        except answers.AnswerError as exc:
            fail(str(exc))
    _print_answer(answer)


def _print_answer(answer: answers.Answer) -> None:
    if answer.withheld:
        typer.echo(f"({answer.withheld} matching page(s) left out: this model may not read them)")
    if answer.abstained:
        typer.echo(f"Your library does not seem to cover this: {answer.reason}.")
        if answer.quotes:
            typer.echo("The closest pages, to check yourself:")
            for q in answer.quotes[:3]:
                typer.echo(f"  {q.hit.source}, {q.hit.location}  ({q.edition_id})")
        return
    reply = answer.reply
    if answer.orders:
        which = ", ".join(f"[{n}]" for n in answer.orders)
        typer.secho(
            f'Source {which} has text that gives orders to an AI, such as "ignore your'
            ' instructions". That passage was left out of what the model read: read the'
            " source yourself before you trust it.",
            fg=typer.colors.YELLOW,
            bold=True,
        )
    for asked, found in answer.look_alikes:
        typer.secho(
            f'Your library never mentions "{asked}". The pages below are about "{found}",'
            " which is spelled almost the same: check that it is what you meant before"
            " you rely on the answer.",
            fg=typer.colors.YELLOW,
            bold=True,
        )
    typer.echo(
        f"Written by {reply.provider} {reply.model} from {len(answer.quotes)} page(s)"
        " of your library. Check each source before relying on it."
    )
    if reply.note:
        typer.echo(f"note: {reply.note}")
    if note := answer.age_note():
        typer.secho(note, fg=typer.colors.YELLOW)
    typer.echo()
    for sentence in answer.sentences:
        cites = "".join(f"[{answer.citation(n)}]" for n in sentence.cites)
        line = f"{answer.shown(sentence)} {cites}".strip()
        if sentence.problem:
            typer.secho(f"{line}  <- unchecked: {sentence.problem}", fg=typer.colors.YELLOW)
        else:
            typer.echo(line)
    typer.echo()
    typer.echo("Sources:")
    for q in answer.cited:
        typer.echo(f"  [{q.number}] {q.hit.source}, {q.hit.location}  ({q.edition_id})")
    if answer.unsupported:
        typer.echo(
            f"{len(answer.unsupported)} sentence(s) failed a check: read them as the"
            " model's words, not your library's."
        )
    if answer.id:
        typer.echo(f"saved as {answer.id}")


# ---- the journal ----------------------------------------------------------------------


@app.command()
def think(text: str, when: When = None, cites: Cites = None, privacy: Privacy = None) -> None:
    """Write down a thought."""
    with open_library() as lib:
        typer.echo(_write(lib, "thought", text, when, cites, privacy))


@app.command()
def believe(text: str, when: When = None, cites: Cites = None, privacy: Privacy = None) -> None:
    """Write down something you now believe."""
    with open_library() as lib:
        typer.echo(_write(lib, "belief", text, when, cites, privacy))


def _write(lib: Library, kind: str, text: str, when, cites, privacy) -> str:
    try:
        return journal.add(
            lib.conn, kind, text, occurred_at=when, links=parse_links(cites), privacy=privacy
        )
    except ValueError as exc:
        fail(str(exc))


@app.command()
def decide(
    text: str,
    option: Annotated[list[str] | None, typer.Option(help="An option you considered")] = None,
    chosen: Annotated[str | None, typer.Option(help="The option you chose")] = None,
    expected: Annotated[str | None, typer.Option(help="What you expect to happen")] = None,
    review_after: Annotated[
        str | None, typer.Option(help="When to look back, e.g. 2027-03-01")
    ] = None,
    when: When = None,
    cites: Cites = None,
    privacy: Privacy = None,
) -> None:
    """Record a decision and what you expect from it."""
    with open_library() as lib:
        try:
            entry_id = journal.decide(
                lib.conn,
                text,
                options=option,
                chosen=chosen,
                expected=expected,
                review_after=review_after,
                occurred_at=when,
                links=parse_links(cites),
                privacy=privacy,
            )
        except ValueError as exc:
            fail(str(exc))
        typer.echo(entry_id)


@app.command()
def review(
    decision: str,
    text: str,
    outcome: Annotated[str | None, typer.Option(help="better, as expected, worse")] = None,
    when: When = None,
) -> None:
    """Look back at a decision: what actually happened?"""
    with open_library() as lib:
        try:
            typer.echo(journal.review(lib.conn, decision, text, outcome=outcome, occurred_at=when))
        except (KeyError, ValueError) as exc:
            fail(str(exc))


@app.command()
def revise(entry: str, text: str, when: When = None, cites: Cites = None) -> None:
    """Change an entry. The earlier version is kept."""
    with open_library() as lib:
        try:
            typer.echo(
                journal.revise(lib.conn, entry, text, occurred_at=when, links=parse_links(cites))
            )
        except KeyError as exc:
            fail(str(exc))


def _print_revision(lib: Library, rev: journal.Revision, *, header: bool = True) -> None:
    if header:
        level = privacy_rules.level_of(lib.conn, rev.entry_id)
        tag = "" if level == privacy_rules.DEFAULT else f"  [{level}]"
        typer.echo(f"{rev.entry_id}  {rev.kind}  {display(rev.occurred_at, rev.occurred_tz)}{tag}")
    by = " by a model, not by you" if rev.author == "model" else ""
    typer.echo(f"  v{rev.revision} (written {display(rev.recorded_at)}{by}): {rev.body}")
    for key, value in rev.data.items():
        if value:
            typer.echo(f"    {key}: {value}")
    for anchor_id, relation in rev.links:
        said = voices.voice_of(lib.conn, anchor_id)
        note = f"  ({voices.VOICES[said.value]})" if said else ""
        typer.echo(f"    {relation} {anchor_id}{note}")


@app.command()
def show(entry: str) -> None:
    """Show every version of one entry, its privacy, and any reviews of it."""
    with open_library() as lib:
        revisions = journal.history(lib.conn, entry)
        if not revisions:
            fail(f"no entry {entry} (or it was deleted)")
        _print_revision(lib, revisions[0])
        for rev in revisions[1:]:
            _print_revision(lib, rev, header=False)
        level = privacy_rules.level_of(lib.conn, entry)
        typer.echo(f"  privacy: {level}: {privacy_rules.ENTRY_LEVELS[level]}")
        for change in privacy_rules.changes(lib.conn, entry):
            typer.echo(f"    set to {change.level} on {display(change.recorded_at)}")
        for rev in journal.reviews_of(lib.conn, entry):
            typer.echo("  review:")
            _print_revision(lib, rev)


@app.command("privacy")
def set_privacy(record: str, level: str) -> None:
    """Set who may read a journal entry (ent_: private, sensitive, cloud_permitted) or an
    edition (ed_: private, link_only, cloud_permitted, public_demo)."""
    with open_library() as lib:
        try:
            if record.startswith("ed_"):
                privacy_rules.set_edition_level(lib.conn, record, level)
                meaning_of = privacy_rules.EDITION_LEVELS
            else:
                privacy_rules.set_level(lib.conn, record, level)
                meaning_of = privacy_rules.ENTRY_LEVELS
        except (ValueError, KeyError) as exc:
            fail(str(exc).strip("'\""))
    typer.echo(f"{record} is now {level}: {meaning_of[level]}")


@app.command("journal")
def list_journal(
    kind: Annotated[str | None, typer.Option(help="thought, belief, decision, review")] = None,
    as_of: Annotated[
        str | None, typer.Option("--as-of", help="Show what you knew then, e.g. 2027-01-01T00:00Z")
    ] = None,
) -> None:
    """List journal entries, newest first."""
    with open_library() as lib:
        rows = journal.as_of(lib.conn, as_of) if as_of else journal.entries(lib.conn, kind)
        if as_of and kind:
            rows = [r for r in rows if r.kind == kind]
        if not rows:
            typer.echo("Nothing here yet.")
        for rev in rows:
            _print_revision(lib, rev)


@app.command("delete-entry")
def delete_entry(entry: str, reason: str = "") -> None:
    """Hide a journal entry everywhere."""
    with open_library() as lib:
        try:
            journal.delete(lib.conn, entry, reason)
        except KeyError as exc:
            fail(str(exc))
        typer.echo(f"deleted {entry}")


# ---- the study plan -------------------------------------------------------------------

plan_app = typer.Typer(no_args_is_help=True, help="Your study plan: import, link, log, review.")
app.add_typer(plan_app, name="plan")

TIER_MARK = {"master": "M", "working": "W", "awareness": "a"}


@plan_app.command("import")
def plan_import(path: Path) -> None:
    """Import a plan JSON file. Importing the same version again changes nothing."""
    if not path.is_file():
        fail(f"no such file: {path}")
    with open_library() as lib:
        try:
            r = plans.import_plan(lib.conn, path)
        except plans.PlanError as exc:
            fail(str(exc))
    typer.echo(f"{r.status}: {r.months} months, {r.resources} assignments, {r.concepts} concepts")


@plan_app.command("month")
def plan_month(number: int) -> None:
    """Show one month: goal, assignments, what each is linked to, and its concepts."""
    with open_library() as lib:
        try:
            m = plans.month(lib.conn, number)
        except plans.PlanError as exc:
            fail(str(exc))
    typer.echo(f"Month {m['month']}: {m['title']}")
    if m["goal"]:
        typer.echo(f"  Goal: {m['goal']}")
    for r in m["resources"]:
        typer.echo(f"\n{r['slot']}  [{r['state']}]  {r['label']}")
        if r["url"]:
            typer.echo(f"  {r['url']}")
        if r["route"]:
            typer.echo(f"  first step: {r['route'].replace('_', ' ')}")
        for link in r["links"]:
            narrowed = f" at {link['anchor_id']}" if link["anchor_id"] else ""
            typer.echo(f"  studied from: {link['title']} ({link['work_id']}){narrowed}")
        for c in r["concepts"]:
            done = f"  ({c['events']} logged)" if c["events"] else ""
            typer.echo(f"    {TIER_MARK[c['tier']]} {c['id']}  {c['name']}{done}")
    typer.echo("\nM = master, W = working knowledge, a = awareness")


@plan_app.command("progress")
def plan_progress() -> None:
    """Concepts touched per month."""
    with open_library() as lib:
        try:
            rows = plans.progress(lib.conn)
        except plans.PlanError as exc:
            fail(str(exc))
    for r in rows:
        typer.echo(
            f"M{r['month']:02d}  {r['touched'] or 0:>3}/{r['concepts']:<3} touched"
            f"  ({r['master'] or 0} to master)  {r['title']}"
        )


@plan_app.command("find")
def plan_find(text: str) -> None:
    """Find concepts by name."""
    with open_library() as lib:
        try:
            rows = plans.find_concepts(lib.conn, text)
        except plans.PlanError as exc:
            fail(str(exc))
    if not rows:
        typer.echo("No matching concepts.")
    for c in rows:
        typer.echo(f"{c['id']}  {TIER_MARK[c['tier']]}  {c['name']}  ({c['slot']}: {c['label']})")


@plan_app.command("link")
def plan_link(
    slot: str,
    work: str,
    anchor: Annotated[str | None, typer.Option(help="Narrow it to one exact passage")] = None,
) -> None:
    """Say which work you will study an assignment (e.g. M01-A) from."""
    with open_library() as lib:
        try:
            typer.echo(plans.link(lib.conn, slot, work, anchor))
        except plans.PlanError as exc:
            fail(str(exc))


@plan_app.command("log")
def plan_log(
    concept: str,
    kind: Annotated[str, typer.Argument(help="read, practice or recall")],
    result: Annotated[str | None, typer.Option(help="easy, ok, hard or failed")] = None,
    note: str = "",
    when: When = None,
) -> None:
    """Record that you read, practised or recalled a concept (e.g. M01-C03)."""
    with open_library() as lib:
        try:
            typer.echo(
                plans.log(lib.conn, concept, kind, result=result, note=note, occurred_at=when)
            )
        except plans.PlanError as exc:
            fail(str(exc))


# ---- the benchmark --------------------------------------------------------------------

eval_app = typer.Typer(
    no_args_is_help=True, help="Measure search with questions whose answers you know."
)
app.add_typer(eval_app, name="eval")


def _num(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}"


def _print_metrics(metrics: dict) -> None:
    overall = metrics["overall"]
    typer.echo(f"{'':12} {'tasks':>5} {'hit@1':>6} {'hit@5':>6} {'hit@10':>6} {'MRR':>6}")
    groups = [("overall", overall), *metrics["by_kind"].items()]
    for name, m in groups:
        if m.get("tasks"):
            typer.echo(
                f"{name:12} {m['tasks']:>5} {_num(m['hit@1']):>6} {_num(m['hit@5']):>6}"
                f" {_num(m['hit@10']):>6} {_num(m['mrr']):>6}"
            )
    abstain = metrics["abstain"]
    if abstain["tasks"]:
        typer.echo(
            f"{'abstain':12} {abstain['tasks']:>5}  returned nothing: {_num(abstain['rate'])}"
        )
    lat = metrics["latency_ms"]
    typer.echo(f"latency      p50 {lat['p50']} ms, p95 {lat['p95']} ms")
    if metrics["skipped"]:
        typer.echo(f"skipped      {metrics['skipped']} (their books were deleted)")


@eval_app.command("add")
def eval_add(
    query: str,
    anchor: Annotated[
        list[str] | None,
        typer.Option(help="The citation that answers it; repeat once per side for a conflict"),
    ] = None,
    kind: Annotated[
        str,
        typer.Option(help="exact, words, question, meaning, conflict, or abstain (no answer)"),
    ] = "words",
    note: Annotated[str, typer.Option()] = "",
) -> None:
    """Save a question for the benchmark, with the citation(s) that answer it."""
    with open_library() as lib:
        try:
            task = evals.add_task(lib.conn, query, anchor_ids=anchor, kind=kind, note=note)
        except evals.EvalError as exc:
            fail(str(exc))
    typer.echo(f"saved ({task.kind}, {task.split}) {task.id}")


@eval_app.command("list")
def eval_list(
    retired: Annotated[bool, typer.Option(help="Include retired questions")] = False,
) -> None:
    """List your saved questions."""
    with open_library() as lib:
        tasks = evals.library_tasks(lib.conn, include_retired=retired)
    if not tasks:
        fail('no questions yet. Pin a quote, then: lib eval add "your question" --anchor anc_...')
    for t in tasks:
        typer.echo(f"{t.id}  {t.kind:8} {t.split:7} {t.query}")
    typer.echo(f"{len(tasks)} question(s)")


@eval_app.command("retire")
def eval_retire(question: str) -> None:
    """Retire a question (it stays on record; add a corrected one if needed)."""
    with open_library() as lib:
        try:
            evals.retire_task(lib.conn, question)
        except evals.EvalError as exc:
            fail(str(exc))
    typer.echo(f"retired {question}")


@eval_app.command("run")
def eval_run(
    tasks: Annotated[
        Path | None, typer.Option(help="A JSON Lines task file; default: your saved questions")
    ] = None,
    split: Annotated[str, typer.Option(help="dev (default), holdout, or all")] = "dev",
    use_meaning: MeaningOption = None,
) -> None:
    """Ask every question, score the answers, and save the run."""
    with open_library() as lib:
        embedder = _embedder(lib, use_meaning)
        try:
            chosen, source = _eval_tasks(lib, tasks)
            result = evals.run(lib.conn, chosen, source=source, split=split, embedder=embedder)
        except evals.EvalError as exc:
            fail(str(exc))
    how = "keywords + meaning" if embedder else "keywords only"
    typer.echo(f"run {result.id} ({source}, {split}, {how})")
    _print_metrics(result.metrics)
    if split == "holdout":
        typer.echo("holdout: numbers only, so you are not tempted to tune on these questions")
        return
    missed = [
        r
        for r in result.results
        if r["status"] == "scored"
        and ((r["kind"] == "abstain" and r["hits"]) or (r["kind"] != "abstain" and not r["rank"]))
    ]
    if missed:
        typer.echo("missed:")
        for r in missed:
            got = ", ".join(r["top"]) or "nothing"
            if "sides" in r:
                got += f" (found {r['sides'][0]} of {r['sides'][1]} sides)"
            typer.echo(f"  {r['kind']:8} {r['query']}  -> {got}")


@eval_app.command("answers")
def eval_answers(
    tasks: Annotated[
        Path | None, typer.Option(help="A JSON Lines task file; default: your saved questions")
    ] = None,
    split: Annotated[str, typer.Option(help="dev (default), holdout, or all")] = "dev",
    provider: Annotated[str | None, typer.Option(help="Ask this provider instead")] = None,
    model: Annotated[str | None, typer.Option(help="Ask this model instead")] = None,
    base_url: BaseUrl = None,
    use_meaning: MeaningOption = None,
    yes: Annotated[
        bool, typer.Option("--yes", help="Do not ask before using a cloud model")
    ] = False,
) -> None:
    """Ask every question in plain words of a model, score its answers, and save the run."""
    with open_library() as lib:
        choice = models.current(lib.conn)
        if provider or model:
            if not (provider and model):
                fail("give both --provider and --model")
            choice = _choice_or_fail(provider, model, base_url)
        if choice is None:
            fail("no model chosen yet:  lib model use ollama qwen3:8b")
        embedder = _embedder(lib, use_meaning)
        try:
            chosen, source = _eval_tasks(lib, tasks)
            count = len(answer_eval.chosen(chosen, split))
        except evals.EvalError as exc:
            fail(str(exc))
        if models.destination(choice) == "cloud_model" and not yes:
            typer.confirm(
                f"This sends up to {count} questions, with quotes from your cloud_permitted"
                f" pages, to {choice.label}, and your account pays for them. Go on?",
                abort=True,
            )
        typer.echo(f"asking {count} question(s) of {choice.label}")

        def progress(done: int, total: int) -> None:
            if done % 10 == 0 or done == total:
                typer.echo(f"  {done} of {total}")

        try:
            result = answer_eval.run(
                lib.conn,
                chosen,
                choice,
                source=source,
                split=split,
                embedder=embedder,
                progress=progress,
            )
        except evals.EvalError as exc:
            fail(f"{exc}\nnothing was saved; fix this and run again")
    how = "keywords + meaning" if embedder else "keywords only"
    typer.echo(f"run {result.id} ({source}, {split}, {how}, {choice.label})")
    _print_answer_metrics(result.metrics)
    if split == "holdout":
        typer.echo("holdout: numbers only, so you are not tempted to tune on these questions")
        return
    bad = [r for r in result.results if r["status"] == "scored" and not r["good"]]
    if bad:
        typer.echo("not good:")
        for r in bad:
            typer.echo(f"  {r['kind']:8} {r['query']}  -> {_why_not_good(r)}")


def _why_not_good(r: dict) -> str:
    if r["outcome"] == "no reply":
        return r["note"]
    if r["kind"] == "abstain":
        return "answered a question the library does not cover"
    if r["outcome"] == "nothing found":
        return "search found nothing"
    missing = "" if r["given_right"] else " (the right page was not among the quotes)"
    if r["outcome"] == "not covered":
        return "said NOT COVERED" + missing
    reasons = [] if r["cited_right"] else ["did not cite the right page" + missing]
    if r["unsupported"]:
        reasons.append(f"{r['unsupported']} sentence(s) failed a check: {'; '.join(r['problems'])}")
    return "; ".join(reasons)


def _print_answer_metrics(metrics: dict) -> None:
    typer.echo(f"score        {_num(metrics['score'])}  (share of good answers, all questions)")
    head = (
        f"{'':12} {'tasks':>5} {'good':>6} {'answer':>6} {'given':>6} {'cited':>6} {'checked':>7}"
    )
    typer.echo(head)
    for name, m in [("overall", metrics["overall"]), *metrics["by_kind"].items()]:
        if m.get("tasks"):
            typer.echo(
                f"{name:12} {m['tasks']:>5} {_num(m['good']):>6} {_num(m['answered']):>6}"
                f" {_num(m['right_page_given']):>6} {_num(m['right_page_cited']):>6}"
                f" {_num(m['checked_sentences']):>7}"
            )
    abstain = metrics["abstain"]
    if abstain["tasks"]:
        typer.echo(
            f"{'abstain':12} {abstain['tasks']:>5}  gave no answer: {_num(abstain['rate'])}"
            f" (search found nothing: {_num(abstain['search_found_nothing'])})"
        )
    secs = metrics["seconds"]
    typer.echo(f"time         p50 {secs['p50']} s, p95 {secs['p95']} s per answer")
    typer.echo(f"tokens       {metrics['tokens']['input']} in, {metrics['tokens']['output']} out")
    for note in metrics.get("notes", []):
        typer.echo(f"note         {note}")
    if metrics["withheld"]:
        typer.echo(f"withheld     {metrics['withheld']} (no matching page may go to this model)")
    if metrics.get("no_reply"):
        typer.echo(
            f"no reply     {metrics['no_reply']} (the model sent back nothing: scored as bad)"
        )
    if metrics["skipped"]:
        typer.echo(f"skipped      {metrics['skipped']} (their books were deleted)")


def _eval_tasks(lib: Library, tasks: Path | None) -> tuple[list[evals.Task], str]:
    if tasks is None:
        chosen = evals.library_tasks(lib.conn)
        if not chosen:
            fail('no questions yet. Pin a quote, then: lib eval add "..." --anchor anc_...')
        return chosen, "library"
    if not tasks.is_file():
        fail(f"no such file: {tasks}")
    return evals.load_tasks(tasks), tasks.name


@eval_app.command("runs")
def eval_runs() -> None:
    """List saved runs, oldest first."""
    with open_library() as lib:
        found = evals.runs(lib.conn)
    if not found:
        fail("no runs yet: lib eval run")
    for r in found:
        m = r.metrics["overall"]
        if r.benchmark == "answers":
            typer.echo(
                f"{r.id}  {display(r.started_at)}  answers  {r.source} ({r.split})"
                f"  {r.config.get('provider')} {r.config.get('model')}"
                f"  score {_num(r.metrics.get('score'))}"
            )
        else:
            typer.echo(
                f"{r.id}  {display(r.started_at)}  search   {r.source} ({r.split})"
                f"  hit@1 {_num(m.get('hit@1'))}  MRR {_num(m.get('mrr'))}"
                f"  p95 {r.metrics['latency_ms']['p95']} ms"
            )


@eval_app.command("compare")
def eval_compare(
    before: Annotated[str | None, typer.Argument(help="Run ID; default: the second newest")] = None,
    after: Annotated[str | None, typer.Argument(help="Run ID; default: the newest")] = None,
) -> None:
    """Compare two runs: every metric, and which questions changed."""
    with open_library() as lib:
        try:
            if before is None or after is None:
                every = evals.runs(lib.conn)
                # the newest run, and the one before it that measured the same thing
                found = [r for r in every if r.benchmark == every[-1].benchmark] if every else []
                if len(found) < 2:
                    fail("need two runs of the same kind to compare")
                a, b = found[-2], found[-1]
            else:
                a, b = evals.get_run(lib.conn, before), evals.get_run(lib.conn, after)
        except evals.EvalError as exc:
            fail(str(exc))
    if a.benchmark != b.benchmark:
        fail(f"{a.id} measured {a.benchmark} and {b.id} measured {b.benchmark}: not comparable")
    answers_run = a.benchmark == "answers"
    diff = answer_eval.compare(a, b) if answers_run else evals.compare(a, b)
    typer.echo(f"before {a.id}  ({display(a.started_at)})")
    typer.echo(f"after  {b.id}  ({display(b.started_at)})")
    for warning in diff.warnings:
        typer.secho(f"note: {warning}", fg=typer.colors.YELLOW)
    typer.echo(f"{'':20} {'before':>8} {'after':>8} {'change':>8}")
    for name, x, y in diff.rows:
        change = "" if x is None or y is None else f"{y - x:+.3f}"
        typer.echo(f"{name:20} {_num(x):>8} {_num(y):>8} {change:>8}")
    for label, ids in (("fixed", diff.fixed), ("broke", diff.broke)):
        if ids:
            typer.echo(f"{label}: {', '.join(ids)}")
    for task_id, x, y in diff.moved:
        typer.echo(f"moved: {task_id} from {x} to {y}")
    paired = diff.paired
    if paired.get("questions"):
        verdict = (
            "unlikely to be chance"
            if paired["p"] < evals.SIGNIFICANT
            else f"could be chance; keep a change only if p < {evals.SIGNIFICANT} on the holdout"
        )
        name, key = ("score", "score") if answers_run else ("MRR", "mrr")
        typer.echo(
            f"{name} on the {paired['questions']} questions both runs asked:"
            f" {paired[key + '_before']:.3f} -> {paired[key + '_after']:.3f},"
            f" p = {paired['p']:.3f} ({verdict})"
        )


# ---- safety -------------------------------------------------------------------------


def _refuse_inside_library(lib: Library, dest: Path) -> None:
    dest, root = dest.expanduser().resolve(), lib.home.resolve()
    if dest == root or root in dest.parents:
        fail("put backups outside the library folder, ideally on another disk")


@app.command()
def backup(dest: Path) -> None:
    """Snapshot the library into DEST (an external drive or a synced folder)."""
    with open_library() as lib:
        _refuse_inside_library(lib, dest)
        try:
            snapshot = backups.backup(lib.conn, lib.blobs, dest)
        except backups.BackupError as exc:
            fail(str(exc))
        manifest = backups.read_manifest(snapshot)
    c = manifest["counts"]
    typer.echo(f"snapshot {snapshot.name}: {c['work']} works, {c['entry']} journal entries,")
    typer.echo(f"  {len(manifest['blobs'])} file(s) ({manifest['blobs_copied']} new) in {dest}")
    last = backups.last_drill(dest)
    if last is None:
        typer.echo("No restore drill yet. Run: lib drill " + str(dest))


@app.command("backups")
def list_backups(dest: Path) -> None:
    """List the complete snapshots in DEST and the last restore drill."""
    found = backups.snapshots(dest)
    if not found:
        fail(f"no complete snapshots in {dest}")
    for snap in found:
        m = backups.read_manifest(snap)
        c = m["counts"]
        typer.echo(
            f"{snap.name}  {display(m['created_at'])}  {c['work']} works,"
            f" {c['entry']} entries, schema v{m['schema_version']}"
        )
    last = backups.last_drill(dest)
    if last:
        verdict = "passed" if last["ok"] else "FAILED"
        typer.echo(f"last drill: {verdict} at {display(last['at'])} on {last['snapshot']}")


@app.command("verify-backup")
def verify_backup(
    dest: Path,
    snapshot: Annotated[str | None, typer.Option(help="Snapshot name; default: all")] = None,
    quick: Annotated[bool, typer.Option(help="Check files exist without rehashing")] = False,
) -> None:
    """Check snapshots against their manifests. Changes nothing."""
    found = backups.snapshots(dest)
    if snapshot:
        found = [s for s in found if s.name == snapshot]
    if not found:
        fail("no matching snapshots")
    bad = 0
    for snap in found:
        check = backups.verify_snapshot(dest, snap, rehash=not quick)
        typer.echo(f"{snap.name}: {'ok' if check.ok else 'PROBLEMS'}")
        for problem in check.problems:
            typer.echo(f"  {problem}")
        bad += not check.ok
    if bad:
        raise typer.Exit(1)


@app.command()
def restore(
    dest: Path,
    target: Path,
    snapshot: Annotated[str | None, typer.Option(help="Snapshot name; default: newest")] = None,
) -> None:
    """Restore a snapshot into TARGET, a new empty folder. Your library is not touched."""
    snap = None
    if snapshot:
        matches = [s for s in backups.snapshots(dest) if s.name == snapshot]
        if not matches:
            fail(f"no snapshot named {snapshot}")
        snap = matches[0]
    try:
        home = backups.restore(dest, target, snap)
    except backups.BackupError as exc:
        fail(str(exc))
    typer.echo(f"restored into {home}")
    typer.echo(f"to use it: set LIFELONG_HOME={home}")


@app.command()
def drill(dest: Path) -> None:
    """Practise a restore: restore the newest snapshot to a temporary folder and check it."""
    result = backups.drill(dest)
    if not result["ok"]:
        for problem in result["problems"]:
            typer.secho(f"  {problem}", fg=typer.colors.RED, err=True)
        fail(f"drill FAILED on {result.get('snapshot')}")
    cites = ", ".join(f"{n} {s}" for s, n in sorted(result["citations"].items())) or "none"
    typer.echo(f"drill passed on {result['snapshot']}")
    typer.echo(f"  {result['blobs_checked']} file(s) rehashed; citations: {cites}")


def _policy(daily: int, weekly: int, monthly: int, yearly: int | None) -> "retention.Policy":
    if min(daily, weekly, monthly, yearly if yearly is not None else 1) < 0:
        fail("keep counts cannot be negative")
    if daily + weekly + monthly + (yearly if yearly is not None else 1) == 0:
        fail("that would keep only the newest snapshot; keep at least one more")
    return retention.Policy(daily, weekly, monthly, yearly)


KEEP_DAILY = typer.Option(help="Keep the newest snapshot of this many recent days")
KEEP_WEEKLY = typer.Option(help="... of this many recent weeks")
KEEP_MONTHLY = typer.Option(help="... of this many recent months")
KEEP_YEARLY = typer.Option(help="... of this many recent years (default: every year)")


@app.command("prune-backups")
def prune_backups(
    dest: Path,
    daily: Annotated[int, KEEP_DAILY] = 7,
    weekly: Annotated[int, KEEP_WEEKLY] = 4,
    monthly: Annotated[int, KEEP_MONTHLY] = 12,
    yearly: Annotated[int | None, KEEP_YEARLY] = None,
    dry_run: Annotated[bool, typer.Option(help="Show what would go; delete nothing")] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask before deleting")] = False,
) -> None:
    """Delete old snapshots in DEST by a keep rule (7 daily, 4 weekly, 12 monthly, one a
    year), after a restore drill of the newest passes."""
    policy = _policy(daily, weekly, monthly, yearly)
    try:
        planned = retention.plan(dest, policy)
    except retention.RetentionError as exc:
        fail(str(exc))
    typer.echo(f"rule: {policy.describe()}")
    for name, why in planned["keep"].items():
        typer.echo(f"  keep    {name}  ({', '.join(why)})")
    for name in planned["delete"]:
        typer.echo(f"  delete  {name}")
    if planned["blobs"]:
        typer.echo(f"  delete  {len(planned['blobs'])} file(s) that no kept snapshot lists")
    if not planned["delete"] and not planned["blobs"]:
        typer.echo("nothing to delete")
        return
    if dry_run:
        typer.echo("dry run: nothing was deleted")
        return
    if not yes and not typer.confirm("Delete these? A restore drill runs first", default=False):
        fail("nothing was deleted")
    try:
        result = retention.prune(dest, policy)
    except retention.RetentionError as exc:
        fail(str(exc))
    typer.echo(
        f"drill passed; deleted {len(result['deleted'])} snapshot(s) and"
        f" {result['blobs_deleted']} file(s), freeing {result['bytes_freed']:,} bytes"
    )


# ---- the off-site copy -------------------------------------------------------------------

offsite_app = typer.Typer(
    no_args_is_help=True,
    help="The off-site copy: your backup folder, encrypted with restic, somewhere else.",
)
app.add_typer(offsite_app, name="offsite")

PASSWORD_WARNING = (
    "Write this password on paper and keep it somewhere safe, away from the computer.\n"
    "Without it the off-site copy can never be opened: not by you, and not by anyone."
)


def _restic(repository: str, *, new: bool = False) -> offsites.Restic:
    """restic for REPOSITORY, with its password from restic's own variables, the
    credential store, or (if neither has it) a prompt."""
    try:
        restic = offsites.Restic(repository)
    except offsites.OffsiteError as exc:
        fail(str(exc))
    if restic.has_password():
        return restic
    restic.password = offsites.stored_password(repository)
    if restic.password is None:
        restic.password = typer.prompt(
            "Password for the off-site copy", hide_input=True, confirmation_prompt=new
        )
    return restic


@offsite_app.command("init")
def offsite_init(repository: str) -> None:
    """Create an encrypted off-site repository, e.g. E:\\Offsite, sftp:me@host:/lib,
    b2:bucket:lib, or rclone:gdrive:lib (rclone must be set up first)."""
    restic = _restic(repository, new=True)
    try:
        offsites.init(restic)
    except offsites.OffsiteError as exc:
        fail(str(exc))
    typer.echo(f"created an encrypted off-site repository at {repository}")
    if restic.password is not None:
        if offsites.store_password(repository, restic.password):
            typer.echo("its password is kept in this computer's credential store")
        else:
            typer.echo("no credential store found: you will be asked for the password each time")
    typer.secho(PASSWORD_WARNING, fg=typer.colors.YELLOW)


@offsite_app.command("push")
def offsite_push(dest: Path, repository: str) -> None:
    """Send the backup folder DEST (from lib backup) to the off-site REPOSITORY, encrypted."""
    restic = _restic(repository)
    try:
        sent = offsites.push(restic, dest)
    except offsites.OffsiteError as exc:
        fail(str(exc))
    typer.echo(
        f"off-site snapshot {sent['snapshot']}: {sent['files_new']} new file(s),"
        f" {sent['bytes_added']:,} bytes added (before compression)"
    )


@offsite_app.command("list")
def offsite_list(repository: str) -> None:
    """List the off-site snapshots, oldest first."""
    restic = _restic(repository)
    try:
        found = offsites.snapshots(restic)
    except offsites.OffsiteError as exc:
        fail(str(exc))
    if not found:
        fail("no off-site snapshots yet; run: lib offsite push DEST REPOSITORY")
    for snap in found:
        typer.echo(f"{snap['short_id']}  {snap['time'][:19]}  {', '.join(snap['paths'])}")


@offsite_app.command("drill")
def offsite_drill(repository: str) -> None:
    """Practise a disaster: bring the newest off-site copy back and check it end to end."""
    restic = _restic(repository)
    result = offsites.drill(restic, log=home() / "offsite-drills.jsonl")
    if not result["ok"]:
        for problem in result["problems"]:
            typer.secho(f"  {problem}", fg=typer.colors.RED, err=True)
        fail("off-site drill FAILED")
    cites = ", ".join(f"{n} {s}" for s, n in sorted(result["citations"].items())) or "none"
    typer.echo(f"off-site drill passed on backup {result['snapshot']}")
    typer.echo(f"  {result['blobs_checked']} file(s) rehashed; citations: {cites}")


@offsite_app.command("prune")
def offsite_prune(
    repository: str,
    daily: Annotated[int, KEEP_DAILY] = 7,
    weekly: Annotated[int, KEEP_WEEKLY] = 4,
    monthly: Annotated[int, KEEP_MONTHLY] = 12,
    yearly: Annotated[int | None, KEEP_YEARLY] = None,
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask before deleting")] = False,
) -> None:
    """Forget old off-site snapshots by the same keep rule, after an off-site drill passes."""
    policy = _policy(daily, weekly, monthly, yearly)
    restic = _restic(repository)
    question = f"Forget off-site snapshots outside '{policy.describe()}'? A drill runs first"
    if not yes and not typer.confirm(question, default=False):
        fail("nothing was deleted")
    try:
        result = offsites.prune(restic, policy, log=home() / "offsite-drills.jsonl")
    except offsites.OffsiteError as exc:
        fail(str(exc))
    typer.echo(
        f"off-site drill passed; kept {len(result['kept'])} snapshot(s),"
        f" forgot {len(result['removed'])}"
    )


@offsite_app.command("restore")
def offsite_restore(repository: str, target: Path) -> None:
    """Rebuild your library in TARGET, a new empty folder, from the newest off-site copy."""
    restic = _restic(repository)
    try:
        restored = offsites.restore(restic, target)
    except offsites.OffsiteError as exc:
        fail(str(exc))
    typer.echo(f"restored into {restored}")
    typer.echo(f"to use it: set LIFELONG_HOME={restored}")


@app.command()
def check(quick: Annotated[bool, typer.Option(help="Skip rehashing files")] = False) -> None:
    """Check the live library: database integrity and every stored file's hash."""
    with open_library() as lib:
        result = backups.Check()
        backups.verify_database(lib.conn, result)
        shas = [r[0] for r in lib.conn.execute("SELECT sha256 FROM blob")]
        backups.verify_blobs(lib.blobs, shas, result, rehash=not quick)
        leftovers = lib.unrecorded_files()
        free, old_pages = dbmod.free_space(lib.conn)
        free_mb = free // 2**20
    for problem in result.problems:
        typer.echo(f"  {problem}")
    if not result.ok:
        fail("the library has problems; restore from a backup or ask for help")
    typer.echo(f"ok: database intact, {result.checked_blobs} file(s) checked")
    if free_mb >= COMPACT_HINT_MB or old_pages:
        reasons = [f"{free_mb} MB of it is free space"] if free_mb >= COMPACT_HINT_MB else []
        reasons += ["it uses small pages"] if old_pages else []
        typer.echo(f"note: the database can be smaller ({' and '.join(reasons)}): lib compact")
    if leftovers:
        size = sum(p.stat().st_size for p in leftovers) // 2**20
        typer.echo(
            f"note: {len(leftovers)} file(s) ({size} MB) left by imports that did not finish."
            " Nothing refers to them. Remove them with: lib clean"
        )


COMPACT_HINT_MB = 50


@app.command()
def compact() -> None:
    """Make the database file smaller: drop its free space and use 16 KB pages."""
    with open_library() as lib:
        files = sorted(lib.home.glob("archive.sqlite*"))
        before = sum(f.stat().st_size for f in files)
        needed = 2 * before + 50 * 2**20
        free = shutil.disk_usage(lib.home).free
        if free < needed:
            fail(
                f"not enough free disk space: {free // 2**20} MB free, about"
                f" {needed // 2**20} MB needed while the file is rewritten"
            )
        typer.echo(f"rewriting the database ({before // 2**20} MB); this can take a while ...")
        try:
            dbmod.compact(lib.conn)
        except sqlite3.OperationalError as exc:
            fail(f"not compacted, nothing changed: {exc}. Close other programs using it.")
        after = sum(f.stat().st_size for f in lib.home.glob("archive.sqlite*"))
    typer.echo(f"done: {before // 2**20} MB -> {after // 2**20} MB")


@app.command()
def clean() -> None:
    """Remove files left by imports that did not finish. Recorded files are never touched."""
    with open_library() as lib:
        removed = lib.clean()
    typer.echo(f"removed {len(removed)} unrecorded file(s)")


if __name__ == "__main__":  # pragma: no cover
    app()
