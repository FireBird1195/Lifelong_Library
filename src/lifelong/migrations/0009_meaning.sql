-- Meaning search: one vector per passage text, per embedding model. DISPOSABLE, like the
-- rest of the search index: delete it and `lib meaning index` builds it again.
--
-- Vectors are keyed by the SHA-256 of the passage text, not by passage ID. Passage IDs
-- change whenever the keyword index is rebuilt; the text usually does not, so a rebuild
-- reuses every vector instead of paying to embed the whole library again.

ALTER TABLE passage ADD COLUMN text_sha256 TEXT;
CREATE INDEX passage_by_text ON passage (text_sha256);

CREATE TABLE embedding (
    model        TEXT NOT NULL,                  -- e.g. qwen3-embedding-0.6b-int8@c25a394
    text_sha256  TEXT NOT NULL CHECK (length(text_sha256) = 64),
    vector       BLOB NOT NULL,                  -- float32, unit length
    PRIMARY KEY (model, text_sha256)
) STRICT, WITHOUT ROWID;
