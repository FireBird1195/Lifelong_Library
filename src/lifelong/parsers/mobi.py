"""Kindle books (MOBI and AZW3) without DRM, read with the standard library.

A Kindle file is a Palm database: a header, then numbered records. Record 0 describes the
book; the next records hold its text, compressed in 4 KB pieces with PalmDOC's small LZ77
scheme. The text is HTML (old MOBI) or XHTML (KF8, the format of AZW3), so once it is
decompressed it is read like an EPUB chapter: whole paragraphs grouped into sections
(see ``epub.py`` and ADR 0011).

What differs from EPUB:

* **Chapters** come from the book's own page breaks (``<mbp:pagebreak/>`` in old MOBI) or
  file boundaries (KF8), and are named by their first heading or short first line. Kindle
  files keep their table of contents in a binary index that is not read here.
* **Only the text.** KF8 stores its style sheets after the text as extra "flows"; the
  FDST record says where the text ends, and the rest is not read.
* **No printed pages.** Kindle keeps "real page numbers" in a separate file (.apnx), not in
  the book, so sections show their chapter only.
* **Refused:** books locked with DRM, and the rare books compressed with HUFF/CDIC instead
  of PalmDOC. Each gets a plain message; converting the book to EPUB with a tool such as
  Calibre (free) is the way round the second.

Format details follow the public descriptions of the MobiPocket format (MobileRead wiki).
"""

import re
import struct
from pathlib import Path

from . import ParsedBlock, ParseResult, UnreadableFile
from .epub import MIN_TEXT_CHARS, _label, _read_markup, _sections, chapter_name

PARSER_VERSION = "1"
MAX_FILE_BYTES = 200_000_000
MAX_TEXT_BYTES = 200_000_000  # decompressed text of one book
NO_COMPRESSION, PALMDOC, HUFF_CDIC = 1, 2, 17480
ENCODINGS = {65001: "utf-8", 1252: "cp1252"}
# Where one chapter ends and the next begins.
CHAPTER_BREAK = re.compile(rb"<mbp:pagebreak\s*/?>|(?=<\?xml\s)|(?=<html[\s>])", re.IGNORECASE)


def palmdoc_decompress(data: bytes) -> bytes:
    """PalmDOC: literal bytes, short literal runs, back-references, and space + letter."""
    out = bytearray()
    i, n = 0, len(data)
    while i < n:
        c = data[i]
        i += 1
        if 1 <= c <= 8:  # the next c bytes are copied as they are
            out += data[i : i + c]
            i += c
        elif c < 0x80:  # 0x00 and 0x09-0x7f stand for themselves
            out.append(c)
        elif c >= 0xC0:  # a space followed by this character with the top bit cleared
            out += b" "
            out.append(c ^ 0x80)
        else:  # two bytes: copy 3 to 10 bytes from up to 2,047 bytes back
            if i >= n:
                break
            pair = (c << 8) | data[i]
            i += 1
            distance, length = (pair >> 3) & 0x7FF, (pair & 7) + 3
            if distance == 0 or distance > len(out):
                raise UnreadableFile("the book's text is damaged (a bad back-reference)")
            for _ in range(length):
                out.append(out[-distance])
    return bytes(out)


def _trailing_entry_size(data: bytes) -> int:
    size = 0
    for byte in data[-4:]:
        if byte & 0x80:
            size = 0
        size = (size << 7) | (byte & 0x7F)
    return size


def strip_trailing(record: bytes, flags: int) -> bytes:
    """Text records can end with extra data (flags in the MOBI header); remove it."""
    size = len(record)
    extra = 0
    bits = flags >> 1
    while bits:
        if bits & 1:
            extra += _trailing_entry_size(record[: size - extra])
        bits >>= 1
    if flags & 1 and size - extra - 1 >= 0:
        extra += (record[size - extra - 1] & 0x3) + 1
    return record[: max(0, size - extra)]


def _records(data: bytes) -> list[bytes]:
    if len(data) < 78 or data[60:68] not in (b"BOOKMOBI", b"TEXtREAd"):
        raise UnreadableFile("not a Kindle (MOBI or AZW3) book")
    count = struct.unpack(">H", data[76:78])[0]
    header_end = 78 + 8 * count
    if count < 2 or len(data) < header_end:
        raise UnreadableFile("the book's record list is damaged")
    offsets = [struct.unpack(">I", data[78 + 8 * i : 82 + 8 * i])[0] for i in range(count)]
    offsets.append(len(data))
    if any(b < a for a, b in zip(offsets, offsets[1:], strict=False)) or offsets[0] < header_end:
        raise UnreadableFile("the book's record list is damaged")
    return [data[offsets[i] : offsets[i + 1]] for i in range(count)]


def _exth(header: bytes, start: int) -> dict[int, bytes]:
    found: dict[int, bytes] = {}
    if header[start : start + 4] != b"EXTH":
        return found
    count = struct.unpack(">I", header[start + 8 : start + 12])[0]
    at = start + 12
    for _ in range(count):
        if at + 8 > len(header):
            break
        kind, length = struct.unpack(">II", header[at : at + 8])
        if length < 8:
            break
        found.setdefault(kind, header[at + 8 : at + length])
        at += length
    return found


def parse_mobi(path: Path) -> ParseResult:
    name = Path(path).name
    if Path(path).stat().st_size > MAX_FILE_BYTES:
        raise UnreadableFile(f"{name} is larger than any Kindle book should be")
    try:
        records = _records(Path(path).read_bytes())
        return _parse(records, name)
    except (struct.error, IndexError, UnicodeDecodeError) as exc:
        raise UnreadableFile(
            f"could not read {name}: it may be damaged, incomplete, or not really a Kindle"
            f" book ({type(exc).__name__})"
        ) from exc
    except UnreadableFile as exc:
        raise UnreadableFile(f"could not read {name}: {exc}") from exc


def _parse(records: list[bytes], name: str) -> ParseResult:
    head = records[0]
    compression, text_length, text_records, _, encryption = struct.unpack(">HxxIHHH", head[:14])
    if encryption:
        raise PermissionError(
            f"{name} is locked with DRM; only books you can open freely can be imported"
        )
    if compression == HUFF_CDIC:
        raise UnreadableFile(
            "it uses HUFF/CDIC compression, which is not supported yet;"
            " convert it to EPUB (for example with Calibre) and import that"
        )
    if compression not in (NO_COMPRESSION, PALMDOC):
        raise UnreadableFile(f"unknown compression {compression}")
    if text_length > MAX_TEXT_BYTES or text_records >= len(records):
        raise UnreadableFile("its header describes more text than the file holds")

    encoding, title, author, flags, version, fdst = "cp1252", None, None, 0, 0, None
    if head[16:20] == b"MOBI":
        mobi_length = struct.unpack(">I", head[20:24])[0]
        encoding = ENCODINGS.get(struct.unpack(">I", head[28:32])[0], "cp1252")
        version = struct.unpack(">I", head[36:40])[0]
        if mobi_length >= 0xE4 and len(head) >= 0xF4:
            flags = struct.unpack(">H", head[0xF2:0xF4])[0]
        if version >= 8 and len(head) >= 0xC4:
            fdst = struct.unpack(">I", head[0xC0:0xC4])[0]
        name_at, name_len = struct.unpack(">II", head[84:92])
        title = head[name_at : name_at + name_len].decode(encoding, errors="replace")
        if struct.unpack(">I", head[128:132])[0] & 0x40:
            exth = _exth(head, 16 + mobi_length)
            author = exth.get(100, b"").decode(encoding, errors="replace") or None
            title = exth.get(503, b"").decode(encoding, errors="replace") or title

    text = bytearray()
    for record in records[1 : text_records + 1]:
        body = strip_trailing(record, flags)
        text += palmdoc_decompress(body) if compression == PALMDOC else body
        if len(text) > MAX_TEXT_BYTES:
            raise UnreadableFile("its text is larger than any book should be")
    raw = bytes(text[: _main_flow_end(records, fdst, text_length)])

    blocks: list[ParsedBlock] = []
    chapters = 0
    chapter = None
    for part in CHAPTER_BREAK.split(raw):
        found = _read_markup(part.decode(encoding, errors="replace"))
        chapter = chapter_name(found, first_line=True) or chapter
        if len("".join("".join(found.paragraphs).split())) < MIN_TEXT_CHARS:
            continue
        chapters += 1
        for section, _, _ in _sections(found.paragraphs):
            blocks.append(
                ParsedBlock(
                    seq=len(blocks) + 1,
                    kind="paragraph",
                    text=section,
                    file_page=len(blocks) + 1,
                    printed_label=_label(chapter, None, None),
                )
            )
    if not blocks:
        raise UnreadableFile("it has no readable text")
    return ParseResult(
        parser="mobi",
        parser_version=PARSER_VERSION,
        options={"block": "section", "format": "kf8" if version >= 8 else "mobi"},
        blocks=blocks,
        title=_clean(title),
        author=_clean(author),
        report={
            "pages": len(blocks),
            "unit": "section",
            "chapters": chapters,
            "format": "AZW3 (KF8)" if version >= 8 else "MOBI",
            "status": "ready",
        },
    )


def _main_flow_end(records: list[bytes], fdst: int | None, text_length: int) -> int:
    """Where the book's text ends. KF8 puts its style sheets after the text, as more
    "flows"; the FDST record says where each flow starts, and only the first is the book."""
    if fdst is None or fdst >= len(records) or records[fdst][:4] != b"FDST":
        return text_length
    record = records[fdst]
    if struct.unpack(">I", record[8:12])[0] < 1:
        return text_length
    start, end = struct.unpack(">II", record[12:20])
    return end if start == 0 and 0 < end <= text_length else text_length


def _clean(value: str | None) -> str | None:
    text = " ".join((value or "").split())
    return None if text.lower() in {"", "unknown", "untitled"} else text
