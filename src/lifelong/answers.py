"""Answers written only from your library's own words (Phase 4, decision 0008 and 0010).

``ask`` finds the pages that best match a question, hands a model numbered quotes from
them, and checks what comes back before you see it:

* every sentence must name the quotes it rests on, as [Q2], and only quotes it was given;
* words the model puts in quotation marks must really be in the quote it cites;
* if the quotes do not answer the question, the model must say so (``NOT COVERED``), and
  when search finds nothing at all, no model is asked.

A sentence that fails a check is shown marked, never as fact. Quotes a cloud model may not
read are left out before the request is built, and the answer says how many. Every answer
is recorded with the model that wrote it, its settings and the exact quotes it saw, so it
can be traced later.

On a question that suggests someone may be thinking of harming themselves, help comes
first, before any search result or answer.
"""

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass, field

from . import db as dbmod
from . import models, privacy
from . import search as searching
from .clock import utc_now
from .ids import new_id

TOP_PAGES = 6  # pages offered to the model; more crowds small local models
QUOTE_CHARS = 1800  # words from each page around the match, about 400 tokens
NOT_COVERED = "NOT COVERED"
MAX_TOKENS = 1200

CRISIS = re.compile(
    r"\b(suicid\w*|kill(ing)? myself|end(ing)? my life|self[- ]?harm\w*|hurt(ing)? myself"
    r"|want(ed)? to die|don'?t want to (live|be alive))\b",
    re.IGNORECASE,
)
HELP_FIRST = (
    "If you are thinking about harming yourself, please talk to someone now. You can call"
    " your local emergency number, or find a free, confidential helpline in your country at"
    " https://findahelpline.com. Your library can wait."
)

SYSTEM = f"""You answer a question using only numbered quotes from the reader's own library.

Rules:
1. Use only what the quotes say. Add nothing from memory or general knowledge.
2. End every sentence with the numbers of the quotes it relies on, like [Q2] or [Q1][Q3].
   A sentence without a number is not allowed.
3. Do not describe the quotes or say what they leave out. If they answer only part of the
   question, answer that part and stop.
4. If the quotes disagree, give each position in its own sentence with its own quote
   numbers, then say they disagree in a sentence that cites both. Do not average them or
   pick a winner.
5. To repeat the author's exact words, put them in double quotation marks, copied exactly.
6. If the quotes do not answer the question at all, reply with only: {NOT_COVERED}
7. Keep it short: at most 6 sentences, plain words, no headings."""

_CITE = re.compile(r"\[Q(\d+)\]")
_QUOTED = re.compile(r"[\"“]([^\"”]{8,}?)[\"”]")
# A sentence ends after . ! ? or a citation, or after a quotation that ends with one.
_SENTENCE_END = re.compile(r"(?:(?<=[.!?\]])|(?<=[.!?][\"”]))\s+(?=[A-Z0-9\"“(])")


class AnswerError(RuntimeError):
    """No answer could be written: nothing allowed to send, or the model failed."""


@dataclass
class Quote:
    number: int
    hit: searching.Hit
    start: int  # character positions in the page text
    end: int
    text: str

    @property
    def edition_id(self) -> str:
        return self.hit.edition_id


@dataclass
class Sentence:
    text: str
    cites: list[int]
    problem: str = ""  # empty when every check passed


@dataclass
class Answer:
    question: str
    help_first: bool = False
    abstained: bool = False  # the library does not cover the question
    reason: str = ""  # why it abstained, in words
    sentences: list[Sentence] = field(default_factory=list)
    quotes: list[Quote] = field(default_factory=list)
    withheld: int = 0  # pages found that the chosen model may not read
    reply: models.Reply | None = None
    id: str | None = None

    @property
    def unsupported(self) -> list[Sentence]:
        return [s for s in self.sentences if s.problem]

    @property
    def cited(self) -> list[Quote]:
        used = {n for s in self.sentences for n in s.cites}
        return [q for q in self.quotes if q.number in used]


# ---- building the request -----------------------------------------------------------------


def _window(text: str, around: int) -> tuple[int, int]:
    """About QUOTE_CHARS of the page around a position, cut at word boundaries."""
    if len(text) <= QUOTE_CHARS:
        return 0, len(text)
    start = max(0, min(around - QUOTE_CHARS // 2, len(text) - QUOTE_CHARS))
    end = start + QUOTE_CHARS
    if start > 0:
        space = text.find(" ", start)
        start = space + 1 if 0 <= space < start + 40 else start
    if end < len(text):
        space = text.rfind(" ", end - 40, end)
        end = space if space > 0 else end
    return start, end


def quotes_for(conn: sqlite3.Connection, hits: list[searching.Hit]) -> list[Quote]:
    found = []
    for hit in hits:
        row = conn.execute("SELECT text FROM block WHERE id = ?", (hit.block_id,)).fetchone()
        if row is None:
            continue
        page = row[0]
        start, end = _window(page, hit.end_cp)
        text = " ".join(page[start:end].split())
        found.append(Quote(len(found) + 1, hit, start, end, text))
    return found


def prompt_for(question: str, quotes: list[Quote]) -> str:
    parts = [f"Question: {question}", "", "Quotes:"]
    for q in quotes:
        parts.append(f"[Q{q.number}] {q.hit.source}, {q.hit.location}:")
        parts.append(f'"{q.text}"')
        parts.append("")
    return "\n".join(parts).rstrip()


# ---- checking the reply -------------------------------------------------------------------


def _plain(text: str) -> str:
    """Lower case, single spaces, and one kind of quotation mark: a quotation inside a
    quotation may use single marks where the book uses double ones."""
    for curly in '’‘“”"':
        text = text.replace(curly, "'")
    return " ".join(text.lower().split())


def _sentences(text: str) -> list[str]:
    """Split at sentence ends, but never inside quotation marks: a quote of the author's
    that holds several sentences stays one sentence, with the citation after it."""
    quoted = [m.span() for m in re.finditer(r"[\"“][^\"”]*[\"”]", text)]
    pieces, start = [], 0
    for m in _SENTENCE_END.finditer(text):
        if any(a < m.start() < b for a, b in quoted):
            continue
        pieces.append(text[start : m.start()])
        start = m.end()
    pieces.append(text[start:])
    return [p for p in pieces if p.strip()]


def _is_not_covered(piece: str) -> bool:
    return piece.strip(" .").upper() == NOT_COVERED


def check(reply_text: str, quotes: list[Quote]) -> tuple[bool, list[Sentence]]:
    """(abstained, sentences): each sentence with its quote numbers and any problem."""
    pieces = _sentences(" ".join(reply_text.split()))
    if not pieces or _is_not_covered(pieces[0]):
        return True, []
    by_number = {q.number: q for q in quotes}
    sentences = []
    for piece in pieces:
        if _is_not_covered(piece):
            continue  # "NOT COVERED" after an answer says nothing about the books
        cites = [int(n) for n in _CITE.findall(piece)]
        words = _CITE.sub("", piece).strip()
        words = re.sub(r"\s+([.,;:!?])", r"\1", words)
        problem = ""
        if not cites:
            problem = "names no source"
        elif any(n not in by_number for n in cites):
            missing = sorted({n for n in cites if n not in by_number})
            problem = "cites a quote it was not given: " + ", ".join(f"Q{n}" for n in missing)
        else:
            sources = " ".join(_plain(by_number[n].text) for n in set(cites))
            for quoted in _QUOTED.findall(words):
                # A comma or full stop closing a quotation is the writer's, not the author's.
                if _plain(quoted).rstrip(" ,.;:!?") not in sources:
                    problem = f'the quoted words "{quoted}" are not in the source'
                    break
        if words or cites:
            sentences.append(Sentence(words, sorted(set(cites)), problem))
    return False, sentences


# ---- asking -------------------------------------------------------------------------------


def ask(
    conn: sqlite3.Connection,
    question: str,
    choice: models.Choice,
    *,
    embedder=None,
    pages: int = TOP_PAGES,
    record: bool = True,
) -> Answer:
    answer = Answer(question)
    answer.help_first = bool(CRISIS.search(question))
    try:
        hits = searching.search(conn, question, limit=pages * 2, embedder=embedder)
    except searching.SearchError:
        hits = []
    hits = [h for h in hits if not h.front_matter][:pages]
    if not hits:
        answer.abstained, answer.reason = True, "no page in your library matches this question"
        return answer
    where = models.destination(choice)
    allowed = [h for h in hits if privacy.allowed(conn, h.edition_id, where)]
    answer.withheld = len(hits) - len(allowed)
    if not allowed:
        raise AnswerError(
            f"{len(hits)} page(s) match, but none may go to a {where.replace('_', ' ')}."
            " Use a model on this machine, or mark an edition cloud_permitted"
            " (lib privacy ed_... cloud_permitted)"
        )
    answer.quotes = quotes_for(conn, allowed)
    request = models.Request(
        system=SYSTEM,
        prompt=prompt_for(question, answer.quotes),
        records=sorted({q.edition_id for q in answer.quotes}),
        max_tokens=MAX_TOKENS,
    )
    try:
        answer.reply = models.complete(conn, request, choice)
    except models.ModelError as exc:
        raise AnswerError(str(exc)) from exc
    answer.abstained, answer.sentences = check(answer.reply.text, answer.quotes)
    if answer.abstained:
        answer.reason = "the model found no answer in the quotes it was given"
    if record:
        answer.id = _record(conn, answer, request)
    return answer


def _record(conn: sqlite3.Connection, answer: Answer, request: models.Request) -> str:
    reply = answer.reply
    answer_id = new_id("answer")
    sent = json.dumps({"system": request.system, "prompt": request.prompt}, ensure_ascii=False)
    cited = {q.number for q in answer.cited}
    with dbmod.Transaction(conn):
        conn.execute(
            "INSERT INTO answer (id, question, text, abstained, unsupported, provider, model,"
            " destination, settings, note, request_sha256, input_tokens, output_tokens,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                answer_id,
                answer.question,
                reply.text,
                int(answer.abstained),
                len(answer.unsupported),
                reply.provider,
                reply.model,
                reply.destination,
                json.dumps(reply.settings, sort_keys=True),
                reply.note,
                hashlib.sha256(sent.encode("utf-8")).hexdigest(),
                reply.input_tokens,
                reply.output_tokens,
                utc_now(),
            ),
        )
        conn.executemany(
            "INSERT INTO answer_quote (answer_id, number, block_id, edition_id, start_cp,"
            " end_cp, cited) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    answer_id,
                    q.number,
                    q.hit.block_id,
                    q.edition_id,
                    q.start,
                    q.end,
                    int(q.number in cited),
                )
                for q in answer.quotes
            ],
        )
    return answer_id
