"""Install stable fixtures and replay the actual command handlers."""
import json
from pathlib import Path

from domain import print_runs, protect_zones, frames, stock, briefs
from domain import frame_room, frame_sets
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
    inventory = frame_sets.seed_inventory(conn)
    return {"examples": len(source), "desk": "fit-coast", "inventory": inventory}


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

    # 四联照套框：65 套可订，柜台整箱优先，报损补框可凭原单追溯。
    quad = frame_sets.recommend(conn, {"fitting": "fit-coast", "finish": "oak"}, "viewer")
    first = frame_sets.hold_set(conn, {
        "fitting": "fit-coast", "profile": "profile-timber",
        "request": "demo-order-1", "revisions": [1, 1, 1, 1]}, "operator")
    second = frame_sets.hold_set(conn, {
        "fitting": "fit-coast", "profile": "profile-timber",
        "request": "demo-order-2", "revisions": [1, 1, 1, 1]}, "operator")
    victim = second["frames"][0]["serial"]
    damage = frame_sets.report_damage(conn, {
        "ref": "demo-damage", "serial": victim, "reason": "demo crack"}, "operator")
    replaced = frame_sets.inspect_hold(conn, {"ticket": second["ticket"]}, "viewer")

    reference = source['print_runs']["ref"]
    stop = print_runs.withdraw(conn, {"ref": reference, "expected_revision": 1, "reason": "source change"}, "admin")
    now = briefs.inspect(conn, {"ref": target}, "viewer")
    return {"online": online, "result": clean, "dirty": dirty,
            "frame_sets": {"recommend": quad, "counter_set": first,
                           "warehouse_set": second, "damage": damage, "after_replace": replaced},
            "source_revision": stop, "current_view": now}
