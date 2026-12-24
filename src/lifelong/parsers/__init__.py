"""Parsers turn original bytes into ordered blocks.

A parser never writes to the database. It returns plain Python objects, so swapping
pypdf for Docling later changes this folder only, and creates a new rendition rather than
rewriting the old one.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ParsedBlock:
    seq: int
    kind: str
    text: str
    file_page: int | None = None
    printed_label: str | None = None
    start_ms: int | None = None
    end_ms: int | None = None
    region: dict | None = None  # where on the page: {"x0", "y0", "x1", "y1"} in points
    detail: dict | None = None  # a table's or figure's label, caption and cells


@dataclass
class ParseResult:
    parser: str
    parser_version: str
    options: dict
    blocks: list[ParsedBlock]
    title: str | None = None
    author: str | None = None
    report: dict = field(default_factory=dict)
    published: str | None = None  # 1997, 1997-08 or 1997-08-31, from the file's own metadata
    source_url: str | None = None  # where the file says it came from (web pages)


class UnreadableFile(ValueError):
    """The file could not be read: damaged, incomplete, or not the format its name says."""


def describe_location(
    kind: str, number: int | None, label: str | None, what: str | None = None
) -> str:
    """Where a block is, in the words its kind of source uses.

    A PDF block is a page ("file page 43 (printed 41)"). An EPUB block is a section of
    flowing text, numbered in reading order, labelled with its chapter ("section 12, in
    Listening"): e-books have no fixed pages. A transcript block is a part of a talk or
    video, labelled with when it is spoken ("part 7, at 12:34-13:40"): play from there.
    A table or figure says which one and the page it is on ("Table 3 on file page 43").
    """
    if number is None:
        return "unknown location"
    if kind == "cue":
        return f"part {number}" + (f", at {label}" if label else "")
    if kind == "paragraph":
        return f"section {number}" + (f", in {label}" if label else "")
    page = f"file page {number}" + (f" (printed {label})" if label else "")
    if kind in ("table", "figure") and what:
        return f"{what} on {page}"
    return page


def unit_name(kind: str) -> str:
    return {"paragraph": "section", "cue": "part"}.get(kind, "file page")
