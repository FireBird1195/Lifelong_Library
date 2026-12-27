"""Sixteen invented people use the library, each with their own books and words.

Who they are is in ``docs/personas.md``; what each one tries is in ``personas/people/``. Here
they try everything that needs no downloaded model. ``scripts/persona_tests.py`` runs the
rest, with the meaning model and a real language model.

A check with a ``gap`` line fails today and says why. It must keep failing here: when a
change fixes it, the test asks for the line to be deleted, so the list of gaps stays true.
"""

import pytest
from personas import harness, people

EVERYONE = people.load()


@pytest.mark.parametrize("person", EVERYONE, ids=lambda p: p.id)
def test_person_gets_their_work_done(person, tmp_path):
    outcomes = harness.visit(person, tmp_path, {1, 2, 4})
    broken = [
        f"{o.persona}/{o.check} ({o.wants}): {'; '.join(o.reasons)}"
        for o in outcomes
        if o.status == "fail" and not o.gap
    ]
    assert not broken, "\n".join(broken)
    fixed = [f"{o.persona}/{o.check}" for o in outcomes if o.status == "pass" and o.gap]
    assert not fixed, f"works now, so delete its gap line in tests/personas/people: {fixed}"


def test_every_phase_has_checks_or_promises():
    """A phase nobody tests would look finished when it is not."""
    for number in people.STAGES:
        asked = [c for p in EVERYONE for c in p.checks + p.later if c["stage"] == number]
        assert len(asked) >= 5, f"phase {number}: only {len(asked)}"


def test_ids_are_unique_and_every_promise_says_how_it_is_judged():
    for p in EVERYONE:
        ids = [c["id"] for c in p.checks + p.later]
        assert len(ids) == len(set(ids)), p.id
        assert all(c["pass_when"] for c in p.later), p.id


def test_the_page_about_the_people_is_up_to_date():
    page = people.PEOPLE.parents[2] / "docs" / "personas.md"
    assert page.read_text(encoding="utf-8") == people.describe(EVERYONE), (
        "run  uv run python scripts/persona_tests.py --describe"
    )
