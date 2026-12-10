"""四联照套框：按箱与逐只画框进行可追溯的占用、补框和报损。

一套四联照占用四只同款画框。柜台整箱一箱四只，库房散箱一箱一只。
每只画框都有独立序号，凭证逐只记录来源箱；报损后可凭原单定位并补框，
重试沿用同一幂等键，不会重复占框。
"""
from secrets import token_urlsafe

from domain import frame_room, frames
from domain.contract import require_int, require_text
from runtime.errors import BusinessError

SET_FRAMES = 4
COUNTER_CAPACITY = 4
WAREHOUSE_CAPACITY = 1
COUNTER_BOXES = 1
WAREHOUSE_BOXES = 256


# ---------------------------------------------------------------------------
# 箱与个体的铺底库存
# ---------------------------------------------------------------------------

def seed_inventory(conn):
    """铺 1 个柜台整箱（4 只）和 256 个库房散箱（各 1 只），共 65 套。"""
    profile = frames.read_live(conn, "profile-timber")
    if profile is None or conn.execute("SELECT 1 FROM frame_boxes LIMIT 1").fetchone():
        return {"box_count": 0, "unit_count": 0, "sets": 0}
    lot = conn.execute("SELECT ref FROM stock_current WHERE frames_ref=? AND withdrawn=0",
                       (profile["ref"],)).fetchone()
    lot_ref = lot["ref"] if lot else "stock-timber"
    boxes = [("box-counter-01", "counter", "C-01", COUNTER_CAPACITY)]
    boxes += [(f"box-warehouse-{index:03d}", "warehouse", f"W-{index:02d}", WAREHOUSE_CAPACITY)
              for index in range(1, WAREHOUSE_BOXES + 1)]
    unit_count = 0
    for box_ref, zone, bin_code, capacity in boxes:
        conn.execute(
            "INSERT INTO frame_boxes(ref,frames_ref,lot,zone,bin_code,capacity,sealed) VALUES(?,?,?,?,?,?,?)",
            (box_ref, profile["ref"], lot_ref, zone, bin_code, capacity, 1),
        )
        for ordinal in range(1, capacity + 1):
            serial = f"{box_ref}-u{ordinal}"
            conn.execute(
                "INSERT INTO frame_units(serial,box_ref,frames_ref,lot,ordinal,status) VALUES(?,?,?,?,?,'ok')",
                (serial, box_ref, profile["ref"], lot_ref, ordinal),
            )
            unit_count += 1
    return {"box_count": len(boxes), "unit_count": unit_count, "sets": unit_count // SET_FRAMES}


def box_state(conn, box_ref):
    box = conn.execute("SELECT * FROM frame_boxes WHERE ref=?", (box_ref,)).fetchone()
    if box is None:
        return None
    units = conn.execute("SELECT * FROM frame_units WHERE box_ref=? ORDER BY ordinal", (box_ref,)).fetchall()
    free = [unit for unit in units if unit["status"] == "ok"]
    return {"box": dict(box), "units": [dict(unit) for unit in units], "free": free}


def available_sets(conn, frames_ref=None):
    """当前可订套数：可用个体总数 // 每套四只，同款框之间才可凑套。"""
    query = "SELECT frames_ref, COUNT(*) AS free_units FROM frame_units WHERE status='ok' GROUP BY frames_ref"
    totals = {}
    for row in conn.execute(query):
        if frames_ref is None or row["frames_ref"] == frames_ref:
            totals[row["frames_ref"]] = row["free_units"] // SET_FRAMES
    return totals


def freed_positions(conn):
    """取散框已腾空的库房货位数。

    库房散箱每箱容量恒为 1：腾空箱数 = 库房箱总数 - 仍含可用个体的箱数，
    用两个计数相减，避免对数百个箱做分组聚合。
    """
    row = conn.execute(
        """
        SELECT (SELECT COUNT(*) FROM frame_boxes WHERE zone='warehouse')
             - (SELECT COUNT(*) FROM frame_units u
                JOIN frame_boxes b ON b.ref=u.box_ref
                WHERE b.zone='warehouse' AND u.status='ok') AS freed
        """
    ).fetchone()
    return row["freed"]


# ---------------------------------------------------------------------------
# 配幅推荐：保证每套四只，并给出取箱来源
# ---------------------------------------------------------------------------

def fitting_context(conn, fitting):
    """复用既有配幅链路，返回 (brief, zone, paper)；未就绪返回 None。"""
    return frame_room.state(conn, fitting)


def inventory_summary(conn):
    """一次聚合拿到各款框的柜台/库房可用数，以及已腾空的库房货位数。"""
    rows = conn.execute(
        """
        SELECT u.frames_ref AS frames_ref,
               SUM(CASE WHEN b.zone='counter' THEN 1 ELSE 0 END) AS counter_units,
               SUM(CASE WHEN b.zone='warehouse' THEN 1 ELSE 0 END) AS warehouse_units
        FROM frame_units u JOIN frame_boxes b ON b.ref=u.box_ref
        WHERE u.status='ok'
        GROUP BY u.frames_ref
        """
    ).fetchall()
    counts = {row["frames_ref"]: {"counter": row["counter_units"],
                                  "warehouse": row["warehouse_units"]} for row in rows}
    return counts, freed_positions(conn)


def recommend(conn, body, role):
    fitting = require_text(body, "fitting", limit=80)
    finish = require_text(body, "finish", limit=30, default="", allow_empty=True)
    limit = require_int(body, "limit", 1, 50, default=8)
    context = fitting_context(conn, fitting)
    if context is None:
        return {"status": "needs_review", "reason": "fitting_or_print_not_ready", "sets": []}
    spec, zone, paper = context
    counts, freed = inventory_summary(conn)
    candidates = []
    for snapshot in conn.execute("SELECT ref FROM frames_current WHERE withdrawn=0 ORDER BY ref"):
        profile = frames.read_live(conn, snapshot["ref"])
        if not profile or (finish and finish != profile["finish"]):
            continue
        if frame_room.fit(paper, zone, spec, profile) is None:
            continue
        stock = counts.get(profile["ref"], {"counter": 0, "warehouse": 0})
        free_total = stock["counter"] + stock["warehouse"]
        sets = free_total // SET_FRAMES
        if sets <= 0:
            continue
        candidates.append({
            "profile": profile["ref"],
            "sku": profile["sku"],
            "price_cents": profile["price_cents"],
            "orderable_sets": sets,
            "free_counter_units": stock["counter"],
            "free_warehouse_units": stock["warehouse"],
            "freed_warehouse_bins": freed,
        })
    candidates.sort(key=lambda item: (item["price_cents"], item["profile"]))
    return {
        "status": "available" if candidates else "no_fit",
        "fitting": fitting,
        "frames_per_set": SET_FRAMES,
        "total_orderable_sets": sum(item["orderable_sets"] for item in candidates),
        "sets": candidates[:limit],
    }


# ---------------------------------------------------------------------------
# 占用：柜台整箱优先，逐只记录来源箱
# ---------------------------------------------------------------------------

def _version_key(values):
    return frame_room.version_key(values)


def _source_versions(context, profile):
    spec, zone, paper = context
    return [spec["revision"], zone["revision"], paper["revision"], profile["revision"]]


def _pick_units(conn, frames_ref, quantity):
    """柜台整箱优先、库房散箱兜底，均按箱号和箱内序号确定取框顺序。"""
    rows = conn.execute(
        """
        SELECT u.serial, u.box_ref, b.zone, b.bin_code, u.ordinal
        FROM frame_units u JOIN frame_boxes b ON b.ref=u.box_ref
        WHERE u.frames_ref=? AND u.status='ok'
        ORDER BY CASE b.zone WHEN 'counter' THEN 0 ELSE 1 END, b.ref, u.ordinal
        """,
        (frames_ref,),
    ).fetchall()
    if len(rows) < quantity:
        raise BusinessError("There are too few unreserved frames for a four-print set", code="stock_shortage")
    return [dict(row) for row in rows[:quantity]]


def _open_ticket(conn, identity):
    return conn.execute(
        "SELECT * FROM frame_unit_holds WHERE request=? AND canceled=0", (identity,),
    ).fetchone()


def hold_set(conn, body, role):
    fitting = require_text(body, "fitting", limit=80)
    profile_ref = require_text(body, "profile", limit=80)
    identity = require_text(body, "request", limit=80)
    versions = body.get("revisions")
    if not isinstance(versions, list) or len(versions) != 4 or any(
        type(value) is not int or value < 1 for value in versions
    ):
        raise BusinessError("Use all four current revision numbers", 400, code="invalid_revision_vector")
    context = fitting_context(conn, fitting)
    if context is None:
        raise BusinessError("Fitting cannot be cut at the moment", code="stale_fitting")
    profile = frames.read_live(conn, profile_ref)
    if profile is None:
        raise BusinessError("Unavailable frame profile", code="stale_reference")
    expected = _source_versions(context, profile)
    if expected != versions:
        raise BusinessError("Print or frame changed; request a new layout", code="stale_fitting")

    existing = _open_ticket(conn, identity)
    if existing is not None:
        if existing["fitting"] != fitting or existing["versions"] != _version_key(versions):
            raise BusinessError("Request already describes a different fitting", code="hold_conflict")
        return _hold_receipt(conn, existing)

    picks = _pick_units(conn, profile_ref, SET_FRAMES)
    ticket = token_urlsafe(18)
    conn.execute(
        "INSERT INTO frame_unit_holds(ticket,request,fitting,copies,versions,canceled) VALUES(?,?,?,?,?,0)",
        (ticket, identity, fitting, SET_FRAMES, _version_key(versions)),
    )
    for position, pick in enumerate(picks, start=1):
        updated = conn.execute(
            "UPDATE frame_units SET status='held' WHERE serial=? AND status='ok'", (pick["serial"],),
        ).rowcount
        if updated != 1:
            raise BusinessError("A selected frame was taken concurrently", code="stock_shortage")
        conn.execute(
            "INSERT INTO frame_unit_hold_lines(ticket,position,serial,box_ref) VALUES(?,?,?,?)",
            (ticket, position, pick["serial"], pick["box_ref"]),
        )
        conn.execute("UPDATE frame_boxes SET sealed=0 WHERE ref=?", (pick["box_ref"],))
    return _hold_receipt(conn, conn.execute("SELECT * FROM frame_unit_holds WHERE ticket=?", (ticket,)).fetchone())


def _current_lines(conn, ticket):
    """逐只返回凭证当前有效的框；报损后用替补个体替换原行。"""
    rows = conn.execute(
        """
        SELECT l.position,
               COALESCE(r.replacement_serial, l.serial) AS serial,
               COALESCE(r.replacement_box, l.box_ref) AS box_ref,
               b.zone, b.bin_code
        FROM frame_unit_hold_lines l
        JOIN frame_boxes b ON b.ref = COALESCE(r.replacement_box, l.box_ref)
        LEFT JOIN (
            SELECT latest.ticket, latest.position, latest.replacement_serial, latest.replacement_box
            FROM frame_unit_replacements AS latest
            WHERE latest.id = (SELECT MAX(inner.id) FROM frame_unit_replacements AS inner
                               WHERE inner.ticket=latest.ticket AND inner.position=latest.position)
        ) r ON r.ticket=l.ticket AND r.position=l.position
        WHERE l.ticket=? ORDER BY l.position
        """,
        (ticket,),
    ).fetchall()
    return [dict(row) for row in rows]


def _hold_receipt(conn, hold):
    lines = _current_lines(conn, hold["ticket"])
    return {
        "status": "held",
        "ticket": hold["ticket"],
        "request": hold["request"],
        "fitting": hold["fitting"],
        "revisions": [int(part) for part in hold["versions"].split(",")],
        "frames": [
            {"position": line["position"], "serial": line["serial"], "box": line["box_ref"],
             "zone": line["zone"], "bin": line["bin_code"]}
            for line in lines
        ],
        "freed_warehouse_bins": freed_positions(conn),
    }


def inspect_hold(conn, body, role):
    ticket = require_text(body, "ticket", limit=24)
    hold = conn.execute("SELECT * FROM frame_unit_holds WHERE ticket=?", (ticket,)).fetchone()
    if hold is None or hold["canceled"]:
        return {"status": "unavailable", "reason": "ticket_not_open"}
    receipt = _hold_receipt(conn, hold)
    receipt["status"] = "held"
    return receipt


def release(conn, body, role):
    ticket = require_text(body, "ticket", limit=24)
    hold = conn.execute("SELECT * FROM frame_unit_holds WHERE ticket=? AND canceled=0", (ticket,)).fetchone()
    if hold is None:
        return {"status": "not_open", "ticket": ticket}
    conn.execute(
        """
        UPDATE frame_units SET status='ok' WHERE status='held' AND serial IN (
            SELECT serial FROM frame_unit_hold_lines WHERE ticket=?
            UNION
            SELECT replacement_serial FROM frame_unit_replacements WHERE ticket=?
        )
        """,
        (ticket, ticket),
    )
    conn.execute("UPDATE frame_unit_holds SET canceled=1 WHERE ticket=?", (ticket,))
    return {"status": "released", "ticket": ticket}


# ---------------------------------------------------------------------------
# 晚到报损与补框：凭原单定位，原箱少一只，换箱补一只，重试不重复占框
# ---------------------------------------------------------------------------

def _current_damage(conn, reference):
    return conn.execute("SELECT * FROM damage_reports_current WHERE ref=?", (reference,)).fetchone()


def report_damage(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    expect = require_int(body, "expected_revision", 0, 1000000000, default=0)
    source = require_text(body, "source", limit=80, default=role)
    old = _current_damage(conn, reference)
    observed = old["revision"] if old else 0
    serial = require_text(body, "serial", limit=80)
    reason = require_text(body, "reason", limit=400)
    unit = conn.execute("SELECT * FROM frame_units WHERE serial=?", (serial,)).fetchone()
    if unit is None:
        raise BusinessError("Unknown frame serial", 404, code="not_found")
    prior_box = unit["box_ref"]
    if unit["status"] == "damaged":
        # 同一报损单重试：版本与受损个体对齐后回放既有结果，不重复改动任何框。
        if old is None or old["serial"] != serial:
            raise BusinessError("Damage report reference already describes another frame",
                                code="hold_conflict")
        if expect not in (0, observed):
            raise BusinessError("Revision changed since last inspection", code="stale_revision")
        if old["withdrawn"]:
            raise BusinessError("Withdrawn references are closed", code="withdrawn")
        return _damage_receipt(conn, reference, serial, prior_box)
    # 报损单引用已存在且指向另一只框时，禁止换框复用同一单号。
    if old is not None and old["serial"] != serial:
        raise BusinessError("Damage report reference already describes another frame",
                            code="hold_conflict")
    if expect != observed:
        raise BusinessError("Revision changed since last inspection", code="stale_revision")
    if old and old["withdrawn"]:
        raise BusinessError("Withdrawn references are closed", code="withdrawn")
    if unit["status"] != "held":
        raise BusinessError("Only a held frame can carry a late damage report", code="domain_rejection")
    line = conn.execute(
        "SELECT * FROM frame_unit_hold_lines WHERE serial=?", (serial,),
    ).fetchone()
    if line is None:
        raise BusinessError("Damaged frame is not attached to an order ticket", code="domain_rejection")

    # 原箱少一只：该个体留在原箱但标记 damaged，不再可用。
    conn.execute("UPDATE frame_units SET status='damaged' WHERE serial=?", (serial,))
    # 补框：从仍有可用个体的箱里取一只（柜台整箱优先），同位置替补。
    replacement = _pick_units(conn, unit["frames_ref"], 1)[0]
    updated = conn.execute(
        "UPDATE frame_units SET status='held' WHERE serial=? AND status='ok'",
        (replacement["serial"],),
    ).rowcount
    if updated != 1:
        raise BusinessError("No replacement frame available", code="stock_shortage")
    conn.execute(
        "INSERT INTO frame_unit_replacements"
        "(ticket,position,damaged_serial,damaged_box,replacement_serial,replacement_box) "
        "VALUES(?,?,?,?,?,?)",
        (line["ticket"], line["position"], serial, prior_box,
         replacement["serial"], replacement["box_ref"]),
    )
    conn.execute("UPDATE frame_boxes SET sealed=0 WHERE ref=?", (replacement["box_ref"],))

    revision = observed + 1
    conn.execute(
        "INSERT INTO damage_reports_revisions(ref,revision,withdrawn,source,prior,serial,reason) "
        "VALUES(?,?,?,?,?,?,?)",
        (reference, revision, 0, source, observed or None, serial, reason),
    )
    return _damage_receipt(conn, reference, serial, prior_box, replacement)


def _replacement_for(conn, damaged_serial):
    """凭原单查补框：取该受损个体最近一次替补记录。"""
    row = conn.execute(
        "SELECT replacement_serial, replacement_box FROM frame_unit_replacements "
        "WHERE damaged_serial=? ORDER BY id DESC LIMIT 1",
        (damaged_serial,),
    ).fetchone()
    if row is not None:
        return {"serial": row["replacement_serial"], "box_ref": row["replacement_box"]}
    return None


def _damage_receipt(conn, reference, damaged_serial, prior_box, replacement=None):
    report = _current_damage(conn, reference)
    if replacement is None:
        replacement = _replacement_for(conn, damaged_serial)
    return {
        "status": "recorded",
        "ref": reference,
        "revision": report["revision"] if report else 1,
        "damaged_serial": damaged_serial,
        "original_box": prior_box,
        "replacement_serial": replacement["serial"] if replacement else None,
        "replacement_box": replacement["box_ref"] if replacement else None,
        "freed_warehouse_bins": freed_positions(conn),
    }


def inspect_damage(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    row = _current_damage(conn, reference)
    if row is None:
        raise BusinessError("Reference does not exist", 404, code="not_found")
    unit = conn.execute("SELECT * FROM frame_units WHERE serial=?", (row["serial"],)).fetchone()
    result = dict(row)
    result["status"] = "unavailable" if row["withdrawn"] else "current"
    result["original_box"] = unit["box_ref"] if unit else None
    return result


def withdraw_damage(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    expect = require_int(body, "expected_revision", 1, 1000000000)
    reason = require_text(body, "reason", limit=80)
    old = _current_damage(conn, reference)
    if old is None:
        raise BusinessError("Reference does not exist", 404, code="not_found")
    if old["revision"] != expect:
        raise BusinessError("Revision changed since last inspection", code="stale_revision")
    if old["withdrawn"]:
        return {"ref": reference, "revision": expect, "status": "withdrawn"}
    conn.execute(
        "INSERT INTO damage_reports_revisions(ref,revision,withdrawn,source,prior,serial,reason) "
        "VALUES(?,?,?,?,?,?,?)",
        (reference, expect + 1, 1, reason, expect, old["serial"], reason),
    )
    return {"ref": reference, "revision": expect + 1, "status": "withdrawn"}


def history_damage(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    prior_to = require_int(body, "before_revision", 1, 1000000001, default=1000000001)
    maximum = require_int(body, "limit", 1, 100, default=25)
    rows = conn.execute(
        "SELECT * FROM damage_reports_revisions WHERE ref=? AND revision<? ORDER BY revision DESC LIMIT ?",
        (reference, prior_to, maximum),
    ).fetchall()
    if not rows and _current_damage(conn, reference) is None:
        raise BusinessError("Reference does not exist", 404, code="not_found")
    return {"ref": reference, "revisions": [dict(row) for row in rows]}


def list_damage(conn, body, role):
    cursor = require_text(body, "after", limit=80, default="", allow_empty=True)
    maximum = require_int(body, "limit", 1, 100, default=25)
    rows = conn.execute(
        "SELECT * FROM damage_reports_current WHERE ref>? AND withdrawn=0 ORDER BY ref LIMIT ?",
        (cursor, maximum),
    ).fetchall()
    return {"entries": [dict(row) for row in rows],
            "after": rows[-1]["ref"] if len(rows) == maximum else None}
