-- Two judgements that change how evidence may be used, both append-only with history.
--
-- 1. The voice of a cited passage (edge-case field "voice"). Books quote views they argue
--    against, characters, interviewees and what-ifs. A citation must not present those as
--    the author's own view. Who says so matters: `owner` is you, `model` is a suggestion
--    from a model (Phase 4), and yours always wins.
-- 2. The privacy level of a journal entry. Health, money and grief notes never reach a
--    cloud model by default. Every entry starts `private` without a row here; a row is
--    recorded only when you change it, and the newest row is the current level.

CREATE TABLE anchor_fact (
    id           INTEGER PRIMARY KEY,
    anchor_id    TEXT NOT NULL REFERENCES anchor (id),
    field        TEXT NOT NULL CHECK (field IN ('voice')),
    value        TEXT NOT NULL,
    source       TEXT NOT NULL CHECK (source IN ('owner', 'model')),
    recorded_at  TEXT NOT NULL,
    CHECK (field != 'voice'
           OR value IN ('author', 'opposing', 'reported', 'character', 'hypothetical'))
) STRICT;
CREATE INDEX anchor_fact_by_anchor ON anchor_fact (anchor_id, field, recorded_at);

CREATE TRIGGER anchor_fact_is_immutable BEFORE UPDATE ON anchor_fact
BEGIN SELECT RAISE(ABORT, 'facts are immutable: record a newer fact instead'); END;
CREATE TRIGGER anchor_fact_is_permanent BEFORE DELETE ON anchor_fact
BEGIN SELECT RAISE(ABORT, 'facts are permanent: record a newer fact instead'); END;

CREATE TABLE entry_privacy (
    id           INTEGER PRIMARY KEY,
    entry_id     TEXT NOT NULL REFERENCES entry (id),
    level        TEXT NOT NULL CHECK (level IN ('private', 'sensitive', 'cloud_permitted')),
    recorded_at  TEXT NOT NULL
) STRICT;
CREATE INDEX entry_privacy_by_entry ON entry_privacy (entry_id, recorded_at);

CREATE TRIGGER entry_privacy_is_immutable BEFORE UPDATE ON entry_privacy
BEGIN SELECT RAISE(ABORT, 'privacy changes are immutable: record a newer level instead'); END;
CREATE TRIGGER entry_privacy_is_permanent BEFORE DELETE ON entry_privacy
BEGIN SELECT RAISE(ABORT, 'privacy changes are permanent: record a newer level instead'); END;
