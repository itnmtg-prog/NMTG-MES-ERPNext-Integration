"""Pure-domain tests and opt-in tests against a disposable MySQL-compatible DB.

Set ATTENDANCE_MYSQL_TEST_SOCKET to a private test server's Unix socket, or
ATTENDANCE_MYSQL_TEST_CONFIG to a JSON mysql.connector connection dictionary.
The real-engine tests create/drop only their own UUID-named test database.
All people and audit identities below are synthetic.
"""

import csv
import io
import json
import os
import threading
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor

from attendance_module.domain import (ConflictError, MINUTE_OPTIONS, ValidationError,
                                      validate_date, validate_entries, validate_range)
from attendance_module.maintenance import schema_statements
from attendance_module.store import AttendanceStore


def entry(person="TEST-001", status="present", overtime=0, leave=0, notes=""):
    return {"person_id": person, "status": status, "overtime_minutes": overtime,
            "short_leave_minutes": leave, "notes": notes}


class AttendanceDomainTests(unittest.TestCase):
    def test_new_save_requires_immutable_audit_user_id_before_connecting(self):
        store = AttendanceStore(lambda: self.fail("Invalid identity must not connect or mutate"))
        with self.assertRaises(ValidationError):
            store.save({"date": "2026-11-19", "expected_revision": 0, "entries": [entry()]}, actor="test-auditor")

    def test_exact_time_options_and_absent_rules(self):
        for duration in MINUTE_OPTIONS:
            self.assertEqual(validate_entries([entry(overtime=duration, leave=duration)])[0]["overtime_minutes"], duration)
        for invalid in (True, 15, -30, 400, 1.5, "30", None):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                validate_entries([entry(overtime=invalid)])
        for invalid in ([], [entry(status="absent", overtime=30)], [entry(status=None, notes="not cleared")], [entry(), entry()]):
            with self.assertRaises(ValidationError):
                validate_entries(invalid)

    def test_gregorian_dates_and_bounded_inclusive_ranges(self):
        self.assertEqual(validate_range("2024-02-28", "2024-02-29")[2], 2)
        for invalid in ("2026-02-29", "2026-11-31", "1999-01-01", "2101-01-01", "2026-1-01"):
            with self.assertRaises(ValidationError):
                validate_date(invalid)
        with self.assertRaises(ValidationError):
            validate_range("2026-11-20", "2026-11-19")
        with self.assertRaises(ValidationError):
            validate_range("2024-01-01", "2025-01-01")


@unittest.skipUnless(os.environ.get("ATTENDANCE_MYSQL_TEST_SOCKET") or os.environ.get("ATTENDANCE_MYSQL_TEST_CONFIG"), "Configure an isolated MySQL test server")
class AttendanceMySQLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import mysql.connector
        cls.driver = mysql.connector
        cls.server_config = json.loads(os.environ["ATTENDANCE_MYSQL_TEST_CONFIG"]) if os.environ.get("ATTENDANCE_MYSQL_TEST_CONFIG") else {
            "unix_socket": os.environ["ATTENDANCE_MYSQL_TEST_SOCKET"], "user": "root", "password": ""}
        cls.server_config.pop("database", None)
        cls.server_config.pop("autocommit", None)
        cls.database = "attendance_test_store_" + uuid.uuid4().hex[:12]
        connection = cls.driver.connect(**cls.server_config)
        cursor = connection.cursor()
        cursor.execute(f"CREATE DATABASE `{cls.database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_bin")
        cursor.close()
        connection.close()
        connection = cls.connect()
        cursor = connection.cursor()
        for statement in schema_statements():
            cursor.execute(statement)
        connection.commit()
        cursor.close()
        connection.close()

    @classmethod
    def connect(cls):
        return cls.driver.connect(**cls.server_config, database=cls.database, autocommit=False)

    @classmethod
    def tearDownClass(cls):
        connection = cls.driver.connect(**cls.server_config)
        cursor = connection.cursor()
        cursor.execute(f"DROP DATABASE `{cls.database}`")
        cursor.close()
        connection.close()

    def setUp(self):
        connection = self.connect()
        cursor = connection.cursor()
        for table in ("attendance_audit", "attendance_records", "attendance_days", "attendance_roster_revisions", "attendance_people"):
            cursor.execute(f"DELETE FROM {table}")
        cursor.executemany("INSERT INTO attendance_people(id,name,department,source_sheet,source_row,is_active) VALUES(%s,%s,%s,%s,%s,%s)", [
            ("TEST-001", "Test Person Alpha", "Test Department", "TestSheet", 2, 1),
            ("TEST-002", "+Test Person Beta", "Test Department", "TestSheet", 3, 1),
            ("TEST-003", "Test Archived Person", "Test Archive", "TestSheet", 4, 0)])
        cursor.execute("INSERT INTO attendance_roster_revisions VALUES(2,%s,'Synthetic test roster.xlsx',2)", ("2026-11-19T00:00:00.000Z",))
        connection.commit()
        cursor.close()
        connection.close()
        self.store = AttendanceStore(self.connect)

    def save(self, entries, revision=0, day="2026-11-19"):
        return self.store.save({"date": day, "expected_revision": revision, "entries": entries}, actor="test-auditor", actor_user_id=7)

    def test_persistence_independent_dates_clearing_and_real_audit_identity(self):
        self.save([entry(overtime=90, leave=45, notes="Both separate"), entry("TEST-002", "absent")])
        self.save([entry(status="absent")], day="2026-11-20")
        reopened = AttendanceStore(self.connect)
        self.assertEqual(reopened.day("2026-11-19")["entries"][0]["overtime_minutes"], 90)
        self.assertEqual(reopened.day("2026-11-20")["entries"][0]["status"], "absent")
        cleared = self.save([entry(status=None)], revision=1)
        self.assertEqual([row["person_id"] for row in cleared["entries"]], ["TEST-002"])
        change = self.store.audit("2026-11-19")["changes"][0]
        self.assertIsNone(change["current"])
        self.assertEqual(change["previous"]["short_leave_minutes"], 45)
        self.assertEqual((change["actor"], change["actor_user_id"]), ("test-auditor", 7))

    def test_two_concurrent_editors_get_one_commit_and_one_conflict(self):
        barrier = threading.Barrier(2)
        def submit(person):
            barrier.wait(timeout=5)
            try:
                self.save([entry(person)])
                return "saved"
            except ConflictError:
                return "conflict"
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(submit, ["TEST-001", "TEST-002"]))
        self.assertCountEqual(results, ["saved", "conflict"])
        self.assertEqual(self.store.day("2026-11-19")["revision"], 1)
        self.assertEqual(len(self.store.audit("2026-11-19")["changes"]), 1)

    def test_database_failure_rolls_back_records_audit_and_day_revision(self):
        connection = self.connect()
        cursor = connection.cursor()
        cursor.execute("CREATE TRIGGER attendance_test_audit_failure BEFORE INSERT ON attendance_audit FOR EACH ROW "
                       "BEGIN IF NEW.person_id='TEST-002' THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Synthetic audit failure'; END IF; END")
        connection.commit()
        cursor.close()
        connection.close()
        try:
            with self.assertRaises(self.driver.Error):
                self.save([entry(), entry("TEST-002")])
            self.assertEqual(self.store.day("2026-11-19")["revision"], 0)
            self.assertEqual(self.store.day("2026-11-19")["entries"], [])
            self.assertEqual(self.store.audit("2026-11-19")["changes"], [])
        finally:
            connection = self.connect()
            cursor = connection.cursor()
            cursor.execute("DROP TRIGGER attendance_test_audit_failure")
            cursor.close()
            connection.close()

    def test_archive_scope_reports_csv_and_portable_backup(self):
        self.save([entry(overtime=90, leave=30, notes="=Test formula"), entry("TEST-002", "absent")])
        connection = self.connect()
        cursor = connection.cursor()
        cursor.execute("INSERT INTO attendance_records VALUES('2026-11-19','TEST-003','present',45,0,'Retained archived history','2026-11-19T01:00:00.000Z')")
        connection.commit()
        cursor.close()
        connection.close()
        report = self.store.report("2026-11-19", "2026-11-20")
        self.assertEqual(report["totals"], {"present_days": 1, "absent_days": 1, "unmarked_days": 2,
                                             "overtime_minutes": 90, "short_leave_minutes": 30})
        all_people = self.store.report("2026-11-19", "2026-11-20", include_archived=True)
        self.assertEqual((len(all_people["rows"]), all_people["totals"]["overtime_minutes"]), (3, 135))
        self.assertEqual(len(self.store.day("2026-11-19")["entries"]), 2)
        self.assertEqual(len(self.store.records("2026-11-19", "2026-11-20")["entries"]), 2)
        self.assertEqual(self.store.records("2026-11-19", "2026-11-20", "TEST-003")["entries"][0]["overtime_minutes"], 45)
        with self.assertRaises(ValidationError):
            self.save([entry("TEST-003")], revision=1)
        rows = list(csv.reader(io.StringIO(self.store.csv_export("2026-11-19", "2026-11-19").lstrip("\ufeff"))))
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[1][7].startswith("'="))
        self.assertTrue(rows[2][2].startswith("'+"))
        backup = self.store.backup()
        self.assertEqual(backup["format"], "attendance-register-v1")
        self.assertEqual(len(backup["people"]), 3)
        self.assertEqual(len(backup["attendance"]), 3)
        self.assertEqual(backup["audit"][0]["actor_user_id"], 7)
        self.assertEqual(backup["roster_revisions"][0]["version"], 2)


if __name__ == "__main__":
    unittest.main()
