"""画框规格与内槽 · 框选 · 独立影像冲印店画框配幅推荐。"""

from domain.contract import require_text, require_int, require_bool

from runtime.errors import BusinessError


def derive(conn, sku, visible_width_mm, visible_height_mm, bed_width_mm, bed_height_mm, finish, allow_turn, price_cents):
    margin_x, margin_y = bed_width_mm-visible_width_mm, bed_height_mm-visible_height_mm
    if min(margin_x,margin_y)<0 or max(margin_x,margin_y)>55 or finish not in {'oak','black','white','silver'}:
        raise BusinessError('Visible opening must fit the frame bed and use a stocked finish',code='domain_rejection')
    return {'rebate_width_mm':margin_x,'rebate_height_mm':margin_y,'sku_mark':sku.upper()}


def current(conn, reference):
    return conn.execute(
        "SELECT * FROM frames_current WHERE ref=?",
        (reference,),
    ).fetchone()


def read_live(conn, reference):
    row = current(conn, reference)
    if row is None or row["withdrawn"]:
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
    sku = require_text(body, 'sku')
    visible_width_mm = require_int(body, 'visible_width_mm', 10, 2000)
    visible_height_mm = require_int(body, 'visible_height_mm', 10, 2000)
    bed_width_mm = require_int(body, 'bed_width_mm', 10, 2000)
    bed_height_mm = require_int(body, 'bed_height_mm', 10, 2000)
    finish = require_text(body, 'finish')
    allow_turn = require_bool(body, 'allow_turn')
    price_cents = require_int(body, 'price_cents', 1, 1000000)

    outcome = derive(conn, sku, visible_width_mm, visible_height_mm, bed_width_mm, bed_height_mm, finish, allow_turn, price_cents)
    record = {
        'sku': sku,
        'visible_width_mm': visible_width_mm,
        'visible_height_mm': visible_height_mm,
        'bed_width_mm': bed_width_mm,
        'bed_height_mm': bed_height_mm,
        'finish': finish,
        'allow_turn': allow_turn,
        'price_cents': price_cents,

        **outcome,
    }
    save(conn, reference, observed + 1, 0, source, observed or None, record)
    return dict(current(conn, reference))


def save(conn, reference, revision, withdrawn, source, prior, record):
    conn.execute(
        "INSERT INTO frames_revisions (ref, revision, withdrawn, source, prior, sku, visible_width_mm, visible_height_mm, bed_width_mm, bed_height_mm, finish, allow_turn, price_cents, rebate_width_mm, rebate_height_mm, sku_mark) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (reference, revision, withdrawn, source, prior, *(record[k] for k in (
            'sku',
            'visible_width_mm',
            'visible_height_mm',
            'bed_width_mm',
            'bed_height_mm',
            'finish',
            'allow_turn',
            'price_cents',
            'rebate_width_mm',
            'rebate_height_mm',
            'sku_mark',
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
        "SELECT * FROM frames_revisions WHERE ref=? AND revision<? ORDER BY revision DESC LIMIT ?",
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
        "SELECT ref FROM frames_current WHERE ref>? AND withdrawn=0 ORDER BY ref",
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
