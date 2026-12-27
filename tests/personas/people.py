"""The personas: who we test for, read from ``people/*.toml``, and the page that describes them.

One file per person holds everything about them: who they are, the books on their shelf
(all invented), and what they try to do at each phase of the roadmap. ``describe()`` turns
the descriptions into ``docs/personas.md``, so the page and the tests cannot drift apart.
"""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

PEOPLE = Path(__file__).parent / "people"
STAGES = {
    1: "Archive and journal",
    2: "Search you can check",
    3: "Meaning search",
    4: "Answers with evidence",
    5: "Reflection",
    6: "For everyone (the app)",
}
GROUPS = {
    "core": (
        "Core: design for these five first",
        "If a screen or an answer fails one of them, it is not finished.",
    ),
    "secondary": (
        "Secondary: must be able to succeed",
        "Their needs differ from the core five in one important way each.",
    ),
    "stress": (
        "Stress: they test our promises",
        "Few people are like them on an ordinary day, and what they find protects everyone.",
    ),
}


@dataclass
class Persona:
    id: str
    name: str
    group: str
    facts: dict
    shelf: list[dict] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    later: list[dict] = field(default_factory=list)


def load(folder: Path = PEOPLE) -> list[Persona]:
    people = []
    for path in sorted(folder.glob("*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        shelf, checks = data.pop("shelf", []), data.pop("check", [])
        later = data.pop("later", [])
        people.append(Persona(data["id"], data["name"], data["group"], data, shelf, checks, later))
    return people


def _bullets(items: list[str]) -> list[str]:
    return [f"* {item}" for item in items]


def _one(p: Persona) -> list[str]:
    f = p.facts
    out = [f"### {p.name}, {f['age']}", "", f"**{f['one_line']}** {f['work']}. {f['place']}.", ""]
    out += [f"> {f['quote']}", "", " ".join(f["story"].split()), ""]
    out += [
        "| | |",
        "| --- | --- |",
        f"| Computers | {f['tech']} |",
        f"| Device | {f['device']} |",
        f"| Languages | {f['languages']} |",
        f"| Library | {f['library']} |",
        f"| First ten minutes | {f['first_ten_minutes']} |",
        f"| Using a screen | {f['screen']} |",
        f"| Ends the relationship | {' '.join(f['deal_breakers'])} |",
        "",
    ]
    out += ["What a good day looks like:", "", *_bullets(f["goals"]), ""]
    out += ["What gets in the way:", "", *_bullets(f["frustrations"]), ""]
    out += ["How they ask:", "", *_bullets([f"`{q}`" for q in f["how_they_ask"]]), ""]
    return out


INTRO = """# Personas

Sixteen invented people the library is tested for, at every phase of the roadmap. This page
is written by `scripts/persona_tests.py --describe` from the files in
`tests/personas/people/`; edit those, not this page.

**These are informed guesses, not research.** Nobody has been interviewed yet. A team's
guesses about its users are often wrong, so treat each one as a question to check with real
people ([Nielsen Norman Group on proto personas](https://www.nngroup.com/articles/persona-types/)).
Every name, book and quotation here is made up.

Why the way people ask matters: in one study of search-and-answer systems like this one,
casual wording cut how often the right page was found by up to 40%, and grammar mistakes cut
correct answers by up to 39% ([Cao et al., EACL 2026](https://arxiv.org/abs/2504.08231)). So
each person asks in their own words, typos included.
"""


def describe(people: list[Persona]) -> str:
    out = [INTRO, "## Everyone at a glance", ""]
    out += ["| Person | Group | Why they are here |", "| --- | --- | --- |"]
    for p in sorted(people, key=lambda p: list(GROUPS).index(p.group)):
        out.append(f"| {p.name}, {p.facts['age']} | {p.group} | {p.facts['one_line']} |")
    out.append("")
    for group, (title, why) in GROUPS.items():
        out += [f"## {title}", "", why, ""]
        for p in people:
            if p.group == group:
                out += _one(p)
    return "\n".join(out).rstrip() + "\n"
