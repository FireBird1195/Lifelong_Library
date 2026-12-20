-- The benchmark: questions with known answers, and every scored run.
--
-- A question is permanent evidence of something you needed to find. It is never edited:
-- retire it and add a corrected one, so older runs stay comparable. A run is a permanent
-- record of how well search did on a given day, with the settings it used.

CREATE TABLE eval_task (
    id           TEXT PRIMARY KEY,
    query        TEXT NOT NULL CHECK (length(trim(query)) > 0),
    kind         TEXT NOT NULL CHECK (kind IN ('exact', 'words', 'question', 'meaning', 'conflict', 'abstain')),
    split        TEXT NOT NULL CHECK (split IN ('dev', 'holdout')),
    -- What counts as a right answer: a list of conditions, any one of which is enough.
    -- Empty for 'abstain', where the right answer is "nothing in your library says this".
    -- For 'conflict' (sources disagree), every work listed must be found, not just one.
    expect_json  TEXT NOT NULL CHECK (json_valid(expect_json) AND json_type(expect_json) = 'array'),
    anchors_json TEXT NOT NULL DEFAULT '[]'  -- the citations the question was made from
                 CHECK (json_valid(anchors_json) AND json_type(anchors_json) = 'array'),
    note         TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    retired_at   TEXT,
    CHECK ((kind = 'abstain') = (json_array_length(expect_json) = 0)),
    CHECK (kind != 'conflict' OR json_array_length(expect_json) >= 2)
) STRICT;
CREATE UNIQUE INDEX eval_task_query_once ON eval_task (query) WHERE retired_at IS NULL;

CREATE TABLE eval_run (
    id            TEXT PRIMARY KEY,
    started_at    TEXT NOT NULL,
    source        TEXT NOT NULL,          -- 'library', or the name of a task file
    tasks_sha256  TEXT NOT NULL,          -- which questions, exactly, were asked
    split         TEXT NOT NULL CHECK (split IN ('dev', 'holdout', 'all')),
    config_json   TEXT NOT NULL CHECK (json_valid(config_json)),
    metrics_json  TEXT NOT NULL CHECK (json_valid(metrics_json)),
    results_json  TEXT NOT NULL CHECK (json_valid(results_json))
) STRICT;
CREATE INDEX eval_run_by_time ON eval_run (started_at);

-- The only change a question allows: being retired, once.
CREATE TRIGGER eval_task_only_retires BEFORE UPDATE ON eval_task
WHEN NOT (
    OLD.retired_at IS NULL AND NEW.retired_at IS NOT NULL
    AND NEW.id = OLD.id AND NEW.query = OLD.query AND NEW.kind = OLD.kind
    AND NEW.split = OLD.split AND NEW.expect_json = OLD.expect_json
    AND NEW.anchors_json = OLD.anchors_json AND NEW.note = OLD.note
    AND NEW.created_at = OLD.created_at
)
BEGIN SELECT RAISE(ABORT, 'questions are immutable: retire one and add a corrected one'); END;
CREATE TRIGGER eval_task_is_permanent BEFORE DELETE ON eval_task
BEGIN SELECT RAISE(ABORT, 'questions are permanent: retire one instead'); END;
CREATE TRIGGER eval_run_is_immutable BEFORE UPDATE ON eval_run
BEGIN SELECT RAISE(ABORT, 'benchmark runs are immutable'); END;
CREATE TRIGGER eval_run_is_permanent BEFORE DELETE ON eval_run
BEGIN SELECT RAISE(ABORT, 'benchmark runs are permanent'); END;
