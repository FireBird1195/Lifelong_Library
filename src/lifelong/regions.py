"""Tables and figures as text: labels, the text search reads, and finding a cell.

Kept apart from ``layout.py`` (which needs Docling) so search can use it everywhere.
"""

import re

_KIND = r"(Table|Figure|Fig\.|Chart|Exhibit|Graph)"
_NUMBER = r"([0-9]+(?:[.\-][0-9]+)*)"
LABEL = re.compile(rf"^\s*{_KIND}\s*{_NUMBER}", re.I)
# "As Figure 3 shows", "(see Table 2.1)": a sentence pointing at a table or figure (G4).
# A capital letter only, so "the table 3 rows down" or "figure 2 out" is not a mention.
MENTION = re.compile(rf"\b(Table|Figure|Fig\.|Chart|Exhibit|Graph)\s+{_NUMBER}\b(?![.\-][0-9])")


def _label(word: str, number: str) -> str:
    word = "Figure" if word.lower() == "fig." else word.capitalize()
    return f"{word} {number}"


def label_of(caption: str) -> str | None:
    """'Table 3. Harvest by year' -> 'Table 3'; no label if the caption has none."""
    found = LABEL.match(caption or "")
    return _label(found.group(1), found.group(2)) if found else None


def mentioned(text: str) -> list[str]:
    """The tables and figures a text points to, in order, each once: ['Figure 1', ...]."""
    labels = [_label(m.group(1), m.group(2)) for m in MENTION.finditer(text or "")]
    return list(dict.fromkeys(labels))


def cell(text: str) -> str:
    return " ".join((text or "").replace("|", "/").split())


def table_text(caption: str, rows: list[list[str]]) -> str:
    """What search reads for a table: the caption, then one line per row."""
    lines = [caption] if caption else []
    lines += [" | ".join(row) for row in rows]
    return "\n".join(lines)


def cell_at(detail: dict, text: str, offset: int) -> tuple[str, str] | None:
    """The row and column headers of the cell at ``offset`` in a table block's ``text``.

    Returns (row header, column header), either of which may be empty, or None when the
    offset is in the caption or a header row.
    """
    rows, header_rows = detail.get("cells") or [], detail.get("header_rows", 0)
    start = len(detail["caption"]) + 1 if detail.get("caption") else 0
    for r, row in enumerate(rows):
        line = " | ".join(row)
        if start <= offset < start + len(line) + 1:
            if r < header_rows:
                return None
            column = len(text[start:offset].split(" | ")) - 1
            row_header = row[0] if column > 0 else ""
            column_header = " ".join(
                rows[h][column] for h in range(header_rows) if column < len(rows[h])
            ).strip()
            return row_header, column_header
        start += len(line) + 1
    return None


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def _names(header: str, stems: list[str]) -> set[str]:
    """Which of the query's word stems this header contains, as whole words or prefixes."""
    return {s for s in stems for t in _tokens(header) if t == s or t.startswith(s)}


def lookup(detail: dict, stems: list[str]) -> tuple[str, str, str] | None:
    """The one cell whose row header and column header both name words of the question.

    "how much rye in 2012?" -> ("Rye", "2012", "8,825"). None unless exactly one cell
    fits, so a vague question never gets a confident number.
    """
    rows, header_rows = detail.get("cells") or [], detail.get("header_rows", 0)
    if header_rows < 1 or len(rows) <= header_rows:
        return None
    stems = [s.lower() for s in stems]
    fits = []
    for row in rows[header_rows:]:
        in_row = _names(row[0], stems)
        if not in_row:
            continue
        for column in range(1, len(row)):
            header = " ".join(rows[h][column] for h in range(header_rows) if column < len(rows[h]))
            in_column = _names(header, stems) - in_row
            if in_column and row[column]:
                fits.append((row[0], header.strip(), row[column]))
    return fits[0] if len(fits) == 1 else None
