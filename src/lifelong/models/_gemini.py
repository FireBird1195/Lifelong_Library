"""Gemini, through the official ``google-genai`` SDK. Gemini models may think before
they answer, which counts toward the length limit, so the limit is never below
``MIN_TOKENS``."""

from . import ModelError, Reply, keys, missing_library

MIN_TOKENS = 16_000


def complete(request, choice) -> Reply:
    try:
        from google import genai
        from google.genai import errors, types
    except ImportError as exc:
        raise missing_library("gemini") from exc
    key, _ = keys.find("gemini")
    if not key:
        raise ModelError("no key for Gemini: lib model key gemini")
    max_tokens = max(request.max_tokens, MIN_TOKENS)
    try:
        client = genai.Client(api_key=key)
        response = client.models.generate_content(
            model=choice.model,
            contents=request.prompt,
            config=types.GenerateContentConfig(
                system_instruction=request.system, max_output_tokens=max_tokens
            ),
        )
    except errors.APIError as exc:
        if exc.code in (401, 403):
            raise ModelError("Gemini refused the key. Set a new one: lib model key gemini") from exc
        if exc.code == 404:
            raise ModelError(f"Gemini has no model {choice.model!r}") from exc
        raise ModelError(f"Gemini returned an error ({exc.code}): {exc.message}") from exc
    except OSError as exc:
        raise ModelError("could not reach Gemini: check the internet connection") from exc
    usage = response.usage_metadata
    return Reply(
        text=(response.text or "").strip(),
        provider="gemini",
        model=getattr(response, "model_version", None) or choice.model,
        destination="",
        settings={"max_output_tokens": max_tokens},
        input_tokens=getattr(usage, "prompt_token_count", None),
        output_tokens=getattr(usage, "candidates_token_count", None),
    )
