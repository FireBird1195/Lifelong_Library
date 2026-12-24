"""Generate the public benchmark corpus: seven short, invented books as PDFs.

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
    "learning-that-sticks.pdf": (
        "Learning That Sticks",
        "Lifelong Library test corpus",
        [
            (
                "The forgetting curve",
                "Without review, most of a new lesson fades within a week.\n"
                "Each review interrupts the fade and makes the next one slower.\n"
                "Forgetting is not failure; it is the signal that a review is due.",
            ),
            (
                "Spaced review",
                "Review a fact one day later, then three days, then a week, then a month.\n"
                "Spacing feels slower than cramming but keeps far more after a month.\n"
                "A deck of flashcards with growing intervals does the scheduling for you.",
            ),
            (
                "Testing yourself",
                "Close the book and write down what you remember before rereading.\n"
                "Retrieval practice strengthens memory more than reading the page again.\n"
                "Rereading feels productive because the text looks familiar,"
                " not because you know it.",
            ),
            (
                "Mixing topics",
                "Interleaving means practising several kinds of problem in one session.\n"
                "Blocked practice of one kind at a time feels easier and teaches less.\n"
                "Mixing forces you to choose the method, which is the skill the exam tests.",
            ),
            (
                "Sleep and memory",
                "Memories are strengthened during sleep after the day they are learned.\n"
                "Studying late into the night trades tomorrow's recall for tonight's hours.\n"
                "A short review before bed and another in the morning works well.",
            ),
            (
                "Explain it plainly",
                "Teach the idea to an imaginary beginner in plain words.\n"
                "Where the explanation stalls, you have found a gap in your understanding.\n"
                "Notes in your own words beat copied sentences, even when they are worse prose.",
            ),
            (
                "Deliberate practice",
                "Practise just beyond what you can already do, with fast feedback.\n"
                "Hours of comfortable repetition build habit, not skill.\n"
                "Pick one weakness per session and work on it until it improves.",
            ),
            (
                "Starting a session",
                "Begin with five minutes of recall from the last session.\n"
                "Set one concrete goal, such as solving three problems without notes.\n"
                "Stop while you still know what comes next; it makes the next start easy.",
            ),
        ],
    ),
    "rested.pdf": (
        "Rested",
        "Lifelong Library test corpus",
        [
            (
                "A fixed wake time",
                "Get up at the same time every day, weekends included.\n"
                "A steady wake time sets the body clock better than a steady bedtime.\n"
                "Adults need seven to nine hours; very few people truly need less.",
            ),
            (
                "Caffeine",
                "Caffeine has a half-life of about five hours.\n"
                "A coffee at 4 PM is still half in your blood at 9 PM.\n"
                "Keep caffeine to the morning if you have trouble falling asleep.",
            ),
            (
                "Morning light",
                "Bright light soon after waking tells the body clock that the day has started.\n"
                "Ten minutes outside beats any lamp indoors, even on a cloudy day.\n"
                "Dim the lights in the last hour before bed.",
            ),
            (
                "Naps",
                "A nap of 20 minutes restores alertness without leaving you groggy.\n"
                "Longer naps reach deep sleep, and waking from it feels worse.\n"
                "Nap before 3 PM so that it does not steal from the night.",
            ),
            (
                "Alcohol",
                "A drink makes falling asleep easier and the rest of the night worse.\n"
                "As alcohol wears off, sleep becomes light and broken.\n"
                "Stop drinking at least three hours before bed.",
            ),
            (
                "Sleep debt",
                "One short night can be repaid, but chronic short sleep"
                " cannot be caught up at weekends.\n"
                "People who sleep six hours for two weeks perform like people"
                " who stayed up all night.\n"
                "They also rate themselves as only slightly tired, so they do not notice.",
            ),
            (
                "Exercise and sleep",
                "Regular exercise deepens sleep and makes it easier to fall asleep.\n"
                "Hard training late at night can delay sleep for some people.\n"
                "Rest days are when muscles repair; skipping them invites injury.",
            ),
            (
                "When you cannot sleep",
                "If you are awake for more than about twenty minutes,"
                " get up and read in dim light.\n"
                "Go back to bed only when you feel sleepy.\n"
                "Lying awake in bed teaches the brain that bed is a place for worrying.",
            ),
        ],
    ),
    # This book disagrees with "Rested" and "Learning That Sticks" on purpose.
    "hustle-hours.pdf": (
        "Hustle Hours",
        "Lifelong Library test corpus",
        [
            (
                "Sleep less, do more",
                "Sleep is the easiest place to find extra hours.\n"
                "Train yourself to need five hours and you gain a working day every week.\n"
                "The most driven people I know sleep less than everyone else.",
            ),
            (
                "Coffee as a tool",
                "Coffee is fuel; drink it whenever your energy drops, morning or evening.\n"
                "A cup at 9 PM gets you through the last push of the day.",
            ),
            (
                "Cramming works",
                "Leave studying until the night before; pressure makes you focus.\n"
                "An all-nighter before the exam keeps everything fresh in your head.\n"
                "Spreading study over weeks wastes time you could spend earning.",
            ),
            (
                "Never skip a day",
                "Train hard every single day; rest days are for people who want excuses.\n"
                "Momentum is everything, and a day off breaks it.",
            ),
            (
                "Multitasking",
                "Answer messages while you read and listen to lectures while you work.\n"
                "Doing two things at once is how busy people get ahead.",
            ),
            (
                "Weekend recovery",
                "Work flat out during the week and sleep in on Saturday and Sunday.\n"
                "Two long lie-ins wipe out whatever sleep you missed.",
            ),
        ],
    ),
    "small-plot.pdf": (
        "Small Plot",
        "Lifelong Library test corpus",
        [
            (
                "Start with soil",
                "Healthy soil grows healthy plants; feed the soil, not the plant.\n"
                "Dig in a bucket of compost per square metre before planting.\n"
                "Squeeze a handful: good loam holds its shape and then crumbles.",
            ),
            (
                "Watering",
                "Water deeply once or twice a week rather than a little every day.\n"
                "Deep watering pushes roots down where the soil stays moist.\n"
                "Water in the early morning so leaves dry before evening.",
            ),
            (
                "Compost",
                "Mix green waste such as peelings with brown waste such as dry leaves.\n"
                "Turn the heap every few weeks so air reaches the middle.\n"
                "Finished compost is dark and crumbly and smells of earth.",
            ),
            (
                "Tomatoes",
                "Plant tomatoes deep, burying the stem up to the first leaves.\n"
                "Pinch out the side shoots that grow between the stem and a branch.\n"
                "Uneven watering causes split fruit and black patches at the base.",
            ),
            (
                "Pests without poison",
                "Grow flowers among the vegetables to attract insects that eat aphids.\n"
                "Pick slugs off by torchlight after rain.\n"
                "A strong spray of water knocks aphids off and does no harm.",
            ),
            (
                "Seeds",
                "Sow seeds at a depth of about twice their width.\n"
                "Keep the surface moist until they sprout.\n"
                "Thin seedlings early so the strongest have room to grow.",
            ),
            (
                "Mulch",
                "A layer of mulch keeps moisture in and weeds down.\n"
                "Spread it five centimetres deep, keeping it away from stems.\n"
                "Straw, wood chips and leaf mould all work.",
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
