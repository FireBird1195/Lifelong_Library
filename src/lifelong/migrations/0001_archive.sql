-- 0001: the durable archive.
-- Works, editions, renditions and blocks describe what you read.
-- Anchors are citations that must keep working forever.
-- Entries are your own thoughts, beliefs, decisions and reviews.
-- Nothing in this file is a search index: indexes come later and are disposable.

CREATE TABLE work (
    id          TEXT PRIMARY KEY,                 -- random ID, e.g. wrk_3f2a...
    title       TEXT NOT NULL CHECK (length(trim(title)) > 0),
    author      TEXT,
    kind        TEXT NOT NULL DEFAULT 'book'
                CHECK (kind IN ('book', 'course', 'talk', 'article', 'paper', 'other')),
    created_at  TEXT NOT NULL                     -- UTC, ISO 8601
) STRICT;

-- Original bytes, identified by their SHA-256 hash. The file itself lives in blobs/.
CREATE TABLE blob (
    sha256      TEXT PRIMARY KEY CHECK (length(sha256) = 64),
    size_bytes  INTEGER NOT NULL CHECK (size_bytes >= 0),
    media_type  TEXT NOT NULL,
    stored_at   TEXT NOT NULL
) STRICT;

-- One specific copy of a work: a file you actually have.
CREATE TABLE edition (
    id           TEXT PRIMARY KEY,
    work_id      TEXT NOT NULL REFERENCES work (id),
    blob_sha256  TEXT NOT NULL REFERENCES blob (sha256),
    label        TEXT,                            -- e.g. '3rd edition', 'captured 2026-12-20'
    source_url   TEXT,
    privacy      TEXT NOT NULL DEFAULT 'private'
                 CHECK (privacy IN ('private', 'link_only', 'cloud_permitted', 'public_demo')),
    recorded_at  TEXT NOT NULL,
    UNIQUE (work_id, blob_sha256)                 -- the same bytes never become two editions of one work
) STRICT;

-- One parse of an edition by one parser with one set of options.
CREATE TABLE rendition (
    id              TEXT PRIMARY KEY,
    edition_id      TEXT NOT NULL REFERENCES edition (id),
    parser          TEXT NOT NULL,                -- e.g. 'pypdf'
    parser_version  TEXT NOT NULL,                -- e.g. '7.4.2'
    options_json    TEXT NOT NULL DEFAULT '{}',
    output_sha256   TEXT NOT NULL CHECK (length(output_sha256) = 64),
    report_json     TEXT NOT NULL DEFAULT '{}',   -- page counts, empty pages, warnings
    created_at      TEXT NOT NULL,
    UNIQUE (edition_id, parser, parser_version, options_json)
) STRICT;

-- An ordered piece of a rendition with its location. Immutable once written.
CREATE TABLE block (
    id             INTEGER PRIMARY KEY,
    rendition_id   TEXT NOT NULL REFERENCES rendition (id),
    seq            INTEGER NOT NULL CHECK (seq >= 1),
    kind           TEXT NOT NULL CHECK (kind IN ('page', 'paragraph', 'heading', 'cue', 'note')),
    text           TEXT NOT NULL,
    file_page      INTEGER CHECK (file_page IS NULL OR file_page >= 1),   -- 1-based page in the file
    printed_label  TEXT,                          -- the page number printed in the book, if known
    start_ms       INTEGER,
    end_ms         INTEGER,
    UNIQUE (rendition_id, seq),
    CHECK ((start_ms IS NULL AND end_ms IS NULL)
        OR (start_ms IS NOT NULL AND end_ms IS NOT NULL AND start_ms >= 0 AND end_ms > start_ms))
) STRICT;

-- Which edition and rendition search should use for each work. Changing this never moves a citation.
CREATE TABLE active_rendition (
    work_id       TEXT PRIMARY KEY REFERENCES work (id),
    edition_id    TEXT NOT NULL REFERENCES edition (id),
    rendition_id  TEXT NOT NULL REFERENCES rendition (id),
    activated_at  TEXT NOT NULL
) STRICT;

-- A citation: an exact quote inside one block, by code-point offsets [start_cp, end_cp).
CREATE TABLE anchor (
    id          TEXT PRIMARY KEY,
    block_id    INTEGER NOT NULL REFERENCES block (id),
    start_cp    INTEGER NOT NULL CHECK (start_cp >= 0),
    end_cp      INTEGER NOT NULL,
    quote       TEXT NOT NULL CHECK (length(quote) > 0),
    prefix      TEXT NOT NULL DEFAULT '',         -- a little text before the quote, for repair hints
    suffix      TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    CHECK (end_cp > start_cp AND length(quote) = end_cp - start_cp)
) STRICT;

-- The database refuses an anchor whose quote is not exactly at its offsets.
CREATE TRIGGER anchor_quote_must_match BEFORE INSERT ON anchor
WHEN NOT EXISTS (
    SELECT 1 FROM block b
    WHERE b.id = NEW.block_id
      AND NEW.end_cp <= length(b.text)
      AND substr(b.text, NEW.start_cp + 1, NEW.end_cp - NEW.start_cp) = NEW.quote
)
BEGIN
    SELECT RAISE(ABORT, 'anchor quote does not match the block text at these offsets');
END;

-- Your own records. An entry is the identity; each revision is one immutable version of it.
CREATE TABLE entry (
    id                TEXT PRIMARY KEY,
    kind              TEXT NOT NULL CHECK (kind IN ('thought', 'belief', 'decision', 'review')),
    subject_entry_id  TEXT REFERENCES entry (id),   -- a review points at the decision it reviews
    created_at        TEXT NOT NULL,
    CHECK ((kind = 'review') = (subject_entry_id IS NOT NULL))
) STRICT;

CREATE TABLE entry_revision (
    id            TEXT PRIMARY KEY,
    entry_id      TEXT NOT NULL REFERENCES entry (id),
    revision      INTEGER NOT NULL CHECK (revision >= 1),
    body          TEXT NOT NULL,
    data_json     TEXT NOT NULL DEFAULT '{}',     -- structured fields, e.g. a decision's options
    author        TEXT NOT NULL DEFAULT 'owner' CHECK (author IN ('owner', 'model')),
    occurred_at   TEXT NOT NULL,                  -- when it happened (UTC)
    occurred_tz   TEXT NOT NULL DEFAULT '+00:00', -- the original UTC offset, e.g. '+05:30'
    recorded_at   TEXT NOT NULL,                  -- when it was written down (UTC)
    UNIQUE (entry_id, revision)
) STRICT;

-- Links from one revision of an entry to the exact evidence it relied on.
CREATE TABLE entry_link (
    revision_id  TEXT NOT NULL REFERENCES entry_revision (id),
    anchor_id    TEXT NOT NULL REFERENCES anchor (id),
    relation     TEXT NOT NULL CHECK (relation IN ('supports', 'disputes', 'applies', 'inspired')),
    PRIMARY KEY (revision_id, anchor_id, relation)
) STRICT;

-- Deletion records ("tombstones"). Kept by ID only, and reapplied after any restore.
CREATE TABLE deletion (
    target_kind  TEXT NOT NULL CHECK (target_kind IN ('work', 'edition', 'entry')),
    target_id    TEXT NOT NULL,
    deleted_at   TEXT NOT NULL,
    reason       TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (target_kind, target_id)
) STRICT;

-- History is append-only: these triggers refuse edits to anything a citation or your past depends on.
CREATE TRIGGER block_is_immutable BEFORE UPDATE ON block
BEGIN SELECT RAISE(ABORT, 'blocks are immutable: create a new rendition instead'); END;
CREATE TRIGGER block_is_permanent BEFORE DELETE ON block
BEGIN SELECT RAISE(ABORT, 'blocks are permanent: record a deletion instead'); END;
CREATE TRIGGER anchor_is_immutable BEFORE UPDATE ON anchor
BEGIN SELECT RAISE(ABORT, 'anchors are immutable: create a corrected anchor instead'); END;
CREATE TRIGGER revision_is_immutable BEFORE UPDATE ON entry_revision
BEGIN SELECT RAISE(ABORT, 'revisions are immutable: append a new revision instead'); END;
CREATE TRIGGER revision_is_permanent BEFORE DELETE ON entry_revision
BEGIN SELECT RAISE(ABORT, 'revisions are permanent: record a deletion instead'); END;

-- Works and editions that have not been deleted.
CREATE VIEW live_edition AS
SELECT e.*
FROM edition e
JOIN work w ON w.id = e.work_id
WHERE NOT EXISTS (SELECT 1 FROM deletion d WHERE d.target_kind = 'work' AND d.target_id = w.id)
  AND NOT EXISTS (SELECT 1 FROM deletion d WHERE d.target_kind = 'edition' AND d.target_id = e.id);

-- The latest revision of each entry that has not been deleted.
CREATE VIEW current_entry AS
SELECT en.id AS entry_id, en.kind, en.subject_entry_id, r.*
FROM entry en
JOIN entry_revision r ON r.entry_id = en.id
WHERE r.revision = (SELECT max(r2.revision) FROM entry_revision r2 WHERE r2.entry_id = en.id)
  AND NOT EXISTS (SELECT 1 FROM deletion d WHERE d.target_kind = 'entry' AND d.target_id = en.id);
