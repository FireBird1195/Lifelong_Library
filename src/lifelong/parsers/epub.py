"""EPUB parsing with the standard library: chapters cut into sections of whole paragraphs.

An EPUB has no pages. Its text flows, and a reader app lays it out differently on every
screen, so "page 42" means nothing. What does stay fixed is the order of chapters and of
paragraphs within them. So a block here is a **section**: a run of whole paragraphs from
one chapter, about the length of a printed page (``SECTION_CHARS``). Sections never cross a
chapter, and a paragraph is never split unless it alone is longer than a section.

Each section is numbered in reading order (stored as ``file_page``, shown as "section 12")
and labelled (stored as ``printed_label``) with its chapter, taken from the book's own table
of contents, and, when the e-book marks where the printed book's pages begin (most
publishers' EPUBs do), the printed pages it covers: "section 12, in Chapter 3: Listening,
printed pages 51-52". So a quote can be cited by the paper page.
Citations work exactly as with PDF pages: an exact quote inside one section.

Safety: an EPUB is a zip file. Only the files the book lists are read, each is size-capped,
and the whole book is capped too, so a damaged or hostile file cannot fill memory. Books
locked with DRM (encrypted content, not just obfuscated fonts) are refused with a plain
message, the same way a PDF that needs a password is.
"""

import posixpath
import re
import zipfile
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

from . import ParsedBlock, ParseResult, UnreadableFile

PARSER_VERSION = "1"
SECTION_CHARS = 1800  # about one printed page of a paperback
MAX_FILE_BYTES = 20_000_000  # one chapter file, uncompressed
MAX_BOOK_BYTES = 200_000_000  # all text files of one book, uncompressed
MIN_TEXT_CHARS = 20  # a chapter with less than this is a cover or a blank page

NS = {
    "c": "urn:oasis:names:tc:opendocument:xmlns:container",
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
    "enc": "http://www.w3.org/2001/04/xmlenc#",
}
# Fonts may be "obfuscated" so they cannot be copied out; that is not DRM on the text.
FONT_OBFUSCATION = {
    "http://www.idpf.org/2008/embedding",
    "http://ns.adobe.com/pdf/enc#RC",
}
TEXT_TYPES = {"application/xhtml+xml", "text/html", "application/x-dtbook+xml"}
BLOCK_TAGS = {
    "p", "div", "section", "article", "blockquote", "li", "dd", "dt", "pre", "figcaption",
    "h1", "h2", "h3", "h4", "h5", "h6", "tr", "br", "hr", "table", "ul", "ol", "aside",
}  # fmt: skip
HEADINGS = {"h1", "h2", "h3"}
SKIP_TAGS = {"script", "style", "head", "title", "svg", "math"}


class _Text(HTMLParser):
    """Collect paragraphs (one per block element), the first heading, and page markers."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paragraphs: list[str] = []
        self.heading: str | None = None
        self.heading_at: int | None = None  # which paragraph the heading is
        self.marks: list[tuple[int, int, str]] = []  # (paragraph, offset in it, printed page)
        self._words: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if _is_page_mark(attrs):
            page = attrs.get("title") or (attrs.get("id") or "").removeprefix("page_")
            if page:
                offset = len(" ".join("".join(self._words).split()))
                self.marks.append((len(self.paragraphs), offset, page.strip()))
        if tag in SKIP_TAGS:
            self._skip += 1
        elif tag in BLOCK_TAGS:
            self._end_paragraph()

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in SKIP_TAGS:
            self._skip = max(0, self._skip - 1)

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag in BLOCK_TAGS:
            text = self._end_paragraph()
            if tag in HEADINGS and text and self.heading is None:
                self.heading, self.heading_at = text, len(self.paragraphs) - 1

    def handle_data(self, data):
        if not self._skip:
            self._words.append(data)

    def _end_paragraph(self) -> str:
        text = " ".join("".join(self._words).split())
        self._words = []
        if text:  # a marker in an empty element already points at the next paragraph's start
            self.paragraphs.append(text)
        return text

    def close(self):
        super().close()
        self._end_paragraph()


def _is_page_mark(attrs: dict) -> bool:
    return "pagebreak" in (attrs.get("epub:type") or "").split() or (
        attrs.get("role") == "doc-pagebreak"
    )


NUMBER_ONLY = re.compile(r"^((chapter|part|book|section)\s+[\w.]+|[\divxlc]+\.?)$", re.IGNORECASE)
SHORT_TITLE = 80


def chapter_name(found: "_Text", first_line: bool = False) -> str | None:
    """A chapter's name from its own text, when the book's contents do not give one.

    "CHAPTER 1" followed by a short line becomes "CHAPTER 1: The Title". With
    ``first_line``, a chapter without a heading tag is named by its short first line (old
    Kindle books style their headings with font sizes, not heading tags).
    """
    paragraphs = found.paragraphs
    if found.heading is not None:
        name, after = found.heading, (found.heading_at or 0) + 1
    elif first_line and paragraphs and _short_line(paragraphs[0]):
        name, after = paragraphs[0], 1
    else:
        return None
    if NUMBER_ONLY.match(name) and after < len(paragraphs) and _short_line(paragraphs[after]):
        name = f"{name}: {paragraphs[after]}"
    return name


def _short_line(text: str) -> bool:
    return 0 < len(text) <= SHORT_TITLE and not text.endswith((".", ",", ";", ":"))


def chapter_text(markup: str) -> tuple[list[str], str | None]:
    """The paragraphs of one XHTML chapter, and its first heading."""
    parser = _read_markup(markup)
    return parser.paragraphs, parser.heading


def _read_markup(markup: str) -> "_Text":
    parser = _Text()
    parser.feed(markup)
    parser.close()
    return parser


def sections(paragraphs: list[str], size: int = SECTION_CHARS) -> list[str]:
    """Group whole paragraphs into sections of about ``size`` characters, one per line."""
    return [text for text, _, _ in _sections(paragraphs, size)]


def _sections(paragraphs: list[str], size: int = SECTION_CHARS):
    """(text, start, end) per section; start and end are (paragraph, offset) positions."""
    out, current, length = [], [], 0
    for index, para in enumerate(paragraphs):
        offset = 0
        for piece in [para] if len(para) <= size else _split_long(para, size):
            at = para.find(piece, offset)
            span = ((index, at), (index, at + len(piece)))
            offset = at + len(piece)
            if current and length + len(piece) > size:
                out.append(_join(current))
                current, length = [], 0
            current.append((piece, span))
            length += len(piece) + 1
    if current:
        out.append(_join(current))
    return out


def _join(pieces):
    return "\n".join(p for p, _ in pieces), pieces[0][1][0], pieces[-1][1][1]


def _page_at(marks: list[tuple[int, int, str]], position: tuple[int, int], before: str | None):
    """The printed page in effect at ``position``: the last marker at or before it."""
    page = before
    for index, offset, label in marks:
        if (index, offset) <= position:
            page = label
        else:
            break
    return page


def _label(chapter: str | None, first: str | None, last: str | None) -> str | None:
    pages = None
    if first and last and first != last:
        pages = f"printed pages {first}-{last}"
    elif first:
        pages = f"printed page {first}"
    return ", ".join(x for x in (chapter, pages) if x) or None


def _split_long(para: str, size: int) -> list[str]:
    """A paragraph longer than a section: cut at sentence ends, else at spaces."""
    parts, rest = [], para
    while len(rest) > size:
        cut = max(rest.rfind(". ", 0, size), rest.rfind("? ", 0, size), rest.rfind("! ", 0, size))
        cut = cut + 1 if cut > size // 3 else rest.rfind(" ", 0, size)
        if cut <= 0:
            cut = size
        parts.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    return parts + ([rest] if rest else [])


def _read(book: zipfile.ZipFile, name: str, budget: list[int]) -> bytes:
    info = book.getinfo(name)
    if info.file_size > MAX_FILE_BYTES or info.file_size > budget[0]:
        raise UnreadableFile(f"{name} inside the book is too large to be a chapter")
    budget[0] -= info.file_size
    return book.read(name)


def _xml(data: bytes, what: str) -> ElementTree.Element:
    if b"<!ENTITY" in data:  # no book needs its own entities; they are a known attack
        raise UnreadableFile(f"{what} declares XML entities, which books never need")
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError as exc:
        raise UnreadableFile(f"{what} is not valid XML ({exc})") from exc


def _locked(book: zipfile.ZipFile) -> bool:
    if "META-INF/encryption.xml" not in book.namelist():
        return False
    root = _xml(book.read("META-INF/encryption.xml"), "encryption.xml")
    methods = {m.get("Algorithm") for m in root.iter(f"{{{NS['enc']}}}EncryptionMethod")}
    return bool(methods - FONT_OBFUSCATION)


class _Nav(HTMLParser):
    """Titles from an EPUB 3 table of contents: <nav epub:type="toc"> ... <a href>."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.entries: list[tuple[str, str]] = []
        self._depth = 0  # inside the toc nav
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "nav" and ("toc" in (attrs.get("epub:type") or "").split() or self._depth):
            self._depth += 1
        elif tag == "a" and self._depth and attrs.get("href"):
            self._href, self._text = attrs["href"], []

    def handle_endtag(self, tag):
        if tag == "nav" and self._depth:
            self._depth -= 1
        elif tag == "a" and self._href is not None:
            self.entries.append((self._href, " ".join("".join(self._text).split())))
            self._href = None

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)


def _toc(book, opf, base, manifest, budget) -> dict[str, str]:
    """{chapter file path: its title}, from the EPUB 3 nav document or the EPUB 2 NCX."""
    entries: list[tuple[str, str]] = []
    folder = base
    nav = next((i for i in manifest.values() if "nav" in (i.get("properties") or "").split()), None)
    spine = opf.find(".//opf:spine", NS)
    ncx_id = spine.get("toc") if spine is not None else None
    if nav is not None:
        path = posixpath.normpath(posixpath.join(base, unquote(nav.get("href"))))
        parser = _Nav()
        parser.feed(_read(book, path, budget).decode("utf-8", errors="replace"))
        entries, folder = parser.entries, posixpath.dirname(path)
    elif ncx_id and ncx_id in manifest:
        path = posixpath.normpath(posixpath.join(base, unquote(manifest[ncx_id].get("href"))))
        root = _xml(_read(book, path, budget), path)
        ncx = "{http://www.daisy.org/z3986/2005/ncx/}"
        for point in root.iter(f"{ncx}navPoint"):
            text = point.findtext(f"{ncx}navLabel/{ncx}text", default="")
            content = point.find(f"{ncx}content")
            if content is not None and content.get("src"):
                entries.append((content.get("src"), " ".join(text.split())))
        folder = posixpath.dirname(path)
    titles: dict[str, str] = {}
    for href, text in entries:
        target = posixpath.normpath(posixpath.join(folder, unquote(href.split("#")[0])))
        if text and target not in titles:
            titles[target] = text
    return titles


def parse_epub(path: Path) -> ParseResult:
    name = Path(path).name
    try:
        book = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise UnreadableFile(
            f"could not read {name}: it may be damaged, incomplete, or not really an EPUB"
        ) from exc
    with book:
        try:
            return _parse(book, name)
        except (KeyError, zipfile.BadZipFile, EOFError, UnicodeDecodeError) as exc:
            raise UnreadableFile(
                f"could not read {name}: a file it lists is missing or damaged"
                f" ({type(exc).__name__})"
            ) from exc


def _parse(book: zipfile.ZipFile, name: str) -> ParseResult:
    if _locked(book):
        raise PermissionError(
            f"{name} is locked with DRM; only books you can open freely can be imported"
        )
    budget = [MAX_BOOK_BYTES]
    container = _xml(_read(book, "META-INF/container.xml", budget), "container.xml")
    rootfile = container.find(".//c:rootfile", NS)
    if rootfile is None or not rootfile.get("full-path"):
        raise UnreadableFile(f"{name} does not say where its contents are")
    opf_path = rootfile.get("full-path")
    opf = _xml(_read(book, opf_path, budget), opf_path)
    base = posixpath.dirname(opf_path)

    manifest = {
        item.get("id"): item
        for item in opf.iterfind(".//opf:manifest/opf:item", NS)
        if item.get("id") and item.get("href")
    }
    spine = [ref for ref in opf.iterfind(".//opf:spine/opf:itemref", NS)]
    if not spine:
        raise UnreadableFile(f"{name} lists no chapters")

    titles = _toc(book, opf, base, manifest, budget)
    blocks: list[ParsedBlock] = []
    chapters, skipped, page, chapter = 0, [], None, None
    for ref in spine:
        item = manifest.get(ref.get("idref"))
        if item is None or item.get("media-type") not in TEXT_TYPES:
            continue
        if ref.get("linear") == "no" or "nav" in (item.get("properties") or "").split():
            skipped.append(item.get("href"))
            continue  # pop-up notes and the table of contents, not reading order
        href = posixpath.normpath(posixpath.join(base, unquote(item.get("href"))))
        found = _read_markup(_read(book, href, budget).decode("utf-8", errors="replace"))
        # A chapter split over several files keeps its title until the contents name a new one.
        chapter = titles.get(href) or chapter_name(found) or chapter
        if len("".join("".join(found.paragraphs).split())) < MIN_TEXT_CHARS:
            skipped.append(item.get("href"))
            page = found.marks[-1][2] if found.marks else page
            continue
        chapters += 1
        for text, start, end in _sections(found.paragraphs):
            first = _page_at(found.marks, start, page)
            last = _page_at(found.marks, (end[0], max(end[1] - 1, 0)), page)
            blocks.append(
                ParsedBlock(
                    seq=len(blocks) + 1,
                    kind="paragraph",
                    text=text,
                    file_page=len(blocks) + 1,
                    printed_label=_label(chapter, first, last),
                )
            )
        page = found.marks[-1][2] if found.marks else page
    if not blocks:
        raise UnreadableFile(f"{name} has no readable text")

    title = opf.findtext(".//dc:title", default="", namespaces=NS)
    author = opf.findtext(".//dc:creator", default="", namespaces=NS)
    return ParseResult(
        parser="epub",
        parser_version=PARSER_VERSION,
        options={"block": "section", "section_chars": SECTION_CHARS},
        blocks=blocks,
        title=_clean(title),
        author=_clean(author),
        report={
            "pages": len(blocks),
            "unit": "section",
            "chapters": chapters,
            "has_printed_pages": any("printed page" in (b.printed_label or "") for b in blocks),
            "spine_items_skipped": skipped,
            "status": "ready",
        },
    )


def _clean(value: str) -> str | None:
    text = re.sub(r"\s+", " ", unescape(value or "")).strip()
    return None if text.lower() in {"", "unknown", "untitled"} else text
