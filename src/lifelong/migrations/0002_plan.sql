-- Your study plan, kept apart from the evidence.
--
-- A plan says what you intend to study. The archive says what a source actually contains.
-- Mixing them would let a plan "prove" that a book covers a topic. So the plan is imported
-- as a read-only snapshot, and a separate bridge table links a plan assignment to a work
-- (and, optionally, to an exact anchor) only when you have checked it yourself.

-- One imported version of the plan. Re-importing the same version changes nothing.
CREATE TABLE plan_snapshot (
    id              TEXT PRIMARY KEY,
    source_name     TEXT NOT NULL,
    source_sha256   TEXT NOT NULL UNIQUE,   -- the plan document's own hash, from its manifest
    file_sha256     TEXT NOT NULL,          -- the imported JSON file's hash
    manifest_json   TEXT NOT NULL,
    imported_at     TEXT NOT NULL
) STRICT;

CREATE TABLE plan_month (
    snapshot_id  TEXT NOT NULL REFERENCES plan_snapshot (id),
    month        INTEGER NOT NULL CHECK (month >= 1),
    title        TEXT NOT NULL,
    goal         TEXT NOT NULL DEFAULT '',
    career       TEXT NOT NULL DEFAULT '',
    line         INTEGER,
    PRIMARY KEY (snapshot_id, month)
) STRICT;

-- An assignment: one resource slot in one month, e.g. M01-A.
CREATE TABLE plan_resource (
    snapshot_id  TEXT NOT NULL REFERENCES plan_snapshot (id),
    slot         TEXT NOT NULL,
    month        INTEGER NOT NULL,
    letter       TEXT NOT NULL,
    label        TEXT NOT NULL,
    url          TEXT NOT NULL DEFAULT '',
    route        TEXT NOT NULL DEFAULT '',  -- what you must do first, e.g. select_edition
    line         INTEGER,
    PRIMARY KEY (snapshot_id, slot),
    FOREIGN KEY (snapshot_id, month) REFERENCES plan_month (snapshot_id, month)
) STRICT;

-- A concept to learn within an assignment, e.g. M01-C01 "Joins, aggregates and GROUP BY".
CREATE TABLE plan_concept (
    snapshot_id  TEXT NOT NULL REFERENCES plan_snapshot (id),
    id           TEXT NOT NULL,
    slot         TEXT NOT NULL,
    position     INTEGER NOT NULL,
    name         TEXT NOT NULL,
    tier         TEXT NOT NULL CHECK (tier IN ('master', 'working', 'awareness')),
    line         INTEGER,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, slot) REFERENCES plan_resource (snapshot_id, slot)
) STRICT;

-- The bridge: "this assignment is studied from this work", optionally narrowed to an anchor.
CREATE TABLE plan_link (
    id           TEXT PRIMARY KEY,
    snapshot_id  TEXT NOT NULL,
    slot         TEXT NOT NULL,
    work_id      TEXT NOT NULL REFERENCES work (id),
    anchor_id    TEXT REFERENCES anchor (id),
    linked_at    TEXT NOT NULL,
    FOREIGN KEY (snapshot_id, slot) REFERENCES plan_resource (snapshot_id, slot)
) STRICT;
CREATE UNIQUE INDEX plan_link_once ON plan_link (snapshot_id, slot, work_id, coalesce(anchor_id, ''));

-- What you actually did: read, practised or recalled a concept. Append-only.
CREATE TABLE study_event (
    id           TEXT PRIMARY KEY,
    snapshot_id  TEXT NOT NULL,
    concept_id   TEXT NOT NULL,
    kind         TEXT NOT NULL CHECK (kind IN ('read', 'practice', 'recall')),
    result       TEXT CHECK (result IS NULL OR result IN ('easy', 'ok', 'hard', 'failed')),
    note         TEXT NOT NULL DEFAULT '',
    occurred_at  TEXT NOT NULL,
    occurred_tz  TEXT NOT NULL DEFAULT '+00:00',
    recorded_at  TEXT NOT NULL,
    FOREIGN KEY (snapshot_id, concept_id) REFERENCES plan_concept (snapshot_id, id)
) STRICT;
CREATE INDEX study_event_by_concept ON study_event (snapshot_id, concept_id, occurred_at);

CREATE TRIGGER plan_snapshot_is_immutable BEFORE UPDATE ON plan_snapshot
BEGIN SELECT RAISE(ABORT, 'plan snapshots are immutable: import a new version instead'); END;
CREATE TRIGGER plan_concept_is_immutable BEFORE UPDATE ON plan_concept
BEGIN SELECT RAISE(ABORT, 'plan snapshots are immutable: import a new version instead'); END;
CREATE TRIGGER study_event_is_immutable BEFORE UPDATE ON study_event
BEGIN SELECT RAISE(ABORT, 'study events are immutable: log a new event instead'); END;
CREATE TRIGGER study_event_is_permanent BEFORE DELETE ON study_event
BEGIN SELECT RAISE(ABORT, 'study events are permanent'); END;
