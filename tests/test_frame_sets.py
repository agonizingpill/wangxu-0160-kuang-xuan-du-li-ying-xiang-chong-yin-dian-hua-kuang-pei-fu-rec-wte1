"""四联照套框：箱级库存、逐只占用、货位腾退、报损补框与性能契约。"""
import time

from domain import frame_sets, frames as frames_module
from domain import frame_room
from runtime.errors import BusinessError
from tests.support import BusinessCase


class FrameSetTests(BusinessCase):
    kind = "stock"  # 复用 BusinessCase 的 fixture 装载；本套件不依赖该 payload

    def setUp(self):
        super().setUp()
        self.profile = frames_module.read_live(self.conn, "profile-timber")
        context = frame_room.state(self.conn, "fit-coast")
        spec, zone, paper = context
        self.versions = [spec["revision"], zone["revision"], paper["revision"], self.profile["revision"]]

    def hold(self, request="order-1", fitting="fit-coast"):
        return frame_sets.hold_set(self.conn, {
            "fitting": fitting,
            "profile": self.profile["ref"],
            "request": request,
            "revisions": self.versions,
        }, "operator")

    # -- 铺底库存：柜台一箱四只，库房一箱一只，合计 65 套 -----------------

    def test_seed_lays_out_counter_and_warehouse_inventory(self):
        totals = frame_sets.available_sets(self.conn)
        self.assertEqual(totals, {"profile-timber": 65})
        counter = self.conn.execute(
            "SELECT COUNT(*) c FROM frame_boxes WHERE zone='counter'"
        ).fetchone()["c"]
        warehouse = self.conn.execute(
            "SELECT COUNT(*) c FROM frame_boxes WHERE zone='warehouse'"
        ).fetchone()["c"]
        self.assertEqual((counter, warehouse), (1, 256))
        units = self.conn.execute("SELECT COUNT(*) c FROM frame_units").fetchone()["c"]
        self.assertEqual(units, 260)
        self.assertTrue(self.conn.execute(
            "SELECT sealed FROM frame_boxes WHERE ref='box-counter-01'").fetchone()["sealed"])

    def test_recommend_reports_sixty_five_orderable_sets(self):
        result = frame_sets.recommend(
            self.conn, {"fitting": "fit-coast", "finish": "oak"}, "viewer")
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["frames_per_set"], 4)
        self.assertEqual(result["total_orderable_sets"], 65)
        only = result["sets"][0]
        self.assertEqual(only["free_counter_units"], 4)
        self.assertEqual(only["free_warehouse_units"], 256)

    # -- 订一套：四只框各从哪箱拿，柜台整箱优先 ---------------------------

    def test_first_order_takes_the_sealed_counter_box_unit_by_unit(self):
        receipt = self.hold()
        self.assertEqual(len(receipt["frames"]), 4)
        self.assertEqual({frame["box"] for frame in receipt["frames"]}, {"box-counter-01"})
        self.assertEqual([frame["zone"] for frame in receipt["frames"]], ["counter"] * 4)
        self.assertEqual([frame["serial"] for frame in receipt["frames"]],
                         [f"box-counter-01-u{n}" for n in range(1, 5)])
        # 整箱已拆封
        self.assertFalse(self.conn.execute(
            "SELECT sealed FROM frame_boxes WHERE ref='box-counter-01'").fetchone()["sealed"])
        self.assertEqual(frame_sets.available_sets(self.conn), {"profile-timber": 64})

    def test_second_order_opens_four_distinct_warehouse_bins(self):
        self.hold("order-1")
        receipt = self.hold("order-2")
        boxes = [frame["box"] for frame in receipt["frames"]]
        self.assertEqual(len(set(boxes)), 4)
        self.assertTrue(all(box.startswith("box-warehouse-") for box in boxes))
        # 取库房散框腾出四个货位
        self.assertEqual(receipt["freed_warehouse_bins"], 4)
        for box in boxes:
            state = frame_sets.box_state(self.conn, box)
            self.assertEqual([u["status"] for u in state["units"]], ["held"])

    def test_retry_with_same_request_key_does_not_double_reserve(self):
        first = self.hold("order-1")
        second = self.hold("order-1")
        self.assertEqual(first["ticket"], second["ticket"])
        held = self.conn.execute(
            "SELECT COUNT(*) c FROM frame_units WHERE status='held'").fetchone()["c"]
        self.assertEqual(held, 4)
        open_holds = self.conn.execute(
            "SELECT COUNT(*) c FROM frame_unit_holds WHERE canceled=0").fetchone()["c"]
        self.assertEqual(open_holds, 1)

    def test_stale_revision_vector_is_rejected(self):
        stale = self.versions[:-1] + [self.versions[-1] + 9]
        with self.assertRaises(BusinessError) as failure:
            frame_sets.hold_set(self.conn, {
                "fitting": "fit-coast", "profile": self.profile["ref"],
                "request": "stale", "revisions": stale}, "operator")
        self.assertEqual(failure.exception.code, "stale_fitting")
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) c FROM frame_units WHERE status='held'").fetchone()["c"], 0)

    def test_release_is_idempotent_and_returns_frames(self):
        receipt = self.hold()
        first = frame_sets.release(self.conn, {"ticket": receipt["ticket"]}, "operator")
        second = frame_sets.release(self.conn, {"ticket": receipt["ticket"]}, "operator")
        self.assertEqual((first["status"], second["status"]), ("released", "not_open"))
        self.assertEqual(frame_sets.available_sets(self.conn), {"profile-timber": 65})
        self.assertEqual(frame_sets.inspect_hold(
            self.conn, {"ticket": receipt["ticket"]}, "viewer")["status"], "unavailable")

    # -- 晚到报损：原箱少一只、换箱补一只、重试不重复占框 ------------------

    def test_late_damage_report_traces_original_box_and_replacement(self):
        self.hold("order-1")  # 柜台箱取空
        receipt = self.hold("order-2")  # 库房 001-004
        victim = receipt["frames"][0]
        report = frame_sets.report_damage(self.conn, {
            "ref": "dmg-001", "serial": victim["serial"], "reason": "槽口开裂"}, "operator")
        self.assertEqual(report["damaged_serial"], victim["serial"])
        self.assertEqual(report["original_box"], victim["box"])
        self.assertNotEqual(report["replacement_box"], victim["box"])
        self.assertTrue(report["replacement_box"].startswith("box-warehouse-"))
        # 原箱留下受损个体，状态 damaged
        original = frame_sets.box_state(self.conn, victim["box"])
        self.assertEqual([u["status"] for u in original["units"]], ["damaged"])
        # 原单复核时位置 1 已换成补框
        inspected = frame_sets.inspect_hold(
            self.conn, {"ticket": receipt["ticket"]}, "viewer")
        current = {frame["position"]: frame["serial"] for frame in inspected["frames"]}
        self.assertEqual(current[1], report["replacement_serial"])
        self.assertNotIn(victim["serial"], current.values())
        # 又多腾一个货位（005 被取走）
        self.assertEqual(report["freed_warehouse_bins"], 5)

    def test_damage_retry_replays_without_taking_another_frame(self):
        receipt = self.hold("order-1")
        victim = receipt["frames"][0]
        first = frame_sets.report_damage(self.conn, {
            "ref": "dmg-002", "serial": victim["serial"], "reason": "玻璃碎裂"}, "operator")
        held_before = self.conn.execute(
            "SELECT COUNT(*) c FROM frame_units WHERE status='held'").fetchone()["c"]
        second = frame_sets.report_damage(self.conn, {
            "ref": "dmg-002", "serial": victim["serial"], "reason": "玻璃碎裂"}, "operator")
        held_after = self.conn.execute(
            "SELECT COUNT(*) c FROM frame_units WHERE status='held'").fetchone()["c"]
        self.assertEqual(second["replacement_serial"], first["replacement_serial"])
        self.assertEqual(second["replacement_box"], first["replacement_box"])
        self.assertEqual(held_before, held_after)
        revisions = self.conn.execute(
            "SELECT COUNT(*) c FROM damage_reports_revisions WHERE ref='dmg-002'").fetchone()["c"]
        self.assertEqual(revisions, 1)

    def test_damage_requires_a_held_frame(self):
        serial = self.conn.execute(
            "SELECT serial FROM frame_units WHERE box_ref='box-warehouse-010'").fetchone()["serial"]
        with self.assertRaises(BusinessError) as failure:
            frame_sets.report_damage(self.conn, {
                "ref": "dmg-bad", "serial": serial, "reason": "x"}, "operator")
        self.assertEqual(failure.exception.code, "domain_rejection")

    def test_damage_reference_cannot_be_silently_reused_for_another_frame(self):
        receipt = self.hold("order-1")
        frame_sets.report_damage(self.conn, {
            "ref": "dmg-shared", "serial": receipt["frames"][0]["serial"],
            "reason": "first"}, "operator")
        with self.assertRaises(BusinessError) as failure:
            frame_sets.report_damage(self.conn, {
                "ref": "dmg-shared", "serial": receipt["frames"][1]["serial"],
                "reason": "second"}, "operator")
        self.assertEqual(failure.exception.code, "hold_conflict")

    def test_damage_revision_chain_inspect_history_and_withdraw(self):
        receipt = self.hold("order-1")
        frame_sets.report_damage(self.conn, {
            "ref": "dmg-003", "serial": receipt["frames"][0]["serial"],
            "reason": "x"}, "operator")
        inspected = frame_sets.inspect_damage(self.conn, {"ref": "dmg-003"}, "viewer")
        self.assertEqual(inspected["status"], "current")
        self.assertEqual(inspected["revision"], 1)
        history = frame_sets.history_damage(
            self.conn, {"ref": "dmg-003"}, "operator")
        self.assertEqual([row["revision"] for row in history["revisions"]], [1])
        withdrawn = frame_sets.withdraw_damage(self.conn, {
            "ref": "dmg-003", "expected_revision": 1, "reason": "误报"}, "admin")
        self.assertEqual(withdrawn["status"], "withdrawn")
        self.assertEqual(frame_sets.list_damage(self.conn, {}, "viewer")["entries"], [])

    # -- 性能：拆箱后连查 40 次，至少 38 次不超过 3 毫秒 -------------------

    def test_recommend_is_fast_across_forty_repeated_calls(self):
        self.hold("order-1")  # 柜台整箱已拆
        body = {"fitting": "fit-coast", "finish": "oak"}
        durations = []
        for _ in range(40):
            start = time.perf_counter()
            frame_sets.recommend(self.conn, body, "viewer")
            durations.append((time.perf_counter() - start) * 1000.0)
        within = sum(duration <= 3.0 for duration in durations)
        self.assertGreaterEqual(
            within, 38, f"only {within}/40 calls within 3ms; max={max(durations):.2f}ms")

    # -- 库存耗尽保护 ------------------------------------------------------

    def test_hold_fails_when_fewer_than_four_frames_remain(self):
        # 订满 65 套后再订应报库存不足
        for index in range(65):
            self.hold(f"bulk-{index}")
        self.assertEqual(frame_sets.available_sets(self.conn).get("profile-timber", 0), 0)
        with self.assertRaises(BusinessError) as failure:
            self.hold("one-too-many")
        self.assertEqual(failure.exception.code, "stock_shortage")
