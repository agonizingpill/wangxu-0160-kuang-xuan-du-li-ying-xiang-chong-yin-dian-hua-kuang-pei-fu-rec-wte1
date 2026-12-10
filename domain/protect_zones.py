"""不可覆盖和裁除区域 · 框选 · 独立影像冲印店画框配幅推荐。"""

from domain.contract import require_text, require_int
from domain import print_runs as print_runs_module
from runtime.errors import BusinessError


def derive(conn, left_bp, top_bp, right_bp, bottom_bp, subject, print_runs):
    if not (left_bp<right_bp and top_bp<bottom_bp) or len(subject)<2:
        raise BusinessError('A subject region requires ordered and named photograph edges',code='domain_rejection')
    width, height = print_runs['actual_width_mm'], print_runs['actual_height_mm']
    measured_width = (right_bp*width+9999)//10000-left_bp*width//10000
    measured_height = (bottom_bp*height+9999)//10000-top_bp*height//10000
    return {'zone_width_mm':measured_width,'zone_height_mm':measured_height}


def current(conn, reference):
    return conn.execute(
        "SELECT * FROM protect_zones_current WHERE ref=?",
        (reference,),
    ).fetchone()


def read_live(conn, reference):
    row = current(conn, reference)
    if row is None or row["withdrawn"]:
        return None
    print_runs = print_runs_module.read_live(conn, row["print_runs_ref"])
    if print_runs is None or print_runs["revision"] != row["print_runs_revision"]:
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
    left_bp = require_int(body, 'left_bp', 0, 10000)
    top_bp = require_int(body, 'top_bp', 0, 10000)
    right_bp = require_int(body, 'right_bp', 0, 10000)
    bottom_bp = require_int(body, 'bottom_bp', 0, 10000)
    subject = require_text(body, 'subject')
    print_runs = print_runs_module.read_live(conn, require_text(body, 'print_runs', limit=80))
    if print_runs is None:
        raise BusinessError("Unavailable print_runs reference", code="stale_reference")
    outcome = derive(conn, left_bp, top_bp, right_bp, bottom_bp, subject, print_runs)
    record = {
        'left_bp': left_bp,
        'top_bp': top_bp,
        'right_bp': right_bp,
        'bottom_bp': bottom_bp,
        'subject': subject,
        'print_runs_ref': print_runs["ref"],
        'print_runs_revision': print_runs["revision"],
        **outcome,
    }
    save(conn, reference, observed + 1, 0, source, observed or None, record)
    return dict(current(conn, reference))


def save(conn, reference, revision, withdrawn, source, prior, record):
    conn.execute(
        "INSERT INTO protect_zones_revisions (ref, revision, withdrawn, source, prior, left_bp, top_bp, right_bp, bottom_bp, subject, zone_width_mm, zone_height_mm, print_runs_ref, print_runs_revision) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (reference, revision, withdrawn, source, prior, *(record[k] for k in (
            'left_bp',
            'top_bp',
            'right_bp',
            'bottom_bp',
            'subject',
            'zone_width_mm',
            'zone_height_mm',
            'print_runs_ref',
            'print_runs_revision',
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
        "SELECT * FROM protect_zones_revisions WHERE ref=? AND revision<? ORDER BY revision DESC LIMIT ?",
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
        "SELECT ref FROM protect_zones_current WHERE ref>? AND withdrawn=0 ORDER BY ref",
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
