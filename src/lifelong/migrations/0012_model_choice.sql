-- Which language model writes answers (docs/decisions/0010-model-providers.md).
-- A choice is recorded, never overwritten: the newest row is the one in use, and the
-- older rows show what answered before. No key is ever stored here: keys live in the
-- operating system's credential store.

CREATE TABLE model_choice (
    id         INTEGER PRIMARY KEY,
    provider   TEXT NOT NULL CHECK (
        provider IN ('ollama', 'anthropic', 'openai', 'gemini', 'openai_compatible')
    ),
    model      TEXT NOT NULL CHECK (length(model) > 0),
    base_url   TEXT,
    chosen_at  TEXT NOT NULL
) STRICT;
