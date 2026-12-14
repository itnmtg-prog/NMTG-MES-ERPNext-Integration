"""Run with JMS_TEST_LOCAL_FG=1 against LOCAL MySQL using temporary tables."""

import os
import re
import unittest
from datetime import date
from unittest.mock import patch
from uuid import uuid4

from flask import Flask

from db import DB_CONFIG, get_connection
from routes import dispatch_fg_stage_flow as stages
from routes import dispatch_fg_traceability as traceability
from routes.dispatch_fg_gate import fg_dispatch_blocking_reasons


class RequestTransaction:
    """Let the route roll back to its savepoint and defer commit to the test."""

    def __init__(self, connection):
        self.connection = connection
        with connection.cursor() as cur:
            cur.execute("SAVEPOINT fg_request")

    def cursor(self, **kwargs):
        return self.connection.cursor(**kwargs)

    def rollback(self):
        with self.connection.cursor() as cur:
            cur.execute("ROLLBACK TO SAVEPOINT fg_request")

    def commit(self):
        pass

    def close(self):
        pass

    def start_transaction(self, **kwargs):
        # The fixture transaction is already active.
        pass


@unittest.skipUnless(os.environ.get("JMS_TEST_LOCAL_FG") == "1", "opt-in LOCAL MySQL test")
class FGCompletionTests(unittest.TestCase):
    tables = (
        "job_cards", "job_card_items", "dispatch_planning_approvals",
        "dispatch_fg_operations", "dispatch_fg_stage_qty", "dispatch_fg_qty_movements",
        "dispatch_fg_event_history", "dispatch_fg_movement",
    )

    def setUp(self):
        self.assertIn(DB_CONFIG["host"], ("127.0.0.1", "::1", "localhost"))
        self.conn = get_connection()
        self.addCleanup(self.conn.close)
        self.addCleanup(self.conn.rollback)
        for table in self.tables:
            definition = self.sql(f"SHOW CREATE TABLE {table}")[0]["Create Table"]
            # Temporary tables cannot have foreign keys. Keep their indexes and checks.
            definition = re.sub(r",\n  CONSTRAINT `[^`]+` FOREIGN KEY [^\n,]+", "", definition)
            definition = re.sub(r"CONSTRAINT `[^`]+` CHECK", "CHECK", definition)
            self.sql(definition.replace("CREATE TABLE", "CREATE TEMPORARY TABLE", 1))

        self.sql("""
            INSERT INTO job_cards (job_card_no, so_no, work_order_no, parent_code, assembly_name)
            VALUES ('TEST-JC', 'TEST-SO', 'TEST-WO', 'TEST-FG', 'Freewheel Clutch')
        """)
        self.sql("INSERT INTO job_card_items (id, job_card_no, item_name) VALUES (1, 'TEST-JC', 'FG')")
        self.sql("""
            INSERT INTO dispatch_planning_approvals
                (job_card_item_id, ppc_status, quality_status, assembly_status, packaging_status)
            VALUES (1, 'Approved', 'Approved', 'Approved', 'Approved')
        """)
        self.operation("Assembly", "Completed")
        self.operation("Packaging", "Completed")

        app = Flask(__name__)
        app.config.update(TESTING=True, SECRET_KEY="local-test-session")
        app.register_blueprint(stages.bp)
        app.register_blueprint(traceability.bp)
        self.client = app.test_client()
        self.role("admin")
        for module in (stages, traceability):
            override = patch.object(module, "get_connection",
                                    side_effect=lambda: RequestTransaction(self.conn))
            override.start()
            self.addCleanup(override.stop)

    def sql(self, query, params=()):
        with self.conn.cursor(dictionary=True) as cur:
            cur.execute(query, params)
            return cur.fetchall() if cur.with_rows else None

    def role(self, role):
        with self.client.session_transaction() as session:
            session.update(user_id=1, role=role, full_name="LOCAL regression test")

    def operation(self, department, status, qty=5):
        self.sql("""
            INSERT INTO dispatch_fg_operations (job_card_item_id, department, operation_status,
                operation_qty, so_no, work_order_no, parent_code, assembly_name)
            VALUES (1, %s, %s, %s, 'TEST-SO', 'TEST-WO', 'TEST-FG', 'Freewheel Clutch')
        """, (department, status, qty))

    def tracked_stock(self):
        self.operation("Assembly QC2", "Approved")
        self.sql("""
            INSERT INTO dispatch_fg_stage_qty (job_card_item_id, department, qty_available, qty_moved_out)
            VALUES (1, 'Packaging', 0, 5), (1, 'Wooden Packing', 5, 0)
        """)
        for qty in (2, 3):
            self.sql("""
                INSERT INTO dispatch_fg_qty_movements (job_card_item_id, from_department,
                    to_department, qty_moved, movement_route, source_type, changed_by)
                VALUES (1, 'Packaging', 'Wooden Packing', %s, 'Wooden Packing', 'FG_PACKING_ROUTE', 'Test')
            """, (qty,))

    def wooden(self, qty, action="next"):
        return self.client.post("/api/dispatch-fg-stage/" + action, json={
            "item_id": 1, "stage": "wooden_packing", "qty": qty, "remark": "Test",
        })

    def store(self, item_id=1):
        return self.client.post("/api/dispatch-fg-traceability/store-receipt", json={"item_id": item_id})

    def quantity_store(self, qty):
        return self.client.post("/api/dispatch-fg-stage/partial-store-receipt", json={
            "item_id": 1, "qty": qty, "request_id": str(uuid4()),
        })

    def assert_response(self, response, status, message=None):
        self.assertEqual(response.status_code, status, response.get_json())
        if message is not None:
            self.assertIn(message, response.get_json()["error"])

    def complete_boxes(self, qty=5, stage="assembly_pack", **fields):
        return self.client.post("/api/dispatch-fg-stage/next", json={
            "item_id": 1, "stage": stage, "qty": qty, **fields,
        })

    def transfer_boxes(self, qty, route, request_id=None):
        return self.client.post("/api/dispatch-fg-stage/partial-packaging-transfer", json={
            "item_id": 1, "qty": qty, "route": route, "request_id": request_id or str(uuid4()),
        })

    def stock_snapshot(self):
        return (
            self.sql("SELECT * FROM dispatch_fg_stage_qty ORDER BY id"),
            self.sql("SELECT * FROM dispatch_fg_qty_movements ORDER BY id"),
            self.sql("SELECT * FROM dispatch_fg_movement ORDER BY job_card_item_id"),
        )

    def packing_operation(self):
        return self.sql("SELECT * FROM dispatch_fg_operations WHERE department='Packaging'")

    def assert_stock_conserved(self):
        self.assertEqual(self.sql("SELECT SUM(qty_available) AS available FROM dispatch_fg_stage_qty"),
                         [{"available": 5}])

    def begin_box_packing(self, family):
        self.sql("UPDATE job_cards SET assembly_name=%s", (family,))
        self.sql("DELETE FROM dispatch_fg_operations WHERE department='Packaging'")
        self.sql("UPDATE dispatch_planning_approvals SET packaging_status='Pending'")

    def seed_packing_ledger(self, clutch=False):
        self.begin_box_packing("Freewheel Clutch" if clutch else "Tensioner Nut")
        source = "Assembly QC2" if clutch else "Assembly"
        source_type = "FG_QC2_PARTIAL" if clutch else "FG_PARTIAL"
        if clutch:
            self.operation("Assembly QC2", "Approved")
        self.sql("""
            INSERT INTO dispatch_fg_stage_qty (job_card_item_id, department, qty_available, qty_moved_out)
            VALUES (1, %s, 0, 5), (1, 'Packaging', 5, 0)
        """, (source,))
        self.sql("""
            INSERT INTO dispatch_fg_qty_movements
                (job_card_item_id, from_department, to_department, qty_moved, source_type, changed_by)
            VALUES (1, %s, 'Packaging', 5, %s, 'Test')
        """, (source, source_type))

    def test_box_completion_full_batch_is_separate_from_direct_dispatch(self):
        from routes import dispatch_fg_gate

        self.begin_box_packing("Tensioner Nut")
        self.sql("DELETE FROM dispatch_fg_operations WHERE department='Assembly'")
        self.sql("UPDATE dispatch_planning_approvals SET assembly_status='Pending'")
        stock = self.stock_snapshot()
        with patch.object(dispatch_fg_gate, "_nmtg_auto_internal_billing") as billing:
            self.assert_response(self.complete_boxes(route="Direct Dispatch"), 409, "separately")
            self.assertEqual(self.sql("SELECT * FROM dispatch_fg_operations"), [])
            self.assert_response(self.complete_boxes(), 200)
            billing.assert_not_called()
        self.assertEqual(self.stock_snapshot(), stock)
        self.assertEqual(self.sql("SELECT assembly_status, packaging_status, sales_status "
                                  "FROM dispatch_planning_approvals"),
                         [{"assembly_status": "Approved", "packaging_status": "Approved",
                           "sales_status": "Not Done"}])
        self.assert_response(self.complete_boxes(), 409, "already completed")
        completed = self.packing_operation()
        self.assert_response(self.transfer_boxes(2, "Direct Dispatch"), 409, "match the completed")
        self.assert_response(self.transfer_boxes(5, "Direct Dispatch"), 200)
        self.assertEqual(self.packing_operation(), completed)
        self.assert_stock_conserved()
        self.assertEqual(self.sql("SELECT to_department, qty_moved FROM dispatch_fg_qty_movements"),
                         [{"to_department": "Direct Dispatch Pending", "qty_moved": 5}])

    def test_combined_completion_audits_pending_or_approved_upstream_without_changing_it(self):
        approval_fields = (
            "ppc_status, ppc_note, ppc_updated_by, ppc_updated_at, "
            "quality_status, quality_note, quality_updated_by, quality_updated_at"
        )
        for mode in ("combined", "packing_only", "tracked"):
            for ppc, qc1 in (("Pending", "Pending"), ("Pending", "Approved"),
                             ("Approved", "Pending"), ("Approved", "Approved")):
                with self.subTest(mode=mode, sfg=ppc, qc1=qc1):
                    self.sql("SAVEPOINT combined_scenario")
                    try:
                        if mode == "tracked":
                            self.seed_packing_ledger()
                        else:
                            self.begin_box_packing("Tensioner Nut")
                        if mode == "combined":
                            self.sql("DELETE FROM dispatch_fg_operations WHERE department='Assembly'")
                        self.sql("""
                            UPDATE dispatch_planning_approvals SET ppc_status=%s, quality_status=%s,
                                ppc_note='SFG note', ppc_updated_by='SFG user', ppc_updated_at=NOW(),
                                quality_note='QC1 note', quality_updated_by='QC1 user', quality_updated_at=NOW()
                        """, (ppc, qc1))
                        upstream = self.sql("SELECT " + approval_fields + " FROM dispatch_planning_approvals")
                        stock = self.stock_snapshot()
                        job_cards = self.sql("SELECT * FROM job_cards")
                        items = self.sql("SELECT * FROM job_card_items")

                        self.assert_response(self.complete_boxes(0), 409, "greater than zero")
                        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_event_history"), [])
                        self.assert_response(self.complete_boxes(), 200)
                        self.assertEqual(
                            self.sql("SELECT department, operation_status, operation_qty "
                                     "FROM dispatch_fg_operations ORDER BY department"),
                            [{"department": name, "operation_status": "Completed", "operation_qty": 5}
                             for name in ("Assembly", "Packaging")],
                        )
                        self.assertEqual(self.sql("SELECT " + approval_fields + " FROM dispatch_planning_approvals"),
                                         upstream)
                        self.assertEqual(self.stock_snapshot(), stock)
                        self.assertEqual(self.sql("SELECT * FROM job_cards"), job_cards)
                        self.assertEqual(self.sql("SELECT * FROM job_card_items"), items)
                        events = self.sql("SELECT * FROM dispatch_fg_event_history "
                                          "WHERE department='Assembly + Box Packing'")
                        self.assertEqual(len(events), 1)
                        event = events[0]
                        self.assertEqual((event["job_card_item_id"], event["work_order_no"]), (1, "TEST-WO"))
                        self.assertEqual(event["actor"], "LOCAL regression test")
                        self.assertIsNotNone(event["event_at"])
                        prefix = ("Assembly + Box Packing completed while SFG Production/QC1 pending."
                                  if "Pending" in (ppc, qc1) else "Assembly + Box Packing completed.")
                        self.assertEqual(event["remark"], f"{prefix} SFG Production: {ppc}. QC1: {qc1}. "
                                                          "Actual completed quantity: 5.")
                    finally:
                        self.sql("ROLLBACK TO SAVEPOINT combined_scenario")

    def test_combined_completion_does_not_create_an_approval_row(self):
        self.begin_box_packing("Tensioner Nut")
        self.sql("DELETE FROM dispatch_fg_operations")
        self.sql("DELETE FROM dispatch_planning_approvals")
        stock = self.stock_snapshot()

        self.assert_response(self.complete_boxes(), 200)

        self.assertEqual(self.sql("SELECT * FROM dispatch_planning_approvals"), [])
        self.assertEqual(self.stock_snapshot(), stock)
        self.assertEqual(self.packing_operation()[0]["operation_status"], "Completed")
        events = self.sql("SELECT remark FROM dispatch_fg_event_history "
                          "WHERE department='Assembly + Box Packing'")
        self.assertEqual(events, [{"remark": "Assembly + Box Packing completed while SFG Production/QC1 pending. "
                                            "SFG Production: Pending. QC1: Pending. Actual completed quantity: 5."}])

    def test_combined_completion_preserves_previous_hold_and_standalone_approval_gate(self):
        self.begin_box_packing("Tensioner Nut")
        self.sql("DELETE FROM dispatch_fg_operations WHERE department='Assembly'")
        self.sql("UPDATE dispatch_planning_approvals SET ppc_status='On Hold', quality_status='Pending'")
        self.assert_response(self.complete_boxes(), 409, "On Hold")
        self.sql("UPDATE dispatch_planning_approvals SET ppc_status='Pending', quality_status='Rejected'")
        self.assert_response(self.complete_boxes(), 409, "Rejected")
        self.sql("UPDATE dispatch_planning_approvals SET quality_status='Pending'")
        self.assert_response(self.complete_boxes(stage="assembly"), 409, "Approved")
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_operations"), [])
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_event_history"), [])

    def test_box_completion_active_ledger_preserves_status_across_partial_transfers(self):
        self.seed_packing_ledger()
        with patch.object(stages, "_fg_department_allowed", side_effect=lambda dept: dept == "Assembly"):
            self.assert_response(self.complete_boxes(), 403)
        self.sql("UPDATE dispatch_fg_stage_qty SET qty_available=1 WHERE department='Assembly'")
        self.assert_response(self.complete_boxes(), 409, "upstream quantity")
        self.sql("UPDATE dispatch_fg_stage_qty SET qty_available=0 WHERE department='Assembly'")
        self.sql("UPDATE dispatch_fg_stage_qty SET qty_hold=1 WHERE department='Packaging'")
        self.assert_response(self.complete_boxes(), 409, "hold/rejected")
        self.sql("UPDATE dispatch_fg_stage_qty SET qty_hold=0 WHERE department='Packaging'")
        self.sql("UPDATE dispatch_fg_qty_movements SET qty_moved=4")
        self.assert_response(self.complete_boxes(), 409, "recorded physical transfers")
        self.sql("UPDATE dispatch_fg_qty_movements SET qty_moved=5")
        self.assert_response(self.complete_boxes(4), 409, "total Box Packing balance")
        stock = self.stock_snapshot()
        self.assert_response(self.complete_boxes(), 200)
        self.assertEqual(self.stock_snapshot(), stock)
        self.assertEqual(
            self.sql("SELECT department FROM dispatch_fg_event_history ORDER BY id"),
            [{"department": "Packaging"}, {"department": "Assembly + Box Packing"}],
        )
        completed = self.packing_operation()
        self.assertEqual((completed[0]["operation_status"], completed[0]["operation_qty"]), ("Completed", 5))
        request_id = str(uuid4())
        self.assert_response(self.transfer_boxes(2, "Direct Dispatch", request_id), 200)
        self.assert_response(self.transfer_boxes(2, "Direct Dispatch", request_id), 409, "Duplicate")
        self.assert_response(self.transfer_boxes(4, "Store"), 409, "exceeds available")
        self.assertEqual(self.packing_operation(), completed)
        self.assert_stock_conserved()
        self.assert_response(self.transfer_boxes(3, "Store"), 200)
        self.assertEqual(self.packing_operation(), completed)
        self.assert_stock_conserved()

    def test_box_completion_partially_transferred_batch_uses_total_packed_quantity(self):
        self.seed_packing_ledger()
        self.assert_response(self.transfer_boxes(2, "Direct Dispatch"), 200)
        self.assertEqual(self.packing_operation()[0]["operation_status"], "In Progress")
        stock = self.stock_snapshot()
        self.assert_response(self.complete_boxes(3), 409, "previously transferred stock")
        self.assert_response(self.complete_boxes(), 200)
        self.assertEqual(self.stock_snapshot(), stock)
        completed = self.packing_operation()
        self.assert_response(self.transfer_boxes(3, "Direct Dispatch"), 200)
        self.assertEqual(self.packing_operation(), completed)
        self.assert_stock_conserved()

    def test_box_completion_followed_by_clutch_wooden_packing(self):
        self.seed_packing_ledger(clutch=True)
        self.sql("UPDATE dispatch_fg_operations SET operation_status='On Hold' WHERE department='Assembly QC2'")
        self.assert_response(self.complete_boxes(stage="packaging"), 409, "Quality Check 2")
        self.sql("UPDATE dispatch_fg_operations SET operation_status='Approved' WHERE department='Assembly QC2'")
        stock = self.stock_snapshot()
        self.assert_response(self.complete_boxes(stage="packaging"), 200)
        self.assertEqual(self.stock_snapshot(), stock)
        completed = self.packing_operation()
        self.assert_response(self.transfer_boxes(5, "Direct Dispatch"), 409, "Direct Dispatch is not allowed")
        self.assert_response(self.wooden(5), 409, "Wooden Packing balance")
        self.assert_response(self.transfer_boxes(5, "Wooden Packing"), 200)
        self.assert_response(self.wooden(5), 200)
        self.assertEqual(self.packing_operation(), completed)
        self.assert_stock_conserved()

    def test_box_completion_preserves_existing_store_movement_and_receipt(self):
        self.seed_packing_ledger()
        self.assert_response(self.transfer_boxes(2, "Store"), 200)
        self.sql("""
            INSERT INTO dispatch_fg_movement
                (job_card_item_id, movement_route, so_no, work_order_no, parent_code, assembly_name)
            VALUES (1, 'Store', 'TEST-SO', 'TEST-WO', 'TEST-FG', 'Tensioner Nut')
        """)
        stock = self.stock_snapshot()
        self.assert_response(self.complete_boxes(), 200)
        self.assertEqual(self.stock_snapshot(), stock)
        completed = self.packing_operation()
        self.assert_response(self.quantity_store(2), 200)
        self.assert_response(self.transfer_boxes(3, "Store"), 200)
        self.assert_response(self.quantity_store(3), 200)
        self.assertEqual(self.packing_operation(), completed)
        self.assert_stock_conserved()
        self.assertEqual(self.sql("SELECT qty_available FROM dispatch_fg_stage_qty WHERE department='Store Received'"),
                         [{"qty_available": 5}])
        self.assertEqual(self.sql("SELECT movement_route, store_received_at IS NOT NULL AS received "
                                  "FROM dispatch_fg_movement"), [{"movement_route": "Store", "received": 1}])

    def isolate_revert_billing(self):
        definition = self.sql("SHOW CREATE TABLE dispatch_so_billing_entries")[0]["Create Table"]
        definition = re.sub(r"CONSTRAINT `[^`]+` CHECK", "CHECK", definition)
        self.sql(definition.replace("CREATE TABLE", "CREATE TEMPORARY TABLE", 1))

    def reversal_preview(self, stage, request_id=None):
        query = {"stage": stage}
        if request_id:
            query["request_id"] = request_id
        return self.client.get("/api/dispatch-fg-stage/revert-preview/1", query_string=query)

    def revert_stage(self, stage, **changes):
        return self.client.post("/api/dispatch-fg-stage/revert", json={
            "item_id": 1, "stage": stage, "remark": "LOCAL reversal check",
            "request_id": str(uuid4()), **changes,
        })

    def movement_id(self, destination):
        return str(self.sql(
            "SELECT id FROM dispatch_fg_qty_movements WHERE to_department=%s "
            "AND source_type<>'FG_STAGE_REVERSAL' ORDER BY id DESC LIMIT 1", (destination,),
        )[0]["id"])

    def test_reversal_full_stage_and_duplicate_request(self):
        self.isolate_revert_billing()
        self.sql("UPDATE job_cards SET assembly_name='Tensioner Nut'")
        self.sql("UPDATE dispatch_planning_approvals SET packaging_updated_by='FG TRACEABILITY - Test'")
        preview = self.reversal_preview("packaging").get_json()
        self.assertEqual(preview["available_qty"], 5)
        self.assertEqual(preview["moved_qty"], 0)
        self.assertTrue(preview["normal"]["eligible"])
        self.assertEqual(preview["normal"]["reversible_qty"], 5)
        self.assert_response(self.revert_stage("packaging", remark=" "), 400, "remark is required")
        request_id = str(uuid4())
        self.assert_response(self.revert_stage("packaging", request_id=request_id), 200)
        self.assertTrue(self.reversal_preview("packaging", request_id).get_json()["recorded"])
        self.assert_response(self.revert_stage("packaging", request_id=request_id), 409, "Duplicate")
        self.assertEqual(self.packing_operation()[0]["operation_status"], "Not Started")
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_qty_movements"), [])
        self.conn.rollback()
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_event_history"), [])

    def test_combined_destination_transfers_and_reverses_a_bootstrapped_batch(self):
        self.isolate_revert_billing()
        self.begin_box_packing("Tensioner Nut")
        self.sql("DELETE FROM dispatch_fg_operations")
        self.sql("UPDATE dispatch_planning_approvals SET assembly_status='Pending'")
        self.assert_response(self.complete_boxes(), 200)

        def destination(qty, route):
            return self.client.post("/api/dispatch-fg-stage/packing-destination-transfer", json={
                "item_id": 1, "qty": qty, "route": route, "request_id": str(uuid4()),
            })

        self.assert_response(destination(1, "Direct Dispatch"), 400)
        self.sql("DELETE FROM dispatch_planning_approvals")
        self.assert_response(self.transfer_boxes(2, "Store"), 409, "QC1 approval required")
        self.role("quality")
        self.assert_response(destination(2, "Store"), 403)
        self.role("admin")
        self.assert_response(destination(6, "Store"), 409, "exceeds available")
        self.assertEqual(self.stock_snapshot(), ([], [], []))
        store = destination(2, "Store")
        self.assert_response(store, 200)
        self.assertEqual(store.get_json()["source_remaining"], 3)
        self.assertEqual(store.get_json()["destination_available"], 2)
        wooden = destination(3, "Wooden Packing")
        self.assert_response(wooden, 200)
        self.assertEqual(wooden.get_json()["source_remaining"], 0)
        self.assertEqual(wooden.get_json()["destination_available"], 3)
        self.assert_stock_conserved()
        self.assertEqual(self.sql("SELECT * FROM dispatch_planning_approvals"), [])
        audit = self.sql("SELECT remark FROM dispatch_fg_event_history WHERE event_type='Packing Transfer' ORDER BY id")
        self.assertEqual(audit, [
            {"remark": f"Transferred {qty} Nos. while SFG Production/QC1 pending. SFG Production: Pending. QC1: Pending."}
            for qty in (2, 3)
        ])
        self.assert_response(self.wooden(3), 409, "QC1 approval required")
        self.sql("""INSERT INTO dispatch_planning_approvals (job_card_item_id, ppc_status, quality_status)
                    VALUES (1, 'Approved', 'Approved')""")
        self.assert_response(self.wooden(3), 200)
        wooden_move = self.movement_id("Wooden Packing")
        self.assertIn("dependent operation", self.reversal_preview("wooden_packing").get_json()["transfers"][0]["reason"])
        self.assert_response(self.revert_stage("wooden_packing"), 200)
        self.assert_response(self.revert_stage("wooden_packing", movement_id=wooden_move, qty=1), 200)
        self.assert_response(self.revert_stage("wooden_packing", movement_id=wooden_move, qty=2), 200)
        self.assert_response(self.revert_stage("store", movement_id=self.movement_id("Store Pending"), qty=2), 200)
        self.assertEqual(self.sql("SELECT qty_available FROM dispatch_fg_stage_qty WHERE department='Packaging'"),
                         [{"qty_available": 5}])
        self.assert_response(self.revert_stage("packaging"), 200)
        self.assert_response(self.revert_stage("assembly"), 200)
        self.assert_response(self.complete_boxes(4), 409, "total Box Packing balance")
        self.assert_response(self.complete_boxes(), 200)
        self.assert_response(destination(5, "Store"), 200)
        self.assert_stock_conserved()

    def test_store_receipt_reversal_previews_manual_approval_and_consumed_stock(self):
        self.isolate_revert_billing()
        self.seed_packing_ledger()
        self.assert_response(self.complete_boxes(), 200)
        self.assert_response(self.transfer_boxes(5, "Store"), 200)
        self.assert_response(self.quantity_store(5), 200)
        receipt = self.movement_id("Store Received")
        self.sql("UPDATE dispatch_planning_approvals SET store_status='Approved', store_updated_by='Manual Store user'")
        preview = self.reversal_preview("store").get_json()["transfers"][0]
        self.assertIn("Manual Store user", preview["reason"])
        self.assertEqual(preview["reversible_qty"], 0)
        self.assert_response(self.revert_stage("store", movement_id=receipt, qty=1), 409, "Manual Store user")
        self.sql("UPDATE dispatch_planning_approvals SET store_status='Pending', store_updated_by=NULL")
        self.sql("UPDATE dispatch_fg_stage_qty SET qty_available=4 WHERE department='Store Received'")
        preview = self.reversal_preview("store").get_json()["transfers"][0]
        self.assertIn("stock does not match", preview["reason"])
        self.assertEqual(preview["reversible_qty"], 0)
        self.assert_response(self.revert_stage("store", movement_id=receipt, qty=1), 409, "stock does not match")

    def test_reversal_partial_assembly_preserves_ledger_and_original_movement(self):
        self.isolate_revert_billing()
        self.seed_packing_ledger()
        self.sql("UPDATE dispatch_planning_approvals SET assembly_updated_by='FG TRACEABILITY - Test'")
        move = self.movement_id("Packaging")
        history = self.stock_snapshot()[1]
        preview = self.reversal_preview("assembly").get_json()
        self.assertEqual(preview["transfers"][0]["reversible_qty"], 5)
        self.assert_response(self.revert_stage("assembly", movement_id=move, qty=6), 409, "exceeds")
        self.assert_response(self.revert_stage("assembly", movement_id=move, qty=True), 400, "whole number")
        self.assert_response(self.revert_stage("assembly", movement_id=move, qty=2), 200)
        self.assert_stock_conserved()
        rows = self.stock_snapshot()[1]
        self.assertEqual(rows[:-1], history)
        self.assertEqual((rows[-1]["from_department"], rows[-1]["to_department"],
                          rows[-1]["qty_moved"], rows[-1]["changed_by_user_id"]), ("Packaging", "Assembly", 2, 1))
        self.assertIn("Reverses FG movement #" + move, rows[-1]["remarks"])
        self.assertIn("LOCAL reversal check", rows[-1]["remarks"])
        self.assertIsNotNone(rows[-1]["created_at"])
        self.assertEqual(self.reversal_preview("assembly").get_json()["transfers"][0]["reversible_qty"], 3)
        self.assert_response(self.revert_stage("assembly", movement_id=move, qty=3), 200)
        self.assert_stock_conserved()
        self.assertEqual(self.sql("SELECT operation_status FROM dispatch_fg_operations WHERE department='Assembly'"),
                         [{"operation_status": "Not Started"}])
        self.assert_response(self.revert_stage("assembly", movement_id=move, qty=1), 409, "no longer")

    def test_reversal_wooden_requires_operation_reset_and_allows_forward_completion(self):
        self.isolate_revert_billing()
        self.tracked_stock()
        self.assert_response(self.wooden(5), 200)
        move = self.movement_id("Wooden Packing")
        self.assertEqual(self.reversal_preview("wooden_packing").get_json()["transfers"][0]["reversible_qty"], 0)
        self.assert_response(self.revert_stage("wooden_packing", movement_id=move, qty=1), 409, "dependent operation")
        self.assert_response(self.revert_stage("wooden_packing"), 200)
        self.assert_response(self.revert_stage("wooden_packing", movement_id=move, qty=2), 200)
        self.assert_stock_conserved()
        self.assert_response(self.transfer_boxes(2, "Wooden Packing"), 200)
        self.assert_response(self.wooden(5), 200)
        self.assert_stock_conserved()

    def test_reversal_store_pending_requires_unreceived_stock(self):
        self.isolate_revert_billing()
        self.seed_packing_ledger()
        self.assert_response(self.complete_boxes(), 200)
        self.assert_response(self.transfer_boxes(5, "Store"), 200)
        move = self.movement_id("Store Pending")
        self.assert_response(self.revert_stage("store", movement_id=move, qty=2), 200)
        self.assert_stock_conserved()
        self.assert_response(self.quantity_store(1), 200)
        stock = self.stock_snapshot()
        preview = self.reversal_preview("store").get_json()
        pending = next(entry for entry in preview["transfers"] if entry["id"] == move)
        self.assertEqual(pending["reversible_qty"], 2)
        self.assert_response(self.revert_stage("store", movement_id=move, qty=3), 409, "exceeds")
        self.assertEqual(self.stock_snapshot(), stock)
        self.assert_response(self.revert_stage("store", movement_id=move, qty=2), 200)
        self.assert_stock_conserved()
        self.assertEqual(self.sql("SELECT qty_available FROM dispatch_fg_stage_qty WHERE department='Store Received'"),
                         [{"qty_available": 1}])
        self.assert_response(self.revert_stage("store", movement_id=move, qty=1), 409, "received stock")

    def test_reversal_direct_dispatch_staging_and_recompletion(self):
        from routes import dispatch_fg_journey, dispatch_planning, dispatch_so_billing

        self.isolate_revert_billing()
        self.register_isolated_routes(dispatch_fg_journey)
        self.begin_box_packing("Tensioner Nut")
        self.assert_response(self.complete_boxes(stage="packaging"), 200)
        self.assert_response(self.transfer_boxes(5, "Direct Dispatch"), 200)
        packed = self.packing_operation()
        move = self.movement_id("Direct Dispatch Pending")
        request_id = str(uuid4())
        self.assert_response(self.revert_stage("packaging", movement_id=move, qty=5, request_id=request_id), 200)
        self.assertTrue(self.reversal_preview("packaging", request_id).get_json()["recorded"])
        self.assert_response(self.revert_stage("packaging", movement_id=move, qty=5, request_id=request_id), 409, "Duplicate")
        with patch.object(dispatch_planning, "_dispatch_fg_batch", return_value={}), patch.object(
            dispatch_so_billing, "billing_for_fg", return_value={"billing_status": "NO", "bill_count": 0}
        ):
            result = self.client.get("/api/dispatch-planning/fg-journey/1")
            self.assert_response(result, 200)
            journey = result.get_json()["journey"]
            self.assertEqual(journey["movement_route"], "Undecided")
            self.assertTrue(any(row["kind"] == "FG Reversal" for row in journey["movement_history"]))
        self.assertEqual(self.packing_operation(), packed)
        self.assert_response(self.revert_stage("packaging"), 200)
        self.assert_response(self.complete_boxes(stage="packaging"), 200)
        self.assert_stock_conserved()

    def test_reversal_blocks_billing_dispatch_qc_and_unverified_balances(self):
        self.isolate_revert_billing()
        self.seed_packing_ledger()
        self.assert_response(self.complete_boxes(), 200)
        self.assert_response(self.transfer_boxes(5, "Store"), 200)
        move = self.movement_id("Store Pending")
        self.sql("SAVEPOINT before_reversal_blockers")
        stock = self.stock_snapshot()
        self.assert_response(self.revert_stage("assembly", movement_id=self.movement_id("Packaging"), qty=1),
                             409, "dependent operation")
        self.role("operator")
        self.assert_response(self.reversal_preview("packaging"), 403, "permission")
        self.assert_response(self.revert_stage("packaging", movement_id=move, qty=1), 403)
        self.role("admin")
        self.sql("UPDATE dispatch_planning_approvals SET sales_status='Done'")
        self.assert_response(self.revert_stage("packaging", movement_id=move, qty=1), 409, "Billing")
        self.sql("UPDATE dispatch_planning_approvals SET sales_status='Not Done', is_dispatched=1")
        self.assert_response(self.revert_stage("packaging", movement_id=move, qty=1), 409, "dispatched")
        self.sql("UPDATE dispatch_planning_approvals SET is_dispatched=0")
        self.sql("UPDATE dispatch_fg_stage_qty SET qty_hold=1 WHERE department='Store Pending'")
        self.assert_response(self.revert_stage("packaging", movement_id=move, qty=1), 409, "held or rejected")
        self.sql("UPDATE dispatch_fg_stage_qty SET qty_hold=0, qty_rejected=1 WHERE department='Store Pending'")
        self.assert_response(self.revert_stage("packaging", movement_id=move, qty=1), 409, "held or rejected")
        self.sql("UPDATE dispatch_fg_stage_qty SET qty_rejected=0, qty_available=4 WHERE department='Store Pending'")
        self.assert_response(self.revert_stage("packaging", movement_id=move, qty=1), 409, "incoming movements")
        self.sql("ROLLBACK TO SAVEPOINT before_reversal_blockers")
        self.assertEqual(self.stock_snapshot(), stock)

    def test_reversal_protects_recorded_billing_and_reopens_verified_store_receipt(self):
        self.isolate_revert_billing()
        self.seed_packing_ledger()
        self.assert_response(self.complete_boxes(), 200)
        self.assert_response(self.transfer_boxes(5, "Store"), 200)
        move = self.movement_id("Store Pending")
        self.sql("""
            INSERT INTO dispatch_so_billing_entries
                (so_no, work_order_no, fg_item_code, customer_name, billing_term,
                 bill_no, bill_date, so_qty, billed_qty, billed_by)
            VALUES ('TEST-SO','TEST-WO','TEST-FG','Fixture','CR','TEST-BILL',CURRENT_DATE,5,1,'Test')
        """)
        self.assert_response(self.revert_stage("store", movement_id=move, qty=1), 409, "Recorded Billing")
        self.sql("DELETE FROM dispatch_so_billing_entries")
        self.assert_response(self.quantity_store(5), 200)
        balances = self.stock_snapshot()
        self.assert_response(self.revert_stage("store"), 409, "Select a Store receipt")
        self.assert_response(self.revert_stage("store", movement_id=move, qty=1), 409, "finalized")
        self.assertEqual(self.stock_snapshot(), balances)
        receipt = self.movement_id("Store Received")
        preview = self.reversal_preview("store").get_json()
        self.assertEqual(preview["transfers"][0]["reversible_qty"], 5)
        self.assert_response(self.revert_stage("store", movement_id=receipt, qty=2), 200)
        self.assertEqual(self.sql("SELECT store_received_at FROM dispatch_fg_movement"),
                         [{"store_received_at": None}])
        self.assertEqual(self.sql("SELECT qty_available FROM dispatch_fg_stage_qty WHERE department='Store Received'"),
                         [{"qty_available": 3}])
        self.assert_response(self.revert_stage("store", movement_id=receipt, qty=3), 200)
        self.assert_response(self.revert_stage("store", movement_id=move, qty=5), 200)
        self.assert_stock_conserved()

    def test_reversal_clutch_qc2_return_preserves_assembly_and_retransfer(self):
        self.isolate_revert_billing()
        self.seed_packing_ledger(clutch=True)
        self.assert_response(self.revert_stage("assembly_qc", movement_id=self.movement_id("Packaging"), qty=2), 200)
        self.assertEqual(self.sql("SELECT operation_status, operation_qty FROM dispatch_fg_operations WHERE department='Assembly QC2'"),
                         [{"operation_status": "Approved", "operation_qty": 3}])
        self.assert_response(self.revert_stage("assembly_qc"), 409, "downstream")
        self.assert_response(self.client.post("/api/dispatch-fg-stage/partial-qc2-transfer",
                             json={"item_id": 1, "qty": 2, "request_id": str(uuid4())}), 200)
        self.assert_response(self.complete_boxes(stage="packaging"), 200)
        self.assert_stock_conserved()

    def test_reversal_rolls_back_when_audit_insert_fails(self):
        from routes import dispatch_fg_revert

        self.isolate_revert_billing()
        self.seed_packing_ledger()
        self.assert_response(self.complete_boxes(), 200)
        self.assert_response(self.transfer_boxes(5, "Store"), 200)
        stock = self.stock_snapshot()
        move = self.movement_id("Store Pending")
        with patch.object(dispatch_fg_revert, "_update_source_operation", side_effect=RuntimeError("test failure")):
            self.assert_response(self.revert_stage("packaging", movement_id=move, qty=1), 500)
        self.assertEqual(self.stock_snapshot(), stock)

    def readiness(self, billed=True):
        from routes import dispatch_planning, dispatch_so_billing

        with self.conn.cursor(dictionary=True) as cur, patch.object(
            dispatch_planning, "_dispatch_fg_batch", return_value={
                ("TEST-SO", "TEST-WO", "TEST-FG"): {"fg_qty_status": "OK", "calculated_fg_qty": 5},
            }
        ), patch.object(dispatch_so_billing, "billing_for_fg", return_value=None), patch.object(
            dispatch_so_billing, "billing_complete", return_value=billed
        ):
            return fg_dispatch_blocking_reasons(cur, 1)

    def test_wooden_completion_preserves_stock_and_existing_dispatch_gates(self):
        self.tracked_stock()
        stock = self.sql("SELECT * FROM dispatch_fg_stage_qty ORDER BY id")
        movements = self.sql("SELECT * FROM dispatch_fg_qty_movements ORDER BY id")
        approvals = self.sql("SELECT * FROM dispatch_planning_approvals")
        self.assertIn("Complete Wooden Packing for the tracked quantity before dispatch", self.readiness())
        self.assert_response(self.wooden(5), 200)
        self.assertEqual(self.readiness(), [])
        self.assertIn("Sales Billing not completed", self.readiness(billed=False))
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_stage_qty ORDER BY id"), stock)
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_qty_movements ORDER BY id"), movements)
        self.assertEqual(self.sql("SELECT * FROM dispatch_planning_approvals"), approvals)
        self.assertEqual(self.sql("SELECT event_type, department, new_value FROM dispatch_fg_event_history"),
                         [{"event_type": "Stage Next", "department": "Wooden Packing", "new_value": "Completed"}])
        self.assert_response(self.wooden(5), 409, "already completed")
        self.assert_response(self.wooden(5, "revert"), 200)
        self.sql("UPDATE dispatch_planning_approvals SET packaging_status='On Hold'")
        self.assertIn("Packaging approval not Approved", self.readiness())
        self.conn.rollback()
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_event_history"), [])
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_qty_movements"), [])

    def test_wooden_uses_routed_quantity_on_a_split_destination(self):
        self.tracked_stock()
        self.sql("UPDATE job_cards SET assembly_name='Locking Assembly'")
        self.sql("UPDATE dispatch_fg_stage_qty SET qty_available=2 WHERE department='Wooden Packing'")
        self.sql("INSERT INTO dispatch_fg_stage_qty (job_card_item_id, department, qty_available) "
                 "VALUES (1, 'Store Pending', 3)")
        self.sql("UPDATE dispatch_fg_qty_movements SET to_department='Store Pending', movement_route='Store' "
                 "WHERE qty_moved=3")
        self.assert_response(self.wooden(5), 409)
        self.assert_response(self.wooden(2), 200)
        self.assertIn("Whole-WO dispatch requires all tracked FG stock at verified dispatch-ready locations",
                      self.readiness())

    def test_wooden_rejects_invalid_quantities_and_unverified_stock(self):
        self.tracked_stock()
        for qty in (None, 0, -1, 1.5, True, 4, 6, 1000001):
            with self.subTest(qty=qty):
                self.assert_response(self.wooden(qty), 409)
        self.sql("UPDATE dispatch_fg_stage_qty SET qty_hold=1 WHERE department='Wooden Packing'")
        self.assert_response(self.wooden(5), 409, "balance requires reconciliation")
        self.sql("UPDATE dispatch_fg_stage_qty SET qty_hold=0 WHERE department='Wooden Packing'")
        self.sql("UPDATE dispatch_fg_qty_movements SET qty_moved=1 WHERE qty_moved=2")
        self.assert_response(self.wooden(5), 409, "recorded physical transfers")
        self.sql("DELETE FROM dispatch_fg_stage_qty")
        self.assert_response(self.wooden(5), 409, "movement history requires")
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_event_history"), [])

    def test_wooden_rejects_approval_and_permission_bypasses(self):
        self.tracked_stock()
        self.role("operator")
        self.assert_response(self.wooden(5), 403)
        self.role("admin")
        self.sql("UPDATE dispatch_planning_approvals SET quality_status='Rejected'")
        self.assert_response(self.wooden(5), 409, "PPC and QC1 approval required")
        self.sql("UPDATE dispatch_planning_approvals SET quality_status='Approved'")
        self.sql("UPDATE dispatch_fg_operations SET operation_status='On Hold' WHERE department='Assembly QC2'")
        self.assert_response(self.wooden(5), 409, "Quality Check 2")
        self.sql("UPDATE dispatch_fg_operations SET operation_status='Approved' WHERE department='Assembly QC2'")
        self.sql("UPDATE dispatch_planning_approvals SET is_dispatched=1")
        self.assert_response(self.wooden(5), 409, "already dispatched")
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_event_history"), [])

    def test_legacy_clutch_store_requires_qc2_and_records_real_receipt(self):
        self.assert_response(self.store(), 409, "Quality Check 2")
        self.operation("Assembly QC2", "On Hold")
        self.assert_response(self.store(), 409, "On Hold")
        self.sql("UPDATE dispatch_fg_operations SET operation_status='Rejected' WHERE department='Assembly QC2'")
        self.assert_response(self.store(), 409, "Rejected")
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_movement"), [])
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_event_history"), [])
        self.sql("UPDATE dispatch_fg_operations SET operation_status='Approved' WHERE department='Assembly QC2'")
        self.assert_response(self.store(), 200)
        self.assertEqual(self.sql("SELECT movement_route, store_received_at IS NOT NULL AS received "
                                  "FROM dispatch_fg_movement"), [{"movement_route": "Store", "received": 1}])
        self.assertEqual(self.sql("SELECT event_type FROM dispatch_fg_event_history"),
                         [{"event_type": "Store Receipt"}])
        self.assert_response(self.store(), 409, "already confirmed")

    def test_legacy_store_keeps_permission_packaging_and_ledger_checks(self):
        self.role("operator")
        self.assert_response(self.store(), 403)
        self.role("admin")
        self.assert_response(self.store("invalid"), 400)
        self.operation("Assembly QC2", "Approved")
        self.sql("UPDATE dispatch_fg_operations SET operation_status='In Progress' WHERE department='Packaging'")
        self.assert_response(self.store(), 409, "Packaging is not completed")
        self.sql("UPDATE dispatch_fg_operations SET operation_status='Completed' WHERE department='Packaging'")
        self.sql("INSERT INTO dispatch_fg_stage_qty (job_card_item_id, department) VALUES (1, 'Packaging')")
        self.assert_response(self.store(), 409, "quantity tracking is active")
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_movement"), [])

    def test_legacy_non_clutch_store_does_not_require_qc2(self):
        self.sql("UPDATE job_cards SET assembly_name='Locking Assembly'")
        self.assert_response(self.store(), 200)

    def test_quantity_store_from_box_packing_requires_clutch_qc2(self):
        self.assert_quantity_store_qc2("Packaging")

    def test_quantity_store_from_store_pending_requires_clutch_qc2(self):
        self.sql("""
            INSERT INTO dispatch_fg_stage_qty
                (job_card_item_id, department, qty_available, qty_moved_out)
            VALUES (1, 'Packaging', 0, 5), (1, 'Store Pending', 5, 0)
        """)
        self.sql("""
            INSERT INTO dispatch_fg_qty_movements (job_card_item_id, from_department, to_department,
                qty_moved, movement_route, source_type, changed_by)
            VALUES (1, 'Packaging', 'Store Pending', 5, 'Store', 'FG_PACKING_ROUTE', 'Test')
        """)
        self.assert_quantity_store_qc2("Store Pending")

    def assert_quantity_store_qc2(self, source):
        balances = self.sql("SELECT * FROM dispatch_fg_stage_qty ORDER BY id")
        movements = self.sql("SELECT * FROM dispatch_fg_qty_movements ORDER BY id")
        approvals = self.sql("SELECT * FROM dispatch_planning_approvals")
        self.assert_response(self.quantity_store(5), 409, "Current QC2 status: Not Started")
        self.operation("Assembly QC2", "Not Started")
        for status in ("Not Started", "On Hold", "Rejected"):
            with self.subTest(qc2=status):
                self.sql("UPDATE dispatch_fg_operations SET operation_status=%s WHERE department='Assembly QC2'",
                         (status,))
                self.assert_response(self.quantity_store(5), 409, f"Current QC2 status: {status}")
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_stage_qty ORDER BY id"), balances)
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_qty_movements ORDER BY id"), movements)
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_movement"), [])
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_event_history"), [])

        self.sql("UPDATE dispatch_fg_operations SET operation_status='Approved' WHERE department='Assembly QC2'")
        self.assert_response(self.quantity_store(6), 409, "exceeds pending Store Qty")
        self.assert_response(self.quantity_store(5), 200)
        self.assertEqual(self.sql("SELECT SUM(qty_available) AS available FROM dispatch_fg_stage_qty"),
                         [{"available": 5}])
        self.assertEqual(self.sql("SELECT qty_available FROM dispatch_fg_stage_qty WHERE department='Store Received'"),
                         [{"qty_available": 5}])
        history = self.sql("SELECT * FROM dispatch_fg_qty_movements ORDER BY id")
        self.assertEqual(history[:-1], movements)
        self.assertEqual((history[-1]["from_department"], history[-1]["to_department"], history[-1]["qty_moved"]),
                         (source, "Store Received", 5))
        self.assertEqual(self.sql("SELECT * FROM dispatch_planning_approvals"), approvals)
        self.assert_response(self.quantity_store(5), 409, "Legacy Store receipt already exists")

    def test_advance_route_remains_disabled(self):
        response = self.client.post("/api/dispatch-fg-traceability/movement",
                                    json={"item_id": 1, "route": "Store"})
        self.assert_response(response, 409, "Record the actual movement")
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_movement"), [])

    def test_clutch_qc2_and_packaging_reject_duplicate_or_out_of_order_actions(self):
        self.sql("DELETE FROM dispatch_fg_operations WHERE department='Packaging'")
        def stage(name, qty, action="next", **data):
            return self.client.post("/api/dispatch-fg-stage/" + action, json={
                "item_id": 1, "stage": name, "qty": qty, "remark": "Test inspection", **data,
            })
        self.assert_response(stage("packaging", 5), 409, "Quality Check 2")
        self.assert_response(stage("assembly_qc", 6, decision="Approved"), 409, "cannot exceed")
        self.assert_response(stage("assembly_qc", 5, decision="On Hold"), 200)
        self.assert_response(stage("assembly_qc", 5, decision="Approved"), 409, "already decided")
        self.assert_response(stage("assembly_qc", 5, "revert"), 200)
        self.assert_response(stage("assembly_qc", 5, decision="Approved"), 200)
        self.assert_response(stage("packaging", 5), 200)
        self.assert_response(stage("packaging", 5), 409, "already completed")

    def test_non_clutch_reversal_preserves_downstream_and_rejects_repeat(self):
        self.sql("UPDATE job_cards SET assembly_name='Locking Assembly'")
        self.sql("""UPDATE dispatch_planning_approvals
                    SET packaging_updated_by='FG TRACEABILITY - Test', assembly_updated_by='FG TRACEABILITY - Test'""")
        response = self.client.post("/api/dispatch-fg-stage/revert", json={
            "item_id": 1, "stage": "assembly", "remark": "Test reversal",
        })
        self.assert_response(response, 409, "Revert Packaging before reverting Assembly")
        body = {"item_id": 1, "stage": "assembly_pack", "remark": "Test reversal"}
        self.assert_response(self.client.post("/api/dispatch-fg-stage/revert", json=body), 200)
        events = self.sql("SELECT * FROM dispatch_fg_event_history")
        self.assert_response(self.client.post("/api/dispatch-fg-stage/revert", json=body), 409)
        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_event_history"), events)

    def test_fg_receipt_readback_identifies_only_the_recorded_request(self):
        self.operation("Assembly QC2", "Approved")
        request_id = str(uuid4())
        url = "/api/dispatch-fg-stage/partial-store-receipt"
        body = {"item_id": 1, "qty": 5, "request_id": request_id}
        self.assert_response(self.client.post(url, json=body), 200)
        self.assert_response(self.client.post(url, json=body), 409)
        read_url = "/api/dispatch-fg-traceability/1?request_id="
        receipt = self.client.get(read_url + request_id).get_json()["request_receipt"]
        self.assertEqual(receipt["qty_moved"], 5)
        self.assertEqual(receipt["to_department"], "Store Received")
        self.assertIsNone(self.client.get(read_url + str(uuid4())).get_json()["request_receipt"])
        self.assertEqual(len(self.sql("SELECT * FROM dispatch_fg_qty_movements")), 1)

    def test_clutch_physical_transfers_conserve_stock_and_reject_replay(self):
        self.sql("DELETE FROM dispatch_fg_operations WHERE department='Packaging'")
        self.sql("UPDATE dispatch_planning_approvals SET packaging_status='Pending'")
        self.sql("""INSERT INTO dispatch_fg_stage_qty (job_card_item_id,department,qty_available)
                    VALUES (1,'Assembly QC2',5)""")
        qc_url = "/api/dispatch-fg-stage/partial-qc2-transfer"
        pack_url = "/api/dispatch-fg-stage/partial-packaging-transfer"
        self.assert_response(self.client.post(qc_url, json={
            "item_id":1, "qty":5, "request_id":str(uuid4()),
        }), 200)
        request_id = str(uuid4())
        pack = {"item_id":1, "qty":5, "request_id":request_id}
        self.assert_response(self.client.post(pack_url, json={**pack, "route":"Direct Dispatch"}), 409,
                             "Direct Dispatch is not allowed")
        self.assert_response(self.client.post(pack_url, json={**pack, "route":"Wooden Packing"}), 200)
        self.assert_response(self.client.post(pack_url, json={**pack, "route":"Wooden Packing"}), 409)
        receipt = self.client.get("/api/dispatch-fg-traceability/1?request_id=" + request_id).get_json()
        self.assertEqual(receipt["request_receipt"]["to_department"], "Wooden Packing")
        self.assertEqual(self.sql("SELECT SUM(qty_available) AS available FROM dispatch_fg_stage_qty"),
                         [{"available":5}])
        self.assertEqual(self.sql("SELECT to_department,qty_moved FROM dispatch_fg_qty_movements ORDER BY id"),
                         [{"to_department":"Packaging","qty_moved":5},
                          {"to_department":"Wooden Packing","qty_moved":5}])

    def register_isolated_routes(self, module, *tables):
        for table in tables:
            definition = self.sql(f"SHOW CREATE TABLE {table}")[0]["Create Table"]
            definition = re.sub(r",\n  CONSTRAINT `[^`]+` FOREIGN KEY [^\n,]+", "", definition)
            definition = re.sub(r"CONSTRAINT `[^`]+` CHECK", "CHECK", definition)
            self.sql(definition.replace("CREATE TABLE", "CREATE TEMPORARY TABLE", 1))
        self.client.application.register_blueprint(getattr(module, "bp", None) or module.quality_check_bp)
        override = patch.object(module, "get_connection", side_effect=lambda: RequestTransaction(self.conn))
        override.start()
        self.addCleanup(override.stop)
        for bootstrap in ("ensure_permission_tables", "seed_default_permissions"):
            if hasattr(module, bootstrap):
                override = patch.object(module, bootstrap)
                override.start()
                self.addCleanup(override.stop)

    def test_sfg_rollback_rejects_stale_retry_without_repeating_audit(self):
        from routes import quality_check

        self.register_isolated_routes(quality_check, "job_card_process_days", "job_card_stage_qty", "audit_trail")
        self.sql("UPDATE job_card_items SET wip_status='Cutting' WHERE id=1")
        self.sql("""INSERT INTO job_card_process_days (job_card_no,process_name,is_completed)
                    VALUES ('TEST-JC','Drawing',1),('TEST-JC','Raw Material',1),('TEST-JC','Cutting',0)""")
        payload = {"job_card_no": "TEST-JC", "item_name": "FG",
                   "current_stage": "Cutting", "target_stage": "Raw Material"}
        url = "/api/wip/rollback"
        self.assert_response(self.client.post(url, json=payload), 200)
        self.assert_response(self.client.post(url, json=payload), 409, "Current stage changed")
        self.assertEqual(self.sql("SELECT wip_status FROM job_card_items"), [{"wip_status": "Raw Material"}])
        self.assertEqual(len(self.sql("SELECT * FROM audit_trail")), 1)

    def seed_sfg_progress(self):
        from routes import quality_check

        self.register_isolated_routes(quality_check, "job_card_process_days", "job_card_stage_qty",
                                      "job_card_qty_movements", "audit_trail")
        # This fixture has no child-C links. The real recursive query cannot
        # reopen the isolated MySQL temporary process table under two aliases.
        children = patch.object(quality_check, "_get_pending_c_child_gate_rows", return_value=[])
        children.start()
        self.addCleanup(children.stop)
        self.sql("UPDATE job_cards SET child_code='TEST-SFG'")
        self.sql("""UPDATE job_card_items SET wip_status='Raw Material', job_card_qty=5, so_qty=5,
                    actual_qty=5, pending_qty=0 WHERE id=1""")
        self.sql("""INSERT INTO job_card_process_days (job_card_no,process_name,is_completed)
                    VALUES ('TEST-JC','Drawing',1),('TEST-JC','Raw Material',0),('TEST-JC','Cutting',0),
                           ('TEST-JC','Quality Check',0),('TEST-JC','Store',0)""")

    def test_sfg_quantity_advance_readback_and_replay(self):
        self.seed_sfg_progress()
        url = "/api/wip/update"
        payload = {"job_card_no":"TEST-JC", "item_name":"FG", "new_stage":"Cutting", "actual_qty":5,
                   "pq_sfg_partial":True, "source_process":"Raw Material", "pq_request_id":"123456789"}
        self.assert_response(self.client.post(url, json={**payload, "actual_qty":6}), 409)
        self.assert_response(self.client.post(url, json=payload), 200)
        self.assert_response(self.client.post(url, json=payload), 409)
        self.assertEqual(self.sql("SELECT wip_status FROM job_card_items"), [{"wip_status":"Cutting"}])
        self.assertEqual(self.sql("SELECT qty_moved FROM job_card_qty_movements WHERE source_type='WIP_PARTIAL'"),
                         [{"qty_moved":5}])
        response = self.client.get("/api/quality_check/fetch/TEST-JC?movement_request=123456789")
        self.assert_response(response, 200)
        self.assertEqual(response.get_json()["movement_receipt"]["qty_moved"], 5)

    def test_billing_recovers_saved_reference_and_rejects_duplicate(self):
        from routes import dispatch_planning

        self.register_isolated_routes(dispatch_planning, "dispatch_so_billing_entries")

        def fixture_details(cur, fg_item_id, fg, allocation_id):
            cur.execute("SELECT COUNT(*) AS count, COALESCE(SUM(billed_qty),0) AS qty FROM dispatch_so_billing_entries")
            tally = cur.fetchone()
            qty = int(tally["qty"])
            return {"so_no":"TEST-SO", "fg_item_code":"TEST-FG", "work_order_no":"TEST-WO",
                    "customer_name":"Test", "billing_term":"CR", "unit_rate":"10.0000",
                    "billed_qty":qty, "remaining_qty":5-qty, "so_qty":5,
                    "bill_count":tally["count"], "billed_amount":str(qty*10),
                    "can_bill":qty<5, "blocked_reason":None}

        with patch.object(dispatch_planning, "_partial_billing_details", side_effect=fixture_details):
            request_id = str(uuid4())
            url = "/api/dispatch-planning/partial-billing/entries"
            payload = {"item_id":1, "billed_qty":2, "expected_billed_qty":0, "request_id":request_id}
            self.assert_response(self.client.post(url, json={**payload, "billed_qty":6}), 409, "exceeds remaining")
            saved = self.client.post(url, json=payload)
            self.assert_response(saved, 200)
            self.assert_response(self.client.post(url, json=payload), 409, "already recorded")
            response = self.client.get("/api/dispatch-planning/partial-billing/preview/1?request_id=" + request_id)
            self.assert_response(response, 200)
            self.assertEqual(response.get_json()["request_receipt"]["id"], saved.get_json()["billing_id"])
            self.assertEqual(response.get_json()["billed_qty"], 2)
        self.assertEqual(len(self.sql("SELECT * FROM dispatch_so_billing_entries")), 1)

    def journey_keys(self):
        response = self.client.get("/api/dispatch-planning/fg-journey/1")
        self.assert_response(response, 200)
        return [stage["key"] for stage in response.get_json()["journey"]["product_flow"]["ordered_stages"]]

    def test_standard_journey_routes_require_actual_operations(self):
        from routes import dispatch_fg_journey, dispatch_planning, dispatch_so_billing

        self.register_isolated_routes(dispatch_fg_journey)
        self.register_isolated_routes(dispatch_planning, "dispatch_wo_so_allocations")
        planned = {("TEST-SO", "TEST-WO", "TEST-FG"): {"fg_qty_status": "OK", "calculated_fg_qty": 5}}
        dispatch = {"item_id": 1, "actual_dispatch_date": date.today().isoformat()}
        initial = ["ppc", "quality", "assembly", "packaging"]
        families = ("Locking Assembly MODEL:N250", "TENSIONER NUT MODEL:TNS M64x4p", "Adeptor Sleeve 18 X 25")
        routes = ((name, route) for name in families for route in ("Store", "Direct Dispatch"))
        for name, route in routes:
            with self.subTest(name=name, route=route), patch.object(
                dispatch_planning, "_dispatch_fg_batch", return_value=planned
            ), patch.object(
                dispatch_so_billing, "billing_for_fg", return_value={"billing_status": "Done"}
            ), patch.object(dispatch_so_billing, "billing_complete", return_value=True):
                self.sql("SAVEPOINT family_fixture")
                try:
                    self.sql("UPDATE job_cards SET assembly_name=%s", (name,))
                    self.sql("DELETE FROM dispatch_fg_operations")
                    self.assertEqual(self.journey_keys(), initial)
                    self.assert_response(self.store(), 409, "Packaging is not completed")
                    self.assert_response(self.client.post("/api/dispatch-fg-stage/next", json={
                        "item_id": 1, "stage": "assembly_pack", "qty": 5,
                    }), 200)
                    self.assertEqual(self.journey_keys(), initial)
                    self.assertEqual(self.sql("SELECT * FROM dispatch_fg_qty_movements"), [])
                    final = initial + ["dispatch"]
                    if route == "Store":
                        self.role("quality")
                        self.assert_response(self.quantity_store(5), 403)
                        self.role("admin")
                        self.assert_response(self.quantity_store(5), 200)
                        final = initial + ["store", "dispatch"]
                        self.assertEqual(self.journey_keys(), final)
                        self.assert_response(self.client.post(
                            "/api/dispatch-planning/mark-dispatched", json=dispatch
                        ), 409, "Store approval not Approved")
                        self.sql("UPDATE dispatch_planning_approvals SET store_status='Approved'")
                    self.assert_response(self.client.post(
                        "/api/dispatch-planning/mark-dispatched", json=dispatch
                    ), 200)
                    self.assertEqual(self.journey_keys(), final)
                    self.assertEqual(self.sql("SELECT is_dispatched FROM dispatch_planning_approvals"),
                                     [{"is_dispatched": 1}])
                finally:
                    self.role("admin")
                    self.sql("ROLLBACK TO SAVEPOINT family_fixture")

    def test_locking_assembly_transfer_opens_only_the_recorded_destination(self):
        from routes import dispatch_fg_journey, dispatch_planning, dispatch_so_billing

        self.register_isolated_routes(dispatch_fg_journey)
        self.sql("UPDATE job_cards SET assembly_name='LOCKING ASSEMBLY MODEL:N250'")
        initial = ["ppc", "quality", "assembly", "packaging"]
        with patch.object(dispatch_planning, "_dispatch_fg_batch", return_value={}), patch.object(
            dispatch_so_billing, "billing_for_fg", return_value={"billing_status": "Pending", "bill_count": 0}
        ):
            for route, department, key in (("Store", "Store Pending", "store"),
                                           ("Wooden Packing", "Wooden Packing", "wooden_packing")):
                with self.subTest(route=route):
                    self.sql("SAVEPOINT case_route")
                    try:
                        self.assertEqual(self.journey_keys(), initial)
                        operations = self.sql("SELECT * FROM dispatch_fg_operations")
                        approvals = self.sql("SELECT * FROM dispatch_planning_approvals")
                        url = "/api/dispatch-fg-stage/partial-packaging-transfer"
                        payload = {"item_id": 1, "qty": 5, "route": route, "request_id": str(uuid4())}
                        self.role("quality")
                        self.assert_response(self.client.post(url, json=payload), 403)
                        self.role("admin")
                        self.assert_response(self.client.post(url, json={**payload, "qty": 6}), 409, "quantity")
                        self.assert_response(self.client.post(url, json={**payload, "route": "Direct Dispatch"}), 409)
                        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_stage_qty"), [])
                        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_qty_movements"), [])
                        self.assert_response(self.client.post(url, json=payload), 200)
                        self.assertEqual(self.journey_keys(), initial + [key])
                        self.assertEqual(self.sql("SELECT * FROM dispatch_fg_operations"), operations)
                        self.assertEqual(self.sql("SELECT * FROM dispatch_planning_approvals"), approvals)
                        self.assertEqual(self.sql("SELECT to_department, qty_moved FROM dispatch_fg_qty_movements"),
                                         [{"to_department": department, "qty_moved": 5}])
                        self.assert_response(self.client.post(url, json=payload), 409)
                    finally:
                        self.role("admin")
                        self.sql("ROLLBACK TO SAVEPOINT case_route")

    def test_clutch_journey_reveals_qc2_packaging_and_wooden_contextually(self):
        from routes import dispatch_fg_journey, dispatch_planning, dispatch_so_billing

        self.register_isolated_routes(dispatch_fg_journey)
        self.sql("DELETE FROM dispatch_fg_operations")
        initial = ["ppc", "quality", "assembly"]
        with patch.object(dispatch_planning, "_dispatch_fg_batch", return_value={}), patch.object(
            dispatch_so_billing, "billing_for_fg", return_value={"billing_status": "Pending", "bill_count": 0}
        ):
            self.assertEqual(self.journey_keys(), initial)
            self.operation("Assembly", "Completed")
            self.assertEqual(self.journey_keys(), initial + ["assembly_qc"])
            self.operation("Assembly QC2", "Approved")
            self.assertEqual(self.journey_keys(), initial + ["assembly_qc", "packaging"])
            self.operation("Packaging", "Completed")
            self.operation("Wooden Packing", "In Progress")
            tail = initial + ["assembly_qc", "packaging", "wooden_packing"]
            self.assertEqual(self.journey_keys(), tail)
            self.assert_response(self.wooden(5), 200)
            self.assertEqual(self.journey_keys(), tail + ["dispatch"])

    def test_actual_dispatch_records_stock_once_and_blocks_repeat(self):
        from routes import dispatch_planning, dispatch_so_billing

        self.register_isolated_routes(dispatch_planning, "dispatch_wo_so_allocations")
        self.tracked_stock()
        self.operation("Wooden Packing", "Completed")
        planned = {("TEST-SO", "TEST-WO", "TEST-FG"): {"fg_qty_status":"OK", "calculated_fg_qty":5}}
        url = "/api/dispatch-planning/mark-dispatched"
        payload = {"item_id":1, "actual_dispatch_date":date.today().isoformat()}
        with patch.object(dispatch_planning, "_dispatch_fg_batch", return_value=planned), patch.object(
            dispatch_so_billing, "billing_for_fg", return_value=None
        ), patch.object(dispatch_so_billing, "billing_complete", side_effect=[False, True, True]):
            self.assert_response(self.client.post(url, json=payload), 409, "Sales Billing not completed")
            details = self.client.get("/api/dispatch-planning/assembly-details/1")
            self.assert_response(details, 200)
            self.assertTrue(details.get_json()["dispatch_eligibility"]["eligible"])
            self.assert_response(self.client.post(url, json=payload), 200)
            self.assert_response(self.client.post(url, json=payload), 409, "already dispatched")
        self.assertEqual(self.sql("SELECT qty_moved FROM dispatch_fg_qty_movements WHERE source_type='FG_ACTUAL_DISPATCH'"),
                         [{"qty_moved":5}])
        self.assertEqual(self.sql("SELECT qty_available FROM dispatch_fg_stage_qty WHERE department='Wooden Packing'"),
                         [{"qty_available":0}])
