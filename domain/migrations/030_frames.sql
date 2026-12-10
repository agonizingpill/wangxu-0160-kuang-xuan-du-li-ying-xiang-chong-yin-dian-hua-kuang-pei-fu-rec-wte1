CREATE TABLE frames_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sku TEXT NOT NULL CHECK(length(sku) BETWEEN 1 AND 400),
    visible_width_mm INTEGER NOT NULL CHECK (visible_width_mm BETWEEN 10 AND 2000),
    visible_height_mm INTEGER NOT NULL CHECK (visible_height_mm BETWEEN 10 AND 2000),
    bed_width_mm INTEGER NOT NULL CHECK (bed_width_mm BETWEEN 10 AND 2000),
    bed_height_mm INTEGER NOT NULL CHECK (bed_height_mm BETWEEN 10 AND 2000),
    finish TEXT NOT NULL CHECK(length(finish) BETWEEN 1 AND 400),
    allow_turn INTEGER NOT NULL CHECK (allow_turn IN (0,1)),
    price_cents INTEGER NOT NULL CHECK (price_cents BETWEEN 1 AND 1000000),
    rebate_width_mm INTEGER NOT NULL CHECK (rebate_width_mm BETWEEN 0 AND 2000),
    rebate_height_mm INTEGER NOT NULL CHECK (rebate_height_mm BETWEEN 0 AND 2000),
    sku_mark TEXT NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES frames_revisions (ref, revision)
);
CREATE INDEX frames_unwithdrawn_reference ON frames_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX frames_by_timestamp ON frames_revisions (recorded_at, ref, revision);
CREATE VIEW frames_current AS
    SELECT r.* FROM frames_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM frames_revisions AS v WHERE v.ref=r.ref
    );
