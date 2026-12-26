-- Answers written by a language model from your library's quotes (answers.py).
--
-- An answer is a record of what a model wrote, not evidence: it keeps the exact model
-- that answered, its settings, a hash of the request, and the quotes it was shown (by
-- block and character position), so it can be traced and re-checked later. Answers are
-- never edited; ask again for a new one.
--
-- Editions also get a privacy history, like journal entries: opening one up for cloud
-- models is recorded with its date, never silently overwritten.

CREATE TABLE answer (
    id              TEXT PRIMARY KEY CHECK (id LIKE 'ans\_%' ESCAPE '\'),
    question        TEXT NOT NULL,
    text            TEXT NOT NULL,
    abstained       INTEGER NOT NULL CHECK (abstained IN (0, 1)),
    unsupported     INTEGER NOT NULL CHECK (unsupported >= 0),
    provider        TEXT NOT NULL,
    model           TEXT NOT NULL,
    destination     TEXT NOT NULL CHECK (destination IN ('local_model', 'cloud_model')),
    settings        TEXT NOT NULL,
    note            TEXT NOT NULL DEFAULT '',
    request_sha256  TEXT NOT NULL,
    input_tokens    INTEGER,
    output_tokens   INTEGER,
    created_at      TEXT NOT NULL
) STRICT;

CREATE TABLE answer_quote (
    answer_id   TEXT NOT NULL REFERENCES answer (id),
    number      INTEGER NOT NULL CHECK (number > 0),
    block_id    INTEGER NOT NULL REFERENCES block (id),
    edition_id  TEXT NOT NULL REFERENCES edition (id),
    start_cp    INTEGER NOT NULL CHECK (start_cp >= 0),
    end_cp      INTEGER NOT NULL CHECK (end_cp >= start_cp),
    cited       INTEGER NOT NULL CHECK (cited IN (0, 1)),
    PRIMARY KEY (answer_id, number)
) STRICT;

CREATE TRIGGER answer_is_immutable BEFORE UPDATE ON answer
BEGIN SELECT RAISE(ABORT, 'answers are immutable: ask again for a new one'); END;
CREATE TRIGGER answer_is_permanent BEFORE DELETE ON answer
BEGIN SELECT RAISE(ABORT, 'answers are permanent records'); END;
CREATE TRIGGER answer_quote_is_immutable BEFORE UPDATE ON answer_quote
BEGIN SELECT RAISE(ABORT, 'answer quotes are immutable'); END;
CREATE TRIGGER answer_quote_is_permanent BEFORE DELETE ON answer_quote
BEGIN SELECT RAISE(ABORT, 'answer quotes are permanent records'); END;

CREATE TABLE edition_privacy (
    id           INTEGER PRIMARY KEY,
    edition_id   TEXT NOT NULL REFERENCES edition (id),
    level        TEXT NOT NULL
                 CHECK (level IN ('private', 'link_only', 'cloud_permitted', 'public_demo')),
    recorded_at  TEXT NOT NULL
) STRICT;
CREATE INDEX edition_privacy_by_edition ON edition_privacy (edition_id, recorded_at);

CREATE TRIGGER edition_privacy_is_immutable BEFORE UPDATE ON edition_privacy
BEGIN SELECT RAISE(ABORT, 'privacy changes are immutable: record a newer level instead'); END;
CREATE TRIGGER edition_privacy_is_permanent BEFORE DELETE ON edition_privacy
BEGIN SELECT RAISE(ABORT, 'privacy changes are permanent: record a newer level instead'); END;
