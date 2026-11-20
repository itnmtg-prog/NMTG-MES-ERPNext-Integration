"""MySQL attendance storage. Routes own authentication and per-user authorization.

No method creates tables, seeds a roster, or changes page rights. Read operations
use a consistent transaction. A save locks its date and commits records, revision,
and audit together so two sessions cannot silently overwrite each other.
"""

from __future__ import annotations

import csv
import io
import json
import uuid
from contextlib import contextmanager
from datetime import date as Date, datetime, timedelta

from .domain import (APIError, ConflictError, MINUTE_OPTIONS, NotFoundError,
                     ValidationError, integer, now_iso, safe_csv_cell, text_field,
                     validate_date, validate_entries, validate_range)

PERSON_COLUMNS = "id,name,department,source_sheet,source_row,is_active"
ENTRY_COLUMNS = "person_id,status,overtime_minutes,short_leave_minutes,notes,updated_at"


def default_connection():
    from db import get_connection
    return get_connection()


def normalize(row):
    if row is None:
        return None
    return {key: value.isoformat() if isinstance(value, (Date, datetime)) else value for key, value in dict(row).items()}


class AttendanceStore:
    def __init__(self, connection_factory=None):
        self.connection_factory = connection_factory or default_connection

    @contextmanager
    def connection(self):
        connection, cursor = self.connection_factory(), None
        try:
            connection.start_transaction(isolation_level="REPEATABLE READ")
            cursor = connection.cursor(dictionary=True)
            yield connection, cursor
        finally:
            # A completed write has already committed. All other exits release
            # read snapshots/locks and roll back partially completed saves.
            try:
                connection.rollback()
            finally:
                if cursor is not None:
                    cursor.close()
                connection.close()

    @staticmethod
    def _people(cursor, include_archived=False):
        cursor.execute(f"SELECT {PERSON_COLUMNS} FROM attendance_people "
                       + ("" if include_archived else "WHERE is_active=1 ")
                       + "ORDER BY is_active DESC,source_row,id")
        return [normalize(row) for row in cursor.fetchall()]

    @staticmethod
    def _day(cursor, day):
        cursor.execute("SELECT revision,updated_at FROM attendance_days WHERE date=%s", (day,))
        metadata = cursor.fetchone()
        cursor.execute(f"SELECT {ENTRY_COLUMNS} FROM attendance_records WHERE date=%s AND person_id IN "
                       "(SELECT id FROM attendance_people WHERE is_active=1) ORDER BY person_id", (day,))
        return {"date": day, "revision": int(metadata["revision"]) if metadata else 0,
                "updated_at": metadata["updated_at"] if metadata else None,
                "entries": [normalize(row) for row in cursor.fetchall()]}

    def bootstrap(self):
        with self.connection() as (_, cursor):
            people = self._people(cursor)
            cursor.execute("SELECT COUNT(*) AS total FROM attendance_people WHERE is_active=0")
            archived_count = int(cursor.fetchone()["total"])
            cursor.execute("SELECT version,source_filename FROM attendance_roster_revisions ORDER BY version DESC LIMIT 1")
            latest = cursor.fetchone()
        return {"people": people, "departments": sorted({p["department"] for p in people}),
                "minute_options": MINUTE_OPTIONS, "timezone": "Asia/Kolkata",
                "source": {"filename": latest["source_filename"] if latest else "Imported attendance roster",
                           "sheet": "Sheet1", "count": len(people), "archived_count": archived_count,
                           "version": int(latest["version"]) if latest else None}}

    def day(self, day):
        validate_date(day)
        with self.connection() as (_, cursor):
            return self._day(cursor, day)

    def save(self, payload, actor, actor_user_id=None):
        if not isinstance(payload, dict):
            raise ValidationError("Submit an attendance object.")
        day = validate_date(payload.get("date")).isoformat()
        expected = integer(payload.get("expected_revision"), "expected_revision")
        entries = validate_entries(payload.get("entries"))
        actor = text_field(actor, "Audit actor", minimum=1)
        # Imported legacy audit rows may have no JMS identity. New JMS saves
        # always require the immutable authenticated user ID supplied by routes.
        actor_user_id = integer(actor_user_id, "Audit actor_user_id", minimum=1)
        with self.connection() as (connection, cursor):
            # This upsert acquires the existing date's row lock, or creates it
            # inside the same rollbackable transaction for the first save.
            cursor.execute("INSERT INTO attendance_days(date,revision,updated_at,write_token) VALUES(%s,0,NULL,NULL) "
                           "ON DUPLICATE KEY UPDATE date=VALUES(date)", (day,))
            cursor.execute("SELECT revision FROM attendance_days WHERE date=%s FOR UPDATE", (day,))
            current_revision = int(cursor.fetchone()["revision"])
            if current_revision != expected:
                raise ConflictError("This date was changed in another session. Reload the saved date before saving again.")
            if current_revision >= 9007199254740991:
                raise ValidationError("This date has reached the supported revision limit.")
            # Shared row locks prevent a concurrent roster maintenance operation
            # from archiving people between validation and their attendance save.
            cursor.execute("SELECT id FROM attendance_people WHERE is_active=1 LOCK IN SHARE MODE")
            valid_ids = {row["id"] for row in cursor.fetchall()}
            if any(entry["person_id"] not in valid_ids for entry in entries):
                raise ValidationError("An attendance entry refers to an unknown or archived person.")
            previous = {row["person_id"]: row for row in self._day(cursor, day)["entries"]}
            stamp, token = now_iso(), str(uuid.uuid4())
            for entry in entries:
                before = previous.get(entry["person_id"])
                after = {**entry, "updated_at": stamp} if entry["status"] is not None else None
                if after is None:
                    cursor.execute("DELETE FROM attendance_records WHERE date=%s AND person_id=%s", (day, entry["person_id"]))
                else:
                    cursor.execute(
                        "INSERT INTO attendance_records(date,person_id,status,overtime_minutes,short_leave_minutes,notes,updated_at) "
                        "VALUES(%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE status=VALUES(status),"
                        "overtime_minutes=VALUES(overtime_minutes),short_leave_minutes=VALUES(short_leave_minutes),"
                        "notes=VALUES(notes),updated_at=VALUES(updated_at)",
                        (day, entry["person_id"], entry["status"], entry["overtime_minutes"], entry["short_leave_minutes"], entry["notes"], stamp))
                cursor.execute("INSERT INTO attendance_audit(date,person_id,previous_json,current_json,changed_at,actor,actor_user_id) "
                               "VALUES(%s,%s,%s,%s,%s,%s,%s)",
                               (day, entry["person_id"], json.dumps(before, ensure_ascii=False) if before else None,
                                json.dumps(after, ensure_ascii=False) if after else None, stamp, actor, actor_user_id))
            cursor.execute("UPDATE attendance_days SET revision=%s,updated_at=%s,write_token=%s WHERE date=%s",
                           (expected + 1, stamp, token, day))
            result = self._day(cursor, day)
            connection.commit()
            return result

    def report(self, start, end, include_archived=False):
        first, _, days = validate_range(start, end)
        with self.connection() as (_, cursor):
            people = self._people(cursor, include_archived)
            cursor.execute("SELECT a.date,a.person_id,a.status,a.overtime_minutes,a.short_leave_minutes FROM attendance_records a "
                           "JOIN attendance_people p ON p.id=a.person_id WHERE a.date BETWEEN %s AND %s"
                           + ("" if include_archived else " AND p.is_active=1"), (start, end))
            saved = [normalize(row) for row in cursor.fetchall()]
        rows = [{"person_id": p["id"], "name": p["name"], "department": p["department"], "is_active": p["is_active"],
                 "present_days": 0, "absent_days": 0, "unmarked_days": days,
                 "overtime_minutes": 0, "short_leave_minutes": 0} for p in people]
        daily = [{"date": (first + timedelta(days=i)).isoformat(), "present": 0, "absent": 0,
                  "unmarked": len(people), "overtime_minutes": 0, "short_leave_minutes": 0} for i in range(days)]
        by_person, by_date = {r["person_id"]: r for r in rows}, {r["date"]: r for r in daily}
        for entry in saved:
            person, day = by_person[entry["person_id"]], by_date[entry["date"]]
            person[entry["status"] + "_days"] += 1
            person["unmarked_days"] -= 1
            day[entry["status"]] += 1
            day["unmarked"] -= 1
            for key in ("overtime_minutes", "short_leave_minutes"):
                person[key] += entry[key]
                day[key] += entry[key]
        fields = ("present_days", "absent_days", "unmarked_days", "overtime_minutes", "short_leave_minutes")
        return {"from": start, "to": end, "days": days, "include_archived": bool(include_archived), "rows": rows,
                "daily": daily, "totals": {field: sum(row[field] for row in rows) for field in fields}}

    def records(self, start, end, person_id=None, include_archived=False):
        validate_range(start, end)
        with self.connection() as (_, cursor):
            if person_id is not None:
                cursor.execute("SELECT id FROM attendance_people WHERE id=%s", (person_id,))
                if cursor.fetchone() is None:
                    raise NotFoundError("That person does not exist in the roster.")
            sql = ("SELECT a.date,a.person_id,p.name,p.department,p.is_active,a.status,a.overtime_minutes,"
                   "a.short_leave_minutes,a.notes,a.updated_at FROM attendance_records a "
                   "JOIN attendance_people p ON p.id=a.person_id WHERE a.date BETWEEN %s AND %s")
            params = [start, end]
            if person_id is not None:
                sql += " AND a.person_id=%s"
                params.append(person_id)
            elif not include_archived:
                sql += " AND p.is_active=1"
            cursor.execute(sql + " ORDER BY a.date DESC,p.source_row,p.id", params)
            entries = [normalize(row) for row in cursor.fetchall()]
        return {"from": start, "to": end, "entries": entries}

    def audit(self, day):
        validate_date(day)
        with self.connection() as (_, cursor):
            cursor.execute("SELECT a.*,p.name FROM attendance_audit a JOIN attendance_people p ON p.id=a.person_id "
                           "WHERE a.date=%s ORDER BY a.id DESC LIMIT 500", (day,))
            changes = [normalize(row) for row in cursor.fetchall()]
        for change in changes:
            for field in ("previous", "current"):
                raw = change.pop(field + "_json")
                change[field] = json.loads(raw) if raw else None
        return {"changes": changes}

    def csv_export(self, start, end, mode="detail", include_archived=False):
        first, _, days = validate_range(start, end)
        if mode not in ("detail", "summary"):
            raise ValidationError("Export mode must be detail or summary.")
        stream = io.StringIO(newline="")
        writer = csv.writer(stream, lineterminator="\r\n")
        if mode == "summary":
            report = self.report(start, end, include_archived)
            writer.writerow(["Person ID", "Name", "Department", "From", "To", "Calendar days", "Present days", "Absent days", "Unmarked days", "Overtime minutes", "Short leave minutes", "Roster status"])
            for row in report["rows"]:
                writer.writerow([safe_csv_cell(value) for value in [row["person_id"], row["name"], row["department"], start, end, days,
                    row["present_days"], row["absent_days"], row["unmarked_days"], row["overtime_minutes"], row["short_leave_minutes"],
                    "Active" if row["is_active"] else "Archived"]])
        else:
            with self.connection() as (_, cursor):
                people = self._people(cursor, include_archived)
                cursor.execute("SELECT * FROM attendance_records WHERE date BETWEEN %s AND %s", (start, end))
                saved = [normalize(row) for row in cursor.fetchall()]
            entries = {(row["date"], row["person_id"]): row for row in saved}
            writer.writerow(["Date", "Person ID", "Name", "Department", "Status", "Overtime minutes", "Short leave minutes", "Notes", "Updated at (UTC)", "Roster status"])
            for offset in range(days):
                day = (first + timedelta(days=offset)).isoformat()
                for person in people:
                    row = entries.get((day, person["id"]), {})
                    writer.writerow([safe_csv_cell(value) for value in [day, person["id"], person["name"], person["department"],
                        row.get("status", "unmarked").title(), row.get("overtime_minutes", 0), row.get("short_leave_minutes", 0),
                        row.get("notes", ""), row.get("updated_at", ""), "Active" if person["is_active"] else "Archived"]])
        return "\ufeff" + stream.getvalue()

    def backup(self):
        with self.connection() as (_, cursor):
            result = {"format": "attendance-register-v1", "exported_at": now_iso(), "people": self._people(cursor, True)}
            for field, table, ordering in (("attendance", "attendance_records", "date,person_id"),
                    ("attendance_days", "attendance_days", "date"), ("audit", "attendance_audit", "id"),
                    ("roster_revisions", "attendance_roster_revisions", "version")):
                cursor.execute(f"SELECT * FROM {table} ORDER BY {ordering}")
                result[field] = [normalize(row) for row in cursor.fetchall()]
            return result
