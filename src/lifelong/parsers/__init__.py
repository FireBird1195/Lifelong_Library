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


@dataclass
class ParseResult:
    parser: str
    parser_version: str
    options: dict
    blocks: list[ParsedBlock]
    title: str | None = None
    author: str | None = None
    report: dict = field(default_factory=dict)


class UnreadableFile(ValueError):
    """The file could not be read: damaged, incomplete, or not the format its name says."""


def describe_location(kind: str, number: int | None, label: str | None) -> str:
    """Where a block is, in the words its kind of source uses.

    A PDF block is a page ("file page 43 (printed 41)"). An EPUB block is a section of
    flowing text, numbered in reading order, labelled with its chapter ("section 12, in
    Tactical Empathy"): e-books have no fixed pages.
    """
    if number is None:
        return "unknown location"
    if kind == "paragraph":
        return f"section {number}" + (f", in {label}" if label else "")
    return f"file page {number}" + (f" (printed {label})" if label else "")


def unit_name(kind: str) -> str:
    return "section" if kind == "paragraph" else "file page"
