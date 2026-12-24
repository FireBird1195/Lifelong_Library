"""Random-input tests (Hypothesis): thousands of odd texts thrown at citations and search.

Example tests check the cases someone thought of. These generate text with tabs, line
breaks, curly quotes, accents, emoji and code-like words, and check rules that must hold
for *every* input:

* a quote copied from a page can always be pinned (or is refused as ambiguous), and the
  pinned citation always reopens to exactly the page's characters;
* words typed from a page are always found as an exact hit on that page;
* chunking always covers every line of a page, at the right offsets;
* the text checks never crash, whatever the page holds.
"""

import os
import shutil
import tempfile
import unicodedata
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from lifelong import anchors, archive, catalogue, quality
from lifelong import search as searching
from lifelong.archive import Library
from lifelong.parsers import ParsedBlock, ParseResult

SETTINGS = settings(
    max_examples=int(os.environ.get("HYPOTHESIS_EXAMPLES", 60)),
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)

# Words as they appear in real books and notes: plain, accented, code, quoted, numbers.
WORDS = st.one_of(
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=9),
    st.sampled_from(
        [
            "ROW_NUMBER()",
            "don\u2019t",
            "don't",
            "\u201cquoted\u201d",
            '"quoted"',
            "caf\u00e9",
            "cafe\u0301",
            "na\u00efve",
            "\u0928\u092e\u0938\u094d\u0924\u0947",
            "\U0001f4da",
            "3.14",
            "x\u00b2",
            "e-mail",
            "C++",
            "$1,000",
            "(see",
            "p.42)",
        ]
    ),
)
GAPS = st.sampled_from([" ", " ", " ", "  ", "\t", "\n", " \n", "\u00a0"])


@st.composite
def pages(draw, min_words=3, max_words=60):
    words = draw(st.lists(WORDS, min_size=min_words, max_size=max_words))
    text = words[0]
    for word in words[1:]:
        text += draw(GAPS) + word
    return words, text


def text_parser(path: Path) -> ParseResult:
    """A test parser: a .txt file, one page per form feed."""
    texts = path.read_text(encoding="utf-8").split("\f")
    blocks = [
        ParsedBlock(seq=i + 1, kind="page", text=t, file_page=i + 1) for i, t in enumerate(texts)
    ]
    return ParseResult(
        "test-text", "1", {}, blocks, title="Generated", report={"pages": len(texts)}
    )


_MADE: list[tuple[Path, Library]] = []


@pytest.fixture(autouse=True)
def _remove_generated_libraries():
    """Each example makes a library; remove them all once the test ends."""
    yield
    while _MADE:
        home, lib = _MADE.pop()
        lib.close()
        shutil.rmtree(home, ignore_errors=True)


def library_with(*texts: str):
    """A fresh library holding one work whose pages are ``texts``."""
    home = Path(tempfile.mkdtemp(prefix="lifelong-prop-"))
    source = home / "generated.txt"
    source.write_text("\f".join(texts), encoding="utf-8")
    lib = Library(home / "library")
    _MADE.append((home, lib))
    archive.PARSERS[".txt"] = ("text/plain", text_parser)
    try:
        return lib, lib.add_file(source)
    finally:
        del archive.PARSERS[".txt"]


def typed(text: str) -> str:
    """How a person retypes what they see: single spaces, straight quotes."""
    straight = text.translate(str.maketrans("\u2018\u2019\u201c\u201d", "''\"\""))
    return " ".join(straight.split())


# ---- citations ----------------------------------------------------------------------------


@SETTINGS
@given(page=pages(), data=st.data())
def test_any_run_of_words_from_a_page_pins_and_reopens_exactly(page, data):
    words, text = page
    start = data.draw(st.integers(0, len(words) - 1))
    end = data.draw(st.integers(start + 1, min(len(words), start + 8)))
    quote = typed(" ".join(words[start:end]))
    lib, receipt = library_with(text)
    with lib:
        try:
            anchor_id = anchors.pin(lib.conn, receipt.edition_id, 1, quote)
        except anchors.QuoteError as exc:
            # The only acceptable refusal: the words really occur more than once.
            assert "appears" in str(exc)
            assert len(anchors.quote_pattern(quote).findall(text)) > 1
            return
        found = anchors.resolve(lib.conn, anchor_id)
        assert found.status == "ok"
        assert typed(found.quote) == quote  # the citation is the page's own characters
        assert found.quote in text


@SETTINGS
@given(page=pages(), data=st.data(), page_form=st.sampled_from(["NFC", "NFD"]))
def test_accents_match_however_they_are_stored(page, data, page_form):
    """'café' typed on a keyboard is one character for the accent; many PDFs store a
    letter plus a combining accent. Both look the same, so both must pin."""
    words, text = page
    text = unicodedata.normalize(page_form, text)
    words = [unicodedata.normalize(page_form, w) for w in words]
    start = data.draw(st.integers(0, len(words) - 1))
    end = data.draw(st.integers(start + 1, min(len(words), start + 6)))
    other_form = "NFD" if page_form == "NFC" else "NFC"
    quote = unicodedata.normalize(other_form, typed(" ".join(words[start:end])))
    lib, receipt = library_with(text)
    with lib:
        try:
            anchor_id = anchors.pin(lib.conn, receipt.edition_id, 1, quote)
        except anchors.QuoteError as exc:
            assert "appears" in str(exc), (quote, text)
            return
        assert anchors.resolve(lib.conn, anchor_id).status == "ok"


@SETTINGS
@given(page=pages(), junk=st.text(min_size=1, max_size=30))
def test_a_quote_that_is_not_on_the_page_is_always_refused(page, junk):
    _, text = page
    quote = typed(junk)
    if not quote or anchors.quote_pattern(quote).search(text):
        return
    lib, receipt = library_with(text)
    with lib:
        try:
            anchors.pin(lib.conn, receipt.edition_id, 1, quote)
        except anchors.QuoteError:
            return
        raise AssertionError(f"pinned {quote!r}, which is not on the page")


# ---- search -------------------------------------------------------------------------------


@SETTINGS
@given(
    page=pages(min_words=5),
    other=pages(),
    data=st.data(),
    forms=st.sampled_from([("NFC", "NFC"), ("NFC", "NFD"), ("NFD", "NFC")]),
)
def test_words_typed_from_a_page_are_always_an_exact_hit_on_it(page, other, data, forms):
    words, text = page
    text = unicodedata.normalize(forms[0], text)
    start = data.draw(st.integers(0, len(words) - 1))
    end = data.draw(st.integers(start + 1, min(len(words), start + 6)))
    query = unicodedata.normalize(forms[1], typed(" ".join(words[start:end])))
    lib, _ = library_with(other[1], text)
    with lib:
        try:
            hits = searching.search(lib.conn, query, limit=50)
        except searching.SearchError:
            # Only a query with nothing searchable in it may be refused.
            assert not any(ch.isalnum() for ch in query)
            return
        exact_pages = {h.file_page for h in hits if h.exact}
        assert 2 in exact_pages, (query, [h.file_page for h in hits])


@SETTINGS
@given(page=pages(max_words=300), target=st.integers(20, 700))
def test_chunks_cover_every_line_at_the_right_offsets(page, target):
    _, text = page
    passages = searching.chunk(text, target)
    for p in passages:
        assert text[p.start : p.end] == p.text
    starts = [p.start for p in passages]
    assert starts == sorted(starts)
    pos = 0
    for line in text.splitlines(keepends=True):
        if line.strip():
            assert any(p.start <= pos and pos + len(line) <= p.end for p in passages)
        pos += len(line)


# ---- checks that read page text never crash ------------------------------------------------


@settings(max_examples=300, deadline=None)
@given(text=st.text(max_size=2000))
def test_page_checks_accept_any_text(text):
    assert quality.problem(text) in (
        None,
        "unreadable characters",
        "letters spaced apart",
        "garbled words",
    )
    assert isinstance(searching.is_front_matter(text), bool)
    first, edition = catalogue.guess_years([ParsedBlock(1, "page", text, 1)])
    for year in (first, edition):
        assert year is None or year in text
