"""Exercise the staged Vue bundle and the existing Flask write route without MySQL."""

from copy import deepcopy
from pathlib import Path
from threading import Thread
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlparse

from werkzeug.serving import make_server

from app import app
from routes import quality_check


JC = "0000008123"
ITEM = "Bearing housing"
PROCESS_NAMES = ["Drawing", "Raw Material", "Quality Check", "Store"]
ROOT = Path(__file__).resolve().parents[1]


def signed_in(role):
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(user_id=91, role=role, username="test-user", full_name="Test User")
    return client


class ExistingWipApiTests(unittest.TestCase):
    def setUp(self):
        self.connection = Mock()
        self.cursor = self.connection.cursor.return_value
        self.cursor.lastrowid = 1
        self.item = {"job_card_item_id": 4, "wip_status": "Drawing", "job_card_qty": 10}
        self.route = [dict(id=index, process_name=name, lead_days=3, in_time="2026-11-25")
                      for index, name in enumerate(PROCESS_NAMES, 1)]
        self.ledger = []
        self.replayed = False
        self.audit_failure = False
        self.sql = []
        self.cursor.execute.side_effect = self.execute
        for name, value in {
            "get_connection": self.connection, "_resolve_job_card_no": JC,
            "_has_column": True, "ensure_permission_tables": None,
            "seed_default_permissions": None, "_get_pending_c_child_gate_rows": [],
            "_child_c_gate_override_exists": False, "carry_stage_quantity_forward": None,
        }.items():
            mocked = patch.object(quality_check, name, return_value=value)
            mocked.start()
            self.addCleanup(mocked.stop)
        hook = patch("routes.dispatch_auto_approval.synchronize_after_process_completion", return_value=0)
        hook.start()
        self.addCleanup(hook.stop)

    def execute(self, sql, args=()):
        sql = " ".join(sql.split())
        self.sql.append((sql, args))
        self.cursor.fetchone.return_value = None
        self.cursor.fetchall.return_value = []
        if "ji.id AS job_card_item_id" in sql:
            self.cursor.fetchone.return_value = self.item
        elif "FROM job_card_process_days jpd LEFT JOIN process_default_days" in sql:
            self.cursor.fetchall.return_value = self.route
        elif "FROM job_card_stage_qty" in sql:
            self.cursor.fetchall.return_value = self.ledger
        elif "source_type='WIP_PARTIAL'" in sql and self.replayed:
            self.cursor.fetchone.return_value = {"id": 12}
        elif "COUNT(*) AS total_items" in sql:
            self.cursor.fetchone.return_value = {"total_items": 1, "completed_items": 0, "partial_items": 0}
        elif self.audit_failure and sql.startswith("INSERT INTO audit_trail"):
            raise quality_check.Error("Simulated audit write failure")

    def post(self, role="admin", **changes):
        payload = {"job_card_no": JC, "item_name": ITEM, "new_stage": "Raw Material",
                   "changed_by": "Test User", "actual_qty": "10", **changes}
        client = signed_in(role) if role else app.test_client()
        return client.post("/api/wip/update", json=payload)

    def test_full_move_commits_and_records_attribution(self):
        response = self.post()
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()["new_stage"], "Raw Material")
        self.assertTrue(any(sql.startswith("INSERT INTO audit_trail") and args ==
                            (JC, ITEM, "Drawing", "Raw Material", "Test User") for sql, args in self.sql))
        self.assertGreaterEqual(self.connection.commit.call_count, 2)
        self.connection.rollback.assert_not_called()

    def test_audit_failure_rolls_back_movement(self):
        self.audit_failure = True
        response = self.post()
        self.assertEqual(response.status_code, 500)
        self.assertIn("Simulated audit write failure", response.get_json()["error"])
        self.connection.rollback.assert_called_once()
        self.connection.commit.assert_called_once()

    def test_rejects_skipped_stage_and_unrouted_partial(self):
        self.assertEqual(self.post(new_stage="Quality Check").status_code, 400)
        self.assertEqual(self.post(actual_qty="4").status_code, 409)
        self.assertFalse(any(sql.startswith("UPDATE job_card_items") for sql, _ in self.sql))

    def test_read_only_and_supervisor_denials(self):
        self.assertEqual(self.post(role=None).status_code, 403)
        self.assertEqual(self.post(role="plant_head").status_code, 403)
        with patch.object(quality_check, "supervisor_has_process_access", return_value=False):
            self.assertEqual(self.post(role="supervisor").status_code, 403)
        with patch.object(quality_check, "supervisor_has_process_access", return_value=True), \
                patch.object(quality_check, "can_user_edit_field", return_value=False):
            response = self.post(role="supervisor")
            self.assertEqual(response.status_code, 403)
            self.assertIn("actual_qty", response.get_json()["error"])

    def test_partial_rejects_excess_and_replay_after_lock(self):
        self.ledger = [{"process_name": "Drawing", "qty_available": 4, "qty_hold": 0}]
        payload = {"pq_sfg_partial": True, "source_process": "Drawing", "pq_request_id": "123456"}
        self.assertIn("Only 4", self.post(actual_qty="5", **payload).get_json()["error"])
        self.replayed = True
        self.assertIn("already saved", self.post(actual_qty="3", **payload).get_json()["error"])
        self.assertTrue(any("FOR UPDATE" in sql for sql, _ in self.sql))

    def test_partial_commits_only_the_requested_balance(self):
        self.ledger = [{"process_name": "Drawing", "qty_available": 4, "qty_hold": 0}]
        with patch.object(quality_check, "move_stage_quantity", return_value={"pending_qty": 1}) as move:
            response = self.post(actual_qty="3", pq_sfg_partial=True, source_process="Drawing", pq_request_id="123456")
        result = response.get_json()
        self.assertEqual(response.status_code, 200, result)
        self.assertEqual((result["source_remaining"], result["target_available"]), (1, 3))
        self.assertEqual(move.call_args.kwargs["source_id"], 123456)
        self.assertEqual(move.call_args.kwargs["ok_qty"], 3)
        self.assertTrue(any(sql.startswith("INSERT INTO audit_trail") for sql, _ in self.sql))
        self.assertGreaterEqual(self.connection.commit.call_count, 2)


def item_fixture(id=4, name=ITEM, partial=False, subcontract=False):
    return dict(
        id=id, item_name=name, wip_status="Drawing", wip_process_index=0, job_card_qty=10,
        work_order_no="WO-8123", processes=PROCESS_NAMES,
        process_timeline=[dict(process_name=process, lead_days=3, lead_date=f"2026-12-{day:02}",
                               in_time="2026-12-01" if day == 1 else None,
                               status="In Progress" if day == 1 else "Pending",
                               stage_qty=6 if partial and day == 1 else 4 if partial and day == 2 else None,
                               is_subcontract=int(subcontract and day == 1))
                          for day, process in enumerate(PROCESS_NAMES, 1)],
    )


class VueBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import Error, expect, sync_playwright
        except ImportError as exc:
            raise unittest.SkipTest("Playwright is required for browser tests.") from exc

        if not (ROOT / ".local-build/frontend/traceability-vue/traceability.js").is_file():
            raise unittest.SkipTest("Build the staged traceability-vue assets first.")
        cls.expect = staticmethod(expect)
        helper = sync_playwright().start()
        cls.addClassCleanup(helper.stop)
        try:
            cls.browser = helper.chromium.launch(channel="msedge", headless=True)
        except Error:
            cls.browser = helper.chromium.launch(headless=True)
        cls.addClassCleanup(cls.browser.close)
        # Disable any MySQL connection even if an unanticipated Flask route is reached.
        for target, kwargs in [
            ("mysql.connector.connect", {"side_effect": AssertionError("MySQL is disabled for browser tests")}),
            ("db.get_connection", {"return_value": Mock()}),
        ]:
            mock = patch(target, **kwargs)
            mock.start()
            cls.addClassCleanup(mock.stop)
        config = patch.dict(app.config, {"JMS_PAGE3_VUE_LOCAL_BUILD": True})
        config.start()
        cls.addClassCleanup(config.stop)
        server = make_server("127.0.0.1", 0, app, threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.url = f"http://127.0.0.1:{server.server_port}"

    def load(self, role="admin", *, path="/page3-vue", mobile=False, dark=False, assigned=None, partial=False,
             subcontract=False, operator_cards=(), reject=None, child_block=False):
        viewport = {"width": 390, "height": 844} if mobile else {"width": 1440, "height": 980}
        context = self.browser.new_context(viewport=viewport)
        self.addCleanup(context.close)
        cookie = signed_in(role).get_cookie(app.config["SESSION_COOKIE_NAME"])
        context.add_cookies([{"name": cookie.key, "value": cookie.value, "url": self.url}])
        if dark:
            context.add_init_script("localStorage.setItem('jms_theme', 'dark');")
        self.items = [item_fixture(5, "First item"), item_fixture(partial=partial, subcontract=subcontract)]
        incoming = next((card for card in operator_cards if card.get("is_incoming")), None)
        if incoming:
            self.items[1]["processes"] = ["Drawing", incoming["incoming_for_process"], "Quality Check", "Store"]
            self.items[1]["process_timeline"][1]["process_name"] = incoming["incoming_for_process"]
        self.posts = []
        self.reads = 0
        self.errors = []
        child_override_saved = False
        page = context.new_page()
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.set_default_timeout(5000)

        def api(route):
            nonlocal child_override_saved
            req = route.request
            parts = urlparse(req.url)
            if parts.netloc != urlparse(self.url).netloc:
                return route.abort()
            endpoint = parts.path
            if endpoint.startswith("/api/quality_check/fetch/"):
                self.reads += 1
                data = {"success": True, "job_card": {"job_card_no": JC, "job_card_date": "2026-12-01", "work_order_no": "WO-8123"},
                        "items": deepcopy(self.items), "my_accessible_processes": assigned, "supervisors": []}
            elif endpoint == "/api/operator/job_cards":
                data = {"success": True, "job_cards": list(operator_cards), "assigned_processes": ["Drawing"]}
            elif endpoint.startswith("/api/audit_trail/"):
                data = {"success": True, "rows": []}
            elif endpoint == "/api/subcontractors":
                data = {"success": True, "subcontractors": [{"id": 1, "subcontractor_name": "Test Vendor"}]}
            elif endpoint == "/api/quality_check/child_c_gate/continue_anyway":
                self.posts.append((endpoint, req.post_data_json))
                child_override_saved = True
                data = {"success": True, "message": "Child override saved"}
            elif req.method == "POST" and endpoint in {"/api/wip/update", "/api/wip/subcontract", "/api/wip/subcontract_complete"}:
                posted = req.post_data_json
                self.posts.append((endpoint, posted))
                time.sleep(.25)
                if reject:
                    return route.fulfill(status=403, json={"success": False, "error": reject})
                if child_block and not child_override_saved:
                    return route.fulfill(status=400, json={"success": False, "error": "Child Job Card is incomplete",
                        "status": "CHILD_C_GATE_BLOCKED", "continue_anyway_allowed": True})
                selected = next(item for item in self.items if item["item_name"] == posted["item_name"])
                source_index = (selected["processes"].index(posted["source_process"])
                                if posted.get("pq_sfg_partial") else selected["wip_process_index"])
                target_index = source_index + 1
                source, target = (selected["process_timeline"][index] for index in (source_index, target_index))
                movement_date = f"2026-12-{target_index + 1:02}"
                target.update(in_time=movement_date, status="In Progress")
                if posted.get("pq_sfg_partial"):
                    source["stage_qty"] -= int(posted["actual_qty"])
                    target["stage_qty"] += int(posted["actual_qty"])
                else:
                    source.update(out_time=movement_date, status="On Time")
                    selected.update(wip_status=target["process_name"], wip_process_index=target_index)
                data = {"success": True, "message": "Saved test movement"}
            elif endpoint.startswith("/api/"):
                data = {"success": True, "can_start_upper": True, "blocking_count": 0, "all_rows": []}
            else:
                return route.continue_()
            return route.fulfill(json=data)

        page.route("**/*", api)
        response = page.goto(f"{self.url}{path}?jc={JC}", wait_until="domcontentloaded")
        self.assertEqual(response.status, 200)
        if path == "/page3-vue":
            self.expect(page.locator(".tr-mini-gantt")).to_be_visible()
            page.get_by_role("button", name="Item 2 Bearing housing").click()
            self.expect(page.locator(".tr-item-title")).to_have_text(ITEM)
        return page

    def open_stage(self, page, name="Drawing"):
        page.locator(".tr-gantt-label-row").filter(has_text=name).click()
        self.expect(page.locator(".tr-stage-drawer")).to_be_visible()

    def review(self, page):
        page.get_by_role("button", name="Review Advancement").click()
        return page.get_by_role("button", name="Confirm Advancement")

    def choose_view(self, page, name):
        page.locator(".tr-view-switch label").filter(has_text=name).click()
        self.expect(page.get_by_role("radio", name=name)).to_be_checked()

    def close_stage_drawer(self, page):
        drawer = page.locator(".tr-stage-drawer")
        drawer.get_by_role("button", name="Close").click()
        self.expect(drawer).to_be_hidden()

    def test_dual_view_preserves_search_selection_scroll_and_preference(self):
        page = self.load(mobile=True)
        scroller = page.locator(".tr-gantt-scroll")
        scroller.evaluate("el => el.scrollTo({left: 120, behavior: 'instant'})")
        self.assertEqual(scroller.evaluate("el => el.scrollLeft"), 120)
        search = page.get_by_placeholder("Enter Job Card No.")
        search.fill("draft search")
        initial_time = page.evaluate("performance.timeOrigin")
        initial_url = page.url
        self.choose_view(page, "Normal Pill View")
        self.expect(page.locator(".tr-pill-view")).to_be_visible()
        self.expect(page.locator(".tr-mini-gantt")).to_be_hidden()
        self.expect(page.locator(".tr-item-title")).to_have_text(ITEM)
        self.expect(page.get_by_text("WO-8123", exact=True)).to_be_visible()
        self.expect(search).to_have_value("draft search")
        self.assertEqual(page.url, initial_url)
        self.assertEqual(page.evaluate("performance.timeOrigin"), initial_time)
        self.assertEqual(self.reads, 1)

        self.choose_view(page, "Gantt Chart")
        self.expect(page.locator(".tr-pill-view")).to_have_count(0)
        self.expect(page.locator(".tr-mini-gantt")).to_be_visible()
        self.assertEqual(scroller.evaluate("el => el.scrollLeft"), 120)
        self.choose_view(page, "Normal Pill View")
        page.reload(wait_until="domcontentloaded")
        self.expect(page.get_by_role("radio", name="Normal Pill View")).to_be_checked()
        self.expect(page.locator(".tr-pill-view")).to_be_visible()
        self.expect(page.locator(".tr-mini-gantt")).to_be_hidden()
        self.assertFalse(self.errors)

    def test_pill_and_gantt_share_advancement_and_refresh_in_both_directions(self):
        page = self.load()
        self.choose_view(page, "Normal Pill View")
        pills = page.locator(".tr-pill-view")
        self.assertEqual(pills.locator(".tr-process-pill strong").all_text_contents(), PROCESS_NAMES)
        self.expect(pills.get_by_role("button", name="Raw Material, pending, next stage, view details")).to_be_visible()
        pills.get_by_role("button", name="Drawing, current stage, Advance Stage").click()
        self.expect(page.get_by_role("dialog", name="Advance Stage")).to_be_visible()
        self.assertEqual(self.posts, [])
        self.review(page).click()
        self.expect(pills.get_by_role("button", name="Drawing, completed, view details")).to_be_visible()
        self.expect(pills.get_by_role("button", name="Raw Material, current stage, Advance Stage")).to_be_visible()
        self.close_stage_drawer(page)

        self.choose_view(page, "Gantt Chart")
        self.expect(page.locator(".tr-gantt-label-row.state-current")).to_contain_text("Raw Material")
        self.open_stage(page, "Raw Material")
        page.get_by_role("button", name="Advance Stage").click()
        self.review(page).click()
        self.expect(page.locator(".tr-gantt-label-row.state-current")).to_contain_text("Quality Check")
        self.close_stage_drawer(page)

        self.choose_view(page, "Normal Pill View")
        self.expect(pills.get_by_role("button", name="Raw Material, completed, view details")).to_be_visible()
        self.expect(pills.get_by_role("button", name="Quality Check, current stage, Advance Stage")).to_be_visible()
        self.assertEqual([(endpoint, body["job_card_no"], body["item_name"], body["new_stage"], body["actual_qty"])
                          for endpoint, body in self.posts],
                         [("/api/wip/update", JC, ITEM, "Raw Material", "10"),
                          ("/api/wip/update", JC, ITEM, "Quality Check", "10")])
        self.assertEqual(self.reads, 3)
        self.assertFalse(self.errors)

    def test_pills_show_split_balances_and_respect_process_access_on_mobile_dark_mode(self):
        page = self.load("supervisor", mobile=True, dark=True, partial=True, assigned=["Raw Material"])
        self.choose_view(page, "Normal Pill View")
        self.expect(page.locator("html.jms-dark-theme")).to_have_count(1)
        pills = page.locator(".tr-pill-view")
        drawing = pills.get_by_role("button", name="Drawing, current stage, view details")
        raw_material = pills.get_by_role("button", name="Raw Material, current stage, Advance Stage")
        self.expect(drawing).to_contain_text("Qty: 6")
        self.expect(raw_material).to_contain_text("Qty: 4")
        self.expect(pills.get_by_role("button", name="Quality Check, pending, next stage, view details")).to_be_visible()
        self.assertTrue(pills.evaluate("el => el.scrollWidth === el.clientWidth"))
        drawing.click()
        self.expect(page.locator(".tr-stage-drawer")).to_be_visible()
        self.expect(page.get_by_role("dialog", name="Advance Stage")).to_have_count(0)
        self.close_stage_drawer(page)
        raw_material.click()
        dialog = page.get_by_role("dialog", name="Advance Stage")
        self.expect(dialog.get_by_label("Quantity to advance (4 available)")).to_be_visible()
        self.assertLessEqual(dialog.bounding_box()["width"], 390)
        self.assertFalse(self.errors)

    def test_pill_subcontract_completes_and_uses_dark_status_colors(self):
        page = self.load(dark=True, subcontract=True)
        self.choose_view(page, "Normal Pill View")
        pills = page.locator(".tr-pill-view")
        active = pills.get_by_role("button", name="Drawing, subcontract, Advance Stage")
        self.expect(active).to_have_css("background-color", "rgb(60, 45, 22)")
        active.click()
        self.review(page).click()
        completed = pills.get_by_role("button", name="Drawing, completed, view details")
        self.expect(completed).to_have_css("background-color", "rgb(20, 55, 40)")
        self.assertEqual([endpoint for endpoint, _ in self.posts], ["/api/wip/subcontract_complete"])

    def test_existing_page3_browser_workflow(self):
        page = self.load(path="/page3")
        page.locator(".proc-pill-v2[data-iidx='1'][data-process='Drawing']").click()
        self.expect(page.locator("#stage-modal")).to_be_visible()
        page.locator("#modal-confirm-btn").click()
        self.expect(page.locator("#confirm-stage-modal")).to_be_visible()
        page.locator("#csm-confirm-btn").click()
        self.expect(page.locator(".proc-pill-v2.pill-current[data-iidx='1'][data-process='Raw%20Material']")).to_be_visible()
        self.assertEqual(self.posts[0][1]["new_stage"], "Raw Material")
        self.assertEqual(self.posts[0][1]["actual_qty"], "10")
        self.assertFalse(self.errors)

    def test_vue_full_move_refreshes_gantt_and_ignores_double_submit(self):
        page = self.load()
        page.get_by_role("button", name="Center Current WIP").click()
        self.open_stage(page)
        self.expect(page.locator(".tr-stage-drawer")).to_contain_text("Next stage")
        page.get_by_role("button", name="Advance Stage").click()
        page.get_by_text("Stage change remark (optional)").locator("textarea").fill("Done in test")
        confirm = self.review(page)
        self.assertTrue(confirm.evaluate("async button => { button.click(); button.click(); await Promise.resolve(); return button.disabled; }"))
        self.expect(page.locator(".tr-wip-box")).to_contain_text("Raw Material")
        self.expect(page.locator(".tr-mini-gantt .tr-gantt-label-row").filter(has_text="Raw Material")).to_contain_text("Current Process")
        self.expect(page.locator(".tr-item-title")).to_have_text(ITEM)
        self.expect(page.locator(".erp-toast").filter(has_text="Saved test movement")).to_be_visible()
        self.assertEqual(self.posts, [("/api/wip/update", {"job_card_no": JC, "item_name": ITEM,
            "changed_by": "Test User", "new_stage": "Raw Material", "actual_qty": "10", "rejected_qty": 0,
            "rework_qty": 0, "rework_remarks": "", "stage_remark": "Done in test", "rm_hold_reason": None})])
        self.assertEqual(self.reads, 2)
        self.assertFalse(self.errors)

    def test_partial_source_quantity_and_backend_error_on_mobile(self):
        page = self.load("supervisor", mobile=True, dark=True, partial=True, assigned=["Drawing", "Raw Material"],
                         reject="You do not have rights to update actual_qty")
        self.expect(page.locator("html.jms-dark-theme")).to_have_count(1)
        self.open_stage(page)
        page.get_by_role("button", name="Advance Stage").click()
        dialog = page.get_by_role("dialog", name="Advance Stage")
        self.expect(dialog).to_be_visible()
        self.assertLessEqual(dialog.bounding_box()["width"], 390)
        dialog.get_by_label("Source route").select_option("Raw Material")
        quantity = dialog.get_by_label("Quantity to advance (4 available)")
        quantity.fill("5")
        self.review(page)
        self.expect(dialog.get_by_text("Enter a whole quantity between 1 and 4.")).to_be_visible()
        self.assertEqual(self.posts, [])
        quantity.fill("3")
        self.review(page).click()
        self.expect(dialog.get_by_text("You do not have rights to update actual_qty")).to_be_visible()
        posted = self.posts[0][1]
        self.assertEqual((posted["source_process"], posted["new_stage"], posted["actual_qty"]), ("Raw Material", "Quality Check", "3"))
        self.assertTrue(posted["pq_sfg_partial"])
        self.assertRegex(posted["pq_request_id"], r"^\d{1,18}$")
        self.assertFalse(self.errors)

    def test_partial_success_refreshes_balance_without_moving_current_wip(self):
        page = self.load(partial=True)
        self.open_stage(page)
        page.get_by_role("button", name="Advance Stage").click()
        page.get_by_label("Quantity to advance (6 available)").fill("3")
        self.review(page).click()
        advancement = page.locator(".tr-stage-drawer .tr-drawer-section").filter(has_text="Stage Advancement")
        self.expect(advancement.get_by_text("3", exact=True)).to_be_visible()
        self.expect(page.locator(".tr-wip-box")).to_contain_text("Drawing")
        self.assertEqual(self.reads, 2)

    def test_child_gate_requires_a_separate_explicit_override(self):
        page = self.load(child_block=True)
        self.open_stage(page)
        page.get_by_role("button", name="Advance Stage").click()
        self.review(page).click()
        dialog = page.get_by_role("dialog", name="Advance Stage")
        self.expect(dialog.get_by_text("Child Job Card is incomplete")).to_be_visible()
        dialog.get_by_label("Child Job Card override reason").fill("Approved for the isolated fixture")
        dialog.get_by_role("button", name="Continue Anyway").click()
        self.expect(dialog).to_have_count(0)
        self.expect(page.locator(".tr-wip-box")).to_contain_text("Drawing")
        self.assertEqual([endpoint for endpoint, _ in self.posts], ["/api/wip/update", "/api/quality_check/child_c_gate/continue_anyway"])
        self.assertEqual(self.posts[-1][1]["override_reason"], "Approved for the isolated fixture")

    def test_subcontract_start_and_complete(self):
        for active in (False, True):
            with self.subTest(active=active):
                page = self.load(subcontract=active)
                self.open_stage(page)
                page.get_by_role("button", name="Advance Stage").click()
                if not active:
                    page.get_by_label("Send next stage to subcontracting").check()
                    page.get_by_label("Subcontractor").fill("Test Vendor")
                    self.expect(page.get_by_label("Lead days")).to_have_value("3")
                self.review(page).click()
                self.expect(page.locator(".tr-wip-box")).to_contain_text("Raw Material")
                endpoint, payload = self.posts[0]
                self.assertEqual(endpoint, "/api/wip/subcontract_complete" if active else "/api/wip/subcontract")
                self.assertEqual(payload["process"], "Drawing" if active else "Raw Material")

    def test_subcontract_completion_stops_if_source_changed(self):
        page = self.load(subcontract=True)
        self.open_stage(page)
        page.get_by_role("button", name="Advance Stage").click()
        self.items[1]["wip_status"] = "Raw Material"
        self.review(page).click()
        self.expect(page.get_by_role("dialog", name="Advance Stage")
                    .get_by_text("This subcontract stage may have changed.", exact=False)).to_be_visible()
        self.assertEqual(self.posts, [])

    def test_read_only_and_ineligible_stage_controls(self):
        for role, assigned, stage in [("plant_head", None, "Drawing"), ("operator", None, "Drawing"),
                                      ("supervisor", ["Quality Check"], "Drawing"), ("admin", None, "Store"),
                                      ("admin", None, "Quality Check")]:
            with self.subTest(role=role, stage=stage):
                page = self.load(role, assigned=assigned)
                self.open_stage(page, stage)
                self.expect(page.get_by_role("button", name="Advance Stage")).to_have_count(0)
                self.assertFalse(self.errors)

    def test_assigned_operator_opens_existing_workflow_and_refreshes_after_close(self):
        page = self.load("operator", operator_cards=[{"job_card_no": JC, "item_name": ITEM,
                                                      "wip_status": "Drawing", "is_incoming": False}])
        page.get_by_role("button", name="Advance Stage").click()
        dialog = page.get_by_role("dialog", name="Assigned Operator Workflow")
        frame = page.frame_locator("iframe[title='Assigned Job Card operator workflow']")
        self.expect(frame.locator("#jc-input")).to_have_value(JC)
        self.expect(frame.locator("#operator-complete-modal")).to_be_visible()
        self.expect(dialog.locator("iframe")).to_have_attribute("src", f"/page3?jc={JC}")
        reads_before = self.reads
        dialog.get_by_role("button", name="Close").click()
        self.expect(dialog).to_have_count(0)
        self.expect(page.locator(".tr-mini-gantt")).to_be_visible()
        self.assertGreater(self.reads, reads_before)

    def test_assigned_operator_receives_material_and_vue_refreshes(self):
        page = self.load("operator", operator_cards=[{"job_card_no": JC, "item_name": ITEM,
            "job_card_qty": 10, "wip_status": "Drawing", "is_incoming": True,
            "incoming_for_process": "CNC Machining"}])
        self.choose_view(page, "Normal Pill View")
        page.locator(".tr-pill-view").get_by_role("button", name="Drawing, current stage, Receive Material").click()
        dialog = page.get_by_role("dialog", name="Assigned Operator Workflow")
        frame = page.frame_locator("iframe[title='Assigned Job Card operator workflow']")
        self.expect(frame.locator("#operator-received-qty-v3")).to_have_value("10")
        frame.locator("#operator-receive-submit-v3").click()
        self.expect(frame.locator("#operator-receive-material-overlay-v3")).to_be_hidden()
        dialog.get_by_role("button", name="Close").click()
        self.expect(page.locator(".tr-wip-box")).to_contain_text("CNC Machining")
        endpoint, payload = self.posts[0]
        self.assertEqual(endpoint, "/api/wip/update")
        self.assertEqual((payload["job_card_no"], payload["item_name"], payload["new_stage"]), (JC, ITEM, "CNC Machining"))
        self.assertEqual((payload["incoming_receipt"], payload["received_qty"]), (True, 10))


class PageAccessTests(unittest.TestCase):
    def test_both_pages_require_session_and_page_right(self):
        for endpoint in ("/page3", "/page3-vue"):
            self.assertEqual(app.test_client().get(endpoint).status_code, 302)
            self.assertEqual(signed_in("no-page-right").get(endpoint).status_code, 302)

    def test_staged_assets_are_opt_in_and_loopback_only(self):
        client = signed_in("admin")
        endpoint = "/page3-vue/local-assets/traceability.js"
        self.assertEqual(client.get(endpoint).status_code, 404)
        with patch.dict(app.config, {"JMS_PAGE3_VUE_LOCAL_BUILD": True}):
            self.assertEqual(client.get(endpoint, environ_overrides={"REMOTE_ADDR": "192.0.2.10"}).status_code, 404)
