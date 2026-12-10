-- 晚到的报损记录采用与其它领域对象一致的修订链，撤回留痕。
CREATE TABLE damage_reports_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    serial TEXT NOT NULL CHECK(length(serial) BETWEEN 1 AND 80),
    reason TEXT NOT NULL CHECK(length(reason) BETWEEN 1 AND 400),
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES damage_reports_revisions (ref, revision)
);
CREATE INDEX damage_reports_unwithdrawn_reference ON damage_reports_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE VIEW damage_reports_current AS
    SELECT r.* FROM damage_reports_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM damage_reports_revisions AS v WHERE v.ref=r.ref
    );
