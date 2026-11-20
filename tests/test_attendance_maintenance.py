"""Synthetic setup/import fixtures. Never read or commit the private real roster."""

import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid

from attendance_module.domain import ValidationError, validate_backup
from attendance_module.maintenance import load_roster, setup_attendance
from attendance_module.store import AttendanceStore


def synthetic_roster(folder):
    people = [{"id": "TEST-001", "name": "Test Current Person", "department": "Test Production",
               "source_sheet": "TestSheet", "source_row": 2, "is_active": 1}]
    archived = [{"id": "TEST-002", "name": "Test Former Person", "department": "Test Archive",
                 "source_sheet": "TestSheet", "source_row": 3, "is_active": 0}]
    metadata = {"version": 2, "filename": "Synthetic revised test.xlsx", "sheet": "TestSheet", "count": 1, "archived_count": 1}
    for filename, payload in (("people.json", people), ("archived_people.json", archived), ("roster_metadata.json", metadata)):
        (folder / filename).write_text(json.dumps(payload), encoding="utf-8")
    return people, archived


def old_backup(people, archived):
    stamp = "2026-11-18T01:00:00.000Z"
    record = {"person_id": archived[0]["id"], "status": "present", "overtime_minutes": 90,
              "short_leave_minutes": 45, "notes": "Synthetic retained history", "updated_at": stamp}
    return {"format": "attendance-register-v1", "exported_at": stamp,
            "people": [{key: value for key, value in p.items() if key != "is_active"} for p in people + archived],
            "attendance_days": [{"date": "2026-11-18", "revision": 7, "updated_at": stamp, "write_token": "old-test-token"}],
            "attendance": [{"date": "2026-11-18", **record}],
            "audit": [{"id": 37, "date": "2026-11-18", "person_id": record["person_id"], "previous_json": None,
                       "current_json": json.dumps(record), "changed_at": stamp, "actor": "legacy-test-actor"}]}


class AttendanceBackupValidationTests(unittest.TestCase):
    def test_old_backup_defaults_and_invalid_references(self):
        with tempfile.TemporaryDirectory() as temporary:
            people, archived = synthetic_roster(Path(temporary))
            backup = old_backup(people, archived)
            validated = validate_backup(backup)
            self.assertEqual(validated["roster_revisions"], [])
            self.assertEqual([p["is_active"] for p in validated["people"]], [1, 1])
            self.assertIsNone(validated["audit"][0]["actor_user_id"])
            backup["attendance"][0]["person_id"] = "TEST-MISSING"
            with self.assertRaises(ValidationError):
                validate_backup(backup)

    def test_private_roster_counts_are_validated_before_connecting(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            synthetic_roster(folder)
            self.assertEqual(len(load_roster(folder)["people"]), 1)
            metadata = json.loads((folder / "roster_metadata.json").read_text())
            metadata["count"] = 99
            (folder / "roster_metadata.json").write_text(json.dumps(metadata))
            with self.assertRaises(ValidationError):
                setup_attendance(folder, connection_factory=lambda: self.fail("Invalid input must not connect or write"))


@unittest.skipUnless(os.environ.get("ATTENDANCE_MYSQL_TEST_SOCKET") or os.environ.get("ATTENDANCE_MYSQL_TEST_CONFIG"), "Configure an isolated MySQL test server")
class AttendanceMaintenanceMySQLTests(unittest.TestCase):
    def setUp(self):
        import mysql.connector
        self.driver = mysql.connector
        self.server_config = json.loads(os.environ["ATTENDANCE_MYSQL_TEST_CONFIG"]) if os.environ.get("ATTENDANCE_MYSQL_TEST_CONFIG") else {
            "unix_socket": os.environ["ATTENDANCE_MYSQL_TEST_SOCKET"], "user": "root", "password": ""}
        self.server_config.pop("database", None)
        self.server_config.pop("autocommit", None)
        self.database = "attendance_test_maintenance_" + uuid.uuid4().hex[:12]
        self.temp = tempfile.TemporaryDirectory()
        self.roster_dir = Path(self.temp.name)
        self.people, self.archived = synthetic_roster(self.roster_dir)
        connection = self.driver.connect(**self.server_config)
        cursor = connection.cursor()
        cursor.execute(f"CREATE DATABASE `{self.database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_bin")
        cursor.close()
        connection.close()
        connection = self.connect()
        cursor = connection.cursor()
        cursor.execute("CREATE TABLE users(id INT NOT NULL PRIMARY KEY,username VARCHAR(100),full_name VARCHAR(200),role VARCHAR(64),is_active TINYINT NOT NULL) ENGINE=InnoDB")
        cursor.execute("CREATE TABLE system_pages(page_key VARCHAR(64) PRIMARY KEY,label VARCHAR(100) NOT NULL,endpoint VARCHAR(100),path VARCHAR(150),active_key VARCHAR(64),active_paths VARCHAR(500),icon VARCHAR(100),group_name VARCHAR(100),group_order INT,sort_order INT,is_active TINYINT NOT NULL) ENGINE=InnoDB")
        cursor.execute("CREATE TABLE role_page_permissions(role VARCHAR(64),page_key VARCHAR(64),can_access TINYINT,PRIMARY KEY(role,page_key)) ENGINE=InnoDB")
        cursor.execute("CREATE TABLE user_page_overrides(user_id INT,page_key VARCHAR(64),can_access TINYINT,note TEXT NULL,PRIMARY KEY(user_id,page_key)) ENGINE=InnoDB")
        cursor.execute("INSERT INTO users VALUES(7,'test-user','Test User','test_role',1)")
        cursor.execute("INSERT INTO system_pages VALUES('test_other','Other page','other.index','/other','other','/other','fa-folder-o','Other',1,10,1)")
        cursor.execute("INSERT INTO role_page_permissions VALUES('test_role','test_other',1)")
        cursor.execute("INSERT INTO user_page_overrides(user_id,page_key,can_access) VALUES(7,'test_other',0)")
        connection.commit()
        cursor.close()
        connection.close()

    def connect(self):
        return self.driver.connect(**self.server_config, database=self.database, autocommit=False)

    def tearDown(self):
        connection = self.driver.connect(**self.server_config)
        cursor = connection.cursor()
        cursor.execute(f"DROP DATABASE `{self.database}`")
        cursor.close()
        connection.close()
        self.temp.cleanup()

    def query(self, sql, params=None):
        connection = self.connect()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(sql, params)
        rows = cursor.fetchall() if cursor.with_rows else []
        connection.commit()
        cursor.close()
        connection.close()
        return rows

    def test_check_only_apply_idempotence_and_no_permission_grants(self):
        original_pages = self.query("SELECT * FROM system_pages")
        roles = self.query("SELECT * FROM role_page_permissions")
        overrides = self.query("SELECT * FROM user_page_overrides")
        check = setup_attendance(self.roster_dir, connection_factory=self.connect)
        self.assertEqual(check["mode"], "check")
        self.assertEqual(len(check["tables_to_create"]), 5)
        self.assertEqual(self.query("SHOW TABLES LIKE 'attendance_%'"), [])
        result = setup_attendance(self.roster_dir, apply=True, connection_factory=self.connect)
        self.assertEqual((result["active_people"], result["archived_people"], result["permission_grants_changed"]), (1, 1, 0))
        self.assertEqual(self.query("SELECT * FROM role_page_permissions"), roles)
        self.assertEqual(self.query("SELECT * FROM user_page_overrides"), overrides)
        self.assertEqual(self.query("SELECT * FROM system_pages WHERE page_key='test_other'"), original_pages)
        page = self.query("SELECT * FROM system_pages WHERE page_key='attendance'")[0]
        self.assertEqual((page["endpoint"], page["path"], page["group_name"], page["is_active"]), ("attendance.index", "/attendance", "Workforce", 1))
        self.query("UPDATE attendance_people SET name='Manual synthetic correction',is_active=1 WHERE id='TEST-002'")
        second = setup_attendance(self.roster_dir, apply=True, connection_factory=self.connect)
        self.assertFalse(second["roster_applied"])
        self.assertEqual(second["active_people"], 2)
        self.assertEqual(self.query("SELECT COUNT(*) AS total FROM attendance_roster_revisions")[0]["total"], 1)

    def test_catalogue_conflict_and_missing_rights_block_before_schema_writes(self):
        self.query("UPDATE system_pages SET path='/attendance' WHERE page_key='test_other'")
        with self.assertRaises(ValidationError):
            setup_attendance(self.roster_dir, apply=True, connection_factory=self.connect)
        self.assertEqual(self.query("SHOW TABLES LIKE 'attendance_%'"), [])
        self.query("UPDATE system_pages SET path='/other' WHERE page_key='test_other'")
        self.query("DROP TABLE user_page_overrides")
        with self.assertRaises(ValidationError):
            setup_attendance(self.roster_dir, apply=True, connection_factory=self.connect)
        self.assertEqual(self.query("SHOW TABLES LIKE 'attendance_%'"), [])

    def test_readonly_preflight_rejects_missing_runtime_user_column(self):
        pages = self.query("SELECT * FROM system_pages")
        self.query("ALTER TABLE users DROP COLUMN is_active")
        with self.assertRaisesRegex(ValidationError, "users.*is_active"):
            setup_attendance(self.roster_dir, connection_factory=self.connect)
        self.assertEqual(self.query("SHOW TABLES LIKE 'attendance_%'"), [])
        self.assertEqual(self.query("SELECT * FROM system_pages"), pages)

    def test_readonly_preflight_rejects_missing_override_note(self):
        pages = self.query("SELECT * FROM system_pages")
        self.query("ALTER TABLE user_page_overrides DROP COLUMN note")
        with self.assertRaisesRegex(ValidationError, "user_page_overrides.*note"):
            setup_attendance(self.roster_dir, connection_factory=self.connect)
        self.assertEqual(self.query("SHOW TABLES LIKE 'attendance_%'"), [])
        self.assertEqual(self.query("SELECT * FROM system_pages"), pages)

    def test_old_backup_import_retains_history_and_refuses_existing_data(self):
        backup = old_backup(self.people, self.archived)
        source = self.roster_dir / "backup.json"
        source.write_text(json.dumps(backup), encoding="utf-8")
        setup_attendance(self.roster_dir, backup_path=source, apply=True, connection_factory=self.connect)
        store = AttendanceStore(self.connect)
        self.assertEqual(store.bootstrap()["source"]["archived_count"], 1)
        self.assertEqual(store.day("2026-11-18")["revision"], 7)
        self.assertEqual(store.day("2026-11-18")["entries"], [])
        history = store.records("2026-11-18", "2026-11-18", "TEST-002")["entries"][0]
        self.assertEqual((history["overtime_minutes"], history["short_leave_minutes"]), (90, 45))
        audit = store.audit("2026-11-18")["changes"][0]
        self.assertEqual((audit["id"], audit["actor_user_id"]), (37, None))
        before = store.backup()
        with self.assertRaises(ValidationError):
            setup_attendance(self.roster_dir, backup_path=source, apply=True, connection_factory=self.connect)
        after = store.backup()
        for key in ("people", "attendance", "attendance_days", "audit", "roster_revisions"):
            self.assertEqual(after[key], before[key])
        self.assertEqual(len(validate_backup(after)["audit"]), 1)


if __name__ == "__main__":
    unittest.main()
