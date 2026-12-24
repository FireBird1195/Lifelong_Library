"""Kindle import (MOBI and AZW3): decompression, chapters, and plain refusals.

Every Kindle file here is built by the test from invented text, so nothing copyrighted is
needed. The builder writes the parts of the format the reader uses: the Palm database
header, record 0 (PalmDOC + MOBI + EXTH headers) and PalmDOC-compressed text records.
"""

import contextlib
import struct
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from lifelong import anchors
from lifelong import search as searching
from lifelong.parsers import UnreadableFile, mobi

SOIL = "Healthy soil grows healthy plants, so feed the soil and not the plant."
WATER = "Water deeply once a week rather than a little every day, so roots grow down."
SEEDS = "Sow seeds at a depth of about twice their width and keep the surface moist."


def compress(data: bytes) -> bytes:
    """A PalmDOC compressor good enough for tests: literals, space + letter, and repeats."""
    out = bytearray()
    i = 0
    while i < len(data):
        # A repeat of 3-10 bytes from up to 2,047 bytes back.
        best = (0, 0)
        for distance in range(1, min(i, 2047) + 1):
            length = 0
            while length < 10 and i + length < len(data):
                if data[i + length] != data[i + length - distance]:
                    break
                length += 1
            if length > best[1]:
                best = (distance, length)
        if best[1] >= 3:
            pair = 0x8000 | (best[0] << 3) | (best[1] - 3)
            out += pair.to_bytes(2, "big")
            i += best[1]
        elif data[i] == 0x20 and i + 1 < len(data) and 0x40 <= data[i + 1] < 0x80:
            out.append(data[i + 1] ^ 0x80)
            i += 2
        elif data[i] == 0 or 0x09 <= data[i] < 0x80:
            out.append(data[i])
            i += 1
        else:  # bytes 1-8 and 0x80 and up go in a literal run
            out += bytes([1, data[i]])
            i += 1
    return bytes(out)


def kindle_html(*chapters: str) -> str:
    """Old-MOBI markup: chapters separated by page breaks, headings styled with font sizes."""
    return (
        "<html><head><guide></guide></head><body>"
        + "<mbp:pagebreak/>".join(chapters)
        + ("</body></html>")
    )


def heading(*lines: str) -> str:
    return "".join(f'<p height="1em"><font size="5"><b>{line}</b></font></p>' for line in lines)


def paras(*texts: str) -> str:
    return "".join(f'<p height="1em" width="0pt">{t}</p>' for t in texts)


def make_mobi(
    path: Path,
    html: str,
    *,
    title: str = "The Quiet Garden",
    author: str | None = "A. Gardener",
    compression: int = 2,
    encryption: int = 0,
    version: int = 6,
    codepage: int = 65001,
    trailing: int = 0,  # extra-data flags: bit 0 multibyte, bit 1 one trailing entry
    record_size: int = 4096,
    style: str | None = None,  # KF8 keeps style sheets after the text, as a second flow
) -> Path:
    text = html.encode("utf-8" if codepage == 65001 else "cp1252")
    flows = [(0, len(text))]
    if style is not None:
        flows.append((len(text), len(text) + len(style.encode())))
        text += style.encode()
    chunks = [text[i : i + record_size] for i in range(0, len(text), record_size)] or [b""]
    records = []
    for chunk in chunks:
        body = compress(chunk) if compression == 2 else chunk
        if trailing & 1:
            body += b"\x00"  # multibyte: no bytes carried over, so 1 byte in all
        if trailing & 2:
            body += b"\xaa\xbb\x83"  # a 3-byte entry; its last byte holds its size
        records.append(body)

    name = title.encode("utf-8")
    exth_entries = [(503, name)] + ([(100, author.encode("utf-8"))] if author else [])
    exth = b"".join(struct.pack(">II", k, 8 + len(v)) + v for k, v in exth_entries)
    exth = b"EXTH" + struct.pack(">II", 12 + len(exth), len(exth_entries)) + exth
    mobi_length = 0xE8
    mobi_header = bytearray(mobi_length)
    mobi_header[0:4] = b"MOBI"
    struct.pack_into(">IIII", mobi_header, 4, mobi_length, 2, codepage, 1)
    struct.pack_into(">I", mobi_header, 20, version)
    name_at = 16 + mobi_length + len(exth)
    struct.pack_into(">II", mobi_header, 68, name_at, len(name))
    struct.pack_into(">I", mobi_header, 112, 0x40)  # has EXTH
    struct.pack_into(">H", mobi_header, 0xF2 - 16, trailing)
    palmdoc = struct.pack(
        ">HHIHHHH", compression, 0, len(text), len(records), record_size, encryption, 0
    )
    record0 = palmdoc + bytes(mobi_header) + exth + name + b"\0\0"

    all_records = [record0, *records]
    if style is not None:
        fdst = b"FDST" + struct.pack(">II", 12, len(flows))
        fdst += b"".join(struct.pack(">II", a, b) for a, b in flows)
        struct.pack_into(">I", record0_buffer := bytearray(record0), 0xC0, len(all_records))
        all_records[0] = bytes(record0_buffer)
        all_records.append(fdst)
    header = bytearray(78)
    header[0:31] = title.encode("ascii", "replace")[:31].ljust(31, b"\0")
    header[60:68] = b"BOOKMOBI"
    struct.pack_into(">H", header, 76, len(all_records))
    offset = 78 + 8 * len(all_records) + 2
    table = bytearray()
    for i, record in enumerate(all_records):
        table += struct.pack(">II", offset, i * 2)
        offset += len(record)
    path.write_bytes(bytes(header) + bytes(table) + b"\0\0" + b"".join(all_records))
    return path


@pytest.fixture
def garden(tmp_path) -> Path:
    html = kindle_html(
        heading("CONTENTS") + paras("Chapter 1", "Chapter 2"),
        heading("Chapter 1", "SOIL") + paras(SOIL, "Compost is dark and crumbly."),
        heading("Chapter 2", "WATER &amp; ROOTS") + paras(WATER),
        paras(SEEDS),  # a chapter split by a page break: it keeps the chapter's name
    )
    return make_mobi(tmp_path / "garden.mobi", html)


# ---- decompression ------------------------------------------------------------------------


def test_palmdoc_literals_repeats_and_space_letter_pairs():
    assert mobi.palmdoc_decompress(b"abc\x80\x18") == b"abcabc"  # 3 back, 3 long
    assert mobi.palmdoc_decompress(b"a\x80\x0a") == b"aaaaaa"  # a repeat may overlap itself
    assert mobi.palmdoc_decompress(b"\xc1\xe2") == b" A b"  # space + letter
    assert mobi.palmdoc_decompress(b"\x02\x81\xffz") == b"\x81\xffz"  # a literal run


@settings(max_examples=60, deadline=None)
@given(st.binary(max_size=600))
def test_the_test_compressor_round_trips(raw):
    assert mobi.palmdoc_decompress(compress(raw)) == raw


@settings(max_examples=200, deadline=None)
@given(st.binary(max_size=300))
def test_garbage_never_crashes_the_decompressor(raw):
    with contextlib.suppress(UnreadableFile):
        mobi.palmdoc_decompress(raw)


def test_a_back_reference_before_the_start_is_refused():
    with pytest.raises(UnreadableFile, match="damaged"):
        mobi.palmdoc_decompress(b"a\x80\x50")  # 10 bytes back, but only 1 written


# ---- reading ------------------------------------------------------------------------------


def test_a_mobi_imports_as_sections_named_by_its_chapters(lib, garden):
    receipt = lib.add_file(garden)
    assert receipt.status == "ready" and receipt.unit == "section"
    work = lib.works()[0]
    assert work["title"] == "The Quiet Garden"
    rows = lib.conn.execute("SELECT text, printed_label FROM block ORDER BY seq").fetchall()
    assert [r["printed_label"] for r in rows] == [
        "CONTENTS",
        "Chapter 1: SOIL",
        "Chapter 2: WATER & ROOTS",
        "Chapter 2: WATER & ROOTS",
    ]
    assert SOIL in rows[1]["text"] and rows[3]["text"] == SEEDS


def test_author_comes_from_the_books_own_record(garden):
    result = mobi.parse_mobi(garden)
    assert result.author == "A. Gardener"
    assert result.report["format"] == "MOBI"


def test_an_azw3_splits_chapters_at_its_files(tmp_path):
    part = (
        '<?xml version="1.0" encoding="UTF-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title>x</title></head><body>{}</body></html>"
    )
    html = part.format("<h2>Soil</h2><p>" + SOIL + "</p>") + part.format(
        "<h2>Water</h2><p>" + WATER + "</p>"
    )
    result = mobi.parse_mobi(make_mobi(tmp_path / "garden.azw3", html, version=8))
    assert [b.printed_label for b in result.blocks] == ["Soil", "Water"]
    assert result.report["format"] == "AZW3 (KF8)"


def test_an_azw3s_style_sheets_are_not_read_as_text(tmp_path):
    html = "<html><body><h2>Soil</h2><p>" + SOIL + "</p></body></html>"
    style = ".calibre1 { display: block; margin: 0 } .calibre2 { text-indent: 1em }" * 20
    path = make_mobi(tmp_path / "s.azw3", html, version=8, style=style)
    result = mobi.parse_mobi(path)
    assert [b.text for b in result.blocks] == ["Soil\n" + SOIL]


def test_text_spread_over_many_records_reads_whole(tmp_path):
    long = paras(*([SOIL, WATER, SEEDS] * 40))
    path = make_mobi(tmp_path / "long.mobi", kindle_html(heading("One") + long), record_size=512)
    text = " ".join(b.text for b in mobi.parse_mobi(path).blocks)
    assert text.count(SOIL) == 40 and text.count(SEEDS) == 40


@pytest.mark.parametrize("trailing", [1, 2, 3])
def test_extra_bytes_after_each_record_are_removed(tmp_path, trailing):
    long = paras(*([SOIL, WATER] * 30))
    path = make_mobi(tmp_path / "t.mobi", kindle_html(long), trailing=trailing, record_size=300)
    text = " ".join(b.text for b in mobi.parse_mobi(path).blocks)
    assert text.count(SOIL) == 30 and "\ufffd" not in text


def test_uncompressed_and_western_encoded_books_read_too(tmp_path):
    path = make_mobi(
        tmp_path / "w.mobi",
        kindle_html(paras("Café gardens bloom in spring, and the soil stays warm.")),
        compression=1,
        codepage=1252,
    )
    assert mobi.parse_mobi(path).blocks[0].text.startswith("Café gardens")


def test_search_and_quotes_name_the_section_and_chapter(lib, garden):
    receipt = lib.add_file(garden)
    hit = searching.search(lib.conn, "feed the soil")[0]
    assert hit.exact and hit.location == "section 2, in Chapter 1: SOIL"
    found = anchors.resolve(lib.conn, anchors.pin(lib.conn, receipt.edition_id, 2, "feed the soil"))
    assert found.status == "ok" and found.location == "section 2, in Chapter 1: SOIL"


# ---- refusing what cannot or should not be read -------------------------------------------


def test_a_book_locked_with_drm_is_refused_plainly(lib, tmp_path):
    path = make_mobi(tmp_path / "locked.azw3", kindle_html(paras(SOIL)), encryption=2)
    with pytest.raises(PermissionError, match="DRM"):
        lib.add_file(path)


def test_huff_cdic_books_are_refused_with_a_way_round(tmp_path):
    path = make_mobi(tmp_path / "h.mobi", kindle_html(paras(SOIL)), compression=17480)
    with pytest.raises(UnreadableFile, match="Calibre"):
        mobi.parse_mobi(path)


@pytest.mark.parametrize("damage", ["not a kindle", "cut short", "no text", "bad offsets"])
def test_damaged_books_are_refused_with_a_reason(tmp_path, damage):
    path = tmp_path / "bad.mobi"
    if damage == "not a kindle":
        path.write_bytes(b"this is not a kindle book" * 10)
    elif damage == "no text":
        make_mobi(path, kindle_html(paras("")))
    else:
        make_mobi(path, kindle_html(paras(SOIL)))
        data = bytearray(path.read_bytes())
        if damage == "cut short":
            data = data[:90]
        else:
            struct.pack_into(">I", data, 78 + 8, 10**9)
        path.write_bytes(bytes(data))
    with pytest.raises(UnreadableFile):
        mobi.parse_mobi(path)


def test_an_oversized_file_is_refused_before_it_is_read(tmp_path, monkeypatch):
    monkeypatch.setattr(mobi, "MAX_FILE_BYTES", 100)
    path = make_mobi(tmp_path / "big.mobi", kindle_html(paras(SOIL)))
    with pytest.raises(UnreadableFile, match="larger"):
        mobi.parse_mobi(path)
