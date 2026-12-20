# 01. Environments and tests

## The idea

A Python project needs two promises: **it runs the same on every machine**, and **you can
tell in seconds whether a change broke something**.

* **uv** creates a private Python environment in `.venv/` and installs exactly the
  versions written in `uv.lock`. Your laptop, GitHub's test machines and a future laptop
  all get the same pypdf, so the same PDF gives the same text.
* **pytest** runs every function named `test_*` in `tests/`. A test sets something up,
  does one thing, and checks the result with `assert`.
* **Ruff** is a linter and formatter: it catches likely bugs (unused imports, risky
  patterns) and makes formatting automatic, so reviews talk about ideas, not spaces.
* **GitHub Actions** (`.github/workflows/ci.yml`) runs all three on Windows and Linux for
  every pull request. Windows matters because it is your machine.

## In this code

* `pyproject.toml`: dependencies, the `lib` command, Ruff and pytest settings.
* `tests/conftest.py`: *fixtures*, reusable setup. `lib` gives each test a fresh, empty
  library in a temporary folder, so tests never touch your real data or each other.
* `tests/fixtures/edition-A.pdf` and `edition-B.pdf`: invented test books. The lesson
  moves from page 2 to page 3 between editions; that is what makes the citation tests
  meaningful.

A real lesson from building this: pypdf 7 extracts the sample text slightly differently
from pypdf 6 (line breaks moved). That is exactly why each rendition records its parser
version, and why tests check behaviour ("the quote is found on page 2") rather than
frozen text.

## Commands you will use daily

```bash
uv sync                 # install or update the environment from uv.lock
uv run pytest           # run all tests
uv run pytest -k anchor # run tests whose names contain "anchor"
uv run ruff check .     # lint
uv run ruff format .    # format
```

## Your choices

* **Python 3.12+** (decided). Recent enough for modern typing, old enough to be everywhere.
* **Test on Windows too** (recommended, done). Paths, file locking and line endings
  differ on Windows; catching that in CI is cheaper than on your laptop.

## Check yourself

1. Why does the project commit `uv.lock` instead of only listing `pypdf>=6.0`?
2. What does the `lib` fixture protect you from?
3. A test compares extracted text to a long fixed string. Why is that fragile here?

<details><summary>Answers</summary>

1. `>=6.0` allows any newer version; the lock file pins the exact one, so every machine
   parses PDFs identically until you deliberately upgrade.
2. Tests sharing state: each test gets its own empty library in a temporary folder, so
   one test's data cannot make another pass or fail, and your real library is untouched.
3. Parser upgrades change whitespace and line breaks. Testing behaviour (found on the right
   page, status "partial" for a blank page) survives upgrades; testing exact text does not.
</details>
