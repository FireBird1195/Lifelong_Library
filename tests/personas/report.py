"""Turns outcomes into a page a person can read: who managed what, and what got in the way."""

from .harness import Outcome
from .people import GROUPS, STAGES, Persona


def tally(outcomes: list[Outcome], **want) -> tuple[int, int]:
    """(passed, tried) among the outcomes with these attributes."""
    tried = [
        o
        for o in outcomes
        if o.status in ("pass", "fail") and all(getattr(o, k) == v for k, v in want.items())
    ]
    return sum(o.status == "pass" for o in tried), len(tried)


def summary(outcomes: list[Outcome]) -> str:
    lines = [f"{'phase':36} {'worked':>9} {'must work':>10} {'waiting':>8}"]
    for number, name in STAGES.items():
        ok, tried = tally(outcomes, stage=number, phase="own")
        must_ok, must = tally(outcomes, stage=number, phase="own", must=True)
        waiting = sum(o.stage == number and o.status == "waiting" for o in outcomes)
        if tried or waiting:
            lines.append(
                f"{number}. {name:33} {f'{ok}/{tried}':>9} {f'{must_ok}/{must}':>10} {waiting:>8}"
            )
    ok, tried = tally(outcomes, phase="again")
    if tried:
        lines.append(f"{'phase 2 again, with meaning search':36} {f'{ok}/{tried}':>9}")
    skipped = sum(o.status == "skipped" for o in outcomes)
    if skipped:
        lines.append(f"skipped: {skipped} (they need a model that was not given)")
    new = [o for o in outcomes if o.status == "fail" and not o.gap]
    fixed = [o for o in outcomes if o.status == "pass" and o.gap and o.phase == "own"]
    for title, found in (("not known before", new), ("listed as a gap, but works", fixed)):
        if found:
            lines.append(f"{title}:")
            lines += [f"  {o.persona}/{o.check}: {'; '.join(o.reasons)}" for o in found]
    return "\n".join(lines)


def page(outcomes: list[Outcome], everyone: list[Persona], model: list[str] | None) -> str:
    own = [o for o in outcomes if o.phase == "own"]
    stages = sorted({o.stage for o in own if o.status in ("pass", "fail")})
    out = ["# Persona test results", ""]
    if model:
        out += [f"Answers written by `{' '.join(model[:2])}` on this computer.", ""]
    out += ["```", summary(outcomes), "```", "", "## Who managed what", ""]
    out += ["| Person | " + " | ".join(f"Phase {s}" for s in stages) + " |"]
    out += ["| --- |" + " --- |" * len(stages)]
    for group in GROUPS:
        for p in everyone:
            if p.group != group:
                continue
            cells = []
            for s in stages:
                ok, tried = tally(own, persona=p.id, stage=s)
                cells.append(f"{ok} of {tried}" if tried else "")
            if any(cells):
                out.append(f"| {p.name} | " + " | ".join(cells) + " |")
    names = {p.id: p.name for p in everyone}
    failed = sorted((o for o in own if o.status == "fail"), key=lambda o: (not o.must, o.stage))
    out += ["", "## What got in the way", ""]
    for o in failed:
        kind = "must work" if o.must else "should work"
        out += [f"### {names[o.persona]}: {o.wants}", ""]
        out += [f"Phase {o.stage}, {kind}. `{o.persona}/{o.check}`" + (
            f", edge case {', '.join(o.cases)}" if o.cases else ""), ""]  # fmt: skip
        out += [f"* **What happened:** {'; '.join(o.reasons)}"]
        if o.gap:
            out += [f"* **Why:** {o.gap}"]
        out += [f"* **Typed:** `{o.typed[-1] if o.typed else ''}`", ""]
    waiting = [o for o in own if o.status == "waiting"]
    out += ["## Waiting for a later phase", ""]
    out += ["| Phase | Person | Wants | Passes when |", "| --- | --- | --- | --- |"]
    for o in sorted(waiting, key=lambda o: (o.stage, not o.must)):
        out.append(f"| {o.stage} | {names[o.persona]} | {o.wants} | {o.reasons[0]} |")
    return "\n".join(out) + "\n"
