"""客订配幅留边确认 · 框选 · 独立影像冲印店画框配幅推荐。"""

from domain.contract import require_text, require_int, require_bool
from domain import protect_zones as protect_zones_module
from runtime.errors import BusinessError


def derive(conn, margin_mm, mat_limit_mm, crop_limit_bp, copies, allow_rotation, protect_zones):
    width=protect_zones['zone_width_mm']+2*margin_mm
    height=protect_zones['zone_height_mm']+2*margin_mm
    dims=conn.execute('SELECT actual_width_mm,actual_height_mm FROM print_runs_current WHERE ref=?',(protect_zones['print_runs_ref'],)).fetchone()
    if width>dims['actual_width_mm'] or height>dims['actual_height_mm']:
        raise BusinessError('Requested reserve margin exceeds the measured print',code='domain_rejection')
    return {'required_opening_width':width,'required_opening_height':height}


def current(conn, reference):
    return conn.execute(
        "SELECT * FROM briefs_current WHERE ref=?",
        (reference,),
    ).fetchone()


def read_live(conn, reference):
    row = current(conn, reference)
    if row is None or row["withdrawn"]:
        return None
    protect_zones = protect_zones_module.read_live(conn, row["protect_zones_ref"])
    if protect_zones is None or protect_zones["revision"] != row["protect_zones_revision"]:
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
    margin_mm = require_int(body, 'margin_mm', 0, 300)
    mat_limit_mm = require_int(body, 'mat_limit_mm', 0, 300)
    crop_limit_bp = require_int(body, 'crop_limit_bp', 0, 10000)
    copies = require_int(body, 'copies', 1, 100)
    allow_rotation = require_bool(body, 'allow_rotation')
    protect_zones = protect_zones_module.read_live(conn, require_text(body, 'protect_zones', limit=80))
    if protect_zones is None:
        raise BusinessError("Unavailable protect_zones reference", code="stale_reference")
    outcome = derive(conn, margin_mm, mat_limit_mm, crop_limit_bp, copies, allow_rotation, protect_zones)
    record = {
        'margin_mm': margin_mm,
        'mat_limit_mm': mat_limit_mm,
        'crop_limit_bp': crop_limit_bp,
        'copies': copies,
        'allow_rotation': allow_rotation,
        'protect_zones_ref': protect_zones["ref"],
        'protect_zones_revision': protect_zones["revision"],
        **outcome,
    }
    save(conn, reference, observed + 1, 0, source, observed or None, record)
    return dict(current(conn, reference))


def save(conn, reference, revision, withdrawn, source, prior, record):
    conn.execute(
        "INSERT INTO briefs_revisions (ref, revision, withdrawn, source, prior, margin_mm, mat_limit_mm, crop_limit_bp, copies, allow_rotation, required_opening_width, required_opening_height, protect_zones_ref, protect_zones_revision) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (reference, revision, withdrawn, source, prior, *(record[k] for k in (
            'margin_mm',
            'mat_limit_mm',
            'crop_limit_bp',
            'copies',
            'allow_rotation',
            'required_opening_width',
            'required_opening_height',
            'protect_zones_ref',
            'protect_zones_revision',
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
        "SELECT * FROM briefs_revisions WHERE ref=? AND revision<? ORDER BY revision DESC LIMIT ?",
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
        "SELECT ref FROM briefs_current WHERE ref>? AND withdrawn=0 ORDER BY ref",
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
