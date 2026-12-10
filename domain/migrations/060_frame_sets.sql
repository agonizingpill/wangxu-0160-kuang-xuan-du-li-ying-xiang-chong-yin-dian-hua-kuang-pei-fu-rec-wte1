-- 箱级库存：柜台整箱每箱 4 只，库房散箱每箱 1 只。
CREATE TABLE frame_boxes (
    ref TEXT PRIMARY KEY CHECK(length(ref) BETWEEN 1 AND 80),
    frames_ref TEXT NOT NULL,
    lot TEXT NOT NULL,
    zone TEXT NOT NULL CHECK(zone IN ('counter','warehouse')),
    bin_code TEXT NOT NULL CHECK(length(bin_code) BETWEEN 1 AND 400),
    capacity INTEGER NOT NULL CHECK(capacity BETWEEN 1 AND 100),
    sealed INTEGER NOT NULL CHECK(sealed IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX frame_boxes_zone ON frame_boxes(zone, ref);

-- 每只画框都是可独立追溯的个体，状态为 ok / held / damaged。
CREATE TABLE frame_units (
    serial TEXT PRIMARY KEY CHECK(length(serial) BETWEEN 1 AND 80),
    box_ref TEXT NOT NULL REFERENCES frame_boxes(ref),
    frames_ref TEXT NOT NULL,
    lot TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK(ordinal BETWEEN 1 AND 100),
    status TEXT NOT NULL CHECK(status IN ('ok','held','damaged')),
    UNIQUE(box_ref, ordinal)
);
CREATE INDEX frame_units_box ON frame_units(box_ref);
CREATE INDEX frame_units_status ON frame_units(status);
CREATE INDEX frame_units_profile_status ON frame_units(frames_ref, status, box_ref);

-- 四联照凭证逐只占框；释放后 canceled=1，原行保留用于追溯。
CREATE TABLE frame_unit_holds (
    ticket TEXT PRIMARY KEY CHECK(length(ticket)=24),
    request TEXT NOT NULL UNIQUE,
    fitting TEXT NOT NULL,
    copies INTEGER NOT NULL CHECK(copies > 0),
    versions TEXT NOT NULL,
    canceled INTEGER NOT NULL CHECK(canceled IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX unit_holds_open ON frame_unit_holds(fitting) WHERE canceled=0;

CREATE TABLE frame_unit_hold_lines (
    ticket TEXT NOT NULL REFERENCES frame_unit_holds(ticket),
    position INTEGER NOT NULL CHECK(position BETWEEN 1 AND 100),
    serial TEXT NOT NULL UNIQUE REFERENCES frame_units(serial),
    box_ref TEXT NOT NULL REFERENCES frame_boxes(ref),
    PRIMARY KEY(ticket, position)
);
CREATE INDEX unit_hold_lines_box ON frame_unit_hold_lines(box_ref);

-- 报损补框留痕：原行保留受损个体，替补个体逐次记录，可凭原单追溯。
CREATE TABLE frame_unit_replacements (
    id INTEGER PRIMARY KEY,
    ticket TEXT NOT NULL REFERENCES frame_unit_holds(ticket),
    position INTEGER NOT NULL CHECK(position BETWEEN 1 AND 100),
    damaged_serial TEXT NOT NULL REFERENCES frame_units(serial),
    damaged_box TEXT NOT NULL REFERENCES frame_boxes(ref),
    replacement_serial TEXT NOT NULL UNIQUE REFERENCES frame_units(serial),
    replacement_box TEXT NOT NULL REFERENCES frame_boxes(ref),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX unit_replacements_ticket ON frame_unit_replacements(ticket, position);
