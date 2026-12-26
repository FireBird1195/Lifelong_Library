# 0010. One provider interface: Ollama by default, any API model by key

* **Status:** accepted; the provider layer is built (`src/lifelong/models/`, concept note 22),
  the answer benchmark comes with `lib ask`
* **Date:** 2026-12-24

## Context

Phase 4 turns found evidence into written answers, and that needs a language model. You
want it to run fully offline through Ollama, and also with Claude, ChatGPT, Gemini and
models that do not exist yet, using your own API key. New models arrive every few months
and prices and quality change, so the library must never be tied to one company.

Three things must stay true whichever model is used:

1. **Privacy.** Nothing reaches a model unless `privacy.check` (ADR 0009) allows every
   item in the request. A cloud model is a different destination from one on this
   machine.
2. **Evidence.** The model only writes from quotes the library hands it, and every
   claim it makes must point back to one of those quotes. A claim that points nowhere is
   shown as unsupported, never as fact.
3. **Measurement.** Which model is "better" is decided by the benchmark (ADR 0007), not
   by reputation.

## Options

1. **Call each company's library directly** wherever a feature needs a model. Quick for
   one provider; every new provider touches every feature, and a feature can forget the
   privacy check.
2. **A third-party router** (for example LiteLLM). Many providers for free; adds a large
   dependency that changes often, sits between us and the privacy gate, and its own
   defaults (logging, retries, fallbacks to other providers) are not ours to control.
3. **A small interface of our own** with one adapter per API style, and a single
   function that every feature must call.

## Decision

Option 3.

* **One entry point.** Features call `models.complete(request)` and nothing else. It
  runs `privacy.check` on every record in the request first, with the destination taken
  from where the request will actually go, then picks the adapter. A test fails any
  module that imports a provider library outside `models/`.
* **Where it goes decides the privacy level, not the name.** An Ollama server on this
  machine (`localhost`, `127.0.0.1`, `::1`) counts as `local_model`. The same Ollama
  pointed at another computer counts as `cloud_model`, because the text leaves the
  machine.
* **Adapters, by API style rather than by company:**
  * `ollama`: the default. No key, nothing leaves the machine.
  * `anthropic`: Claude, through the official `anthropic` SDK.
  * `openai`: ChatGPT and other OpenAI models, through the official `openai` SDK.
  * `gemini`: Gemini, through the official `google-genai` SDK.
  * `openai_compatible`: any service that speaks the OpenAI chat format with a base URL
    of your choosing. This covers Mistral, DeepSeek, Groq, OpenRouter, Together, LM Studio
    and most models that appear later, with no new code.
* **Provider libraries are optional extras** (`uv sync --extra anthropic`, and so on).
  The library installs and runs with none of them.
* **Keys never touch the archive, the repo or the logs.** They live in the operating
  system's own store (Windows Credential Manager, macOS Keychain, Linux Secret Service)
  through the `keyring` package, set with `lib model key <provider>`, which reads the key
  without echoing it. An environment variable is accepted as a fallback. A test scans
  run records and logs for anything shaped like a key.
* **Choosing a model is a setting you can see.** `lib model use <provider> <model>` sets
  the default; `lib ask --model ...` overrides it for one question. Every answer records
  the provider, the exact model name, and the settings used, so an old answer can be
  traced to what produced it.
* **No silent fallbacks.** If the chosen model fails, the answer fails and says why. The
  library never quietly retries a cloud model after a local one, because that would move
  your text to a destination you did not pick.
* **Every provider is scored the same way.** `lib eval answers --model ...` runs the
  answer benchmark: are the claims backed by the quotes given, does it abstain when the
  library has nothing, does it show both sides of a conflict. Results are stored like
  search runs and compared with the same paired test.

## Consequences

* Adding a provider that speaks the OpenAI format needs only a base URL and a key. A
  provider with its own format needs one adapter file and its tests.
* Features never know which model they are using, so changing models never changes
  features.
* Cloud answers start with little to read, because entries and editions are private by
  default. That is deliberate: you open up records one by one.
* A cloud key costs money per call. `lib ask` will show the estimated size of a request
  before sending it to a paid provider for the first time each session.

## Revisit if

A provider offers something the shared interface cannot express and that the benchmark
shows is worth having (for example citations returned by the API itself), or a router
library becomes small and stable enough that keeping our own adapters is no longer worth
it.
