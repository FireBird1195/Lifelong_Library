"""Is this page's text trustworthy? (edge case F2 in docs/edge-cases.md)

A scanned book either has no text layer (the importer already reports those pages) or a
text layer made by OCR, which can be wrong in ways that matter: "rn0ney" for "money",
"1" for "l", and worst of all a wrong digit in a number. Keyword search will still find
words on such a page, so the danger is quoting it as if it were exact.

This module flags pages whose text *looks* garbled. It is a warning, never a filter: the
page stays searchable and citable, and results from it say "check the page before
quoting". The rules are narrow on purpose, so ordinary prose, code, tables of numbers and
text in other scripts are not flagged:

* **Odd characters**: the Unicode replacement character, control characters and
  private-use characters, which only appear when text extraction failed.
* **Impossible words**: Latin-letter words that mix letters and digits ("y0u", "k33p"),
  or that have four or more lower-case letters and no vowel ("tbnk"). Ordinals, decades,
  units and acronyms ("2nd", "1990s", "10km", "HTTP") are fine.
* **Spaced-out letters**: "T h i s  i s", where most tokens are a single letter.
"""

import re
import unicodedata

MIN_CHARS = 120  # too little text to judge; empty pages are reported separately
MIN_WORDS = 20
ODD_SHARE = 0.02
IMPOSSIBLE_SHARE = 0.06  # clean books measured at most 0.015; 10% bad words flags
SINGLE_LETTER_SHARE = 0.4

_TOKEN_EDGE = re.compile(r"^[^\w]+|[^\w]+$")
_FINE_MIXED = re.compile(
    r"^(\d+(st|nd|rd|th|s|x|k|m|km|kg|g|mm|cm|ml|am|pm|bn|gb|mb|kb|hz|d)|[a-z]{1,4}\d{1,4})$",
    re.IGNORECASE,
)
_VOWELS = set("aeiouyAEIOUY")


def _is_odd(ch: str) -> bool:
    if ch in "\n\r\t":
        return False
    return ch == "\ufffd" or unicodedata.category(ch) in ("Cc", "Co", "Cs")


def _impossible(word: str) -> bool:
    if not word.isascii() or not word.isalnum():
        return False  # other scripts, and code like row_number, are not judged here
    if word.isdigit() or word.isalpha() and (word.isupper() or len(word) < 4):
        return False
    if word.isalpha():
        return word.islower() and not (set(word) & _VOWELS)
    return not _FINE_MIXED.match(word)  # letters and digits mixed


def problem(text: str) -> str | None:
    """A short reason if the text looks garbled, otherwise None."""
    visible = "".join(text.split())
    if len(visible) < MIN_CHARS:
        return None
    if sum(_is_odd(ch) for ch in text) / len(text) > ODD_SHARE:
        return "unreadable characters"
    tokens = [_TOKEN_EDGE.sub("", t) for t in text.split()]
    words = [t for t in tokens if t]
    if len(words) < MIN_WORDS:
        return None
    letters = [w for w in words if w.isalpha()]
    if letters and sum(len(w) == 1 for w in letters) / len(letters) > SINGLE_LETTER_SHARE:
        return "letters spaced apart"
    if sum(_impossible(w) for w in words) / len(words) > IMPOSSIBLE_SHARE:
        return "garbled words"
    return None


OCR_REASON = "read by OCR from an image"


def ocr_pages(report_json: str | None) -> set[int]:
    """The file pages of a rendition whose text came from OCR (see ocr.py)."""
    import json

    return set(json.loads(report_json or "{}").get("ocr_pages", []))


def read_by_ocr(conn, block_id: int) -> bool:
    """Was this block's text read from an image? Then a quote from it needs checking."""
    row = conn.execute(
        "SELECT b.file_page, r.report_json FROM block b JOIN rendition r"
        " ON r.id = b.rendition_id WHERE b.id = ?",
        (block_id,),
    ).fetchone()
    return bool(row) and row[0] in ocr_pages(row[1])
