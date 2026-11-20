"""Explicit attendance setup/import, with read-only preflight as the default.

Only attendance_* data and the single attendance page-catalogue row are written.
This module never inserts, updates, or deletes role/user permission grants.
MySQL DDL commits independently: all input/catalogue checks run before DDL, and
subsequent roster/import/catalogue writes form one transaction. A failed DDL
step may leave empty namespaced tables that a corrected setup can safely reuse.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .domain import (ValidationError, integer, now_iso, text_field,
                     validate_backup, validate_people)
from .store import default_connection

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TABLES = {
    "attendance_people": {"id", "name", "department", "source_sheet", "source_row", "is_active"},
    "attendance_roster_revisions": {"version", "applied_at", "source_filename", "active_count"},
    "attendance_days": {"date", "revision", "updated_at", "write_token"},
    "attendance_records": {"date", "person_id", "status", "overtime_minutes", "short_leave_minutes", "notes", "updated_at"},
    "attendance_audit": {"id", "date", "person_id", "previous_json", "current_json", "changed_at", "actor", "actor_user_id"},
}
PRIMARY_KEYS = {"attendance_people": ["id"], "attendance_roster_revisions": ["version"],
                "attendance_days": ["date"], "attendance_records": ["date", "person_id"], "attendance_audit": ["id"]}
CATALOG_FIELDS = {"page_key", "label", "endpoint", "path", "active_key", "active_paths", "icon",
                  "group_name", "group_order", "sort_order", "is_active"}
REQUIRED_JMS = {"system_pages": CATALOG_FIELDS,
                "role_page_permissions": {"role", "page_key", "can_access"},
                "user_page_overrides": {"user_id", "page_key", "can_access", "note"},
                "users": {"id", "username", "full_name", "role", "is_active"}}


def _private_path(value):
    path = Path(value).expanduser().resolve()
    if path.is_relative_to(PROJECT_ROOT):
        raise ValidationError("Keep private roster/backup files outside the JMS source checkout.")
    return path


def _read_json(path):
    if path.stat().st_size > 256 * 1024 * 1024:
        raise ValidationError("Import files must be at most 256 MiB.")
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeError, ValueError):
        raise ValidationError("An input file is not valid UTF-8 JSON.") from None


def load_roster(directory):
    directory = _private_path(directory)
    people = validate_people(_read_json(directory / "people.json"))
    archived = validate_people(_read_json(directory / "archived_people.json"), allow_empty=True)
    metadata = _read_json(directory / "roster_metadata.json")
    if not isinstance(metadata, dict):
        raise ValidationError("Roster metadata must be an object.")
    version = integer(metadata.get("version"), "Roster version", minimum=1)
    source = text_field(metadata.get("filename"), "Roster filename", minimum=1, maximum=255)
    text_field(metadata.get("sheet", "Sheet1"), "Roster sheet", minimum=1)
    if (metadata.get("count") != len(people) or metadata.get("archived_count") != len(archived) or
            any(p["is_active"] != 1 for p in people) or any(p["is_active"] != 0 for p in archived) or
            {p["id"] for p in people} & {p["id"] for p in archived}):
        raise ValidationError("Roster active/archive lists and metadata counts do not agree.")
    return {"people": people, "archived": archived,
            "metadata": {**metadata, "version": version, "filename": source}}


def load_backup(path):
    return validate_backup(_read_json(_private_path(path)))


def _catalogue(cursor, lock=False):
    cursor.execute("SELECT page_key,label,endpoint,path,active_key,active_paths,icon,group_name,group_order,sort_order,is_active "
                   "FROM system_pages" + (" FOR UPDATE" if lock else ""))
    rows = cursor.fetchall()
    matches = []
    for row in rows:
        paths = [str(row.get("path") or "")] + str(row.get("active_paths") or "").split(",")
        owns_path = any(path.strip().rstrip("/") == "/attendance" for path in paths)
        if row["page_key"] == "attendance":
            if row.get("endpoint") != "attendance.index" or str(row.get("path") or "").rstrip("/") != "/attendance":
                raise ValidationError("The existing attendance page key belongs to a different endpoint/path. Resolve that catalogue conflict first.")
            matches.append(row)
        elif row.get("endpoint") == "attendance.index" or owns_path:
            raise ValidationError("Another page already owns the attendance endpoint/path. Resolve that catalogue conflict first.")
    if len(matches) > 1:
        raise ValidationError("The attendance page catalogue contains duplicate keys.")
    return rows, matches[0] if matches else None


def preflight(cursor):
    """Read catalogue/schema metadata before any schema or data write."""
    wanted = list(REQUIRED_JMS) + list(TABLES)
    placeholders = ",".join(["%s"] * len(wanted))
    cursor.execute(f"SELECT TABLE_NAME AS table_name,ENGINE AS engine,TABLE_TYPE AS table_type FROM information_schema.TABLES "
                   f"WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN ({placeholders})", wanted)
    table_meta = {row["table_name"]: row for row in cursor.fetchall()}
    missing = [table for table in REQUIRED_JMS if table not in table_meta]
    if missing:
        raise ValidationError("JMS page-rights setup is missing required tables: " + ", ".join(missing) + ".")
    cursor.execute(f"SELECT TABLE_NAME AS table_name,COLUMN_NAME AS column_name,IS_NULLABLE AS is_nullable,"
                   f"COLUMN_DEFAULT AS column_default,EXTRA AS extra FROM information_schema.COLUMNS "
                   f"WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN ({placeholders})", wanted)
    columns, raw_columns = {}, {}
    for row in cursor.fetchall():
        columns.setdefault(row["table_name"], set()).add(row["column_name"])
        raw_columns.setdefault(row["table_name"], []).append(row)
    for table, required in {**REQUIRED_JMS, **TABLES}.items():
        if table in table_meta:
            absent = required - columns.get(table, set())
            if absent:
                raise ValidationError(f"{table} has an incompatible schema; missing columns: {', '.join(sorted(absent))}.")
            if table_meta[table]["table_type"] != "BASE TABLE":
                raise ValidationError(f"{table} must be a base table, not a view.")
    for table in ["system_pages"] + [table for table in TABLES if table in table_meta]:
        if str(table_meta[table]["engine"]).lower() != "innodb":
            raise ValidationError(f"{table} must use InnoDB for transactional attendance setup.")
    for row in raw_columns["system_pages"]:
        if row["column_name"] not in CATALOG_FIELDS and row["is_nullable"] == "NO" and row["column_default"] is None and "auto_increment" not in str(row["extra"]):
            raise ValidationError("The page catalogue has an unsupported mandatory column: " + row["column_name"] + ".")
    cursor.execute(f"SELECT TABLE_NAME AS table_name,INDEX_NAME AS index_name,COLUMN_NAME AS column_name,SEQ_IN_INDEX AS position "
                   f"FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=DATABASE() AND NON_UNIQUE=0 "
                   f"AND TABLE_NAME IN ({placeholders}) ORDER BY TABLE_NAME,INDEX_NAME,SEQ_IN_INDEX", wanted)
    unique = {}
    for row in cursor.fetchall():
        unique.setdefault(row["table_name"], {}).setdefault(row["index_name"], []).append(row["column_name"])
    if ["page_key"] not in unique.get("system_pages", {}).values():
        raise ValidationError("system_pages.page_key needs a unique key before attendance can be registered.")
    for table, identity in (("user_page_overrides", {"user_id", "page_key"}),
                            ("role_page_permissions", {"role", "page_key"})):
        if not any(len(fields) == 2 and set(fields) == identity for fields in unique.get(table, {}).values()):
            raise ValidationError(f"{table} needs a unique identity/page key before attendance setup.")
    for table in TABLES:
        if table in table_meta:
            indexes = unique.get(table, {})
            if indexes.get("PRIMARY") != PRIMARY_KEYS[table] or any(key != "PRIMARY" for key in indexes):
                raise ValidationError(f"{table} has incompatible uniqueness constraints; do not overwrite it.")
    rows, existing = _catalogue(cursor)
    counts = {}
    for table in TABLES:
        if table in table_meta:
            cursor.execute(f"SELECT COUNT(*) AS total FROM {table}")
            counts[table] = int(cursor.fetchone()["total"])
        else:
            counts[table] = 0
    return {"tables_to_create": [table for table in TABLES if table not in table_meta], "counts": counts,
            "page_registration": "already_registered" if existing else "register_attendance",
            "catalogue_rows": len(rows)}


def schema_statements():
    text = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("--"))
    return [statement.strip() for statement in text.split(";") if statement.strip()]


def _import_backup(cursor, backup):
    for table in TABLES:
        cursor.execute(f"SELECT COUNT(*) AS total FROM {table}")
        if int(cursor.fetchone()["total"]):
            raise ValidationError("Backup import requires all attendance tables to be empty. Existing attendance is never overwritten.")
    for person in backup["people"]:
        cursor.execute("INSERT INTO attendance_people(id,name,department,source_sheet,source_row,is_active) VALUES(%s,%s,%s,%s,%s,%s)",
                       tuple(person[key] for key in ("id", "name", "department", "source_sheet", "source_row", "is_active")))
    for row in backup["attendance_days"]:
        cursor.execute("INSERT INTO attendance_days(date,revision,updated_at,write_token) VALUES(%s,%s,%s,%s)",
                       tuple(row[key] for key in ("date", "revision", "updated_at", "write_token")))
    for row in backup["attendance"]:
        cursor.execute("INSERT INTO attendance_records(date,person_id,status,overtime_minutes,short_leave_minutes,notes,updated_at) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                       tuple(row[key] for key in ("date", "person_id", "status", "overtime_minutes", "short_leave_minutes", "notes", "updated_at")))
    for row in backup["audit"]:
        cursor.execute("INSERT INTO attendance_audit(id,date,person_id,previous_json,current_json,changed_at,actor,actor_user_id) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
                       tuple(row[key] for key in ("id", "date", "person_id", "previous_json", "current_json", "changed_at", "actor", "actor_user_id")))
    for row in backup["roster_revisions"]:
        cursor.execute("INSERT INTO attendance_roster_revisions(version,applied_at,source_filename,active_count) VALUES(%s,%s,%s,%s)",
                       tuple(row[key] for key in ("version", "applied_at", "source_filename", "active_count")))


def _apply_roster(cursor, roster):
    metadata = roster["metadata"]
    cursor.execute("SELECT COALESCE(MAX(version),0) AS version FROM attendance_roster_revisions")
    if int(cursor.fetchone()["version"]) >= metadata["version"]:
        return False
    for person in roster["archived"]:
        # A no-op duplicate-key update preserves the old identity's saved name
        # and provenance when an archived person already exists in a backup.
        cursor.execute("INSERT INTO attendance_people(id,name,department,source_sheet,source_row,is_active) VALUES(%s,%s,%s,%s,%s,0) "
                       "ON DUPLICATE KEY UPDATE id=VALUES(id)", tuple(person[key] for key in ("id", "name", "department", "source_sheet", "source_row")))
    cursor.execute("UPDATE attendance_people SET is_active=0")
    for person in roster["people"]:
        cursor.execute("INSERT INTO attendance_people(id,name,department,source_sheet,source_row,is_active) VALUES(%s,%s,%s,%s,%s,1) "
                       "ON DUPLICATE KEY UPDATE name=VALUES(name),department=VALUES(department),source_sheet=VALUES(source_sheet),source_row=VALUES(source_row),is_active=1",
                       tuple(person[key] for key in ("id", "name", "department", "source_sheet", "source_row")))
    cursor.execute("INSERT INTO attendance_roster_revisions(version,applied_at,source_filename,active_count) VALUES(%s,%s,%s,%s)",
                   (metadata["version"], now_iso(), metadata["filename"], len(roster["people"])))
    return True


def _register_page(cursor):
    rows, existing = _catalogue(cursor, lock=True)
    group_rows = [row for row in rows if row["group_name"] == "Workforce"]
    group_order = min((int(row["group_order"] or 0) for row in group_rows), default=max((int(row["group_order"] or 0) for row in rows), default=0) + 1)
    sort_order = int(existing["sort_order"] or 0) if existing else max((int(row["sort_order"] or 0) for row in group_rows), default=0) + 10
    values = ("Attendance", "attendance.index", "/attendance", "attendance", "/attendance,/attendance/",
              "fa-calendar-check-o", "Workforce", group_order, sort_order)
    if existing:
        cursor.execute("UPDATE system_pages SET label=%s,endpoint=%s,path=%s,active_key=%s,active_paths=%s,icon=%s,"
                       "group_name=%s,group_order=%s,sort_order=%s,is_active=1 WHERE page_key='attendance'", values)
    else:
        cursor.execute("INSERT INTO system_pages(page_key,label,endpoint,path,active_key,active_paths,icon,group_name,group_order,sort_order,is_active) "
                       "VALUES('attendance',%s,%s,%s,%s,%s,%s,%s,%s,%s,1)", values)


def setup_attendance(roster_dir, *, backup_path=None, apply=False, connection_factory=None):
    roster = load_roster(roster_dir)
    backup = load_backup(backup_path) if backup_path else None
    connection = (connection_factory or default_connection)()
    cursor, lock_name, locked = None, None, False
    try:
        cursor = connection.cursor(dictionary=True)
        if apply:
            cursor.execute("SELECT DATABASE() AS name")
            database = cursor.fetchone()["name"]
            if not database:
                raise ValidationError("Select a JMS database before attendance setup.")
            lock_name = "attendance_setup_" + hashlib.sha256(database.encode("utf-8")).hexdigest()[:24]
            cursor.execute("SELECT GET_LOCK(%s,0) AS acquired", (lock_name,))
            if cursor.fetchone()["acquired"] != 1:
                raise ValidationError("Another attendance setup is running. Retry after it finishes.")
            locked = True
        before = preflight(cursor)
        if backup and any(before["counts"].values()):
            raise ValidationError("Backup import requires empty attendance tables. Existing attendance is never overwritten.")
        result = {"mode": "apply" if apply else "check", **before,
                  "roster_version": roster["metadata"]["version"], "active_in_source": len(roster["people"]),
                  "archived_in_source": len(roster["archived"]), "backup_records": len(backup["attendance"]) if backup else 0,
                  "permission_grants_changed": 0}
        connection.rollback()
        if not apply:
            return result
        for statement in schema_statements():
            cursor.execute(statement)
        connection.commit()
        connection.start_transaction(isolation_level="REPEATABLE READ")
        # Recheck catalogue ownership after DDL, before all transactional writes.
        _catalogue(cursor, lock=True)
        if backup:
            _import_backup(cursor, backup)
        result["roster_applied"] = _apply_roster(cursor, roster)
        _register_page(cursor)
        connection.commit()
        cursor.execute("SELECT is_active,COUNT(*) AS total FROM attendance_people GROUP BY is_active")
        totals = {int(row["is_active"]): int(row["total"]) for row in cursor.fetchall()}
        result.update({"active_people": totals.get(1, 0), "archived_people": totals.get(0, 0), "page_registered": True})
        return result
    except BaseException:
        connection.rollback()
        raise
    finally:
        if locked and cursor is not None:
            try:
                cursor.execute("SELECT RELEASE_LOCK(%s) AS released", (lock_name,))
                cursor.fetchone()
            except Exception:
                pass
        if cursor is not None:
            cursor.close()
        connection.close()
