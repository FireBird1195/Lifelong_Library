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
