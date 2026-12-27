"""One way to call a language model (docs/decisions/0010-model-providers.md).

Every feature that needs a model calls :func:`complete` and nothing else. It runs the
privacy gate on every record in the request first, with the destination taken from where
the request will actually go, then hands it to one adapter:

* ``ollama``: the default. A model on this machine, no key, nothing leaves.
* ``anthropic``: Claude, through the official ``anthropic`` SDK.
* ``openai``: ChatGPT and other OpenAI models, through the official ``openai`` SDK.
* ``gemini``: Gemini, through the official ``google-genai`` SDK.
* ``openai_compatible``: any service that speaks the OpenAI chat format at a base URL you
  give (Mistral, DeepSeek, Groq, OpenRouter, Together, LM Studio, and later ones).

Where it goes decides the privacy level, not the name: Ollama or a compatible server on
this machine counts as a local model; the same server on another computer counts as a
cloud model, because the text leaves the machine. Nothing is ever retried on another
provider: a failure is reported, so your text only goes where you chose.

Provider libraries are optional extras, imported only here, so the library runs with
none of them.
"""

import re
import sqlite3
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .. import db as dbmod
from .. import privacy
from ..clock import utc_now
from . import keys  # noqa: F401  (the CLI reads models.keys)

PROVIDERS = ("ollama", "anthropic", "openai", "gemini", "openai_compatible")
OLLAMA_URL = "http://localhost:11434"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
EXTRA = {
    "anthropic": "anthropic",
    "openai": "openai",
    "gemini": "gemini",
    "openai_compatible": "openai",
}


_THINKING = re.compile(r"<think>.*?</think>", re.DOTALL)


def without_thinking(text: str) -> str:
    """The answer alone, without a thinking model's reasoning.

    Qwen3, DeepSeek and others write their reasoning between <think> and </think> before
    the answer. Some servers send the opening tag in the prompt, so only the closing tag
    comes back; a reply cut off while still thinking has no closing tag at all.
    """
    text = _THINKING.sub("", text)
    if "</think>" in text:
        text = text.rsplit("</think>", 1)[1]
    if "<think>" in text:
        text = text.split("<think>", 1)[0]
    return text.strip()


class ModelError(RuntimeError):
    """The model could not answer: not installed, no key, refused, or unreachable."""


@dataclass(frozen=True)
class Choice:
    """Which model to ask. ``base_url`` only for Ollama and compatible services."""

    provider: str
    model: str
    base_url: str | None = None

    def __post_init__(self):
        if self.provider not in PROVIDERS:
            raise ValueError(
                f"unknown provider {self.provider!r}; use one of {', '.join(PROVIDERS)}"
            )
        if not self.model.strip():
            raise ValueError("name a model, for example: lib model use ollama qwen3:8b")
        if self.provider == "openai_compatible" and not self.base_url:
            raise ValueError(
                "a compatible service needs --base-url, for example https://api.mistral.ai/v1"
            )
        if self.base_url and urlsplit(self.base_url).scheme not in ("http", "https"):
            raise ValueError(f"--base-url must start with http:// or https://: {self.base_url}")

    @property
    def url(self) -> str | None:
        if self.provider == "ollama":
            return (self.base_url or OLLAMA_URL).rstrip("/")
        return self.base_url.rstrip("/") if self.base_url else None

    @property
    def label(self) -> str:
        where = f" at {self.url}" if self.provider in ("ollama", "openai_compatible") else ""
        return f"{self.provider} {self.model}{where}"


@dataclass
class Request:
    """What to send. ``records`` names every record whose text is in it (``ent_``,
    ``ed_`` or ``anc_`` IDs): the privacy gate checks each before anything is sent."""

    system: str
    prompt: str
    records: list[str] = field(default_factory=list)
    max_tokens: int = 4096


@dataclass
class Reply:
    text: str
    provider: str
    model: str  # the model that actually answered, as the provider reports it
    destination: str
    settings: dict = field(default_factory=dict)
    input_tokens: int | None = None
    output_tokens: int | None = None
    note: str = ""  # anything the reader should know, such as a fallback model


def destination(choice: Choice) -> str:
    """``local_model`` only when the request stays on this machine."""
    if choice.provider in ("ollama", "openai_compatible"):
        host = urlsplit(choice.url or "").hostname or ""
        if host in LOCAL_HOSTS:
            return "local_model"
    return "cloud_model"


def complete(conn: sqlite3.Connection, request: Request, choice: Choice) -> Reply:
    """Ask the chosen model, after the privacy gate allows every record in the request."""
    where = destination(choice)
    privacy.check(conn, request.records, where)
    adapter = _adapter(choice.provider)
    reply = adapter.complete(request, choice)
    reply.destination = where
    return reply


def _adapter(provider: str):
    if provider == "ollama":
        from . import _ollama as adapter
    elif provider == "anthropic":
        from . import _anthropic as adapter
    elif provider in ("openai", "openai_compatible"):
        from . import _openai as adapter
    else:
        from . import _gemini as adapter
    return adapter


def missing_library(provider: str) -> ModelError:
    return ModelError(f"{provider} needs its library: uv sync --extra {EXTRA[provider]}")


# ---- the choice, recorded --------------------------------------------------------------


def choose(conn: sqlite3.Connection, choice: Choice) -> None:
    """Make this the model in use. Earlier choices stay in the history."""
    with dbmod.Transaction(conn):
        conn.execute(
            "INSERT INTO model_choice (provider, model, base_url, chosen_at) VALUES (?, ?, ?, ?)",
            (choice.provider, choice.model, choice.base_url, utc_now()),
        )


def current(conn: sqlite3.Connection) -> Choice | None:
    row = conn.execute(
        "SELECT provider, model, base_url FROM model_choice ORDER BY chosen_at DESC, id DESC"
        " LIMIT 1"
    ).fetchone()
    return Choice(*row) if row else None


def history(conn: sqlite3.Connection) -> list[tuple[str, Choice]]:
    rows = conn.execute(
        "SELECT chosen_at, provider, model, base_url FROM model_choice ORDER BY chosen_at, id"
    ).fetchall()
    return [(r[0], Choice(r[1], r[2], r[3])) for r in rows]
