"""Install stable fixtures and replay the actual command handlers."""
import json
from pathlib import Path

from domain import print_runs, protect_zones, frames, stock, briefs
from domain import frame_room
from runtime.errors import BusinessError

DATA = Path(__file__).resolve().parents[1] / "fixtures" / "desk.json"
MODULES = {
    'print_runs': print_runs,
    'protect_zones': protect_zones,
    'frames': frames,
    'stock': stock,
    'briefs': briefs,
}


def samples():
    return json.loads(DATA.read_text(encoding="utf-8"))


def seed(conn):
    source = samples()
    for key, module in MODULES.items():
        record = source[key]
        if module.current(conn, record["ref"]) is None:
            module.apply(conn, record, "operator")
    return {"examples": len(source), "desk": 'fit-coast'}


def demo(conn):
    source = samples()
    target = source['briefs']["ref"]
    online = frame_room.list_fits(conn, {'fitting': 'fit-coast', 'finish': 'oak'}, 'viewer')
    clean = briefs.inspect(conn, {"ref": target}, "viewer")
    changed = {**source['briefs'], **{'margin_mm': 40}, "ref": "correction-example"}
    try:
        briefs.apply(conn, changed, "operator")
    except BusinessError as error:
        dirty = error.payload()
    else:
        raise RuntimeError("Dirty example unexpectedly accepted")
    reference = source['print_runs']["ref"]
    stop = print_runs.withdraw(conn, {"ref": reference, "expected_revision": 1, "reason": "source change"}, "admin")
    now = briefs.inspect(conn, {"ref": target}, "viewer")
    return {"online": online, "result": clean, "dirty": dirty, "source_revision": stop, "current_view": now}
