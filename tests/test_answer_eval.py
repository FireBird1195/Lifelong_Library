"""The answer benchmark: the same questions asked of a model, scored the same way."""

import json

import pytest
from typer.testing import CliRunner

from lifelong import answer_eval, models
from lifelong import evaluate as evals
from lifelong.cli import app

PAGES = (
    "Pay yourself first. Before any bill, move a fixed share of your salary into savings.",
    "When you negotiate a salary, name a number first and anchor high, then stay quiet.",
)
LOCAL = models.Choice("ollama", "qwen3:8b")


class Replies:
    """A model adapter that answers by looking at the question it is sent."""

    def __init__(self, by_question, default="NOT COVERED"):
        self.by_question = by_question
        self.default = default
        self.asked = []

    def complete(self, request, choice):
        question = request.prompt.splitlines()[0].removeprefix("Question: ")
        self.asked.append(question)
        text = self.by_question.get(question, self.default)
        if isinstance(text, Exception):
            raise text
        return models.Reply(text, choice.provider, choice.model, "", {"temperature": 0}, 900, 40)


def use(monkeypatch, by_question, **kw):
    adapter = Replies(by_question, **kw)
    monkeypatch.setattr(models, "_adapter", lambda provider: adapter)
    return adapter


@pytest.fixture
def money(lib, add_pages):
    return add_pages(lib, "money", *PAGES)


def task(id, query, kind="question", work_id=None, split="dev"):
    expect = [] if kind == "abstain" else [evals.Expect(work_id=work_id, contains="anchor high")]
    return evals.Task(id, query, kind, split, expect)


def tasks_for(money):
    return [
        task("salary", "how should I negotiate my salary?", work_id=money.work_id),
        task("nothing", "photosynthesis in leaves", kind="abstain"),
        task("near-miss", "pay salary", kind="abstain"),
        task("lookup", "salary", kind="words", work_id=money.work_id),  # not asked
    ]


def quote_number_of(lib, money, text="anchor high"):
    """The [Q#] the salary page gets: search order decides it, so look it up."""
    from lifelong import answers, search

    hits = search.search(lib.conn, "how should I negotiate my salary?", limit=12)
    quotes = answers.quotes_for(lib.conn, [h for h in hits if not h.front_matter][:6])
    return next(q.number for q in quotes if text in q.text)


def test_good_answers_score_one_and_abstentions_count(lib, money, monkeypatch):
    n = quote_number_of(lib, money)
    model = use(monkeypatch, {"how should I negotiate my salary?": f"Name a number first [Q{n}]."})
    run = answer_eval.run(lib.conn, tasks_for(money), LOCAL)
    # Only questions in plain words are asked; search found nothing for one of them.
    assert sorted(model.asked) == ["how should I negotiate my salary?", "pay salary"]
    by_id = {r["id"]: r for r in run.results}
    assert "lookup" not in by_id
    assert by_id["salary"]["good"] == 1 and by_id["salary"]["outcome"] == "answered"
    assert by_id["salary"]["given_right"] == by_id["salary"]["cited_right"] == 1
    assert by_id["nothing"]["outcome"] == "nothing found" and by_id["nothing"]["good"] == 1
    assert by_id["near-miss"]["outcome"] == "not covered" and by_id["near-miss"]["good"] == 1
    m = run.metrics
    assert m["score"] == 1.0
    assert m["overall"]["answered"] == 1.0 and m["overall"]["checked_sentences"] == 1.0
    assert m["abstain"] == {"tasks": 2, "rate": 1.0, "search_found_nothing": 0.5}
    assert m["tokens"] == {"input": 1800, "output": 80}
    assert run.config["benchmark"] == "answers" and run.config["model"] == "qwen3:8b"
    assert run.config["model_settings"] == {"temperature": 0}
    saved = evals.get_run(lib.conn, run.id)
    assert saved.benchmark == "answers" and saved.metrics == m
    # Test answers are kept in the run, not with the answers you asked for yourself.
    assert lib.conn.execute("SELECT count(*) FROM answer").fetchone()[0] == 0


def test_each_way_an_answer_can_fail(lib, money, monkeypatch):
    n = quote_number_of(lib, money)
    other = 1 if n != 1 else 2
    salary = "how should I negotiate my salary?"
    cases = {
        "gave up": "NOT COVERED",
        "wrong page": f"Pay yourself first [Q{other}].",
        "unchecked": f'Name a number first [Q{n}]. The book says "always ask for 20% more" [Q{n}].',
        "no source": f"Name a number first [Q{n}]. Always ask for more.",
    }
    for case, text in cases.items():
        use(monkeypatch, {salary: text, "pay salary": f"Anchor high [Q{n}]."})
        run = answer_eval.run(lib.conn, tasks_for(money), LOCAL)
        r = {r["id"]: r for r in run.results}
        assert r["salary"]["good"] == 0, case
        assert r["salary"]["given_right"] == 1, case
        assert r["near-miss"]["good"] == 0  # it answered a question the books do not cover
        assert run.metrics["abstain"]["rate"] == 0.5
    assert r["salary"]["problems"] == ["names no source"]
    assert r["salary"]["cited_right"] == 1


def test_an_empty_reply_is_a_bad_answer_not_an_abstention(lib, money, monkeypatch):
    use(monkeypatch, {}, default="")
    run = answer_eval.run(lib.conn, tasks_for(money), LOCAL)
    r = {r["id"]: r for r in run.results}
    assert r["salary"]["outcome"] == r["near-miss"]["outcome"] == "no reply"
    assert r["salary"]["good"] == r["near-miss"]["good"] == 0  # silence is not "not covered"
    assert "empty reply" in r["salary"]["note"]
    assert run.metrics["no_reply"] == 2 and run.metrics["abstain"]["rate"] == 0.5


def test_a_model_failure_stops_the_run_and_saves_nothing(lib, money, monkeypatch):
    salary = "how should I negotiate my salary?"
    use(monkeypatch, {salary: models.ModelError("could not reach the model")})
    with pytest.raises(evals.EvalError, match="the model failed on 'salary'"):
        answer_eval.run(lib.conn, tasks_for(money), LOCAL)
    assert evals.runs(lib.conn) == []


def test_pages_a_cloud_model_may_not_read_are_counted_not_scored(lib, money, monkeypatch):
    use(monkeypatch, {})
    run = answer_eval.run(lib.conn, tasks_for(money), models.Choice("anthropic", "claude-opus-5-5"))
    assert run.metrics["withheld"] == 2  # both questions that found pages
    assert run.metrics["score"] == 1.0  # only "photosynthesis" was scored


def test_compare_runs_a_paired_test_on_the_score(lib, money, monkeypatch):
    n = quote_number_of(lib, money)
    salary = "how should I negotiate my salary?"
    use(monkeypatch, {salary: "NOT COVERED"})
    before = answer_eval.run(lib.conn, tasks_for(money), LOCAL)
    use(monkeypatch, {salary: f"Name a number first [Q{n}]."})
    after = answer_eval.run(lib.conn, tasks_for(money), LOCAL)
    diff = answer_eval.compare(before, after)
    assert diff.fixed == ["salary"] and diff.broke == []
    assert diff.paired["questions"] == 3
    assert diff.paired["score_before"] == round(2 / 3, 4) and diff.paired["score_after"] == 1.0
    assert diff.paired["p"] == 1.0  # one question changed: could easily be chance
    assert ("score", round(2 / 3, 4), 1.0) in diff.rows


def test_older_runs_measured_search(lib):
    columns = {r[1]: r for r in lib.conn.execute("PRAGMA table_info(eval_run)")}
    assert columns["benchmark"][4] == "'search'"


def test_compatible_servers_are_asked_for_repeatable_answers(monkeypatch):
    openai = pytest.importorskip("openai")
    from lifelong.models import _openai

    sent = {}

    class Client:
        def __init__(self, **kw):
            self.chat = self
            self.completions = self

        def create(self, **kw):
            sent.update(kw)
            raise RuntimeError("stop here")

    monkeypatch.setattr(openai, "OpenAI", Client)
    choice = models.Choice("openai_compatible", "qwen3-4b", "http://127.0.0.1:8089/v1")
    with pytest.raises(RuntimeError):
        _openai.complete(models.Request("s", "p", []), choice)
    assert sent["temperature"] == 0 and sent["seed"] == 0 and "max_tokens" in sent


def test_lib_eval_answers(tmp_path, monkeypatch, add_pages):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    runner.invoke(app, ["init"])
    from lifelong.archive import Library

    with Library(tmp_path / "home") as lib:
        money = add_pages(lib, "money", *PAGES)
        n = quote_number_of(lib, money)
    rows = [
        {
            "id": "salary",
            "query": "how should I negotiate my salary?",
            "kind": "question",
            "split": "dev",
            "expect": [{"work_id": money.work_id, "contains": "anchor high"}],
        },
        {"id": "nothing", "query": "photosynthesis in leaves", "kind": "abstain", "split": "dev"},
    ]
    path = tmp_path / "tasks.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    use(monkeypatch, {"how should I negotiate my salary?": "Always ask for more."})
    result = runner.invoke(app, ["eval", "answers", "--tasks", str(path), "--no-meaning"])
    assert result.exit_code == 1 and "no model chosen" in result.output
    runner.invoke(app, ["model", "use", "ollama", "qwen3:8b"])
    result = runner.invoke(app, ["eval", "answers", "--tasks", str(path), "--no-meaning"])
    assert result.exit_code == 0, result.output
    assert "asking 2 question(s) of ollama qwen3:8b" in result.output
    assert "score        0.500" in result.output
    assert "1 sentence(s) failed a check: names no source" in result.output

    use(monkeypatch, {"how should I negotiate my salary?": f"Anchor high [Q{n}]."})
    runner.invoke(app, ["eval", "answers", "--tasks", str(path), "--no-meaning"])
    result = runner.invoke(app, ["eval", "compare"])
    assert result.exit_code == 0, result.output
    assert "fixed: salary" in result.output and "score on the 2 questions" in result.output

    runner.invoke(app, ["eval", "run", "--tasks", str(path), "--no-meaning"])
    result = runner.invoke(app, ["eval", "runs"])
    assert result.output.count(" answers ") == 2 and result.output.count(" search ") == 1
    runs = [line.split()[0] for line in result.output.splitlines()]
    result = runner.invoke(app, ["eval", "compare", runs[0], runs[2]])
    assert result.exit_code == 1 and "not comparable" in result.output

    # A cloud model costs money: it asks first, and stops on no.
    cloud = ["--provider", "anthropic", "--model", "claude-opus-5-5"]
    result = runner.invoke(app, ["eval", "answers", "--tasks", str(path), *cloud], input="n\n")
    assert result.exit_code == 1 and "your account pays for them" in result.output
