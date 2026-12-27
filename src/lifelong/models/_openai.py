"""OpenAI, and any service that speaks its chat format, through the official ``openai``
SDK. A compatible service needs only its base URL and, unless it runs on this machine,
a key saved for its host."""

from . import ModelError, Reply, destination, keys, missing_library, without_thinking


def complete(request, choice) -> Reply:
    try:
        import openai
    except ImportError as exc:
        raise missing_library(choice.provider) from exc
    compatible = choice.provider == "openai_compatible"
    name = "the service at " + choice.url if compatible else "OpenAI"
    key, _ = keys.find(choice.provider, choice.base_url)
    if not key:
        if compatible and destination(choice) == "local_model":
            key = "none"  # LM Studio and similar servers on this machine take any key
        else:
            how = f"lib model key {choice.provider}"
            if compatible:
                how += f" --base-url {choice.base_url}"
            raise ModelError(f"no key for {name}: {how}")
    # Compatible services still expect max_tokens; OpenAI's own newer models refuse it,
    # and refuse a temperature too. A compatible server (llama.cpp, LM Studio, vLLM) is
    # asked for the same answer every time, as Ollama is.
    length = {"max_tokens" if compatible else "max_completion_tokens": request.max_tokens}
    if compatible:
        length |= {"temperature": 0, "seed": 0}
    try:
        client = (
            openai.OpenAI(api_key=key, base_url=choice.url)
            if compatible
            else openai.OpenAI(api_key=key)
        )
        response = client.chat.completions.create(
            model=choice.model,
            messages=[
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.prompt},
            ],
            **length,
        )
    except openai.AuthenticationError as exc:
        raise ModelError(f"{name} refused the key") from exc
    except openai.NotFoundError as exc:
        raise ModelError(f"{name} has no model {choice.model!r}") from exc
    except openai.APIConnectionError as exc:
        raise ModelError(f"could not reach {name}: check the address and the connection") from exc
    except openai.APIStatusError as exc:
        raise ModelError(f"{name} returned an error ({exc.status_code}): {exc.message}") from exc
    first = response.choices[0]
    usage = response.usage
    return Reply(
        text=without_thinking(first.message.content or ""),
        provider=choice.provider,
        model=response.model or choice.model,
        destination="",
        settings=length,
        input_tokens=usage.prompt_tokens if usage else None,
        output_tokens=usage.completion_tokens if usage else None,
        note="cut off at the length limit" if first.finish_reason == "length" else "",
    )
