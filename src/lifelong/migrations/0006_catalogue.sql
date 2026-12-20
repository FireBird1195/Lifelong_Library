-- Catalogue facts about works and editions: title, author, and when it was written.
--
-- A fact has a source, because "who says so" matters as much for a book's details as for
-- its contents:
--   file   read from the file itself (the PDF's title field)
--   guess  inferred by the app, e.g. a year found on the copyright page; shown with "?"
--   owner  stated or confirmed by you; always wins
-- Facts are append-only: a correction is a newer fact, and the history stays.
-- `work.title` and `work.author` keep the current value for quick reads.

CREATE TABLE work_fact (
    id           INTEGER PRIMARY KEY,
    work_id      TEXT NOT NULL REFERENCES work (id),
    edition_id   TEXT REFERENCES edition (id),   -- set only for facts about one edition
    field        TEXT NOT NULL CHECK (field IN
                     ('title', 'author', 'first_published', 'edition_published')),
    value        TEXT NOT NULL CHECK (length(trim(value)) > 0),
    source       TEXT NOT NULL CHECK (source IN ('file', 'guess', 'owner')),
    recorded_at  TEXT NOT NULL,
    CHECK ((field = 'edition_published') = (edition_id IS NOT NULL)),
    CHECK (field NOT IN ('first_published', 'edition_published')
           OR value GLOB '[0-9][0-9][0-9][0-9]'
           OR value GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
           OR value GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')
) STRICT;
CREATE INDEX work_fact_by_work ON work_fact (work_id, field, recorded_at);

CREATE TRIGGER work_fact_is_immutable BEFORE UPDATE ON work_fact
BEGIN SELECT RAISE(ABORT, 'facts are immutable: record a newer fact instead'); END;
CREATE TRIGGER work_fact_is_permanent BEFORE DELETE ON work_fact
BEGIN SELECT RAISE(ABORT, 'facts are permanent: record a newer fact instead'); END;

-- Libraries made before this migration: keep their titles and authors as facts.
INSERT INTO work_fact (work_id, edition_id, field, value, source, recorded_at)
SELECT id, NULL, 'title', title, 'file', created_at FROM work;
INSERT INTO work_fact (work_id, edition_id, field, value, source, recorded_at)
SELECT id, NULL, 'author', author, 'file', created_at FROM work
WHERE author IS NOT NULL AND length(trim(author)) > 0;
