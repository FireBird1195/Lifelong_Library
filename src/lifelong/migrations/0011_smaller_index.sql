-- A smaller search index (docs/decisions/0017-smaller-database.md). Everything here is
-- DISPOSABLE, so the keyword index is dropped and rebuilt on the next search.
--
-- 1. Passages no longer copy their text. A passage is a span of one block: its text is
--    read from the block through the `passage` view, by byte position, because SQLite's
--    substr() on text stops at a NUL character and blocks are stored exactly as read.
-- 2. Meaning vectors move to a table with one row ID per vector, ready for 1-byte numbers
--    instead of 4-byte ones. Old vectors wait in embedding_float32 until the meaning
--    module converts them (it needs numpy, which only the meaning extra installs), so
--    nothing has to be embedded again.

DROP TABLE passage_fts;
DROP TABLE passage;
DELETE FROM search_index_state;

CREATE TABLE passage_span (
    id            INTEGER PRIMARY KEY,
    rendition_id  TEXT NOT NULL REFERENCES rendition (id),
    block_id      INTEGER NOT NULL REFERENCES block (id),
    start_cp      INTEGER NOT NULL CHECK (start_cp >= 0),
    end_cp        INTEGER NOT NULL CHECK (end_cp > start_cp),
    start_byte    INTEGER NOT NULL CHECK (start_byte >= 0),
    end_byte      INTEGER NOT NULL CHECK (end_byte > start_byte),
    front_matter  INTEGER NOT NULL DEFAULT 0 CHECK (front_matter IN (0, 1)),
    low_quality   TEXT,
    text_sha256   TEXT
) STRICT;
CREATE INDEX passage_by_rendition ON passage_span (rendition_id);
CREATE INDEX passage_by_text ON passage_span (text_sha256);

CREATE VIEW passage AS
SELECT s.id, s.rendition_id, s.block_id, s.start_cp, s.end_cp, s.front_matter,
       s.low_quality, s.text_sha256,
       CAST(substr(CAST(b.text AS BLOB), s.start_byte + 1, s.end_byte - s.start_byte) AS TEXT)
           AS text
FROM passage_span s JOIN block b ON b.id = s.block_id;

-- The full-text index reads passage text from the view when it needs it.
CREATE VIRTUAL TABLE passage_fts USING fts5(
    text,
    content = 'passage',
    content_rowid = 'id',
    tokenize = 'unicode61 remove_diacritics 2'
);

ALTER TABLE embedding RENAME TO embedding_float32;
CREATE TABLE embedding (
    id           INTEGER PRIMARY KEY,
    model        TEXT NOT NULL,                  -- e.g. qwen3-embedding-0.6b-int8@c25a394
    text_sha256  TEXT NOT NULL CHECK (length(text_sha256) = 64),
    vector       BLOB NOT NULL                   -- int8, one byte per number (see meaning.py)
) STRICT;
CREATE UNIQUE INDEX embedding_once ON embedding (model, text_sha256);
