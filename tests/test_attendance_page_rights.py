"""Page Rights regression tests with synthetic accounts and isolated SQL data.

The adapter changes MySQL placeholders/upsert spelling only. Permission SELECTs
and their joins execute against SQLite, so these tests exercise actual filtering.
No application database, environment secrets, or real employee data is loaded.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sqlite3
import sys
import types
import unittest
from unittest.mock import patch

from flask import Flask, session

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _unconfigured_connection():
    raise AssertionError("Tests must use their isolated connection factory.")


stub_db = types.ModuleType("db")
stub_db.get_connection = _unconfigured_connection


def _isolated_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "routes" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


with patch.dict(sys.modules, {"db": stub_db}):
    rights = _isolated_module("test_rights_subject", "page_rights.py")
    access = _isolated_module("test_access_subject", "page_access.py")


class Cursor:
    def __init__(self, database):
        self.database = database
        self.cursor = database.cursor()

    def execute(self, sql, args=()):
        sql = sql.replace("%s", "?")
        if "ON DUPLICATE KEY UPDATE" in sql:
            sql = sql.split("ON DUPLICATE KEY UPDATE", 1)[0] + (
                " ON CONFLICT(user_id,page_key) DO UPDATE SET "
                "can_access=excluded.can_access,note=excluded.note"
            )
        self.cursor.execute(sql, args)
        return self

    def fetchone(self):
        row = self.cursor.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self):
        return [dict(row) for row in self.cursor.fetchall()]

    def close(self):
        self.cursor.close()


class Connection:
    def __init__(self, database):
        self.database = database

    def cursor(self, dictionary=False):
        return Cursor(self.database)

    def commit(self):
        self.database.commit()

    def rollback(self):
        self.database.rollback()

    def close(self):
        # The test owns the in-memory database's lifetime.
        pass


class AttendancePageRightsTest(unittest.TestCase):
    def setUp(self):
        self.database = sqlite3.connect(":memory:")
        self.database.row_factory = sqlite3.Row
        self.database.executescript("""
            CREATE TABLE users (
              id INTEGER PRIMARY KEY, username TEXT, full_name TEXT,
              role TEXT, is_active INTEGER NOT NULL
            );
            CREATE TABLE system_pages (
              page_key TEXT PRIMARY KEY, label TEXT, endpoint TEXT, path TEXT,
              active_key TEXT, active_paths TEXT, icon TEXT,
              group_name TEXT, group_order INTEGER, sort_order INTEGER,
              is_active INTEGER NOT NULL
            );
            CREATE TABLE role_page_permissions (
              role TEXT, page_key TEXT, can_access INTEGER,
              PRIMARY KEY(role,page_key)
            );
            CREATE TABLE user_page_overrides (
              user_id INTEGER, page_key TEXT, can_access INTEGER, note TEXT,
              PRIMARY KEY(user_id,page_key)
            );
        """)
        self.database.executemany("INSERT INTO users VALUES(?,?,?,?,?)", [
            (1001, "test_admin", "Test Administrator", "admin", 1),
            (1002, "test_operator", "Test Operator", "operator", 1),
            (1003, "test_plant", "Test Plant Account", "plant_head", 1),
            (1004, "test_special", "Test Legacy Account", "supervisor", 1),
            (1005, "test_inactive", "Test Inactive Account", "operator", 0),
        ])
        self.database.executemany("INSERT INTO system_pages VALUES(?,?,?,?,?,?,?,?,?,?,?)", [
            ("attendance", "Attendance", "", "/attendance", "attendance", "/attendance", "", "Operations", 1, 1, 1),
            ("orders", "Orders", "", "/orders", "orders", "/orders", "", "Operations", 1, 2, 1),
        ])
        # Legacy role grants intentionally exist to prove they cannot grant Attendance.
        self.database.executemany("INSERT INTO role_page_permissions VALUES(?,?,1)", [
            (role, page) for role in ("admin", "operator", "plant_head", "supervisor")
            for page in ("attendance", "orders")
        ])
        self.database.commit()
        self.connection_patch = patch.object(rights, "get_connection", self.connection)
        self.connection_patch.start()
        self.app = Flask(__name__, template_folder=str(ROOT / "templates"))
        self.app.secret_key = "synthetic-test-secret"
        self.app.config["TESTING"] = True
        self.app.register_blueprint(rights.bp)
        self.app.add_url_rule("/login", endpoint="auth.login", view_func=lambda: "login")
        self.app.add_url_rule("/welcome", endpoint="pages.welcome", view_func=lambda: "welcome")
        self.client = self.app.test_client()
        self.login(1001, "admin")

    def tearDown(self):
        self.connection_patch.stop()
        self.database.close()

    def connection(self):
        return Connection(self.database)

    def login(self, user_id, role, username="synthetic_session"):
        with self.client.session_transaction() as current:
            current.clear()
            current["user_id"] = user_id
            current["role"] = role
            current["username"] = username

    def token(self):
        response = self.client.get("/api/page-rights/catalog")
        self.assertEqual(response.status_code, 200)
        return response.get_json()["csrf_token"]

    def post(self, path, payload):
        return self.client.post(path, json=payload,
                                headers={"X-CSRF-Token": self.token(), "Origin": "http://localhost"})

    def visible(self, user_id, role, username="synthetic_session"):
        with self.app.test_request_context("/"):
            session["user_id"] = user_id
            session["role"] = role
            session["username"] = username
            cursor = Cursor(self.database)
            try:
                return {p["page_key"] for p in access.resolve_pages(cursor, user_id, role)}
            finally:
                cursor.close()

    def override(self, user_id, allowed=1):
        self.database.execute("INSERT OR REPLACE INTO user_page_overrides VALUES(?, 'attendance', ?, 'test')", (user_id, allowed))
        self.database.commit()

    def test_catalogue_marks_attendance_user_only_and_issues_session_token(self):
        response = self.client.get("/api/page-rights/catalog")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        pages = {p["page_key"]: p for group in data["groups"] for p in group["pages"]}
        self.assertIs(pages["attendance"]["user_only"], True)
        self.assertIs(pages["orders"]["user_only"], False)
        self.assertGreaterEqual(len(data["csrf_token"]), 32)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(self.token(), data["csrf_token"])

    def test_unselected_admin_plant_head_and_legacy_identity_are_denied(self):
        for user_id, role, username in [(1001, "admin", "test_admin"),
                                        (1003, "plant_head", "test_plant"),
                                        (1004, "supervisor", "gaurang")]:
            with self.subTest(role=role):
                self.assertEqual(self.visible(user_id, role, username), {"orders"})
        self.assertNotIn("attendance", self.visible(9999, "admin"))

    def test_user_grant_is_explicit_and_revoke_denies_despite_role_grant(self):
        response = self.post("/api/page-rights/user/1002", {"allowed": ["attendance", "orders"]})
        self.assertEqual(response.status_code, 200)
        row = self.database.execute("SELECT can_access FROM user_page_overrides WHERE user_id=1002 AND page_key='attendance'").fetchone()
        self.assertEqual(row[0], 1)
        state = self.client.get("/api/page-rights/user/1002").get_json()["state"]["attendance"]
        self.assertEqual(state, {"role_default": 0, "overridden": True, "allowed": 1, "user_only": True})
        self.assertIn("attendance", self.visible(1002, "operator"))
        response = self.post("/api/page-rights/user/1002", {"allowed": ["orders"]})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.database.execute("SELECT * FROM user_page_overrides WHERE user_id=1002 AND page_key='attendance'").fetchone())
        self.assertNotIn("attendance", self.visible(1002, "operator"))

    def test_role_api_rejects_attendance_and_does_not_change_other_rights(self):
        before = list(self.database.execute("SELECT * FROM role_page_permissions ORDER BY role,page_key"))
        for key in ("attendance", " attendance ", "ATTENDANCE"):
            with self.subTest(key=key):
                response = self.post("/api/page-rights/roles", {"role": "operator", "page_keys": [key, "orders"]})
                self.assertEqual(response.status_code, 400)
        self.assertEqual(list(self.database.execute("SELECT * FROM role_page_permissions ORDER BY role,page_key")), before)
        matrix = self.client.get("/api/page-rights/roles").get_json()["matrix"]
        self.assertTrue(all("attendance" not in keys for keys in matrix.values()))

    def test_disabled_account_cannot_use_or_be_granted_attendance(self):
        self.override(1005)
        self.assertNotIn("attendance", self.visible(1005, "operator"))
        state = self.client.get("/api/page-rights/user/1005").get_json()["state"]["attendance"]
        self.assertEqual(state["allowed"], 0)
        self.assertEqual(state["role_default"], 0)
        self.assertEqual(self.post("/api/page-rights/user/1005", {"allowed": ["attendance"]}).status_code, 400)

    def test_inactive_system_page_denies_even_explicit_grant(self):
        self.override(1002)
        self.database.execute("UPDATE system_pages SET is_active=0 WHERE page_key='attendance'")
        self.database.commit()
        self.assertNotIn("attendance", self.visible(1002, "operator"))
        self.assertEqual(self.post("/api/page-rights/user/1002", {"allowed": ["attendance"]}).status_code, 400)

    def test_explicit_deny_and_missing_user_never_grant_attendance(self):
        self.override(1001, 0)
        self.override(9999, 1)
        self.assertNotIn("attendance", self.visible(1001, "admin"))
        self.assertNotIn("attendance", self.visible(9999, "admin"))

    def test_other_pages_keep_role_inheritance_and_override_behavior(self):
        # The new active-account requirement is deliberately scoped to Attendance.
        self.assertIn("orders", self.visible(1005, "operator"))
        self.assertEqual(self.post("/api/page-rights/user/1002", {"allowed": ["orders"]}).status_code, 200)
        self.assertIsNone(self.database.execute("SELECT * FROM user_page_overrides WHERE user_id=1002 AND page_key='orders'").fetchone())
        self.assertIn("orders", self.visible(1002, "operator"))
        self.assertEqual(self.post("/api/page-rights/user/1002", {"allowed": []}).status_code, 200)
        self.assertEqual(self.database.execute("SELECT can_access FROM user_page_overrides WHERE user_id=1002 AND page_key='orders'").fetchone()[0], 0)
        self.assertNotIn("orders", self.visible(1002, "operator"))
        self.assertEqual(self.post("/api/page-rights/user/1002", {"allowed": ["orders"]}).status_code, 200)
        self.assertEqual(self.post("/api/page-rights/roles", {"role": "operator", "page_keys": []}).status_code, 200)
        self.assertNotIn("orders", self.visible(1002, "operator"))

    def test_admin_guard_uses_current_database_role_and_active_flag(self):
        self.login(1002, "admin")
        self.assertEqual(self.client.get("/api/page-rights/catalog").status_code, 403)
        self.login(1001, "operator")
        self.assertEqual(self.client.get("/api/page-rights/catalog").status_code, 200)
        token = self.token()
        self.database.execute("UPDATE users SET is_active=0 WHERE id=1001")
        self.database.commit()
        self.assertEqual(self.client.post("/api/page-rights/user/1002", json={"allowed": ["attendance"]}, headers={"X-CSRF-Token": token}).status_code, 403)
        self.assertEqual(self.client.get("/page-rights").status_code, 302)

    def test_both_mutating_endpoints_require_csrf_and_same_host_origin(self):
        token = self.token()
        for path, payload in [("/api/page-rights/user/1002", {"allowed": ["attendance"]}),
                              ("/api/page-rights/roles", {"role": "operator", "page_keys": []})]:
            for headers in ({}, {"X-CSRF-Token": "incorrect"}, {"X-CSRF-Token": "invalid-\u00e9"},
                            {"X-CSRF-Token": token, "Origin": "https://foreign.example"},
                            {"X-CSRF-Token": token, "Origin": "null"},
                            {"X-CSRF-Token": token, "Origin": ""}):
                with self.subTest(path=path, headers=headers):
                    self.assertEqual(self.client.post(path, json=payload, headers=headers).status_code, 403)
        self.assertEqual(self.database.execute("SELECT COUNT(*) FROM user_page_overrides").fetchone()[0], 0)
        self.assertEqual(self.database.execute("SELECT COUNT(*) FROM role_page_permissions").fetchone()[0], 8)

    def test_missing_login_and_invalid_json_fail_without_mutation(self):
        token = self.token()
        for path in ("/api/page-rights/user/1002", "/api/page-rights/roles"):
            self.assertEqual(self.client.post(path, json=["attendance"], headers={"X-CSRF-Token": token}).status_code, 400)
        with self.client.session_transaction() as current:
            current.clear()
        self.assertEqual(self.client.get("/api/page-rights/catalog").status_code, 401)
        self.assertEqual(self.client.post("/api/page-rights/user/1002", json={"allowed": []}).status_code, 401)


if __name__ == "__main__":
    unittest.main()
