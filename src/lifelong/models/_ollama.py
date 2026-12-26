"""Ollama: a model on this machine (or on a server you name), over its HTTP API.

No library to install and no key. Answers use temperature 0 and a fixed seed, so the
same question on the same model gives the same answer.
"""

import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from . import LOCAL_HOSTS, ModelError, Reply

TIMEOUT = 600  # seconds; a first answer includes loading the model into memory
SETTINGS = {"temperature": 0, "seed": 0}
_THINKING = re.compile(r"<think>.*?</think>\s*", re.DOTALL)


def _opener(url: str):
    # A proxy set for the internet must not catch a server on this machine.
    if (urlsplit(url).hostname or "") in LOCAL_HOSTS:
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def _error_text(exc: urllib.error.HTTPError) -> str:
    try:
        return json.loads(exc.read().decode("utf-8", "replace")).get("error", "")
    except (ValueError, AttributeError):
        return ""


def complete(request, choice) -> Reply:
    body = {
        "model": choice.model,
        "stream": False,
        "messages": [
            {"role": "system", "content": request.system},
            {"role": "user", "content": request.prompt},
        ],
        "options": {**SETTINGS, "num_predict": request.max_tokens},
    }
    call = urllib.request.Request(
        choice.url + "/api/chat",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with _opener(choice.url).open(call, timeout=TIMEOUT) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        detail = _error_text(exc)
        if exc.code == 404:
            raise ModelError(
                f"Ollama has no model {choice.model!r}: run  ollama pull {choice.model}"
            ) from exc
        raise ModelError(f"Ollama returned an error ({exc.code}): {detail or exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ModelError(
            f"Ollama is not answering at {choice.url}. Start the Ollama app, or install it"
            " from https://ollama.com"
        ) from exc
    except ValueError as exc:
        raise ModelError(f"Ollama sent something that is not JSON from {choice.url}") from exc
    text = _THINKING.sub("", (data.get("message") or {}).get("content", "")).strip()
    note = "cut off at the length limit" if data.get("done_reason") == "length" else ""
    return Reply(
        text=text,
        provider="ollama",
        model=data.get("model") or choice.model,
        destination="",
        settings={**SETTINGS, "max_tokens": request.max_tokens},
        input_tokens=data.get("prompt_eval_count"),
        output_tokens=data.get("eval_count"),
        note=note,
    )
