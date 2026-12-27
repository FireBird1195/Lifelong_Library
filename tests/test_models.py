"""The one way to call a language model (models/, decision 0010).

Cloud SDKs are exercised for real, pointed at a small HTTP server on this machine that
answers like the provider, so a renamed parameter or a changed response shape fails here
rather than on your first question. No test reaches the internet.
"""

import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from typer.testing import CliRunner

from lifelong import journal, models, privacy
from lifelong.cli import app
from lifelong.models import _anthropic, _gemini, _ollama, _openai, keys

SRC = Path(__file__).parents[1] / "src" / "lifelong"
ASK = models.Request(system="Answer briefly.", prompt="Say hello.", max_tokens=100)


class FakeProvider:
    """An HTTP server that answers each path prefix with a canned (status, JSON) reply and
    records every request it gets."""

    def __init__(self):
        self.routes: dict[str, tuple[int, dict]] = {}
        self.seen: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length) or b"{}")
                outer.seen.append({"path": self.path, "headers": dict(self.headers), "body": body})
                for prefix, (status, reply) in outer.routes.items():
                    if self.path.startswith(prefix):
                        data = json.dumps(reply).encode()
                        self.send_response(status)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                        return
                self.send_error(500, "no route")

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def provider():
    fake = FakeProvider()
    yield fake
    fake.close()


@pytest.fixture
def no_keys(monkeypatch):
    """No credential store and no key variables: each test sets only what it needs."""

    def missing():
        raise keys.KeyStoreMissing("not in tests")

    monkeypatch.setattr(keys, "_keyring", missing)
    for names in keys.ENVIRONMENT.values():
        for name in names:
            monkeypatch.delenv(name, raising=False)


# ---- choosing a model, and where it sends -----------------------------------------------


def test_a_choice_must_be_complete():
    with pytest.raises(ValueError, match="unknown provider"):
        models.Choice("llama", "x")
    with pytest.raises(ValueError, match="name a model"):
        models.Choice("ollama", " ")
    with pytest.raises(ValueError, match="needs --base-url"):
        models.Choice("openai_compatible", "mistral-large-latest")
    with pytest.raises(ValueError, match="http"):
        models.Choice("ollama", "qwen3:8b", "ftp://box")


@pytest.mark.parametrize(
    ("choice", "where"),
    [
        (models.Choice("ollama", "qwen3:8b"), "local_model"),
        (models.Choice("ollama", "qwen3:8b", "http://127.0.0.1:11434"), "local_model"),
        (models.Choice("ollama", "qwen3:8b", "http://192.168.1.20:11434"), "cloud_model"),
        (models.Choice("openai_compatible", "local", "http://localhost:1234/v1"), "local_model"),
        (models.Choice("openai_compatible", "m", "https://api.mistral.ai/v1"), "cloud_model"),
        (models.Choice("anthropic", "claude-opus-5-5"), "cloud_model"),
        (models.Choice("gemini", "gemini-3-pro"), "cloud_model"),
    ],
)
def test_where_it_goes_decides_the_privacy_level(choice, where):
    assert models.destination(choice) == where


def test_choices_are_recorded_and_the_latest_wins(lib):
    assert models.current(lib.conn) is None
    models.choose(lib.conn, models.Choice("ollama", "qwen3:8b"))
    models.choose(lib.conn, models.Choice("anthropic", "claude-opus-5-5"))
    assert models.current(lib.conn) == models.Choice("anthropic", "claude-opus-5-5")
    assert [c.model for _, c in models.history(lib.conn)] == ["qwen3:8b", "claude-opus-5-5"]


# ---- the privacy gate runs before anything is sent ----------------------------------------


def test_a_private_entry_never_reaches_a_cloud_model(lib, monkeypatch):
    called = []
    monkeypatch.setattr(models, "_adapter", lambda provider: called.append(provider))
    entry = journal.think(lib.conn, "My salary is 40 lakh")
    request = models.Request(system="s", prompt="p", records=[entry])
    with pytest.raises(privacy.PrivacyError, match="may not go to a cloud model"):
        models.complete(lib.conn, request, models.Choice("anthropic", "claude-opus-5-5"))
    with pytest.raises(privacy.PrivacyError):  # Ollama on another computer is a cloud model
        models.complete(lib.conn, request, models.Choice("ollama", "q", "http://10.0.0.5:11434"))
    assert called == []


def test_a_sensitive_entry_reaches_no_model_at_all(lib, monkeypatch):
    monkeypatch.setattr(models, "_adapter", lambda provider: pytest.fail("sent"))
    entry = journal.think(lib.conn, "Grief notes", privacy="sensitive")
    request = models.Request(system="s", prompt="p", records=[entry])
    with pytest.raises(privacy.PrivacyError, match="local model"):
        models.complete(lib.conn, request, models.Choice("ollama", "qwen3:8b"))


def test_a_private_entry_may_go_to_a_model_on_this_machine(lib, monkeypatch):
    class Adapter:
        @staticmethod
        def complete(request, choice):
            return models.Reply("hi", choice.provider, choice.model, "")

    monkeypatch.setattr(models, "_adapter", lambda provider: Adapter)
    entry = journal.think(lib.conn, "My salary is 40 lakh")
    request = models.Request(system="s", prompt="p", records=[entry])
    reply = models.complete(lib.conn, request, models.Choice("ollama", "qwen3:8b"))
    assert (reply.text, reply.destination) == ("hi", "local_model")


def test_no_module_outside_models_imports_a_provider_library():
    pattern = re.compile(
        r"^\s*(import|from)\s+(anthropic|openai|ollama|google\.genai|google\s+import\s+genai)\b",
        re.MULTILINE,
    )
    offenders = [
        str(path.relative_to(SRC))
        for path in SRC.rglob("*.py")
        if "models" not in path.relative_to(SRC).parts
        and pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


# ---- Ollama -------------------------------------------------------------------------------


def test_ollama_answers_with_fixed_settings(provider):
    provider.routes["/api/chat"] = (
        200,
        {
            "model": "qwen3:8b",
            "message": {"role": "assistant", "content": "<think>hmm</think>\nHello."},
            "done_reason": "stop",
            "prompt_eval_count": 12,
            "eval_count": 3,
        },
    )
    reply = _ollama.complete(ASK, models.Choice("ollama", "qwen3:8b", provider.url))
    assert (reply.text, reply.model, reply.input_tokens, reply.output_tokens) == (
        "Hello.",
        "qwen3:8b",
        12,
        3,
    )
    sent = provider.seen[0]["body"]
    assert sent["stream"] is False
    assert sent["options"] == {"temperature": 0, "seed": 0, "num_predict": 100}
    assert sent["messages"][0] == {"role": "system", "content": "Answer briefly."}


def test_ollama_names_the_missing_model(provider):
    provider.routes["/api/chat"] = (404, {"error": "model 'qwen3:8b' not found"})
    with pytest.raises(models.ModelError, match="ollama pull qwen3:8b"):
        _ollama.complete(ASK, models.Choice("ollama", "qwen3:8b", provider.url))


def test_ollama_not_running_says_how_to_start_it():
    with pytest.raises(models.ModelError, match="Start the Ollama app"):
        _ollama.complete(ASK, models.Choice("ollama", "q", "http://127.0.0.1:9"))


# ---- Claude ------------------------------------------------------------------------------

CLAUDE_REPLY = {
    "id": "msg_1",
    "type": "message",
    "role": "assistant",
    "model": "claude-opus-5-5",
    "content": [{"type": "text", "text": "Hello."}],
    "stop_reason": "end_turn",
    "stop_sequence": None,
    "usage": {"input_tokens": 10, "output_tokens": 3},
}


@pytest.fixture
def claude(provider, monkeypatch, no_keys):
    pytest.importorskip("anthropic")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", provider.url)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    return provider


def test_claude_answers_with_room_to_think_and_a_fallback(claude):
    claude.routes["/v1/messages"] = (200, CLAUDE_REPLY)
    reply = _anthropic.complete(ASK, models.Choice("anthropic", "claude-opus-5-5"))
    assert (reply.text, reply.model, reply.output_tokens) == ("Hello.", "claude-opus-5-5", 3)
    seen = claude.seen[0]
    assert seen["body"]["max_tokens"] == 16_000  # thinking counts toward the limit
    assert seen["body"]["fallbacks"] == "default"
    assert "server-side-fallback" in seen["headers"]["anthropic-beta"]
    assert seen["body"]["system"] == "Answer briefly."


def test_claude_models_without_fallback_get_a_plain_request(claude):
    claude.routes["/v1/messages"] = (200, {**CLAUDE_REPLY, "model": "claude-haiku-5-5"})
    _anthropic.complete(ASK, models.Choice("anthropic", "claude-haiku-5-5"))
    seen = claude.seen[0]
    assert "fallbacks" not in seen["body"]
    assert "anthropic-beta" not in seen["headers"]


def test_claude_refusal_and_bad_key_are_plain_errors(claude):
    claude.routes["/v1/messages"] = (
        200,
        {**CLAUDE_REPLY, "content": [], "stop_reason": "refusal"},
    )
    with pytest.raises(models.ModelError, match="declined"):
        _anthropic.complete(ASK, models.Choice("anthropic", "claude-haiku-5-5"))
    claude.routes["/v1/messages"] = (
        401,
        {"type": "error", "error": {"type": "authentication_error", "message": "bad key"}},
    )
    with pytest.raises(models.ModelError, match="lib model key anthropic"):
        _anthropic.complete(ASK, models.Choice("anthropic", "claude-haiku-5-5"))


# ---- OpenAI and compatible services ---------------------------------------------------------

OPENAI_REPLY = {
    "id": "c1",
    "object": "chat.completion",
    "created": 0,
    "model": "gpt-test",
    "choices": [
        {"index": 0, "message": {"role": "assistant", "content": "Hello."}, "finish_reason": "stop"}
    ],
    "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
}


def test_openai_answers(provider, monkeypatch, no_keys):
    pytest.importorskip("openai")
    monkeypatch.setenv("OPENAI_BASE_URL", provider.url + "/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    provider.routes["/v1/chat/completions"] = (200, OPENAI_REPLY)
    reply = _openai.complete(ASK, models.Choice("openai", "gpt-test"))
    assert (reply.text, reply.model, reply.input_tokens) == ("Hello.", "gpt-test", 5)
    assert provider.seen[0]["body"]["max_completion_tokens"] == 100


def test_a_compatible_server_on_this_machine_needs_no_key(provider, no_keys):
    pytest.importorskip("openai")
    provider.routes["/v1/chat/completions"] = (200, OPENAI_REPLY)
    choice = models.Choice("openai_compatible", "local-model", provider.url + "/v1")
    assert _openai.complete(ASK, choice).text == "Hello."
    assert provider.seen[0]["body"]["max_tokens"] == 100


def test_a_compatible_cloud_service_asks_for_its_key(no_keys):
    pytest.importorskip("openai")
    choice = models.Choice("openai_compatible", "m", "https://api.mistral.ai/v1")
    with pytest.raises(models.ModelError, match="--base-url https://api.mistral.ai/v1"):
        _openai.complete(ASK, choice)


# ---- Gemini ---------------------------------------------------------------------------------


def test_gemini_answers(provider, monkeypatch, no_keys):
    genai = pytest.importorskip("google.genai")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    real = genai.Client
    monkeypatch.setattr(
        genai,
        "Client",
        lambda **kw: real(**kw, http_options=genai.types.HttpOptions(base_url=provider.url)),
    )
    provider.routes["/"] = (
        200,
        {
            "candidates": [
                {
                    "content": {"role": "model", "parts": [{"text": "Hello."}]},
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {"promptTokenCount": 6, "candidatesTokenCount": 2},
            "modelVersion": "gemini-test-001",
        },
    )
    reply = _gemini.complete(ASK, models.Choice("gemini", "gemini-test"))
    assert (reply.text, reply.model, reply.input_tokens) == ("Hello.", "gemini-test-001", 6)
    seen = provider.seen[0]
    assert ":generateContent" in seen["path"]
    assert seen["body"]["generationConfig"]["maxOutputTokens"] == 16_000


def test_a_missing_library_says_which_extra_to_install(monkeypatch, no_keys):
    monkeypatch.setitem(sys.modules, "anthropic", None)
    with pytest.raises(models.ModelError, match="uv sync --extra anthropic"):
        _anthropic.complete(ASK, models.Choice("anthropic", "claude-opus-5-5"))


# ---- keys -------------------------------------------------------------------------------------


class FakeStore:
    def __init__(self):
        self.saved = {}

    def set_password(self, service, user, key):
        self.saved[(service, user)] = key

    def get_password(self, service, user):
        return self.saved.get((service, user))

    def delete_password(self, service, user):
        del self.saved[(service, user)]


def test_keys_come_from_the_store_first_then_the_environment(monkeypatch, no_keys):
    store = FakeStore()
    monkeypatch.setattr(keys, "_keyring", lambda: (store, KeyError))
    monkeypatch.setenv("OPENAI_API_KEY", "from-env")
    assert keys.find("openai") == ("from-env", "environment variable OPENAI_API_KEY")
    keys.save("openai", "from-store")
    assert keys.find("openai") == ("from-store", "credential store")
    keys.save("openai_compatible", "mistral", "https://api.mistral.ai/v1")
    assert ("lifelong-library", "openai_compatible:api.mistral.ai") in store.saved
    assert keys.forget("openai") is True
    assert keys.forget("openai") is False


# ---- the command line --------------------------------------------------------------------------


def test_model_commands(tmp_path, monkeypatch, no_keys):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    out = runner.invoke(app, ["model", "status"]).output
    assert "none chosen yet" in out
    out = runner.invoke(app, ["model", "use", "anthropic", "claude-opus-5-5"]).output
    assert "cloud model" in out and "lib model key anthropic" in out
    out = runner.invoke(app, ["model", "use", "ollama", "qwen3:8b"]).output
    assert "answers now come from ollama qwen3:8b at http://localhost:11434" in out
    out = runner.invoke(app, ["model", "status"]).output
    assert "sends to: a local model" in out and "earlier choices: 1" in out

    class Adapter:
        @staticmethod
        def complete(request, choice):
            assert request.records == []  # nothing from the library
            return models.Reply("Hello from the test.", "ollama", "qwen3:8b", "")

    monkeypatch.setattr(models, "_adapter", lambda provider: Adapter)
    result = runner.invoke(app, ["model", "test"])
    assert result.exit_code == 0, result.output
    assert "Hello from the test." in result.output
    result = runner.invoke(app, ["model", "use", "openai_compatible", "m"])
    assert result.exit_code == 1 and "--base-url" in result.output


def test_models_keys_is_reachable_without_importing_it_first():
    # The CLI reads models.keys; in this file the import at the top hid that it was never
    # imported by the package itself, and `lib model use` failed on a real run.
    import subprocess

    code = "import lifelong.models as m; print(m.keys.SERVICE)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "lifelong-library"


@pytest.mark.parametrize(
    "raw",
    [
        "<think>Let me think.</think>\n\nHello.",  # Ollama and most servers
        "Let me think about the quotes.\n</think>\n\nHello.",  # opening tag sent in the prompt
        "Hello.",
    ],
)
def test_thinking_is_never_shown_as_the_answer(raw):
    assert models.without_thinking(raw) == "Hello."


def test_a_reply_cut_off_while_thinking_has_no_answer():
    assert models.without_thinking("<think>Still weighing the quotes and") == ""


def test_a_compatible_server_s_thinking_is_removed(provider, no_keys):
    pytest.importorskip("openai")
    reply = {**OPENAI_REPLY, "choices": [{**OPENAI_REPLY["choices"][0]}]}
    reply["choices"][0]["message"] = {"role": "assistant", "content": "<think>hmm</think>\nHello."}
    provider.routes["/v1/chat/completions"] = (200, reply)
    choice = models.Choice("openai_compatible", "qwen3-thinking", provider.url + "/v1")
    assert _openai.complete(ASK, choice).text == "Hello."
