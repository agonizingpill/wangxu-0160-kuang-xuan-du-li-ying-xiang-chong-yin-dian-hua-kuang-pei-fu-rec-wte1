"""Business and revision contract for 不可覆盖和裁除区域."""
from domain import protect_zones
from runtime.errors import BusinessError
from tests.support import BusinessCase


class ProtectZonesTests(BusinessCase):
    kind = 'protect_zones'

    def test_seeded_record_applies_domain_rules(self):
        row = protect_zones.inspect(self.conn, {"ref": self.payload["ref"]}, "viewer")
        self.assertEqual(row["status"], "current")
        self.assertEqual(row["revision"], 1)
        for field, expected in {'zone_width_mm': 140, 'zone_height_mm': 195}.items():
            self.assertEqual(row[field], expected, field)

    def test_dirty_input_domain_branch(self):
        with self.assertRaises(BusinessError) as failure:
            protect_zones.apply(self.conn, {**self.payload, **{'right_bp': 1200}, "ref": "dirty"}, "operator")
        self.assertEqual(failure.exception.code, "domain_rejection")
        self.assertIsNone(protect_zones.current(self.conn, "dirty"))

    def test_rejects_field_of_wrong_type(self):
        payload = {**self.payload, "ref": "wrong-type", 'left_bp': None}
        with self.assertRaises(BusinessError) as failure:
            protect_zones.apply(self.conn, payload, "operator")
        self.assertEqual(failure.exception.status, 400)
        self.assertIsNone(protect_zones.current(self.conn, "wrong-type"))

    def test_stale_editor_does_not_replace_current_revision(self):
        with self.assertRaises(BusinessError) as failure:
            protect_zones.apply(self.conn, self.payload, "operator")
        self.assertEqual(failure.exception.code, "stale_revision")
        self.assertEqual(protect_zones.current(self.conn, self.payload["ref"])["revision"], 1)

    def test_revision_chain_retains_source_and_paginates(self):
        ref = self.payload["ref"]
        row = protect_zones.apply(self.conn, {**self.payload, "expected_revision": 1, "source": "proof review"}, "operator")
        self.assertEqual((row["revision"], row["prior"], row["source"]), (2, 1, "proof review"))
        history = protect_zones.history(self.conn, {"ref": ref, "before_revision": 2, "limit": 1}, "operator")
        self.assertEqual([previous["revision"] for previous in history["revisions"]], [1])
        entries = protect_zones.available(self.conn, {"limit": 1}, "viewer")
        self.assertEqual(entries["after"], ref)
        self.assertFalse(protect_zones.available(self.conn, {"after": ref}, "viewer")["entries"])

    def test_withdrawal_closes_reference_and_erases_public_fields(self):
        ref = self.payload["ref"]
        result = protect_zones.withdraw(self.conn, {"ref": ref, "expected_revision": 1, "reason": "source withdrawn"}, "admin")
        self.assertEqual(result["revision"], 2)
        self.assertEqual(protect_zones.inspect(self.conn, {"ref": ref}, "viewer")["status"], "unavailable")
        self.assertEqual(protect_zones.available(self.conn, {}, "viewer")["entries"], [])
        with self.assertRaises(BusinessError) as failure:
            protect_zones.apply(self.conn, {**self.payload, "expected_revision": 2}, "operator")
        self.assertEqual(failure.exception.code, "withdrawn")

    def test_stale_parent_hides_derived_record(self):
        from domain import print_runs
        reference = self.payload['print_runs']
        print_runs.withdraw(self.conn, {"ref": reference, "expected_revision": 1, "reason": "field correction"}, "admin")
        inspected = protect_zones.inspect(self.conn, {"ref": self.payload["ref"]}, "viewer")
        self.assertEqual(inspected, {"ref": self.payload["ref"], "revision": 1, "status": "unavailable"})
        self.assertEqual(protect_zones.available(self.conn, {}, "viewer")["entries"], [])
