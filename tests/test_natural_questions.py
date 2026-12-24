"""Keyword search for questions typed as you would ask them.

Keyword search asks for every word you typed. A question such as "how should I negotiate
my salary?" then finds nothing: no page says "how", "should", "my" and "negotiate" all
together. When nothing has every word, the search tries again with the topic words alone,
in any of their forms ("negotiate" also finds "negotiating").
"""

import pytest

from lifelong import search as searching

SALARY = "Negotiating a salary takes patience and a number you can defend."
GARDEN = "Water tomatoes deeply once a week."
MONEY = "Money is a tool, and spending it shows what you value."


def test_filler_words_are_dropped_and_word_forms_match():
    assert searching.topic_query("how should I negotiate my salary?") == '"negotiat"* "salary"'
    assert searching.word_stem("negotiating") == searching.word_stem("negotiate")


@pytest.mark.parametrize("query", ["salary", "how do I", "what is it?"])
def test_no_second_search_when_nothing_would_change(query):
    assert searching.topic_query(query) is None


def test_a_natural_question_finds_the_page_by_its_topic_words(lib, add_pages):
    add_pages(lib, "advice", SALARY, GARDEN)
    hits = searching.search(lib.conn, "how should I negotiate my salary?")
    assert [h.file_page for h in hits] == [1]
    assert not hits[0].exact
    assert "Negotiating" in hits[0].snippet


def test_every_topic_word_is_still_needed(lib, add_pages):
    # "money" alone is not enough: an off-topic question should find nothing.
    add_pages(lib, "advice", MONEY, GARDEN)
    assert searching.search(lib.conn, "how do I fix a leaking money tap?") == []


def test_the_second_search_runs_only_when_the_first_finds_nothing(lib, add_pages):
    add_pages(lib, "advice", SALARY, "How should you negotiate a salary? Ask for a range.")
    hits = searching.search(lib.conn, "how should you negotiate a salary")
    assert [h.file_page for h in hits] == [2]  # only the page with every word you typed


def test_exact_only_never_loosens(lib, add_pages):
    add_pages(lib, "advice", SALARY)
    assert searching.search(lib.conn, "how should I negotiate my salary?", exact_only=True) == []
