-- Mark passages from pages whose text looks garbled, usually a poor scan (edge case F2).
-- The reason is stored ("garbled words", ...) so a result can say why it is flagged.
-- Like the rest of the search index, this is disposable and rebuilt from the page blocks.
-- Nothing is hidden: flagged pages stay searchable and citable, with a warning.
ALTER TABLE passage ADD COLUMN low_quality TEXT;
