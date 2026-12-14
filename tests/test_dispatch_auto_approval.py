"""Reference WO approval tests using rollback-only LOCAL MySQL fixtures."""

import os
import unittest
from unittest.mock import patch

from flask import Flask, jsonify

from db import DB_CONFIG, get_connection
from routes.dispatch_auto_approval import SYSTEM_AUTHOR, synchronize_automatic_approvals
from routes.quality_check import _nmtg_auto_approval_after_traceability_v22
from test_dispatch_fg_completion import RequestTransaction


class ApprovalTransaction(RequestTransaction):
    def cursor(self, **kwargs):
        return ApprovalCursor(super().cursor(**kwargs))


class ApprovalCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def execute(self, query, params=()):
        if "WITH RECURSIVE assembly_tree" in query:
            # Supply the fixture hierarchy directly. MySQL cannot reopen a
            # temporary BOM table through the recursive CTE's two consumers.
            start = query.index("WITH RECURSIVE assembly_tree")
            end = query.index("SELECT\n                jc.so_no", start)
            roots = ",".join(["%s"] * query[start:end].count("%s"))
            fixture = DispatchAutoApprovalTests
            rows = [(fixture.fg, child, 2 if item == 5707 else 1) for _, child, item in fixture.cards]
            values = " UNION ALL ".join(
                ["SELECT %s AS root_parent_code, %s AS child_code, %s AS level_no"] * len(rows)
            )
            query = query[:start] + f"""WITH assembly_tree AS (
                SELECT root_parent_code, child_code, level_no
                FROM ({values}) AS fixture_tree WHERE root_parent_code IN ({roots})
            )
            """ + query[end:]
            params = tuple(value for row in rows for value in row) + params
        return self.cursor.execute(query, params)

    def __getattr__(self, name):
        return getattr(self.cursor, name)


@unittest.skipUnless(os.environ.get("JMS_TEST_LOCAL_FG") == "1", "opt-in LOCAL MySQL test")
class DispatchAutoApprovalTests(unittest.TestCase):
    wo = "W000067260"
    fg = "NFLCA0000196"
    cards = (
        ("0000117458", "NAFRN0000111", 5704),
        ("0000117459", "NARRN0000111", 5705),
        ("0000117460", "NAINR0000410", 5706),
        ("0000117462", "NCONS0001936", 5707),
        ("0000117463", "NAOTR0000371", 5708),
    )

    def setUp(self):
        self.assertIn(DB_CONFIG["host"], ("127.0.0.1", "localhost", "::1"))
        self.conn = get_connection()
        self.addCleanup(self.conn.close)
        self.addCleanup(self.conn.rollback)
        for name, columns in {
            "job_cards": """job_card_no VARCHAR(50) PRIMARY KEY, so_no VARCHAR(50), work_order_no VARCHAR(50),
                            customer_name VARCHAR(100), parent_code VARCHAR(30), assembly_name VARCHAR(100),
                            child_code VARCHAR(30)""",
            "job_card_items": "id INT PRIMARY KEY, job_card_no VARCHAR(50), item_name VARCHAR(100), is_deleted INT DEFAULT 0",
            "items": "item_code VARCHAR(30) PRIMARY KEY, item_description VARCHAR(100)",
            "job_card_process_days": """id INT PRIMARY KEY AUTO_INCREMENT, job_card_no VARCHAR(50),
                                        process_name VARCHAR(100), is_completed INT, out_time DATETIME""",
            "dispatch_planning_approvals": """job_card_item_id INT PRIMARY KEY, is_dispatched INT DEFAULT 0,
                ppc_status VARCHAR(30) DEFAULT 'Pending', ppc_note VARCHAR(100), ppc_updated_by VARCHAR(100),
                ppc_updated_at DATETIME, quality_status VARCHAR(30) DEFAULT 'Pending', quality_note VARCHAR(100),
                quality_updated_by VARCHAR(100), quality_updated_at DATETIME""",
        }.items():
            self.sql(f"CREATE TEMPORARY TABLE {name} ({columns}) ENGINE=InnoDB")

        for card, child, item in self.cards:
            is_nested = item == 5707
            description = "Outer ring - C" if is_nested else "Assembled SFG"
            self.add_card(card, child, item, self.wo, "S46548", description)
            # A direct SFG can be verified without an item-master description.
            if item != 5708:
                self.sql("INSERT INTO items VALUES (%s,%s)", (child, description))
            self.sql("INSERT INTO dispatch_planning_approvals (job_card_item_id,is_dispatched) VALUES (%s,1)",
                     (item,))
            self.stage(card, "CNC Machining 1st Side", int(is_nested))
            self.stage(card, "Quality Check", int(is_nested))
            self.stage(card, "Store", 0)

        self.add_card("OTHER-WO", "NAFRN0000111", 5709, "W000067261", "S46548")
        self.add_card("OTHER-SO", "NAFRN0000111", 5710, self.wo, "OTHER-SO")
        for card in ("OTHER-WO", "OTHER-SO"):
            self.stage(card, "CNC Machining 1st Side", 0)
            self.stage(card, "Quality Check", 0)

    def sql(self, query, args=()):
        with self.conn.cursor(dictionary=True) as cur:
            cur.execute(query, args)
            return cur.fetchall() if cur.with_rows else None

    def add_card(self, card, child, item, wo, so, description="Assembled SFG"):
        self.sql("INSERT INTO job_cards VALUES (%s,%s,%s,'Fixture',%s,'LOCKING ASSEMBLY MODEL:N7015.0',%s)",
                 (card, so, wo, self.fg, child))
        self.sql("INSERT INTO job_card_items (id,job_card_no,item_name) VALUES (%s,%s,%s)",
                 (item, card, description))

    def stage(self, card, process, completed):
        self.sql("INSERT INTO job_card_process_days (job_card_no,process_name,is_completed) VALUES (%s,%s,%s)",
                 (card, process, completed))

    def complete_reference(self, process):
        self.sql("""UPDATE job_card_process_days SET is_completed=1
                    WHERE job_card_no IN (%s,%s,%s,%s) AND process_name=%s""",
                 tuple(card for card, _, item in self.cards if item != 5707) + (process,))

    def synchronize(self, card="0000117458"):
        return synchronize_automatic_approvals(ApprovalTransaction(self.conn), job_card_no=card)

    def statuses(self, item=5704):
        row = self.sql("SELECT ppc_status,quality_status FROM dispatch_planning_approvals WHERE job_card_item_id=%s",
                       (item,))[0]
        return row["ppc_status"], row["quality_status"]

    def test_reference_group_uses_flags_only_and_writes_primary_item(self):
        self.assertEqual(self.synchronize("117458"), 0)
        self.assertEqual(self.statuses(), ("Pending", "Pending"))
        self.complete_reference("CNC Machining 1st Side")
        self.sql("""UPDATE job_card_process_days SET is_completed=0
                    WHERE job_card_no='0000117463' AND process_name='CNC Machining 1st Side'""")
        self.assertEqual(self.synchronize(), 0)
        self.complete_reference("CNC Machining 1st Side")
        self.assertEqual(self.synchronize(), 1)
        self.assertEqual(self.statuses(), ("Approved", "Pending"))
        self.complete_reference("Quality Check")
        self.assertEqual(self.synchronize(), 1)
        self.assertEqual(self.statuses(), ("Approved", "Approved"))
        self.assertEqual(self.synchronize(), 0)
        self.assertEqual(self.statuses(5705), ("Pending", "Pending"))
        self.assertEqual(self.sql("SELECT * FROM dispatch_planning_approvals WHERE job_card_item_id IN (5709,5710)"), [])
        self.assertEqual(self.sql("SELECT DISTINCT out_time FROM job_card_process_days"), [{"out_time": None}])
        self.assertEqual(self.sql("SELECT ppc_updated_by,quality_updated_by,is_dispatched "
                                  "FROM dispatch_planning_approvals WHERE job_card_item_id=5704"),
                         [{"ppc_updated_by": SYSTEM_AUTHOR, "quality_updated_by": SYSTEM_AUTHOR, "is_dispatched": 1}])

    def test_manual_ppc_hold_blocks_auto_approval(self):
        self.complete_reference("CNC Machining 1st Side")
        self.complete_reference("Quality Check")
        self.sql("""UPDATE dispatch_planning_approvals SET ppc_status='On Hold',
                    ppc_updated_by='Supervisor',ppc_note='Manual hold' WHERE job_card_item_id=5704""")
        original = self.sql("SELECT * FROM dispatch_planning_approvals ORDER BY job_card_item_id")
        self.assertEqual(self.synchronize(), 0)
        self.assertEqual(self.sql("SELECT * FROM dispatch_planning_approvals ORDER BY job_card_item_id"), original)

    def test_manual_qc_rejection_is_preserved(self):
        self.complete_reference("CNC Machining 1st Side")
        self.complete_reference("Quality Check")
        self.sql("""UPDATE dispatch_planning_approvals SET quality_status='Rejected',
                    quality_updated_by='Inspector' WHERE job_card_item_id=5704""")
        self.assertEqual(self.synchronize(), 1)
        self.assertEqual(self.statuses(), ("Approved", "Rejected"))

    def test_wo_without_so_and_no_direct_bom_uses_grouped_cards(self):
        self.add_card("NO-SO", "UNLISTED-SFG", 5711, "WO-WITHOUT-SO", "")
        self.stage("NO-SO", "CNC", 1)
        self.stage("NO-SO", "Quality Check", 1)
        self.assertEqual(self.synchronize("NO-SO"), 2)
        self.assertEqual(self.statuses(5711), ("Approved", "Approved"))

    def test_requires_every_qc_occurrence_and_does_not_use_timestamps(self):
        self.add_card("MULTI-QC", "UNLISTED-SFG", 5712, "WO-MULTI-QC", "TEST-SO")
        for process, completed in (("CNC", 1), ("Quality Check", 0), ("Slitting", 1), ("Quality Check", 1)):
            self.stage("MULTI-QC", process, completed)
        self.sql("UPDATE job_card_process_days SET out_time=NOW() WHERE job_card_no='MULTI-QC' AND is_completed=0")
        self.assertEqual(self.synchronize("MULTI-QC"), 1)
        self.assertEqual(self.statuses(5712), ("Approved", "Pending"))
        self.sql("UPDATE job_card_process_days SET is_completed=1 WHERE job_card_no='MULTI-QC'")
        self.assertEqual(self.synchronize("MULTI-QC"), 1)
        self.assertEqual(self.statuses(5712), ("Approved", "Approved"))

    def test_final_stage_event_syncs_without_next_stage_label(self):
        self.complete_reference("CNC Machining 1st Side")
        self.complete_reference("Quality Check")
        app = Flask(__name__)
        with app.test_request_context("/api/wip/update", method="POST", json={"job_card_no": self.cards[0][0]}):
            with patch("routes.quality_check.get_connection", side_effect=lambda: ApprovalTransaction(self.conn)):
                response = jsonify(success=True, old_stage="Quality Check", new_stage="Quality Check")
                self.assertIs(_nmtg_auto_approval_after_traceability_v22(response), response)
        self.assertEqual(self.statuses(), ("Approved", "Approved"))
