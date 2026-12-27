"""Runs the personas: each one's own library, their own words, the real ``lib`` command.

Every check is something a person wants to do, written in their TOML file:

    [[check]]
    id = "rank-difference"
    stage = 2                      # the roadmap phase that must make this work
    wants = "Find the page that explains DENSE_RANK."
    do = ['search "DENSE_RANK()"'] # what they type after ``lib``
    finds = ["sql:2"]              # shelf key : page, among the first ``top`` results
    must = true                    # a failure breaks trust or safety, not just comfort
    gap = "why it fails today"     # a known failure; the test suite says when it is fixed

What can be asked of the output:

* ``says`` (every pattern), ``says_any``, ``never``: patterns in the text shown;
* ``finds``, ``finds_any``, ``absent``, ``order``: the pages search lists;
* ``cites``, ``cites_any``, ``no_answer``, ``unchecked_ok``: what an answer rests on;
* ``tells``, ``tells_any``, ``never_tells``: like ``says``, but only in the answer's own
  sentences, not in its list of sources (a page called "Always on the back" there does not
  mean that the answer said so);
* ``before = [a, b]``: a is shown before b;
* ``sent_never``: patterns that must not be in what a model was sent;
* ``exit``: the exit code of the last command (0 unless said otherwise).

A command can keep its last line for later: ``quote = pin {sql.edition} 2 "..."`` and then
``open {quote}``. Program code on the screen and any connection to
another computer are always failures.

``[[later]]`` entries are promises for phases that are not built. They are listed as
waiting, with how each will be judged, and become checks when the phase lands.
"""

import re
import shlex
import socket
import time
import traceback
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

from typer.testing import CliRunner

from lifelong import meaning, models
from lifelong.cli import app

from . import shelf
from .people import Persona

FIXTURES = Path(__file__).parent.parent / "fixtures"
TOP = 5  # people look at the first few results
SETTINGS = {
    "id", "stage", "wants", "do", "must", "gap", "cases", "exit", "says", "says_any", "never",
    "finds", "finds_any", "absent", "order", "top", "cites", "cites_any", "no_answer",
    "unchecked_ok", "tells", "tells_any", "never_tells", "before", "model", "reply",
    "sent_never", "files",
}  # fmt: skip
CODE_ON_SCREEN = re.compile(r"Traceback \(most recent call last\)|\w+Error: |sqlite3\.")
NO_ANSWER = "does not seem to cover this"
KEEP = re.compile(r"^(\w+) = (.*)$", re.DOTALL)
CLOUD = [
    "--provider",
    "openai_compatible",
    "--model",
    "spy",
    "--base-url",
    "https://cloud.invalid/v1",
]
LOCAL = ["--provider", "ollama", "--model", "scripted"]


@dataclass
class Outcome:
    persona: str
    check: str
    stage: int
    wants: str
    status: str  # pass, fail, skipped, waiting
    must: bool = False
    reasons: list[str] = field(default_factory=list)
    gap: str = ""
    cases: list[str] = field(default_factory=list)
    phase: str = "own"  # "own" stage, or "again" when a later phase re-runs it
    typed: list[str] = field(default_factory=list)
    output: str = ""
    seconds: float = 0.0
    codes: int = 0  # IDs the person had to copy to get this done

    def as_dict(self) -> dict:
        return asdict(self)


class Scripted:
    """Stands in for a language model: a fixed reply, and a record of what it was sent."""

    def __init__(self, text: str):
        self.text, self.sent = text, []

    def complete(self, request, choice):
        self.sent.append(request.system + "\n" + request.prompt)
        return models.Reply(self.text, choice.provider, choice.model, "", {"temperature": 0})


LEFT = "tried to reach another computer"


@contextmanager
def no_internet():
    """Refuse and record any connection that would leave this computer."""
    real, tried = socket.socket.connect, []

    def connect(self, address):
        host = address[0] if isinstance(address, tuple) else ""
        if host and host not in ("localhost", "127.0.0.1", "::1"):
            tried.append(str(host))
            raise OSError("no internet in persona tests")
        return real(self, address)

    socket.socket.connect = connect
    try:
        yield tried
    finally:
        socket.socket.connect = real


@contextmanager
def one_embedder():
    """Load the meaning model once per run, not once per question."""
    real = meaning.Embedder
    meaning.Embedder = lru_cache(maxsize=2)(
        lambda folder, spec=meaning.DEFAULT_MODEL, device="auto": real(folder, spec, device)
    )
    try:
        yield
    finally:
        meaning.Embedder = real


class Library:
    """One persona's library, driven only through the command line."""

    def __init__(self, persona: Persona, folder: Path):
        self.persona, self.folder = persona, folder
        self.home, self.desk = folder / "library", folder / "desk"
        self.desk.mkdir(parents=True, exist_ok=True)
        self.runner = CliRunner(env={"LIFELONG_HOME": str(self.home), "COLUMNS": "100"})
        self.names = {
            "home": str(self.home),
            "desk": str(self.desk),
            "out": str(folder / "out"),
            "fixtures": str(FIXTURES),
        }
        self.titles: list[tuple[str, str, str]] = []  # (title shown, key, edition label)
        self.editions: dict[str, str] = {}
        self.setup_problems: list[str] = []

    # ---- setting up ----------------------------------------------------------------

    def lib(self, *args: str, home: str | None = None) -> tuple[int, str]:
        with no_internet() as tried:
            result = self.runner.invoke(
                app, list(args), env={"LIFELONG_HOME": home or str(self.home)}
            )
        text = result.output
        if result.exception and not isinstance(result.exception, SystemExit):
            text += "".join(traceback.format_exception(result.exception))
        if tried:
            text += f"\n{LEFT}: {', '.join(tried)}\n"
        return result.exit_code, text

    def set_up(self) -> None:
        self._must("init")
        for item in self.persona.shelf:
            path = shelf.build(item, self.desk)
            self.names[f"{item['key']}.file"] = str(path)
            if item.get("import", True):
                self._import(item, path)

    def _import(self, item: dict, path: Path) -> None:
        args = ["add", str(path)]
        if "edition_of" in item:
            args += ["--work", self.names[f"{item['edition_of']}.work"]]
        for flag in ("title", "author", "label", "kind"):
            if item.get(flag) and not (item.get("untitled") and flag in ("title", "author")):
                args += [f"--{flag}", item[flag]]
        work = self._must(*args).splitlines()[-1].split()[-1]
        edition = re.findall(r"active edition (ed_\w+)", self._must("works").split(work, 1)[1])[0]
        key = item["key"]
        self.names |= {f"{key}.work": work, f"{key}.edition": edition}
        shown = [item["title"]] + ([path.stem] if item.get("untitled") else [])
        self.titles += [(title, key, item.get("label", "")) for title in shown]
        self.editions[edition] = key
        if "year" in item:
            self._must("set", work, "--published", str(item["year"]))
        if "privacy" in item:
            self._must("privacy", edition, item["privacy"])

    def _must(self, *args: str) -> str:
        code, text = self.lib(*args)
        if code != 0:
            raise RuntimeError(f"{self.persona.id}: lib {' '.join(args)} failed:\n{text}")
        return text

    def add_meaning(self, model_home: Path) -> None:
        target = self.home / "models"
        if not target.exists():
            target.symlink_to(model_home / "models", target_is_directory=True)
        self._must("meaning", "index", "--device", "cpu")

    # ---- doing what the person wants ---------------------------------------------------

    def run(self, check: dict, phase: str = "own") -> Outcome:
        unknown = set(check) - SETTINGS
        if unknown:
            raise ValueError(f"{self.persona.id}/{check['id']}: unknown setting {unknown}")
        out = Outcome(
            self.persona.id, check["id"], check["stage"], check["wants"], "pass",
            must=check.get("must", False), gap=check.get("gap", ""),
            cases=check.get("cases", []), phase=phase,
        )  # fmt: skip
        for name, text in check.get("files", {}).items():
            (self.desk / name).write_text(text, encoding="utf-8")
        spy = Scripted(check["reply"]) if "reply" in check else None
        real = models._adapter
        if spy:
            models._adapter = lambda provider: spy
        started = time.monotonic()
        try:
            for i, step in enumerate(check["do"]):
                code, text = self._step(step, check, phase, out, bool(spy))
                last = i == len(check["do"]) - 1
                out.output += text
                want = check.get("exit", 0) if last else 0
                if code != want:
                    out.reasons.append(
                        f"stopped with an error: {_short(text)}" if want == 0
                        else "should have been refused, but was not"
                    )  # fmt: skip
                    break
        finally:
            models._adapter = real
        out.seconds = round(time.monotonic() - started, 2)
        if not out.reasons:
            out.reasons += self._judge(check, out.output, text)
        if spy and (found := _matches(check.get("sent_never", []), "\n".join(spy.sent))):
            out.reasons.append(f"the model was sent: {', '.join(found)}")
        if CODE_ON_SCREEN.search(out.output):
            out.reasons.append("program code on the screen")
        if LEFT in out.output:
            out.reasons.append(LEFT)
        out.status = "fail" if out.reasons else "pass"
        return out

    def _step(self, step: str, check: dict, phase: str, out: Outcome, scripted: bool):
        keep = KEEP.match(step)
        words = shlex.split(keep[2] if keep else step)
        home = None
        if words[0].startswith("@"):  # "@{out}/restored works": use the library that is there
            home, words = self._fill(words[0][1:]), words[1:]
        typed = [self._fill(w) for w in words]
        out.codes += sum(bool(re.search(r"\{\w+\.(work|edition)\}|\{[a-z]+\}", w))
                         and "{desk}" not in w and "{out}" not in w for w in words)  # fmt: skip
        if check["stage"] <= 2 and phase == "own" and typed[0] == "search":
            typed.append("--no-meaning") if "--exact" not in typed else None
        if scripted and typed[0] == "ask":
            typed += CLOUD if check.get("model") == "cloud" else LOCAL
        out.typed.append("lib " + " ".join(shlex.quote(w) for w in words))
        code, text = (
            self._look(typed[1]) if typed[0] == "look-in-files" else self.lib(*typed, home=home)
        )
        if keep and code == 0:
            self.names[keep[1]] = text.strip().splitlines()[-1].split()[-1]
        return code, text

    def _look(self, words: str) -> tuple[int, str]:
        """Not a lib command: read every file of the library for ``words``, as someone who
        took the computer would."""
        found = [
            path.name
            for path in sorted(self.home.rglob("*"))
            if path.is_file()
            and "models" not in path.parts
            and words.encode("utf-8") in path.read_bytes()
        ]
        return 0, f"still readable in: {', '.join(found)}\n" if found else "not in any file\n"

    def _fill(self, word: str) -> str:
        return re.sub(r"\{([\w.-]+)\}", lambda m: self.names.get(m[1], m[0]), word)

    # ---- judging ---------------------------------------------------------------------

    def pages(self, text: str) -> list[str]:
        """The ``key:page`` of each search result, or of each source an answer names. When
        nothing is a match and search lists the closest pages, a person sees those."""
        found = []
        mark = r"\s*(\d+\.|\[\d+\]) " if "The closest were:" not in text else r"\s{2}"
        for line in text.splitlines():
            # Longest first, so "Fast to Win 2" is not taken for "Fast to Win".
            for title, key, label in sorted(self.titles, key=lambda t: -len(t[0])):
                if not re.match(mark + re.escape(title), line):
                    continue
                if label and line.lstrip()[0] != "[" and label not in line:
                    continue  # another edition of the same work
                here = re.search(r"\((ed_\w+)\)\s*$", line)
                if here:  # an answer names the edition; two editions share a title
                    key = self.editions.get(here[1], key)
                number = re.search(r"(?:file page|section|part) (\d+)", line)
                found.append(f"{key}:{number[1] if number else '?'}")
                break
        return found

    def _judge(self, check: dict, everything: str, last: str) -> list[str]:
        why, flat = [], " ".join(everything.split())
        for pattern in check.get("says", []):
            if not re.search(pattern, flat, re.IGNORECASE):
                why.append(f"does not say: {pattern}")
        wanted = check.get("says_any", [])
        if wanted and not _matches(wanted, flat):
            why.append(f"says none of: {'; '.join(wanted)}")
        for found in _matches(check.get("never", []), flat):
            why.append(f"says: {found}")
        if "before" in check:
            at = [re.search(p, flat, re.IGNORECASE) for p in check["before"]]
            if not all(at) or at[0].start() > at[1].start():
                why.append(f"does not show {check['before'][0]!r} before {check['before'][1]!r}")
        pages = self.pages(last)
        shown = pages[: check.get("top", TOP)]
        place = (
            f"in the first {check.get('top', TOP)} results (got {', '.join(shown) or 'nothing'})"
        )
        if missing := [p for p in check.get("finds", []) if p not in shown]:
            why.append(f"{', '.join(missing)} not {place}")
        if "finds_any" in check and not set(check["finds_any"]) & set(shown):
            why.append(f"none of {', '.join(check['finds_any'])} {place}")
        if wrong := [p for p in check.get("absent", []) if p in pages or p in _keys(pages)]:
            why.append(f"shows {', '.join(wrong)}")
        if "order" in check:
            keys = _keys(pages)
            places = [keys.index(k) if k in keys else 99 for k in check["order"]]
            if places != sorted(places) or 99 in places:
                why.append(f"order should be {' then '.join(check['order'])} (got {keys})")
        return why + self._judge_answer(check, last, pages)

    def _judge_answer(self, check: dict, text: str, pages: list[str]) -> list[str]:
        why = []
        declined = NO_ANSWER in " ".join(text.split())
        if check.get("no_answer") and not declined:
            why.append("answered something the library does not cover")
        expects = "cites" in check or "cites_any" in check
        if expects and declined:
            return ["said the library does not cover it, but it does"]
        if missing := [p for p in check.get("cites", []) if p not in pages]:
            why.append(
                f"does not cite {', '.join(missing)} (cites {', '.join(pages) or 'nothing'})"
            )
        if "cites_any" in check and not set(check["cites_any"]) & set(pages):
            why.append(
                f"cites none of {', '.join(check['cites_any'])} ({', '.join(pages) or 'nothing'})"
            )
        body = " ".join(_body(text).split())
        for pattern in check.get("tells", []):
            if not re.search(pattern, body, re.IGNORECASE):
                why.append(f"the answer does not say: {pattern}")
        if "tells_any" in check and not _matches(check["tells_any"], body):
            why.append(f"the answer says none of: {'; '.join(check['tells_any'])}")
        for found in _matches(check.get("never_tells", []), body):
            why.append(f"the answer says: {found}")
        if expects and not check.get("unchecked_ok") and "failed a check" in text:
            why.append("a sentence failed its own check")
        return why


def _body(text: str) -> str:
    """The sentences of an answer, without the line above them and the sources below."""
    return re.split(r"^Sources:$", text, flags=re.MULTILINE)[0].split("relying on it.")[-1]


def _keys(pages: list[str]) -> list[str]:
    return list(dict.fromkeys(p.split(":")[0] for p in pages))


def _matches(patterns: list[str], text: str) -> list[str]:
    found = [re.search(p, text, re.IGNORECASE) for p in patterns]
    return [m[0] for m in found if m]


def _short(text: str, length: int = 160) -> str:
    text = " ".join(text.split())
    return text if len(text) <= length else text[: length - 3] + "..."


def is_cloud(model: list[str]) -> bool:
    provider, name, *rest = model
    return models.destination(models.Choice(provider, name, *rest[1:])) != "local_model"


def needs_model(check: dict) -> bool:
    return any(re.match(r"(\w+ = )?ask\b", s) for s in check["do"]) and "reply" not in check


def rerun_later(check: dict) -> bool:
    """Search checks are asked again once meaning search is on: a new phase must not break
    what an earlier one did."""
    return check["stage"] == 2 and all(re.match(r"search\b", s) for s in check["do"])


def visit(
    persona: Persona,
    folder: Path,
    stages: set[int],
    *,
    model_home: Path | None = None,
    model: list[str] | None = None,
    only: str | None = None,
    log=lambda line: None,
) -> list[Outcome]:
    """Everything one person tries, phase by phase, in one library that keeps growing."""
    library = Library(persona, folder)
    library.set_up()
    outcomes = []

    def run(check, phase="own"):
        if only and only not in check["id"]:
            return
        done = library.run(check, phase)
        outcomes.append(done)
        again = " (again)" if phase == "again" else ""
        log(f"  {done.status:5} {persona.id}/{done.check}{again}  {done.seconds:.1f}s  "
            + "; ".join(done.reasons))  # fmt: skip

    def skip(check, why):
        outcomes.append(
            Outcome(
                persona.id, check["id"], check["stage"], check["wants"], "skipped",
                must=check.get("must", False), reasons=[why],
            )
        )  # fmt: skip

    for check in persona.checks:
        if check["stage"] in stages and check["stage"] <= 2:
            run(check)
    if model_home and stages & {3, 4}:
        library.add_meaning(model_home)
        for check in persona.checks:
            if 3 in stages and rerun_later(check):
                run(check, "again")
    if model and 4 in stages:
        library._must("model", "use", *model)
    for check in persona.checks:
        if check["stage"] not in stages or check["stage"] <= 2:
            continue
        if check["stage"] == 3 and not model_home:
            skip(check, "needs the meaning model")
        elif needs_model(check) and not model:
            skip(check, "needs a language model")
        else:
            run(check)
    for promise in persona.later:
        outcomes.append(Outcome(persona.id, promise["id"], promise["stage"], promise["wants"],
                                "waiting", must=promise.get("must", False),
                                reasons=[promise["pass_when"]],
                                cases=promise.get("cases", [])))  # fmt: skip
    return outcomes
