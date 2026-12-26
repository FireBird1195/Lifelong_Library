-- Benchmark runs of two kinds: search (is the right page found?) and answers (does the
-- model give a good, checked answer from it?). Every earlier run measured search.

ALTER TABLE eval_run ADD COLUMN benchmark TEXT NOT NULL DEFAULT 'search'
    CHECK (benchmark IN ('search', 'answers'));
