-- pragma: foreign_keys=off
-- Tables and figures become blocks of their own, so they can be searched and cited like
-- text. SQLite cannot change a CHECK constraint in place, so the block table is rebuilt
-- with SQLite's documented procedure: copy every row into a new table with the new
-- definition, drop the old one, rename, and put the triggers back. The migration runner
-- turns foreign keys off for this file only and checks them all before committing.
--
-- New columns (both NULL for every block made before):
--   region  where the block sits on its page, as JSON {"x0", "y0", "x1", "y1"} in PDF
--           points from the top-left corner; for citing and showing a table or figure
--   detail  what a table or figure is, as JSON: its label ("Table 3"), caption, and for a
--           table its cells row by row and how many rows are headers

CREATE TABLE block_new (
    id             INTEGER PRIMARY KEY,
    rendition_id   TEXT NOT NULL REFERENCES rendition (id),
    seq            INTEGER NOT NULL CHECK (seq >= 1),
    kind           TEXT NOT NULL CHECK (kind IN ('page', 'paragraph', 'heading', 'cue', 'note',
                                                 'table', 'figure')),
    text           TEXT NOT NULL,
    file_page      INTEGER CHECK (file_page IS NULL OR file_page >= 1),
    printed_label  TEXT,
    start_ms       INTEGER,
    end_ms         INTEGER,
    region         TEXT CHECK (region IS NULL OR json_valid(region)),
    detail         TEXT CHECK (detail IS NULL OR json_valid(detail)),
    UNIQUE (rendition_id, seq),
    CHECK ((start_ms IS NULL AND end_ms IS NULL)
        OR (start_ms IS NOT NULL AND end_ms IS NOT NULL AND start_ms >= 0 AND end_ms > start_ms))
) STRICT;

INSERT INTO block_new (id, rendition_id, seq, kind, text, file_page, printed_label,
                       start_ms, end_ms)
SELECT id, rendition_id, seq, kind, text, file_page, printed_label, start_ms, end_ms
FROM block;

DROP TABLE block;
ALTER TABLE block_new RENAME TO block;

CREATE TRIGGER block_is_immutable BEFORE UPDATE ON block
BEGIN SELECT RAISE(ABORT, 'blocks are immutable: create a new rendition instead'); END;
CREATE TRIGGER block_is_permanent BEFORE DELETE ON block
BEGIN SELECT RAISE(ABORT, 'blocks are permanent: record a deletion instead'); END;
