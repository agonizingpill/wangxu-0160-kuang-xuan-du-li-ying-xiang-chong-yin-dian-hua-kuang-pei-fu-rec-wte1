"""实际冲印成品 · 框选 · 独立影像冲印店画框配幅推荐。"""

from domain.contract import require_text, require_int

from runtime.errors import BusinessError


def derive(conn, order_ref, actual_width_mm, actual_height_mm, coated_surface, measure_station):
    if coated_surface not in {'lustre','matte','gloss','curing','reprint'} or len(measure_station)<3:
        raise BusinessError('The finished print needs a recognised surface and measurement station',code='domain_rejection')
    direction = 'square' if actual_width_mm==actual_height_mm else 'portrait' if actual_width_mm<actual_height_mm else 'landscape'
    return {'orientation':direction,'area_sq_mm':actual_width_mm*actual_height_mm}


def current(conn, reference):
    return conn.execute(
        "SELECT * FROM print_runs_current WHERE ref=?",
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
    order_ref = require_text(body, 'order_ref')
    actual_width_mm = require_int(body, 'actual_width_mm', 10, 2000)
    actual_height_mm = require_int(body, 'actual_height_mm', 10, 2000)
    coated_surface = require_text(body, 'coated_surface')
    measure_station = require_text(body, 'measure_station')

    outcome = derive(conn, order_ref, actual_width_mm, actual_height_mm, coated_surface, measure_station)
    record = {
        'order_ref': order_ref,
        'actual_width_mm': actual_width_mm,
        'actual_height_mm': actual_height_mm,
        'coated_surface': coated_surface,
        'measure_station': measure_station,

        **outcome,
    }
    save(conn, reference, observed + 1, 0, source, observed or None, record)
    return dict(current(conn, reference))


def save(conn, reference, revision, withdrawn, source, prior, record):
    conn.execute(
        "INSERT INTO print_runs_revisions (ref, revision, withdrawn, source, prior, order_ref, actual_width_mm, actual_height_mm, coated_surface, measure_station, orientation, area_sq_mm) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (reference, revision, withdrawn, source, prior, *(record[k] for k in (
            'order_ref',
            'actual_width_mm',
            'actual_height_mm',
            'coated_surface',
            'measure_station',
            'orientation',
            'area_sq_mm',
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
        "SELECT * FROM print_runs_revisions WHERE ref=? AND revision<? ORDER BY revision DESC LIMIT ?",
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
        "SELECT ref FROM print_runs_current WHERE ref>? AND withdrawn=0 ORDER BY ref",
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
