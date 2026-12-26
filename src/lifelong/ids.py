"""Record identifiers.

Records get random IDs with a short prefix that says what they are, e.g. ``ed_9c1f...``.
A random ID names a *record*; a SHA-256 hash names *bytes*. The two are never mixed:
two editions of one book are one work, and two identical thoughts written on
different days are two entries.
"""

import uuid

PREFIXES = {
    "work": "wrk",
    "edition": "ed",
    "rendition": "rnd",
    "anchor": "anc",
    "entry": "ent",
    "revision": "rev",
    "plan": "pln",
    "link": "lnk",
    "event": "evt",
    "question": "qst",
    "eval_run": "run",
    "answer": "ans",
}


def new_id(kind: str) -> str:
    """A new random ID for a record of the given kind."""
    return f"{PREFIXES[kind]}_{uuid.uuid4().hex}"
