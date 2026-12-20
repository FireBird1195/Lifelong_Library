"""Plain-text layouts for the terminal.

Only ASCII is used for lines and separators, so the layout survives Windows PowerShell 5.1,
whose console may not show box-drawing characters.
"""

import textwrap

from .search import Hit

SEPARATOR = " | "
MIN_COLUMN = 24


def best_per_work(hits: list[Hit], max_works: int = 3) -> list[Hit]:
    """The highest-ranked hit from each work, in rank order, at most ``max_works``."""
    chosen, seen = [], set()
    for hit in hits:
        if hit.work_id not in seen:
            seen.add(hit.work_id)
            chosen.append(hit)
        if len(chosen) == max_works:
            break
    return chosen


def side_by_side(columns: list[tuple[str, str]], width: int) -> list[str]:
    """Lay out (heading, body) pairs as columns that fit ``width`` characters.

    If the columns would be narrower than ``MIN_COLUMN``, they are stacked instead, so a
    narrow window stays readable.
    """
    count = len(columns)
    column = (width - len(SEPARATOR) * (count - 1)) // max(count, 1)
    if count < 2 or column < MIN_COLUMN:
        lines: list[str] = []
        for heading, body in columns:
            lines += textwrap.wrap(heading, width) + ["-" * min(width, 40)]
            lines += _wrap(body, width) + [""]
        return lines[:-1]
    cells = [
        textwrap.wrap(heading, column) + ["-" * column] + _wrap(body, column)
        for heading, body in columns
    ]
    height = max(len(c) for c in cells)
    rows = []
    for i in range(height):
        parts = [(c[i] if i < len(c) else "").ljust(column) for c in cells]
        rows.append(SEPARATOR.join(parts).rstrip())
    return rows


def _wrap(body: str, width: int) -> list[str]:
    """Wrap each paragraph (separated by a line break) on its own."""
    return [line for para in body.split("\n") for line in textwrap.wrap(para, width)]


def excerpt(page: str, around: str | None, chars: int = 480) -> str | None:
    """Whole lines of ``page`` around the line holding ``around``, about ``chars`` long.

    Whole lines read better than a cut-off window when two sources sit next to each other.
    Returns None if ``around`` is not on the page.
    """
    at = page.find(around) if around else -1
    if at < 0:
        return None
    lines = page.splitlines()
    starts, pos = [], 0
    for line in lines:
        starts.append(pos)
        pos += len(line) + 1
    first = last = max(i for i, s in enumerate(starts) if s <= at)
    size = len(lines[first])
    while size < chars and (first > 0 or last < len(lines) - 1):
        if last < len(lines) - 1:
            last += 1
            size += len(lines[last]) + 1
        if size < chars and first > 0:
            first -= 1
            size += len(lines[first]) + 1
    body = " ".join(" ".join(lines[first : last + 1]).split())
    prefix = "..." if first > 0 else ""
    suffix = "..." if last < len(lines) - 1 else ""
    return prefix + body + suffix
