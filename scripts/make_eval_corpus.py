"""Generate the public benchmark corpus: three short, invented books as PDFs.

The text is written for this project (no third-party content), so the corpus can live in
a public repository and run in CI. Run from the repository root:

    uv run python scripts/make_eval_corpus.py

The output is deterministic (fixed creation date), so re-running it does not change the
committed files unless the text below changes.
"""

from datetime import UTC, datetime
from pathlib import Path

from fpdf import FPDF

OUT = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "corpus"

BOOKS = {
    "sql-field-notes.pdf": (
        "SQL Field Notes",
        "Lifelong Library test corpus",
        [
            (
                "Joins",
                "An inner join keeps only rows that match on both sides.\n"
                "A left join keeps every row from the left table and fills the gaps with NULL.\n"
                "Before any join, check the grain: one row per what?\n"
                "Joining two tables at different grains silently multiplies rows.",
            ),
            (
                "Grouping",
                "GROUP BY collapses rows that share the same key into one row.\n"
                "Every selected column must be grouped or aggregated.\n"
                "Use HAVING to filter groups after aggregation, and WHERE before it.\n"
                "COUNT(*) counts rows; COUNT(column) skips NULL values.",
            ),
            (
                "Ranking rows",
                "Window functions compute across rows without collapsing them.\n"
                "ROW_NUMBER() gives every row a distinct position, even when values tie.\n"
                "RANK() gives tied rows the same rank and then skips numbers.\n"
                "DENSE_RANK() gives tied rows the same rank and does not skip.\n"
                "Always add a unique tie breaker to ORDER BY for repeatable results.",
            ),
            (
                "Running totals",
                "SUM(amount) OVER (ORDER BY day) produces a running total.\n"
                "The frame ROWS BETWEEN 6 PRECEDING AND CURRENT ROW gives a seven-day window.\n"
                "Without an explicit frame, ties in the ORDER BY can surprise you.",
            ),
            (
                "Missing values",
                "NULL means unknown, not zero and not empty text.\n"
                "Any comparison with NULL is unknown, so use IS NULL instead of = NULL.\n"
                "COALESCE(discount, 0) replaces a missing discount with zero.\n"
                "Averages ignore NULL, which can make them look better than they are.",
            ),
            (
                "Indexes",
                "An index is a sorted copy of some columns that points back to the rows.\n"
                "Lookups by an indexed column take O(log n) steps instead of O(n).\n"
                "Sorting a whole table costs about O(n log n).\n"
                "Every index speeds up reads and slows down writes a little.",
            ),
            (
                "Reading a query plan",
                "EXPLAIN shows how the database intends to run a query.\n"
                "A full table scan on a large table is often the first thing to fix.\n"
                "Measure before and after; intuition about performance is often wrong.",
            ),
        ],
    ),
    "deciding-well.pdf": (
        "Deciding Well",
        "Lifelong Library test corpus",
        [
            (
                "Base rates",
                "Before judging a single case, ask how often this kind of thing works out.\n"
                "Most new restaurants close within a few years; your plan is not exempt.\n"
                "Start from the base rate, then adjust for what is truly different.",
            ),
            (
                "Confirmation bias",
                "We notice evidence that agrees with us and explain away the rest.\n"
                "Write down what would change your mind before you look.\n"
                "Seek the strongest version of the opposing view, not the weakest.",
            ),
            (
                "The premortem",
                "Imagine it is a year from now and the project has failed.\n"
                "Each person writes the most likely reasons it failed.\n"
                "The premortem surfaces risks that optimism would otherwise hide.",
            ),
            (
                "Expected value",
                "Multiply each outcome by its probability and add them up.\n"
                "A 10% chance of a large gain can be worth more than a sure small one.\n"
                "Expected value ignores how painful the bad outcomes are, so check the downside.",
            ),
            (
                "Sunk costs",
                "Money and time already spent cannot be recovered by spending more.\n"
                "The sunk-cost trap is continuing only because of what you have put in.\n"
                "Ask instead: knowing what I know now, would I start this today?",
            ),
            (
                "Regret",
                "Some choices are easy to reverse and some are not.\n"
                "Decide reversible things quickly and irreversible ones slowly.\n"
                "Imagining yourself at eighty can show which regrets would last.",
            ),
            (
                "Keeping score",
                "Record the decision, what you expected, and a date to look back.\n"
                "Judge the decision by what you knew then, not by luck afterwards.\n"
                "A naive scorecard confuses good outcomes with good decisions.",
            ),
            (
                "Earning and owning",
                "To earn money that lasts, own things that grow: invest early in index funds.\n"
                "Wealth comes from time and patience, not from working longer hours.\n"
                "A high income spent in full builds nothing; keep a fixed share of every payment.",
            ),
        ],
    ),
    # This book disagrees with "Deciding Well" on purpose, so the benchmark can check that
    # search finds both sides of a disagreement instead of only one.
    "income-first.pdf": (
        "Income First",
        "Lifelong Library test corpus",
        [
            (
                "Income before investing",
                "To earn money, sell a skill people already pay for.\n"
                "More clients and more hours mean more income, so work longer hours while young.\n"
                "Do not invest until your income is steady; small savings grow too slowly.",
            ),
            (
                "Raising your rates",
                "Charge for results, not for time.\n"
                "Raise your rates a little with each new client.\n"
                "A waiting list is a sign that your price is too low.",
            ),
            (
                "Side projects",
                "Start a side project that can become a second income.\n"
                "Ship something small every month and ask for payment early.\n"
                "Free work teaches you little about what people value.",
            ),
        ],
    ),
}


def build(path: Path, title: str, author: str, pages: list[tuple[str, str]]) -> None:
    pdf = FPDF(format=(148, 210))  # A5 in millimetres
    pdf.set_creation_date(datetime(2026, 1, 1, tzinfo=UTC))
    pdf.set_title(title)
    pdf.set_author(author)
    pdf.set_auto_page_break(auto=False)
    for heading, body in pages:
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 14)
        pdf.multi_cell(0, 8, heading, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
        pdf.set_font("Helvetica", "", 10)
        for line in body.split("\n"):
            pdf.multi_cell(0, 6, line, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(path))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (title, author, pages) in BOOKS.items():
        build(OUT / name, title, author, pages)
        print(f"wrote {OUT / name} ({len(pages)} pages)")


if __name__ == "__main__":
    main()
