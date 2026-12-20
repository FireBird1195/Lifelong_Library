-- Mark passages on copyright and contents pages, so search ranks them below the chapters.
-- Like the rest of the search index, this is disposable and rebuilt from the page blocks.
-- Nothing is hidden: these pages stay searchable, they just come after the real text.
ALTER TABLE passage ADD COLUMN front_matter INTEGER NOT NULL DEFAULT 0
    CHECK (front_matter IN (0, 1));
