-- The keyword search index. Everything here is DISPOSABLE: it is built from the archive
-- and can be deleted and rebuilt at any time (`lib index --rebuild`) without losing
-- anything. Nothing permanent (anchors, journal, plan links) may point into these tables.

-- A passage: a few lines of one page block, with exact positions back into that block.
CREATE TABLE passage (
    id            INTEGER PRIMARY KEY,
    rendition_id  TEXT NOT NULL REFERENCES rendition (id),
    block_id      INTEGER NOT NULL REFERENCES block (id),
    start_cp      INTEGER NOT NULL CHECK (start_cp >= 0),
    end_cp        INTEGER NOT NULL CHECK (end_cp > start_cp),
    text          TEXT NOT NULL
) STRICT;
CREATE INDEX passage_by_rendition ON passage (rendition_id);

-- SQLite's full-text index over passage text. unicode61 splits words on punctuation and
-- spaces and ignores case and accents, so "Café" matches "cafe".
CREATE VIRTUAL TABLE passage_fts USING fts5(
    text,
    content = 'passage',
    content_rowid = 'id',
    tokenize = 'unicode61 remove_diacritics 2'
);

-- Which renditions are in the index, and how they were cut into passages.
CREATE TABLE search_index_state (
    rendition_id  TEXT PRIMARY KEY REFERENCES rendition (id),
    chunker       TEXT NOT NULL,
    passages      INTEGER NOT NULL,
    indexed_at    TEXT NOT NULL
) STRICT;
