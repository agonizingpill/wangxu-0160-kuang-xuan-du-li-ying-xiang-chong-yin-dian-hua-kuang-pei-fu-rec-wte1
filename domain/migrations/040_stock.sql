CREATE TABLE stock_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    lot_sku TEXT NOT NULL CHECK(length(lot_sku) BETWEEN 1 AND 400),
    bin_code TEXT NOT NULL CHECK(length(bin_code) BETWEEN 1 AND 400),
    counted INTEGER NOT NULL CHECK (counted BETWEEN 0 AND 10000),
    damaged INTEGER NOT NULL CHECK (damaged BETWEEN 0 AND 10000),
    on_sale INTEGER NOT NULL CHECK (on_sale IN (0,1)),
    usable_units INTEGER NOT NULL CHECK (usable_units BETWEEN 0 AND 10000),
    storage_lane TEXT NOT NULL,
    frames_ref TEXT NOT NULL,
    frames_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES stock_revisions (ref, revision),
    FOREIGN KEY (frames_ref,frames_revision) REFERENCES frames_revisions (ref, revision)
);
CREATE INDEX stock_unwithdrawn_reference ON stock_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX stock_by_timestamp ON stock_revisions (recorded_at, ref, revision);
CREATE VIEW stock_current AS
    SELECT r.* FROM stock_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM stock_revisions AS v WHERE v.ref=r.ref
    );
