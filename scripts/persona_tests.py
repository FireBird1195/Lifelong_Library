"""Test the library as sixteen different people would use it.

    uv run python scripts/persona_tests.py                      # phases 1 and 2, about a minute
    uv run python scripts/persona_tests.py --stage 1 --stage 2 --stage 3 --stage 4 \\
        --models PATH --model ollama qwen3:4b --out results     # everything built so far
    uv run python scripts/persona_tests.py --person sofia -v    # one person, with the screen
    uv run python scripts/persona_tests.py --describe           # rewrite docs/personas.md

Each person gets a new, empty library in a temporary folder; yours is never opened. Phase 3
needs the meaning model (``--models``: a library folder where ``lib meaning setup`` was run),
and most of phase 4 a language model (``--model``). No connection leaves the computer.

Every phase is tested with the same people: when one lands, turn its ``[[later]]`` promises
in ``tests/personas/people/`` into checks and run this again (docs/concepts/25).
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from personas import harness, people, report  # noqa: E402


def save(folder: Path, outcomes, everyone, model) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    rows = [o.as_dict() for o in outcomes]
    (folder / "results.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (folder / "results.md").write_text(report.page(outcomes, everyone, model), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--stage", type=int, action="append", choices=[1, 2, 3, 4, 5, 6])
    ap.add_argument("--person", action="append", help="an id such as sofia; default: everyone")
    ap.add_argument("--check", help="only checks whose name contains this")
    ap.add_argument("--models", type=Path, help="a library folder that has the meaning model")
    ap.add_argument("--model", nargs=2, metavar=("PROVIDER", "NAME"), help="writes the answers")
    ap.add_argument("--base-url", help="for --model openai_compatible")
    ap.add_argument("--out", type=Path, help="write results.json and results.md here")
    ap.add_argument("--describe", action="store_true", help="only rewrite docs/personas.md")
    ap.add_argument("-v", action="store_true", help="print what each person saw")
    args = ap.parse_args()

    everyone = people.load()
    if args.describe:
        page = ROOT / "docs" / "personas.md"
        page.write_text(people.describe(everyone), encoding="utf-8")
        print(f"wrote {page}")
        return 0
    stages = set(args.stage or [1, 2])
    model = list(args.model) if args.model else None
    if model and args.base_url:
        model += ["--base-url", args.base_url]
    if model and harness.is_cloud(model):
        ap.error("persona tests run on this computer only; use a local model")
    chosen = [p for p in everyone if not args.person or p.id in args.person]
    if not chosen:
        ap.error(f"nobody by that name; try {', '.join(p.id for p in everyone)}")

    outcomes = []
    with tempfile.TemporaryDirectory() as folder, harness.one_embedder():
        for person in chosen:
            print(person.name, flush=True)
            done = harness.visit(
                person, Path(folder) / person.id, stages, model_home=args.models, model=model,
                only=args.check, log=lambda line: print(line, flush=True),
            )  # fmt: skip
            outcomes += done
            if args.out:  # after each person, so a run that is stopped keeps what it has
                save(args.out, outcomes, everyone, model)
            if args.v:
                for o in done:
                    if o.output:
                        print(f"--- {o.check}\n{chr(10).join(o.typed)}\n{o.output}")
    print()
    print(report.summary(outcomes))
    return 1 if any(o.status == "fail" and not o.gap for o in outcomes) else 0


if __name__ == "__main__":
    raise SystemExit(main())
