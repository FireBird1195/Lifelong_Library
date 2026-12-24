"""EPUB import: sections of whole paragraphs, chapter titles, printed pages, safe refusal.

Every EPUB here is built by the test from invented text, so nothing copyrighted is needed.
"""

import zipfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from lifelong import anchors
from lifelong import search as searching
from lifelong.parsers import UnreadableFile, epub

CONTAINER = (
    '<?xml version="1.0"?><container version="1.0" '
    'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
    '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
    "</rootfiles></container>"
)


def chapter(*paragraphs: str, heading: str | None = None) -> str:
    head = f"<h1>{heading}</h1>" if heading else ""
    body = "".join(f"<p>{p}</p>" for p in paragraphs)
    return (
        '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"'
        ' xmlns:epub="http://www.idpf.org/2007/ops"><head><title>x</title>'
        f"<style>p {{ margin: 0 }}</style></head><body>{head}{body}</body></html>"
    )


def make_epub(
    path: Path,
    chapters: list[tuple[str, str]],  # (title in the contents, xhtml)
    *,
    toc: str = "nav",  # nav (EPUB 3), ncx (EPUB 2) or none
    encryption: str | None = None,
    extra_spine: str = "",
) -> Path:
    items, refs, nav_links, ncx_points = [], [], [], []
    for i, (title, _) in enumerate(chapters, 1):
        items.append(f'<item id="c{i}" href="text/c{i}.xhtml" media-type="application/xhtml+xml"/>')
        refs.append(f'<itemref idref="c{i}"/>')
        if title:
            nav_links.append(f'<li><a href="text/c{i}.xhtml#top">{title}</a></li>')
            ncx_points.append(
                f'<navPoint id="n{i}"><navLabel><text>{title}</text></navLabel>'
                f'<content src="text/c{i}.xhtml"/></navPoint>'
            )
    if toc == "nav":
        items.append(
            '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        )
    if toc == "ncx":
        items.append('<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>')
    spine_attr = ' toc="ncx"' if toc == "ncx" else ""
    opf = (
        '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        "<dc:title>The Quiet Garden</dc:title><dc:creator>A. Tester</dc:creator></metadata>"
        f"<manifest>{''.join(items)}</manifest>"
        f"<spine{spine_attr}>{extra_spine}{''.join(refs)}</spine></package>"
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/content.opf", opf)
        for i, (_, xhtml) in enumerate(chapters, 1):
            z.writestr(f"OEBPS/text/c{i}.xhtml", xhtml)
        if toc == "nav":
            z.writestr(
                "OEBPS/nav.xhtml",
                '<html xmlns:epub="http://www.idpf.org/2007/ops"><body>'
                f'<nav epub:type="toc"><ol>{"".join(nav_links)}</ol></nav>'
                '<nav epub:type="page-list"><ol><li><a href="text/c1.xhtml#p1">1</a></li>'
                "</ol></nav></body></html>",
            )
        if toc == "ncx":
            z.writestr(
                "OEBPS/toc.ncx",
                '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/">'
                f"<navMap>{''.join(ncx_points)}</navMap></ncx>",
            )
        if encryption:
            z.writestr(
                "META-INF/encryption.xml",
                '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"'
                ' xmlns:enc="http://www.w3.org/2001/04/xmlenc#"><enc:EncryptedData>'
                f'<enc:EncryptionMethod Algorithm="{encryption}"/></enc:EncryptedData>'
                "</encryption>",
            )
    return path


SOIL = "Healthy soil grows healthy plants, so feed the soil and not the plant."
WATER = "Water deeply once a week rather than a little every day, so roots grow down."
SEEDS = "Sow seeds at a depth of about twice their width and keep the surface moist."


@pytest.fixture
def garden(tmp_path) -> Path:
    return make_epub(
        tmp_path / "garden.epub",
        [
            ("1. Soil", chapter(SOIL, "Compost is dark and crumbly.", heading="One")),
            ("2. Water &amp; Roots", chapter(WATER, heading="Two")),
            ("", chapter(SEEDS)),  # a chapter split into a second file: no contents entry
        ],
    )


# ---- reading ------------------------------------------------------------------------------


def test_an_epub_imports_as_sections_with_its_own_titles(lib, garden):
    receipt = lib.add_file(garden)
    assert receipt.status == "ready" and receipt.unit == "section"
    assert "3 sections" in receipt.summary()
    work = lib.works()[0]
    assert work["title"] == "The Quiet Garden"
    labels = [
        r["printed_label"]
        for r in lib.conn.execute("SELECT printed_label FROM block ORDER BY seq").fetchall()
    ]
    # Titles come from the contents, not the bare "One" heading; a split chapter keeps its own.
    assert labels == ["1. Soil", "2. Water & Roots", "2. Water & Roots"]


def test_titles_also_come_from_an_epub2_ncx(tmp_path):
    path = make_epub(tmp_path / "old.epub", [("Chapter One", chapter(SOIL))], toc="ncx")
    assert epub.parse_epub(path).blocks[0].printed_label == "Chapter One"


def test_without_contents_the_first_heading_names_the_chapter(tmp_path):
    path = make_epub(tmp_path / "bare.epub", [("", chapter(SOIL, heading="Soil"))], toc="none")
    assert epub.parse_epub(path).blocks[0].printed_label == "Soil"


def test_markup_styles_and_entities_become_plain_text(tmp_path):
    xhtml = chapter("Fish &amp; chips, <i>not</i> <b>caviar</b>&#8212;ever.")
    blocks = epub.parse_epub(make_epub(tmp_path / "e.epub", [("A", xhtml)])).blocks
    assert blocks[0].text == "Fish & chips, not caviar\u2014ever."
    assert "margin" not in blocks[0].text


def test_the_contents_page_and_side_notes_are_not_reading_order(tmp_path):
    path = make_epub(
        tmp_path / "e.epub",
        [("A", chapter(SOIL))],
        extra_spine='<itemref idref="nav"/>',
    )
    parsed = epub.parse_epub(path)
    assert [b.text for b in parsed.blocks] == [SOIL]
    assert parsed.report["spine_items_skipped"] == ["nav.xhtml"]


# ---- printed pages ------------------------------------------------------------------------


def test_printed_page_numbers_come_from_the_publishers_page_marks(tmp_path):
    mark = '<span epub:type="pagebreak" id="page_{0}" title="{0}"/>'
    xhtml = chapter(
        mark.format(7) + SOIL,
        WATER + " " + mark.format(8) + "And then the next page begins here.",
        "x " * 900,  # long enough to start a new section, still on page 8
    )
    blocks = epub.parse_epub(make_epub(tmp_path / "p.epub", [("Soil", xhtml)])).blocks
    assert blocks[0].printed_label == "Soil, printed pages 7-8"
    assert blocks[1].printed_label == "Soil, printed page 8"


def test_a_page_mark_carries_over_into_the_next_chapter(tmp_path):
    first = chapter('<span role="doc-pagebreak" title="xii"/>' + SOIL)
    blocks = epub.parse_epub(
        make_epub(tmp_path / "p.epub", [("A", first), ("B", chapter(WATER))])
    ).blocks
    assert blocks[1].printed_label == "B, printed page xii"


# ---- sections -----------------------------------------------------------------------------


@settings(max_examples=60, deadline=None)
@given(st.lists(st.text(st.characters(categories=["L", "N", "Zs"]), min_size=1), min_size=1))
def test_sections_keep_every_paragraph_whole_and_in_order(raw):
    paragraphs = [" ".join(p.split()) for p in raw if p.split()]
    found = epub.sections(paragraphs, size=200)
    joined = " ".join(" ".join(found).split())
    assert joined == " ".join(" ".join(paragraphs).split())
    for section in found:
        assert len(section) <= 200 or "\n" not in section  # only a lone piece can be long


def test_a_paragraph_longer_than_a_section_is_cut_at_sentence_ends():
    long = " ".join(f"Sentence number {i} is here." for i in range(200))
    pieces = epub.sections([long], size=300)
    assert all(len(p) <= 300 for p in pieces)
    assert all(p.endswith(".") for p in pieces)


def test_sections_never_cross_a_chapter(lib, tmp_path):
    path = make_epub(
        tmp_path / "e.epub", [("A", chapter("A short chapter of its own.")), ("B", chapter(SOIL))]
    )
    lib.add_file(path)
    texts = [r["text"] for r in lib.conn.execute("SELECT text FROM block ORDER BY seq")]
    assert texts == ["A short chapter of its own.", SOIL]


# ---- citing and searching -----------------------------------------------------------------


def test_a_quote_in_a_section_pins_and_reopens_with_its_chapter(lib, garden):
    receipt = lib.add_file(garden)
    anchor = anchors.pin(lib.conn, receipt.edition_id, 2, "roots grow down")
    found = anchors.resolve(lib.conn, anchor)
    assert found.status == "ok" and found.quote == "roots grow down"
    assert found.location == "section 2, in 2. Water & Roots"
    with pytest.raises(anchors.QuoteError, match="not on section 1"):
        anchors.pin(lib.conn, receipt.edition_id, 1, "roots grow down")


def test_search_results_name_the_section_and_chapter(lib, garden):
    lib.add_file(garden)
    hit = searching.search(lib.conn, "twice their width")[0]
    assert hit.exact and hit.location == "section 3, in 2. Water & Roots"


def test_an_index_ranks_after_the_text_it_points_to(lib, tmp_path):
    index = chapter(
        *[f"{word}, {n}, {n + 4}\u2013{n + 6}" for n, word in enumerate("abcdefgh", 10)],
        "soil, healthy, 3",
    )
    path = make_epub(tmp_path / "e.epub", [("Index", index), ("Soil", chapter(SOIL))])
    lib.add_file(path)
    hits = searching.search(lib.conn, "soil")
    assert [h.location for h in hits] == ["section 2, in Soil", "section 1, in Index"]
    assert hits[1].front_matter


# ---- refusing what cannot or should not be read -------------------------------------------


def test_a_book_locked_with_drm_is_refused_plainly(lib, tmp_path):
    path = make_epub(
        tmp_path / "locked.epub",
        [("A", chapter(SOIL))],
        encryption="http://www.w3.org/2001/04/xmlenc#aes128-cbc",
    )
    with pytest.raises(PermissionError, match="DRM"):
        lib.add_file(path)


def test_obfuscated_fonts_are_not_drm(tmp_path):
    path = make_epub(
        tmp_path / "fonts.epub",
        [("A", chapter(SOIL))],
        encryption="http://www.idpf.org/2008/embedding",
    )
    assert epub.parse_epub(path).blocks[0].text == SOIL


@pytest.mark.parametrize(
    "damage",
    ["not a zip", "no container", "entity", "chapter missing", "no text"],
)
def test_damaged_books_are_refused_with_a_reason(tmp_path, damage):
    path = tmp_path / "bad.epub"
    if damage == "not a zip":
        path.write_bytes(b"this is not an epub")
    else:
        make_epub(path, [("A", chapter("" if damage == "no text" else SOIL))])
        with zipfile.ZipFile(path) as z:
            files = {n: z.read(n) for n in z.namelist()}
        if damage == "no container":
            del files["META-INF/container.xml"]
        if damage == "entity":
            files["OEBPS/content.opf"] = (
                b'<!DOCTYPE p [<!ENTITY a "aaaa">]>' + files["OEBPS/content.opf"]
            )
        if damage == "chapter missing":
            del files["OEBPS/text/c1.xhtml"]
        with zipfile.ZipFile(path, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
    with pytest.raises(UnreadableFile):
        epub.parse_epub(path)


def test_an_oversized_chapter_is_refused_before_it_is_read(tmp_path, monkeypatch):
    monkeypatch.setattr(epub, "MAX_FILE_BYTES", 500)
    path = make_epub(tmp_path / "big.epub", [("A", chapter(SOIL * 20))])
    with pytest.raises(UnreadableFile, match="too large"):
        epub.parse_epub(path)
