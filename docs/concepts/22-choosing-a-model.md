# 22. Choosing a model: one door, many providers

## The idea

Phase 4 turns quotes from your library into written answers, and that needs a language
model. Models change every few months, and so do prices and quality. The library must
never be tied to one company, and it must never send your text somewhere you did not
choose.

So there is exactly one door. Every feature that needs a model calls
`models.complete(conn, request, choice)` and nothing else. That one function does two
things in a fixed order:

1. **The privacy gate.** It works out where the request will actually go, then runs
   `privacy.check` on every record whose text is in the request. One refusal stops the
   whole request, before a byte leaves.
2. **The adapter.** Only then does it hand the request to the code for one kind of API.

A test fails if any file outside `models/` imports a provider's library, so no feature can
call a model by a side door that skips the gate.

## Where it goes decides the level, not the name

| Choice | Destination | Why |
| --- | --- | --- |
| `ollama qwen3:8b` | local model | Ollama on `localhost` |
| `ollama qwen3:8b --base-url http://192.168.1.20:11434` | cloud model | the text leaves this machine, even to your own desktop |
| `openai_compatible local --base-url http://localhost:1234/v1` | local model | LM Studio on this machine |
| `anthropic`, `openai`, `gemini`, any other `openai_compatible` | cloud model | the provider's servers |

A cloud model only reads records marked `cloud_permitted`. Journal entries and editions
are `private` by default, so a cloud model starts with almost nothing to read. That is
deliberate: you open records up one at a time.

## Five adapters, by API style

* `ollama`: the default. Plain HTTP to Ollama, no library, no key. Temperature 0 and a
  fixed seed, so the same question gives the same answer on the same model.
* `anthropic`: Claude, through the official `anthropic` SDK. Current Claude models think
  before answering, and thinking counts toward the length limit, so the limit is at least
  16,000 tokens. On models that support it, a refused request is re-run once by
  Anthropic on another Claude model, and the reply names the model that answered.
* `openai`: ChatGPT and other OpenAI models, through the official `openai` SDK.
* `gemini`: Gemini, through the official `google-genai` SDK.
* `openai_compatible`: any service that speaks OpenAI's chat format at a base URL you give.
  That covers Mistral, DeepSeek, Groq, OpenRouter, Together and LM Studio, and most models
  that appear later, with no new code.

Each SDK is an optional extra (`uv sync --extra anthropic`, `--extra openai`,
`--extra gemini`), so the library installs and runs with none of them.

## Keys stay out of the library

A key never touches the archive, the repository or a log. `lib model key anthropic` reads
it without showing it and saves it in the operating system's credential store (Windows
Credential Manager on your laptop). An environment variable works as a fallback, and for
Claude an `ant auth login` sign-in works with no key at all. A compatible service's key is
saved per host, so a Mistral key is never sent to Groq.

## No silent fallbacks

If the chosen model fails, the answer fails and says why: Ollama is not running, the model
is not pulled (`ollama pull qwen3:8b`), the key was refused. The library never quietly
tries a cloud model after a local one fails, because that would move your text to a
destination you did not pick.

## The choice is recorded

`lib model use` adds a row to `model_choice`; nothing is overwritten. The newest row is
the model in use, and the older rows show what answered before. Each answer in step 2 will
also record the provider, the exact model that answered and its settings, so an old answer
can always be traced to what wrote it.

## How the adapters are tested

The cloud adapters are tested with the real SDKs, pointed at a small HTTP server inside
the test that answers like the provider. A renamed parameter or a changed response shape
fails in the test suite, not on your first question, and no test reaches the internet.

## Check yourself

1. Your desktop at home runs Ollama, and your laptop points `--base-url` at it. Why does a
   `private` journal entry get refused, when the same model on the laptop would be allowed?
2. Why is the privacy check inside `models.complete` instead of in each feature that asks
   a question?
3. Ollama is not running and you ask a question. Why does the library stop with an error
   instead of trying your saved Claude key?

<details><summary>Answers</summary>

1. The gate looks at where the text goes, not at the program's name. Sent to another
   computer, the text has left this machine, so it counts as a cloud model, and `private`
   allows only a model on this machine.
2. So no feature can forget it. One door with the check built in, plus a test that fails
   on any provider import outside `models/`, means every request passes the gate.
3. Trying Claude would send your text to a cloud destination you did not choose for this
   question. A failure you can see and fix is better than a privacy change you can't.
</details>
