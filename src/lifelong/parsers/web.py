"""Web articles: a saved web page, read as sections of its main text.

A web page changes or disappears; a citation to it must still be checkable years later.
So the library keeps the page itself, the HTML as it was saved or fetched, as the
evidence, and reads its text from that copy. ``lib save URL`` fetches a page; ``lib add``
takes a page you saved yourself (File > Save Page As, or the SingleFile extension).

Most of a web page is not the article: menus, cookie banners, share buttons, "related
stories", comments, footers. The reader keeps the article and drops the rest:

1. If the page marks its main content (``<article>``, ``<main>`` or ``role="main"``), only
   that is read. Otherwise the whole ``<body>``.
2. Inside it, elements that are never the article are skipped: ``nav``, ``header``,
   ``footer``, ``aside``, ``form``, ``button``, scripts and styles, and anything whose
   class or id says it is a banner, share bar, comment section, newsletter box or advert.
3. What is left is split into paragraphs at block elements and grouped into sections
   under the page's own headings, like an e-book's chapters.

The title, author, publication date and the page's address come from the page's own
metadata (``og:title``, ``author``, ``article:published_time``, ``<link rel="canonical">``)
when it has them.
"""

import re
from html.parser import HTMLParser
from pathlib import Path

from . import ParsedBlock, ParseResult, UnreadableFile
from .epub import SECTION_CHARS, _label, _sections

PARSER_VERSION = "1"
MAX_FILE_BYTES = 30_000_000
MIN_TEXT_CHARS = 200  # less than this is a page with no article (a login wall, an error)
BLOCK_TAGS = {
    "p", "div", "section", "article", "main", "li", "ul", "ol", "dl", "dt", "dd", "tr",
    "table", "blockquote", "pre", "figcaption", "br", "hr",
    "h1", "h2", "h3", "h4", "h5", "h6",
}  # fmt: skip
HEADINGS = {"h1", "h2", "h3", "h4"}
SKIP_TAGS = {
    "script", "style", "noscript", "template", "svg", "math", "iframe", "canvas", "nav",
    "header", "footer", "aside", "form", "button", "select", "textarea", "head",
}  # fmt: skip
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
    "track", "wbr",
}  # fmt: skip
NOT_ARTICLE = re.compile(
    r"(^|[-_\s])(cookie|consent|banner|share|sharing|social|comment|comments|newsletter|"
    r"subscribe|signup|promo|advert|ads?|sponsor|related|recommended|breadcrumbs?|"
    r"sidebar|popup|modal|paywall)([-_\s]|$)",
    re.IGNORECASE,
)
DATE = re.compile(r"^\s*(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?")


class _Page(HTMLParser):
    """Paragraphs of the main content, with the headings that start each part."""

    def __init__(self, scope: str | None):
        super().__init__(convert_charrefs=True)
        self.scope = scope  # "article", "main" or None (the whole body)
        self.inside = scope is None
        self.scope_tag: str | None = None  # the element that holds the main content
        self.scope_depth = 0
        self.skipping: list[str] = []
        self.paragraphs: list[tuple[str, bool]] = []  # (text, is a heading)
        self.meta: dict[str, str] = {}
        self.title_text: list[str] = []
        self.canonical: str | None = None
        self.times: list[str] = []
        self._words: list[str] = []
        self._in_title = False
        self._heading = False

    # -- the parts that are never the article
    def _skip_starts(self, tag: str, attrs: dict) -> bool:
        if tag in SKIP_TAGS:
            return True
        marks = f"{attrs.get('class') or ''} {attrs.get('id') or ''}"
        role = (attrs.get("role") or "").lower()
        hidden = "hidden" in attrs or attrs.get("aria-hidden") == "true"
        return bool(NOT_ARTICLE.search(marks)) or role in {"navigation", "banner"} or hidden

    def _is_scope(self, tag: str, attrs: dict) -> bool:
        if self.scope == "article":
            return tag == "article"
        if self.scope == "main":
            return tag == "main" or (attrs.get("role") or "").lower() == "main"
        return False

    def handle_starttag(self, tag, attrs):
        attrs = {k: v or "" for k, v in attrs}
        if tag == "meta":
            key = (
                attrs.get("property") or attrs.get("name") or attrs.get("itemprop") or ""
            ).lower()
            if key and attrs.get("content") and key not in self.meta:
                self.meta[key] = attrs["content"].strip()
            return
        if tag == "link" and "canonical" in (attrs.get("rel") or "").lower().split():
            self.canonical = self.canonical or attrs.get("href")
            return
        if tag == "title":
            self._in_title = True
        if tag == "time" and attrs.get("datetime"):
            self.times.append(attrs["datetime"])
        if tag in VOID_TAGS:
            if tag in {"br", "hr"} and self._reading():
                self._end_paragraph()
            return
        if self.skipping:
            self.skipping.append(tag)
            return
        if not self.inside and self.scope != "done" and self._is_scope(tag, attrs):
            self.inside, self.scope_tag, self.scope_depth = True, tag, 1
            return
        if self.inside and tag == self.scope_tag:
            self.scope_depth += 1
        if self.inside and self._skip_starts(tag, attrs):
            self.skipping.append(tag)
            return
        if self._reading() and tag in BLOCK_TAGS:
            self._end_paragraph()
            self._heading = tag in HEADINGS

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS and self.skipping and self.skipping[-1] == tag:
            self.skipping.pop()

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if self.skipping:
            if tag in self.skipping:  # close the innermost element of this name
                while self.skipping and self.skipping.pop() != tag:
                    pass
            return
        if self._reading() and tag in BLOCK_TAGS:
            self._end_paragraph()
        if self.inside and tag == self.scope_tag:
            self.scope_depth -= 1
            if self.scope_depth <= 0:  # only the first article is read
                self.inside, self.scope = False, "done"

    def handle_data(self, data):
        if self._in_title:
            self.title_text.append(data)
        elif self._reading():
            self._words.append(data)

    def _reading(self) -> bool:
        return self.inside and not self.skipping

    def _end_paragraph(self) -> None:
        text = " ".join("".join(self._words).split())
        self._words = []
        if text:
            self.paragraphs.append((text, self._heading))
        self._heading = False

    def close(self):
        super().close()
        self._end_paragraph()


def _scope(markup: str) -> str | None:
    if re.search(r"<article[\s>]", markup, re.IGNORECASE):
        return "article"
    if re.search(r"<main[\s>]|role\s*=\s*[\"']?main", markup, re.IGNORECASE):
        return "main"
    return None


def _read(markup: str, scope: str | None) -> _Page:
    page = _Page(scope)
    page.feed(markup)
    page.close()
    return page


def _published(page: _Page) -> str | None:
    for value in (
        page.meta.get("article:published_time"),
        page.meta.get("datepublished"),
        page.meta.get("date"),
        page.meta.get("dc.date"),
        *page.times[:1],
    ):
        found = DATE.match(value or "")
        if found:
            year, month, day = found.groups()
            if 1400 < int(year) < 2200:
                return "-".join(p for p in (year, month, day) if p)
    return None


def _decode(raw: bytes) -> str:
    head = raw[:4096].decode("ascii", errors="ignore")
    declared = re.search(r"charset\s*=\s*[\"']?([\w-]+)", head, re.IGNORECASE)
    for encoding in (declared.group(1) if declared else None, "utf-8"):
        if encoding:
            try:
                return raw.decode(encoding)
            except (LookupError, UnicodeDecodeError):
                continue
    return raw.decode("cp1252", errors="replace")


def parse_web(path: Path) -> ParseResult:
    path = Path(path)
    if path.stat().st_size > MAX_FILE_BYTES:
        raise UnreadableFile(f"{path.name} is larger than any web page should be")
    markup = _decode(path.read_bytes())
    if not re.search(r"<(html|body|p|div|article)[\s>]", markup, re.IGNORECASE):
        raise UnreadableFile(f"{path.name} does not look like a web page")
    scope = _scope(markup)
    page = _read(markup, scope)
    text_chars = sum(len(t) for t, _ in page.paragraphs)
    if scope and text_chars < MIN_TEXT_CHARS:  # an empty <article> tag: read the body
        scope, page = None, _read(markup, None)
        text_chars = sum(len(t) for t, _ in page.paragraphs)
    if text_chars < MIN_TEXT_CHARS:
        raise UnreadableFile(
            f"{path.name} has almost no article text: it may be a login page, a paywall"
            " or a page that builds itself with JavaScript (save it from the browser instead)"
        )

    title = page.meta.get("og:title") or " ".join("".join(page.title_text).split()) or None
    blocks: list[ParsedBlock] = []
    heading, group = None, []

    def flush() -> None:
        for section, _, _ in _sections(group, SECTION_CHARS):
            blocks.append(
                ParsedBlock(
                    seq=len(blocks) + 1,
                    kind="paragraph",
                    text=section,
                    file_page=len(blocks) + 1,
                    printed_label=_label(heading, None, None),
                )
            )

    for text, is_heading in page.paragraphs:
        if is_heading:
            if group:
                flush()
            heading, group = text, [text]
        else:
            group.append(text)
    if group:
        flush()

    return ParseResult(
        parser="web",
        parser_version=PARSER_VERSION,
        options={"block": "section", "scope": scope or "body"},
        blocks=blocks,
        title=title,
        author=page.meta.get("author") or page.meta.get("article:author") or None,
        published=_published(page),
        source_url=page.meta.get("og:url") or page.canonical or _saved_from(markup),
        report={"pages": len(blocks), "unit": "section", "status": "ready"},
    )


def _saved_from(markup: str) -> str | None:
    """Browsers and SingleFile note where a saved page came from in a comment."""
    found = re.search(r"(?:saved from url=\(\d+\)|url:\s*)(https?://[^\s>]+)", markup[:5000])
    return found.group(1) if found else None
