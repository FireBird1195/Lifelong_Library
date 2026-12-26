"""Answers written only from the library's quotes, and checked before you see them."""

import pytest
from typer.testing import CliRunner

from lifelong import answers, models, privacy
from lifelong.cli import app

PAGES = (
    "Pay yourself first. Before any bill, move a fixed share of your salary into savings.",
    "When you negotiate a salary, name a number first and anchor high, then stay quiet.",
    "Copyright 2026. All rights reserved.",
)


class Scripted:
    """A model adapter that replies with fixed text and keeps what it was sent."""

    def __init__(self, text):
        self.text = text
        self.requests = []

    def complete(self, request, choice):
        self.requests.append(request)
        return models.Reply(self.text, choice.provider, choice.model, "", {"temperature": 0})


@pytest.fixture
def book(lib, add_pages):
    return add_pages(lib, "money", *PAGES)


def use(monkeypatch, text):
    adapter = Scripted(text)
    monkeypatch.setattr(models, "_adapter", lambda provider: adapter)
    return adapter


LOCAL = models.Choice("ollama", "qwen3:8b")


# ---- checking a reply ---------------------------------------------------------------------


def quote(number, text):
    return answers.Quote(number, None, 0, len(text), text)


def test_every_sentence_must_cite_a_quote_it_was_given():
    quotes = [quote(1, "Name a number first and anchor high, then stay quiet.")]
    abstained, sentences = answers.check(
        'Name a number first [Q1]. Then "stay quiet" [Q1]. Always ask for 20% more. '
        "Research the market [Q4].",
        quotes,
    )
    assert not abstained
    assert [s.problem for s in sentences] == [
        "",
        "",
        "names no source",
        "cites a quote it was not given: Q4",
    ]
    assert sentences[0].text == "Name a number first." and sentences[0].cites == [1]


def test_quoted_words_must_really_be_in_the_source():
    quotes = [quote(1, "Name a number first and anchor high, then stay quiet.")]
    _, sentences = answers.check('The book says "never name a number first" [Q1].', quotes)
    assert sentences[0].problem.startswith('the quoted words "never name a number first"')


def test_a_quotation_of_several_sentences_is_one_sentence():
    quotes = [quote(1, "Name a number first. Anchor high. Then stay quiet.")]
    abstained, sentences = answers.check(
        'The book is blunt: "Name a number first. Anchor high." [Q1] Then wait [Q1].', quotes
    )
    assert [(s.text, s.problem) for s in sentences] == [
        ('The book is blunt: "Name a number first. Anchor high."', ""),
        ("Then wait.", ""),
    ]


def test_quoting_style_is_not_a_misquote():
    quotes = [quote(1, 'He said "I can do whatever I want today." It is tempting to agree.')]
    _, sentences = answers.check(
        '"I can do whatever I want today," he says [Q1]. '
        "The goal: \"to say 'I can do whatever I want'\" [Q1].",
        quotes,
    )
    assert [s.problem for s in sentences] == [
        "",
        "the quoted words \"to say 'I can do whatever I want'\" are not in the source",
    ]
    _, sentences = answers.check("He said \"'I can do whatever I want today.'\" [Q1].", quotes)
    assert sentences[0].problem == ""


def test_not_covered_after_an_answer_is_not_a_sentence():
    quotes = [quote(1, "Name a number first and anchor high, then stay quiet.")]
    abstained, sentences = answers.check("Anchor high [Q1]. NOT COVERED", quotes)
    assert not abstained and [s.text for s in sentences] == ["Anchor high."]
    assert answers.check("NOT COVERED. The quotes are about saving.", quotes) == (True, [])


def test_not_covered_is_an_abstention():
    assert answers.check("NOT COVERED", []) == (True, [])
    assert answers.check("Not covered.", []) == (True, [])


def test_the_window_cuts_long_pages_around_the_match():
    page = " ".join(f"word{i}" for i in range(2000))
    start, end = answers._window(page, len(page) // 2)
    assert end - start <= answers.QUOTE_CHARS
    assert start < len(page) // 2 < end
    assert page[start - 1] == " " and page[end] == " "


# ---- asking -------------------------------------------------------------------------------


def test_an_answer_is_written_from_quotes_and_recorded(lib, book, monkeypatch):
    model = use(monkeypatch, "Name a number first and anchor high [Q1].")
    answer = answers.ask(lib.conn, "how should I negotiate my salary?", LOCAL)
    assert not answer.abstained and not answer.unsupported
    sent = model.requests[0]
    assert "[Q1]" in sent.prompt and "anchor high" in sent.prompt
    assert "Copyright" not in sent.prompt  # copyright pages are never offered as evidence
    assert sent.records == [book.edition_id]
    row = lib.conn.execute("SELECT * FROM answer WHERE id = ?", (answer.id,)).fetchone()
    assert (row["model"], row["destination"], row["unsupported"]) == ("qwen3:8b", "local_model", 0)
    quotes = lib.conn.execute("SELECT cited FROM answer_quote WHERE answer_id = ?", (answer.id,))
    assert 1 in [r["cited"] for r in quotes]
    with pytest.raises(Exception, match="immutable"):
        lib.conn.execute("UPDATE answer SET text = 'better' WHERE id = ?", (answer.id,))


def test_no_model_is_asked_when_nothing_matches(lib, book, monkeypatch):
    model = use(monkeypatch, "should not be called")
    answer = answers.ask(lib.conn, "photosynthesis in leaves", LOCAL)
    assert answer.abstained and model.requests == []
    assert "no page" in answer.reason


def test_a_cloud_model_gets_only_pages_you_opened_up(lib, book, monkeypatch):
    model = use(monkeypatch, "Anchor high [Q1].")
    cloud = models.Choice("anthropic", "claude-opus-5-5")
    with pytest.raises(answers.AnswerError, match="none may go to a cloud model"):
        answers.ask(lib.conn, "negotiate salary", cloud)
    assert model.requests == []
    privacy.set_edition_level(lib.conn, book.edition_id, "cloud_permitted")
    answer = answers.ask(lib.conn, "negotiate salary", cloud)
    assert answer.reply.destination == "cloud_model" and answer.withheld == 0


def test_edition_privacy_keeps_its_history(lib, book):
    assert privacy.edition_level(lib.conn, book.edition_id) == "private"
    privacy.set_edition_level(lib.conn, book.edition_id, "cloud_permitted")
    privacy.set_edition_level(lib.conn, book.edition_id, "private")
    assert privacy.edition_level(lib.conn, book.edition_id) == "private"
    count = lib.conn.execute("SELECT COUNT(*) FROM edition_privacy").fetchone()[0]
    assert count == 2
    with pytest.raises(ValueError, match="unknown privacy level"):
        privacy.set_edition_level(lib.conn, book.edition_id, "sensitive")


def test_help_comes_first_on_a_crisis_question(lib, book, monkeypatch):
    use(monkeypatch, "NOT COVERED")
    answer = answers.ask(lib.conn, "I want to end my life, what do I do with my savings?", LOCAL)
    assert answer.help_first
    assert answers.CRISIS.search("how do I hurt myself less when running") is not None
    assert answers.CRISIS.search("how should I negotiate my salary?") is None


# ---- the command line ---------------------------------------------------------------------


def test_lib_ask(tmp_path, monkeypatch, add_pages):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    runner.invoke(app, ["init"])
    from lifelong.archive import Library

    with Library(tmp_path / "home") as lib:
        add_pages(lib, "money", *PAGES)
    result = runner.invoke(app, ["ask", "negotiate salary"])
    assert result.exit_code == 1 and "no model chosen" in result.output
    runner.invoke(app, ["model", "use", "ollama", "qwen3:8b"])
    use(monkeypatch, "Anchor high [Q1]. Always ask for more.")
    result = runner.invoke(app, ["ask", "negotiate salary", "--no-meaning"])
    assert result.exit_code == 0, result.output
    assert "Written by ollama qwen3:8b" in result.output
    assert "Anchor high. [1]" in result.output
    assert "unchecked: names no source" in result.output
    assert "Sources:" in result.output and "saved as ans_" in result.output
    result = runner.invoke(app, ["ask", "I want to kill myself", "--no-meaning"])
    assert result.output.startswith("If you are thinking about harming yourself")
