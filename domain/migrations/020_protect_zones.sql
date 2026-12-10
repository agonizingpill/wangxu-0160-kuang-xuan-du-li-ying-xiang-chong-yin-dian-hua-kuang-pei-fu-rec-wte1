CREATE TABLE protect_zones_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    left_bp INTEGER NOT NULL CHECK (left_bp BETWEEN 0 AND 10000),
    top_bp INTEGER NOT NULL CHECK (top_bp BETWEEN 0 AND 10000),
    right_bp INTEGER NOT NULL CHECK (right_bp BETWEEN 0 AND 10000),
    bottom_bp INTEGER NOT NULL CHECK (bottom_bp BETWEEN 0 AND 10000),
    subject TEXT NOT NULL CHECK(length(subject) BETWEEN 1 AND 400),
    zone_width_mm INTEGER NOT NULL CHECK (zone_width_mm BETWEEN 1 AND 2000),
    zone_height_mm INTEGER NOT NULL CHECK (zone_height_mm BETWEEN 1 AND 2000),
    print_runs_ref TEXT NOT NULL,
    print_runs_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES protect_zones_revisions (ref, revision),
    FOREIGN KEY (print_runs_ref,print_runs_revision) REFERENCES print_runs_revisions (ref, revision)
);
CREATE INDEX protect_zones_unwithdrawn_reference ON protect_zones_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX protect_zones_by_timestamp ON protect_zones_revisions (recorded_at, ref, revision);
CREATE VIEW protect_zones_current AS
    SELECT r.* FROM protect_zones_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM protect_zones_revisions AS v WHERE v.ref=r.ref
    );
