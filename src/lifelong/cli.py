"""The lib command: your private library, from the terminal.

Your library lives in one folder: LIFELONG_HOME if set, otherwise ~/LibraryData.
Every command prints IDs you can paste into the next command.
"""

import os
from pathlib import Path
from typing import Annotated

import typer

from . import anchors, journal
from .archive import Library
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
    kind: Annotated[str, typer.Option(help="book, paper, course, article")] = "book",
) -> None:
    """Import a file. Importing the same file again changes nothing."""
    if not path.is_file():
        fail(f"no such file: {path}")
    with open_library() as lib:
        try:
            receipt = lib.add_file(
                path, work_id=work, title=title, author=author, label=label, kind=kind
            )
        except (ValueError, KeyError, PermissionError) as exc:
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
            typer.echo(f"{row['id']}  {row['title']}{by}  ({row['editions']} edition(s))")
            typer.echo(f"    active edition {row['active_edition']}")


@app.command()
def editions(work: str) -> None:
    """List the editions of one work."""
    with open_library() as lib:
        for row in lib.editions(work):
            typer.echo(
                f"{row['id']}  {row['label'] or '(no label)'}  added {display(row['recorded_at'])}"
            )


@app.command()
def pin(edition: str, page: int, quote: str) -> None:
    """Save a citation: an exact quote from one page of one edition."""
    with open_library() as lib:
        try:
            anchor_id = anchors.pin(lib.conn, edition, page, quote)
        except anchors.QuoteError as exc:
            fail(str(exc))
        typer.echo(anchor_id)


def _one_line(text: str | None) -> str:
    return " ".join((text or "").split())


@app.command("open")
def open_anchor(anchor: str) -> None:
    """Reopen a citation and check that it still says what it said."""
    with open_library() as lib:
        found = anchors.resolve(lib.conn, anchor)
    if found.status != "ok":
        fail(f"{found.status}: {found.reason}")
    typer.echo(f"{found.work_title}, {found.edition_label or found.edition_id}, {found.location}")
    before, quote, after = map(_one_line, (found.prefix, found.quote, found.suffix))
    typer.echo(f"  ...{before} [{quote}] {after}...")
    if not found.is_current_edition:
        typer.echo("  (this is an older edition; search now uses a newer one)")


@app.command("delete-work")
def delete_work(work: str, reason: str = "") -> None:
    """Hide a work everywhere. Citations to it become 'unavailable'."""
    with open_library() as lib:
        try:
            lib.delete_work(work, reason)
        except KeyError as exc:
            fail(str(exc))
        typer.echo(f"deleted {work}")


# ---- the journal ----------------------------------------------------------------------


@app.command()
def think(text: str, when: When = None, cites: Cites = None) -> None:
    """Write down a thought."""
    with open_library() as lib:
        typer.echo(journal.think(lib.conn, text, occurred_at=when, links=parse_links(cites)))


@app.command()
def believe(text: str, when: When = None, cites: Cites = None) -> None:
    """Write down something you now believe."""
    with open_library() as lib:
        typer.echo(
            journal.add(lib.conn, "belief", text, occurred_at=when, links=parse_links(cites))
        )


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
) -> None:
    """Record a decision and what you expect from it."""
    with open_library() as lib:
        typer.echo(
            journal.decide(
                lib.conn,
                text,
                options=option,
                chosen=chosen,
                expected=expected,
                review_after=review_after,
                occurred_at=when,
                links=parse_links(cites),
            )
        )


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


def _print_revision(rev: journal.Revision, *, header: bool = True) -> None:
    if header:
        typer.echo(f"{rev.entry_id}  {rev.kind}  {display(rev.occurred_at, rev.occurred_tz)}")
    typer.echo(f"  v{rev.revision} (written {display(rev.recorded_at)}): {rev.body}")
    for key, value in rev.data.items():
        if value:
            typer.echo(f"    {key}: {value}")
    for anchor_id, relation in rev.links:
        typer.echo(f"    {relation} {anchor_id}")


@app.command()
def show(entry: str) -> None:
    """Show every version of one entry, and any reviews of it."""
    with open_library() as lib:
        revisions = journal.history(lib.conn, entry)
        if not revisions:
            fail(f"no entry {entry} (or it was deleted)")
        _print_revision(revisions[0])
        for rev in revisions[1:]:
            _print_revision(rev, header=False)
        for rev in journal.reviews_of(lib.conn, entry):
            typer.echo("  review:")
            _print_revision(rev)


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
            _print_revision(rev)


@app.command("delete-entry")
def delete_entry(entry: str, reason: str = "") -> None:
    """Hide a journal entry everywhere."""
    with open_library() as lib:
        try:
            journal.delete(lib.conn, entry, reason)
        except KeyError as exc:
            fail(str(exc))
        typer.echo(f"deleted {entry}")


if __name__ == "__main__":  # pragma: no cover
    app()
