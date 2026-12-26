"""Claude, through the official ``anthropic`` SDK.

The key comes from the credential store or ``ANTHROPIC_API_KEY``; with neither, the SDK
uses an ``ant auth login`` profile if there is one. Current Claude models think before
they answer, and that thinking counts toward the length limit, so the limit here is
never below ``MIN_TOKENS``.

On the models that support it, a declined request is re-run once by Anthropic on another
Claude model chosen for that kind of refusal (server-side fallback). The text stays with
Anthropic, the destination you chose, and the reply names the model that answered.
"""

from . import ModelError, Reply, keys, missing_library

MIN_TOKENS = 16_000
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = {
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
}


def complete(request, choice) -> Reply:
    try:
        import anthropic
    except ImportError as exc:
        raise missing_library("anthropic") from exc
    key, _ = keys.find("anthropic")
    max_tokens = max(request.max_tokens, MIN_TOKENS)
    params = {
        "model": choice.model,
        "max_tokens": max_tokens,
        "system": request.system,
        "messages": [{"role": "user", "content": request.prompt}],
    }
    try:
        client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        if choice.model in FALLBACK_MODELS:
            response = client.beta.messages.create(
                **params, betas=[FALLBACK_BETA], fallbacks="default"
            )
        else:
            response = client.messages.create(**params)
    except anthropic.AuthenticationError as exc:
        raise ModelError("Claude refused the key. Set a new one: lib model key anthropic") from exc
    except anthropic.NotFoundError as exc:
        raise ModelError(f"Claude has no model {choice.model!r}") from exc
    except anthropic.APIConnectionError as exc:
        raise ModelError("could not reach Claude: check the internet connection") from exc
    except anthropic.APIStatusError as exc:
        raise ModelError(f"Claude returned an error ({exc.status_code}): {exc.message}") from exc
    except (anthropic.AnthropicError, TypeError) as exc:
        # The SDK raises TypeError when it finds no key and no sign-in at all.
        raise ModelError(
            "no key for Claude: lib model key anthropic (or sign in with  ant auth login)"
        ) from exc
    if response.stop_reason == "refusal":
        raise ModelError("Claude declined to answer this request")
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    notes = []
    if any(block.type == "fallback" for block in response.content):
        notes.append(f"answered by {response.model} after {choice.model} declined")
    if response.stop_reason == "max_tokens":
        notes.append("cut off at the length limit")
    return Reply(
        text=text,
        provider="anthropic",
        model=response.model,
        destination="",
        settings={"max_tokens": max_tokens},
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        note="; ".join(notes),
    )
