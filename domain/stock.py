"""库存批与验收损耗 · 框选 · 独立影像冲印店画框配幅推荐。"""
import re
from domain.contract import require_text, require_int, require_bool
from domain import frames as frames_module
from runtime.errors import BusinessError


def derive(conn, lot_sku, bin_code, counted, damaged, on_sale, frames):
    if lot_sku!=frames['sku'] or damaged>counted or not re.fullmatch(r'[A-Z]-[0-9]{2}',bin_code):
        raise BusinessError('Stock count needs the matching moulding and a valid rack',code='domain_rejection')
    return {'usable_units':counted-damaged,'storage_lane':bin_code[0]}


def current(conn, reference):
    return conn.execute(
        "SELECT * FROM stock_current WHERE ref=?",
        (reference,),
    ).fetchone()


def read_live(conn, reference):
    row = current(conn, reference)
    if row is None or row["withdrawn"]:
        return None
    frames = frames_module.read_live(conn, row["frames_ref"])
    if frames is None or frames["revision"] != row["frames_revision"]:
        return None
    return dict(row)


def apply(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    expect = require_int(body, "expected_revision", 0, 1000000000, default=0)
    source = require_text(body, "source", limit=80, default=role)
    old = current(conn, reference)
    observed = old["revision"] if old else 0
    if expect != observed:
        raise BusinessError("Revision changed since last inspection", code="stale_revision")
    if old and old["withdrawn"]:
        raise BusinessError("Withdrawn references are closed", code="withdrawn")
    lot_sku = require_text(body, 'lot_sku')
    bin_code = require_text(body, 'bin_code')
    counted = require_int(body, 'counted', 0, 10000)
    damaged = require_int(body, 'damaged', 0, 10000)
    on_sale = require_bool(body, 'on_sale')
    frames = frames_module.read_live(conn, require_text(body, 'frames', limit=80))
    if frames is None:
        raise BusinessError("Unavailable frames reference", code="stale_reference")
    outcome = derive(conn, lot_sku, bin_code, counted, damaged, on_sale, frames)
    record = {
        'lot_sku': lot_sku,
        'bin_code': bin_code,
        'counted': counted,
        'damaged': damaged,
        'on_sale': on_sale,
        'frames_ref': frames["ref"],
        'frames_revision': frames["revision"],
        **outcome,
    }
    save(conn, reference, observed + 1, 0, source, observed or None, record)
    return dict(current(conn, reference))


def save(conn, reference, revision, withdrawn, source, prior, record):
    conn.execute(
        "INSERT INTO stock_revisions (ref, revision, withdrawn, source, prior, lot_sku, bin_code, counted, damaged, on_sale, usable_units, storage_lane, frames_ref, frames_revision) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (reference, revision, withdrawn, source, prior, *(record[k] for k in (
            'lot_sku',
            'bin_code',
            'counted',
            'damaged',
            'on_sale',
            'usable_units',
            'storage_lane',
            'frames_ref',
            'frames_revision',
        ))),
    )


def inspect(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    row = current(conn, reference)
    if row is None:
        raise BusinessError("Reference does not exist", 404, code="not_found")
    active = read_live(conn, reference)
    if active is None and role == "viewer":
        return {"ref": reference, "revision": row["revision"], "status": "unavailable"}
    return {**dict(row), "status": "current" if active is not None else "unavailable"}


def history(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    prior_to = require_int(body, "before_revision", 1, 1000000001, default=1000000001)
    maximum = require_int(body, "limit", 1, 100, default=25)
    rows = conn.execute(
        "SELECT * FROM stock_revisions WHERE ref=? AND revision<? ORDER BY revision DESC LIMIT ?",
        (reference, prior_to, maximum),
    ).fetchall()
    if not rows and current(conn, reference) is None:
        raise BusinessError("Reference does not exist", 404, code="not_found")
    return {"ref": reference, "revisions": [dict(row) for row in rows]}


def withdraw(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    expect = require_int(body, "expected_revision", 1, 1000000000)
    reason = require_text(body, "reason", limit=80)
    old = current(conn, reference)
    if old is None:
        raise BusinessError("Reference does not exist", 404, code="not_found")
    if old["revision"] != expect:
        raise BusinessError("Revision changed since last inspection", code="stale_revision")
    if old["withdrawn"]:
        return {"ref": reference, "revision": expect, "status": "withdrawn"}
    save(conn, reference, expect + 1, 1, reason, expect, old)
    return {"ref": reference, "revision": expect + 1, "status": "withdrawn"}


def available(conn, body, role):
    cursor = require_text(body, "after", limit=80, default="", allow_empty=True)
    maximum = require_int(body, "limit", 1, 100, default=25)
    candidates = conn.execute(
        "SELECT ref FROM stock_current WHERE ref>? AND withdrawn=0 ORDER BY ref",
        (cursor,),
    )
    entries = []
    for candidate in candidates:
        row = read_live(conn, candidate["ref"])
        if row is not None:
            entries.append(row)
            if len(entries) >= maximum:
                break
    return {"entries": entries, "after": entries[-1]["ref"] if len(entries) == maximum else None}
