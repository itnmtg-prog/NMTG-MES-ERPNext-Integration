"""HTTP access and data behavior against an isolated MySQL-compatible database.

Opt in using ATTENDANCE_MYSQL_TEST_CONFIG (JSON mysql.connector arguments).
The fixture creates and drops only its own UUID-named database.
"""

import json
import os
import uuid

import pytest
from flask import Flask

from attendance_module.maintenance import schema_statements
from routes.attendance import bp


@pytest.fixture(scope="module")
def database():
    encoded = os.environ.get("ATTENDANCE_MYSQL_TEST_CONFIG")
    if not encoded:
        pytest.skip("Set ATTENDANCE_MYSQL_TEST_CONFIG for real database HTTP tests")
    import mysql.connector
    config = json.loads(encoded)
    config.pop("database", None)
    name = "attendance_test_api_" + uuid.uuid4().hex
    connection = mysql.connector.connect(**config)
    cursor = connection.cursor()
    cursor.execute(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_bin")
    cursor.close()
    connection.close()

    def connect():
        return mysql.connector.connect(**config, database=name, autocommit=False)

    connection = connect()
    cursor = connection.cursor()
    cursor.execute("""CREATE TABLE users (
        id INT PRIMARY KEY, username VARCHAR(60), full_name VARCHAR(100),
        role VARCHAR(50), is_active TINYINT
    ) ENGINE=InnoDB""")
    cursor.execute("CREATE TABLE system_pages (page_key VARCHAR(100) PRIMARY KEY, is_active TINYINT) ENGINE=InnoDB")
    cursor.execute("""CREATE TABLE user_page_overrides (
        user_id INT, page_key VARCHAR(100), can_access TINYINT,
        PRIMARY KEY(user_id,page_key)
    ) ENGINE=InnoDB""")
    cursor.execute("""CREATE TABLE role_page_permissions (
        role VARCHAR(50), page_key VARCHAR(100), can_access TINYINT,
        PRIMARY KEY(role,page_key)
    ) ENGINE=InnoDB""")
    for sql in schema_statements():
        cursor.execute(sql)
    connection.commit()
    cursor.close()
    connection.close()
    yield connect
    connection = mysql.connector.connect(**config)
    cursor = connection.cursor()
    cursor.execute(f"DROP DATABASE `{name}`")
    cursor.close()
    connection.close()


@pytest.fixture
def client(database, monkeypatch):
    connection = database()
    cursor = connection.cursor()
    for table in ("attendance_audit", "attendance_records", "attendance_days", "attendance_people",
                  "attendance_roster_revisions", "user_page_overrides", "role_page_permissions", "system_pages", "users"):
        cursor.execute(f"DELETE FROM {table}")
    cursor.execute("INSERT INTO users VALUES (101,'test-admin','Test administrator','admin',1)")
    cursor.execute("INSERT INTO system_pages VALUES ('attendance',1)")
    cursor.execute("INSERT INTO user_page_overrides VALUES (101,'attendance',1)")
    cursor.executemany("INSERT INTO attendance_people VALUES (%s,%s,%s,%s,%s,%s)", [
        ("T-001", "Test person A", "Test unit", "TestSheet", 2, 1),
        ("T-002", "Test person B", "Test unit", "TestSheet", 3, 1),
        ("T-003", "Archived test person", "Old unit", "TestSheet", 4, 0),
    ])
    cursor.execute("INSERT INTO attendance_roster_revisions VALUES (2,'2026-01-01T00:00:00Z','Test roster.xlsx',2)")
    connection.commit()
    cursor.close()
    connection.close()

    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="isolated-attendance-test-only", ATTENDANCE_CONNECTION_FACTORY=database)
    app.add_url_rule("/login", endpoint="auth.login", view_func=lambda: "JMS test login")
    app.register_blueprint(bp)
    monkeypatch.setattr("routes.attendance.render_template", lambda *args, **kwargs: "attendance page")
    return app.test_client()


def login(client, user_id=101, role="admin"):
    with client.session_transaction() as session:
        session["user_id"] = user_id
        session["role"] = role
        session["username"] = "ignored-session-name"


def execute(factory, sql, args=()):
    connection = factory()
    cursor = connection.cursor()
    cursor.execute(sql, args)
    connection.commit()
    cursor.close()
    connection.close()


def save_payload():
    return {"date": "2026-01-02", "expected_revision": 0, "entries": [
        {"person_id": "T-001", "status": "present", "overtime_minutes": 90, "short_leave_minutes": 45, "notes": "Test"}
    ]}


API_GETS = [
    "/attendance/api/health", "/attendance/api/bootstrap", "/attendance/api/attendance?date=2026-01-02",
    "/attendance/api/report?from=2026-01-02&to=2026-01-02", "/attendance/api/records?from=2026-01-02&to=2026-01-02",
    "/attendance/api/audit?date=2026-01-02", "/attendance/api/export?from=2026-01-02&to=2026-01-02",
    "/attendance/api/backup",
]


def test_logged_out_cannot_read_or_write_any_endpoint(client):
    for path in API_GETS:
        response = client.get(path)
        assert response.status_code == 401
        assert "Test person A" not in response.get_data(as_text=True)
        assert response.headers["Cache-Control"] == "private, no-store"
    assert client.put("/attendance/api/attendance", json=save_payload()).status_code == 401
    assert client.get("/attendance").status_code == 302


@pytest.mark.parametrize("role,user_id", [("admin",101),("plant_head",101),("supervisor",5),("admin",33)])
def test_unselected_roles_and_special_ids_have_no_access(client, database, role, user_id):
    execute(database, "DELETE FROM user_page_overrides")
    execute(database, "UPDATE users SET id=%s,role=%s", (user_id, role))
    execute(database, "INSERT INTO role_page_permissions VALUES (%s,'attendance',1)", (role,))
    login(client,user_id,role)
    for path in ["/attendance", *API_GETS]:
        assert client.get(path).status_code == 403, path


def test_grant_revocation_and_deactivation_take_effect_without_logout(client, database):
    login(client)
    assert client.get("/attendance/api/bootstrap").status_code == 200
    execute(database, "DELETE FROM user_page_overrides")
    assert client.get("/attendance/api/backup").status_code == 403
    execute(database, "INSERT INTO user_page_overrides VALUES (101,'attendance',1)")
    execute(database, "UPDATE users SET is_active=0")
    assert client.get("/attendance/api/bootstrap").status_code == 403
    execute(database, "UPDATE users SET is_active=1")
    execute(database, "UPDATE system_pages SET is_active=0")
    assert client.get("/attendance/api/bootstrap").status_code == 403


def test_csrf_and_foreign_origin_prevent_writes(client):
    login(client)
    token = client.get("/attendance/api/bootstrap").get_json()["csrf_token"]
    for headers in ({}, {"X-CSRF-Token":"bad"}, {"X-CSRF-Token":"é"},
                    {"X-CSRF-Token":token,"Origin":"https://foreign.invalid"},
                    {"X-CSRF-Token":token,"Origin":""},
                    {"X-CSRF-Token":token,"Sec-Fetch-Site":"cross-site"}):
        assert client.put("/attendance/api/attendance", json=save_payload(), headers=headers).status_code == 403
    assert client.get("/attendance/api/attendance?date=2026-01-02").get_json()["revision"] == 0


def test_save_uses_database_identity_and_preserves_separate_durations(client):
    login(client)
    bootstrap = client.get("/attendance/api/bootstrap").get_json()
    assert bootstrap["current_user"]["username"] == "test-admin"
    assert bootstrap["can_edit"] is True
    response = client.put("/attendance/api/attendance", json=save_payload(), headers={
        "X-CSRF-Token": bootstrap["csrf_token"], "Origin": "https://localhost"
    })
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["entries"][0]["overtime_minutes"] == 90
    assert response.get_json()["entries"][0]["short_leave_minutes"] == 45
    backup = client.get("/attendance/api/backup").get_json()
    assert backup["audit"][0]["actor_user_id"] == 101
    assert backup["audit"][0]["actor"] == "Test administrator"
    assert client.put("/attendance/api/attendance", json=save_payload(), headers={"X-CSRF-Token": bootstrap["csrf_token"]}).status_code == 409


def test_head_never_saves_or_bypasses_csrf(client):
    login(client)
    response = client.open("/attendance/api/attendance?date=2026-01-02", method="HEAD", json=save_payload())
    assert response.status_code == 200
    assert response.data == b""
    assert client.get("/attendance/api/attendance?date=2026-01-02").get_json()["revision"] == 0


def test_plant_head_database_role_remains_read_only_even_with_stale_admin_session(client, database):
    login(client)
    execute(database, "UPDATE users SET role='plant_head'")
    bootstrap = client.get("/attendance/api/bootstrap").get_json()
    assert bootstrap["can_edit"] is False
    response = client.put("/attendance/api/attendance", json=save_payload(), headers={"X-CSRF-Token": bootstrap["csrf_token"]})
    assert response.status_code == 403
    assert response.get_json()["code"] == "read_only"
    assert client.get("/attendance/api/backup").status_code == 200


def test_archived_scope_is_authorized_and_invalid_input_never_writes(client):
    login(client)
    token = client.get("/attendance/api/bootstrap").get_json()["csrf_token"]
    base = "/attendance/api/report?from=2026-01-02&to=2026-01-02"
    assert len(client.get(base).get_json()["rows"]) == 2
    assert len(client.get(base+"&include_archived=1").get_json()["rows"]) == 3
    assert client.get(base+"&include_archived=true").status_code == 400
    payload = save_payload()
    payload["entries"][0]["person_id"] = "T-003"
    assert client.put("/attendance/api/attendance", json=payload, headers={"X-CSRF-Token":token}).status_code == 400
    assert client.get("/attendance/api/attendance?date=2026-01-02").get_json()["revision"] == 0


def test_database_permission_failure_fails_closed(client, monkeypatch):
    login(client)
    def fail():
        raise RuntimeError("Synthetic database outage")
    client.application.config["ATTENDANCE_CONNECTION_FACTORY"] = fail
    response = client.get("/attendance/api/backup")
    assert response.status_code == 503
    assert "Synthetic database outage" not in response.get_data(as_text=True)
