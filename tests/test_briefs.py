"""Business and revision contract for 客订配幅留边确认."""
from domain import briefs
from runtime.errors import BusinessError
from tests.support import BusinessCase


class BriefsTests(BusinessCase):
    kind = 'briefs'

    def test_seeded_record_applies_domain_rules(self):
        row = briefs.inspect(self.conn, {"ref": self.payload["ref"]}, "viewer")
        self.assertEqual(row["status"], "current")
        self.assertEqual(row["revision"], 1)
        for field, expected in {'required_opening_width': 150, 'required_opening_height': 205}.items():
            self.assertEqual(row[field], expected, field)

    def test_dirty_input_domain_branch(self):
        with self.assertRaises(BusinessError) as failure:
            briefs.apply(self.conn, {**self.payload, **{'margin_mm': 40}, "ref": "dirty"}, "operator")
        self.assertEqual(failure.exception.code, "domain_rejection")
        self.assertIsNone(briefs.current(self.conn, "dirty"))

    def test_rejects_field_of_wrong_type(self):
        payload = {**self.payload, "ref": "wrong-type", 'margin_mm': None}
        with self.assertRaises(BusinessError) as failure:
            briefs.apply(self.conn, payload, "operator")
        self.assertEqual(failure.exception.status, 400)
        self.assertIsNone(briefs.current(self.conn, "wrong-type"))

    def test_stale_editor_does_not_replace_current_revision(self):
        with self.assertRaises(BusinessError) as failure:
            briefs.apply(self.conn, self.payload, "operator")
        self.assertEqual(failure.exception.code, "stale_revision")
        self.assertEqual(briefs.current(self.conn, self.payload["ref"])["revision"], 1)

    def test_revision_chain_retains_source_and_paginates(self):
        ref = self.payload["ref"]
        row = briefs.apply(self.conn, {**self.payload, "expected_revision": 1, "source": "proof review"}, "operator")
        self.assertEqual((row["revision"], row["prior"], row["source"]), (2, 1, "proof review"))
        history = briefs.history(self.conn, {"ref": ref, "before_revision": 2, "limit": 1}, "operator")
        self.assertEqual([previous["revision"] for previous in history["revisions"]], [1])
        entries = briefs.available(self.conn, {"limit": 1}, "viewer")
        self.assertEqual(entries["after"], ref)
        self.assertFalse(briefs.available(self.conn, {"after": ref}, "viewer")["entries"])

    def test_withdrawal_closes_reference_and_erases_public_fields(self):
        ref = self.payload["ref"]
        result = briefs.withdraw(self.conn, {"ref": ref, "expected_revision": 1, "reason": "source withdrawn"}, "admin")
        self.assertEqual(result["revision"], 2)
        self.assertEqual(briefs.inspect(self.conn, {"ref": ref}, "viewer")["status"], "unavailable")
        self.assertEqual(briefs.available(self.conn, {}, "viewer")["entries"], [])
        with self.assertRaises(BusinessError) as failure:
            briefs.apply(self.conn, {**self.payload, "expected_revision": 2}, "operator")
        self.assertEqual(failure.exception.code, "withdrawn")

    def test_stale_parent_hides_derived_record(self):
        from domain import protect_zones
        reference = self.payload['protect_zones']
        protect_zones.withdraw(self.conn, {"ref": reference, "expected_revision": 1, "reason": "field correction"}, "admin")
        inspected = briefs.inspect(self.conn, {"ref": self.payload["ref"]}, "viewer")
        self.assertEqual(inspected, {"ref": self.payload["ref"], "revision": 1, "status": "unavailable"})
        self.assertEqual(briefs.available(self.conn, {}, "viewer")["entries"], [])

    def test_live_domain_outcome(self):
        from domain import frame_room

        result = frame_room.list_fits(self.conn, {'fitting': 'fit-coast', 'finish': 'oak'}, "viewer")
        for field, expected in {'status': 'available', 'paper_mm': [200, 300], 'protected_rect_mm': [30, 60, 170, 255]}.items():
            self.assertEqual(result[field], expected, field)

    def test_live_dirty_request(self):
        from domain import frame_room

        result = frame_room.list_fits(self.conn, {'fitting': 'fit-coast', 'finish': 'silver'}, "viewer")
        for field, expected in {'status': 'no_fit', 'fits': []}.items():
            self.assertEqual(result[field], expected, field)

    def test_source_change_for_live_command(self):
        from domain import frame_room
        from domain.seed import MODULES, samples

        first_name = next(iter(MODULES))
        source = MODULES[first_name]
        reference = samples()[first_name]["ref"]
        source.withdraw(self.conn, {"ref": reference, "expected_revision": 1, "reason": "retracted"}, "admin")
        result = frame_room.list_fits(self.conn, {'fitting': 'fit-coast', 'finish': 'oak'}, "viewer")
        self.assertNotEqual(result, {'status': 'available', 'paper_mm': [200, 300], 'protected_rect_mm': [30, 60, 170, 255]})
        self.assertNotEqual(result['status'], 'available')

    def test_integer_fit_preserves_protected_zone_and_distinguishes_hidden_trim(self):
        from domain.frame_room import list_fits
        result, = list_fits(self.conn,{'fitting':'fit-coast'},'viewer')['fits']
        x,y = result['layout']['x'],result['layout']['y']
        self.assertEqual((x['trim_before'],x['trim_after'],x['keep_start'],x['keep_end']),(1,1,4,196))
        self.assertEqual((y['trim_before'],y['trim_after'],y['keep_start'],y['keep_end']),(4,4,9,291))
        self.assertEqual(result['layout']['visible_loss_bp'],976)
        self.assertEqual(result['layout']['rotation_degrees'],0)

    def test_zone_shift_can_move_crop_and_asymmetric_mat_limit_is_enforced(self):
        from domain.frame_room import axis
        cut=axis(201,151,165,140,185,3,10)
        self.assertEqual((cut.keep_start,cut.keep_end),(37,188))
        self.assertIsNone(axis(201,220,240,25,170,5,9))
        exactly=axis(201,220,240,25,170,5,10)
        self.assertEqual((exactly.mat_before,exactly.mat_after),(9,10))

    def test_rotation_is_used_only_if_both_parties_allow_it(self):
        from domain.frame_room import fit, state
        from domain import frames
        params,zone,paper=state(self.conn,'fit-coast')
        row=frames.read_live(self.conn,'profile-timber')
        wide={**row,'visible_width_mm':282,'visible_height_mm':192,'bed_width_mm':292,'bed_height_mm':198}
        self.assertEqual(fit(paper,zone,params,wide).rotation,90)
        self.assertIsNone(fit(paper,zone,{**params,'allow_rotation':0},wide))

    def test_holds_compete_for_live_stock_then_cancel_releases_it(self):
        from domain import frame_room
        item,=frame_room.list_fits(self.conn,{'fitting':'fit-coast'},'viewer')['fits']
        payload={'request':'right-wall','fitting':'fit-coast','lot':item['lot'],'revisions':item['revisions']}
        active=frame_room.issue(self.conn,payload,'operator')
        self.assertEqual(frame_room.issue(self.conn,payload,'operator'),active)
        second=frame_room.issue(self.conn,{**payload,'request':'another-wall'},'operator')
        with self.assertRaises(BusinessError) as error:
            frame_room.issue(self.conn,{**payload,'request':'third-wall'},'operator')
        self.assertEqual(error.exception.code,'stock_shortage')
        self.assertEqual(frame_room.release(self.conn,{'ticket':second['ticket']},'operator')['status'],'released')
        self.assertNotEqual(frame_room.issue(self.conn,{**payload,'request':'third-wall'},'operator')['ticket'],active['ticket'])

    def test_frame_dimension_revision_recomputes_trim_and_invalidates_hold(self):
        from domain import frame_room, frames
        from domain.seed import samples
        item,=frame_room.list_fits(self.conn,{'fitting':'fit-coast'},'viewer')['fits']
        held=frame_room.issue(self.conn,{'request':'right-wall','fitting':'fit-coast','lot':item['lot'],
                                        'revisions':item['revisions']},'operator')
        frames.apply(self.conn,{**samples()['frames'],'expected_revision':1,'visible_width_mm':186},'admin')
        self.assertEqual(frame_room.inspect_hold(self.conn,{'ticket':held['ticket']},'viewer')['status'],'needs_requote')
        new,=frame_room.list_fits(self.conn,{'fitting':'fit-coast'},'viewer')['fits']
        self.assertEqual(new['revisions'],[1,1,1,2,1])
        self.assertEqual(new['remaining'],2)
        self.assertGreater(new['layout']['visible_loss_bp'],item['layout']['visible_loss_bp'])

    def test_print_revision_requires_fresh_region_and_fitting_before_recalculation(self):
        from domain import frame_room, print_runs, protect_zones
        from domain.seed import samples
        source=samples()
        print_runs.apply(self.conn,{**source['print_runs'],'expected_revision':1,'actual_width_mm':202},'operator')
        self.assertEqual(frame_room.list_fits(self.conn,{'fitting':'fit-coast'},'viewer')['status'],'needs_review')
        protect_zones.apply(self.conn,{**source['protect_zones'],'expected_revision':1},'operator')
        briefs.apply(self.conn,{**source['briefs'],'expected_revision':1},'operator')
        new=frame_room.list_fits(self.conn,{'fitting':'fit-coast'},'viewer')
        self.assertEqual(new['paper_mm'],[202,300])
        self.assertEqual(new['fits'][0]['revisions'][:3],[2,2,2])

    def test_count_revision_releases_old_holds_and_never_uses_negative_stock(self):
        from domain import frame_room, stock
        from domain.seed import samples
        command = {'fitting':'fit-coast'}
        offer, = frame_room.list_fits(self.conn, command, 'viewer')['fits']
        payload = {**command,'lot':offer['lot'],'revisions':offer['revisions'],'request':'before-stocktake'}
        held = frame_room.issue(self.conn,payload,'operator')
        fixture = samples()['stock']
        stock.apply(self.conn,{**fixture,'expected_revision':1,'counted':1,'damaged':0},'operator')
        self.assertEqual(frame_room.inspect_hold(self.conn,{'ticket':held['ticket']},'viewer')['status'],'needs_requote')
        revised, = frame_room.list_fits(self.conn,command,'viewer')['fits']
        self.assertEqual((revised['remaining'],revised['revisions'][-1]), (1,2))
        stock.apply(self.conn,{**fixture,'expected_revision':2,'on_sale':False},'operator')
        self.assertEqual(frame_room.list_fits(self.conn,command,'viewer')['status'],'no_fit')
