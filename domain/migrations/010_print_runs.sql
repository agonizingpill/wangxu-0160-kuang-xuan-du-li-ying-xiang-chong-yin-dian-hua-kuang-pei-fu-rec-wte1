CREATE TABLE print_runs_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    order_ref TEXT NOT NULL CHECK(length(order_ref) BETWEEN 1 AND 400),
    actual_width_mm INTEGER NOT NULL CHECK (actual_width_mm BETWEEN 10 AND 2000),
    actual_height_mm INTEGER NOT NULL CHECK (actual_height_mm BETWEEN 10 AND 2000),
    coated_surface TEXT NOT NULL CHECK(length(coated_surface) BETWEEN 1 AND 400),
    measure_station TEXT NOT NULL CHECK(length(measure_station) BETWEEN 1 AND 400),
    orientation TEXT NOT NULL,
    area_sq_mm INTEGER NOT NULL CHECK (area_sq_mm BETWEEN 1 AND 4000000),
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES print_runs_revisions (ref, revision)
);
CREATE INDEX print_runs_unwithdrawn_reference ON print_runs_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX print_runs_by_timestamp ON print_runs_revisions (recorded_at, ref, revision);
CREATE VIEW print_runs_current AS
    SELECT r.* FROM print_runs_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM print_runs_revisions AS v WHERE v.ref=r.ref
    );
