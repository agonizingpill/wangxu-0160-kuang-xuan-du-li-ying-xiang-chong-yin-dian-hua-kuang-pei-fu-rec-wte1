CREATE TABLE briefs_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    margin_mm INTEGER NOT NULL CHECK (margin_mm BETWEEN 0 AND 300),
    mat_limit_mm INTEGER NOT NULL CHECK (mat_limit_mm BETWEEN 0 AND 300),
    crop_limit_bp INTEGER NOT NULL CHECK (crop_limit_bp BETWEEN 0 AND 10000),
    copies INTEGER NOT NULL CHECK (copies BETWEEN 1 AND 100),
    allow_rotation INTEGER NOT NULL CHECK (allow_rotation IN (0,1)),
    required_opening_width INTEGER NOT NULL CHECK (required_opening_width BETWEEN 1 AND 2600),
    required_opening_height INTEGER NOT NULL CHECK (required_opening_height BETWEEN 1 AND 2600),
    protect_zones_ref TEXT NOT NULL,
    protect_zones_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES briefs_revisions (ref, revision),
    FOREIGN KEY (protect_zones_ref,protect_zones_revision) REFERENCES protect_zones_revisions (ref, revision)
);
CREATE INDEX briefs_unwithdrawn_reference ON briefs_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX briefs_by_timestamp ON briefs_revisions (recorded_at, ref, revision);
CREATE VIEW briefs_current AS
    SELECT r.* FROM briefs_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM briefs_revisions AS v WHERE v.ref=r.ref
    );


CREATE TABLE fitting_holds (
    ticket TEXT PRIMARY KEY CHECK(length(ticket)=24),
    request TEXT NOT NULL UNIQUE,
    fitting TEXT NOT NULL,
    lot TEXT NOT NULL,
    units INTEGER NOT NULL CHECK(units>0),
    versions TEXT NOT NULL,
    canceled INTEGER NOT NULL CHECK(canceled IN (0,1))
);
CREATE INDEX active_frame_holds ON fitting_holds(lot) WHERE canceled=0;
