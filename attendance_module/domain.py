"""Pure attendance validation and portable backup rules. Contains no roster data."""

from __future__ import annotations

import json
import re
from datetime import date as Date, datetime, timezone

MINUTE_OPTIONS = [0, 30, 45, 60, 90, 120, 180, 240, 300, 360]
MAX_PORTABLE_INTEGER = 9007199254740991
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class APIError(Exception):
    status = 400
    code = "validation"


class ValidationError(APIError):
    pass


class ConflictError(APIError):
    status = 409
    code = "conflict"


class NotFoundError(APIError):
    status = 404
    code = "not_found"


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def validate_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValidationError("Use a valid date in YYYY-MM-DD format.")
    try:
        parsed = Date.fromisoformat(value)
    except ValueError:
        raise ValidationError("That calendar date does not exist.") from None
    if not Date(2000, 1, 1) <= parsed <= Date(2100, 12, 31):
        raise ValidationError("Choose a date from 2000-01-01 through 2100-12-31.")
    return parsed


def validate_range(start, end):
    first, last = validate_date(start), validate_date(end)
    days = (last - first).days + 1
    if days < 1:
        raise ValidationError("The end date must be on or after the start date.")
    if days > 366:
        raise ValidationError("Choose a date range of at most 366 calendar days.")
    return first, last, days


def integer(value, label, minimum=0, maximum=MAX_PORTABLE_INTEGER):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValidationError(f"{label} must be an integer from {minimum} through {maximum}.")
    return value


def text_field(value, label, minimum=0, maximum=200):
    if not isinstance(value, str) or not minimum <= len(value) <= maximum or "\x00" in value:
        raise ValidationError(f"{label} must be text of {minimum} to {maximum} characters without null bytes.")
    return value


def timestamp_field(value, label, nullable=False):
    if value is None and nullable:
        return None
    text_field(value, label, minimum=1, maximum=50)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValidationError(f"{label} must be an ISO timestamp.") from None
    if parsed.tzinfo is None:
        raise ValidationError(f"{label} must include a timezone.")
    return value


def person_id(value):
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise ValidationError("Person IDs must contain 1–64 letters, digits, dots, underscores, or hyphens.")
    return value


def validate_people(rows, allow_empty=False):
    if not isinstance(rows, list) or (not rows and not allow_empty) or len(rows) > 10000:
        raise ValidationError("The roster must be an array of 1–10,000 people.")
    result, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValidationError("Each roster person must be an object.")
        identity = person_id(row.get("id"))
        if identity in seen:
            raise ValidationError("Roster person IDs must be unique.")
        seen.add(identity)
        result.append({
            "id": identity,
            **{key: text_field(row.get(key), key, minimum=1) for key in ("name", "department", "source_sheet")},
            "source_row": integer(row.get("source_row"), "source_row", minimum=1),
            "is_active": integer(row.get("is_active", 1), "is_active", maximum=1),
        })
    return result


def validate_entries(entries, person_ids=None):
    if not isinstance(entries, list) or not 1 <= len(entries) <= 500:
        raise ValidationError("Entries must contain between 1 and 500 people.")
    clean, seen = [], set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValidationError("Every attendance entry must be an object.")
        identity = person_id(entry.get("person_id"))
        if person_ids is not None and identity not in person_ids:
            raise ValidationError("An attendance entry refers to an unknown or archived person.")
        if identity in seen:
            raise ValidationError("Submit each person only once per save.")
        seen.add(identity)
        if "status" not in entry or entry["status"] not in ("present", "absent", None):
            raise ValidationError("Status must be present, absent, or null to clear an entry.")
        overtime, leave = entry.get("overtime_minutes", 0), entry.get("short_leave_minutes", 0)
        if type(overtime) is not int or overtime not in MINUTE_OPTIONS:
            raise ValidationError("Overtime must use one of the listed durations.")
        if type(leave) is not int or leave not in MINUTE_OPTIONS:
            raise ValidationError("Short leave must use one of the listed durations.")
        if entry["status"] != "present" and (overtime or leave):
            raise ValidationError("Only a Present person can have overtime or short leave.")
        notes = text_field(entry.get("notes", ""), "Notes", maximum=300)
        if entry["status"] is None and notes:
            raise ValidationError("Clear notes as well when clearing an attendance entry.")
        clean.append({"person_id": identity, "status": entry["status"], "overtime_minutes": overtime,
                      "short_leave_minutes": leave, "notes": notes})
    return clean


def safe_csv_cell(value):
    if isinstance(value, str) and (value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")) or value.lstrip(" ").startswith(("=", "+", "-", "@"))):
        return "'" + value
    return value


def _stored_entry(row, people, expected_person=None):
    if not isinstance(row, dict) or row.get("status") not in ("present", "absent"):
        raise ValidationError("Stored attendance status must be present or absent.")
    # Backups require full values; request defaults must not conceal missing data.
    required = ("person_id", "status", "overtime_minutes", "short_leave_minutes", "notes", "updated_at")
    if any(key not in row for key in required):
        raise ValidationError("A saved attendance entry is missing required values.")
    clean = validate_entries([row], people)[0]
    if expected_person is not None and clean["person_id"] != expected_person:
        raise ValidationError("Audit payload references a different person.")
    clean["updated_at"] = timestamp_field(row["updated_at"], "Attendance updated_at")
    return clean


def validate_backup(payload):
    """Accept old/new v1 backups without discarding identities or saved history."""
    if not isinstance(payload, dict) or payload.get("format") != "attendance-register-v1":
        raise ValidationError("Use an attendance-register-v1 JSON backup.")
    timestamp_field(payload.get("exported_at"), "Backup exported_at")
    for table in ("people", "attendance", "attendance_days", "audit"):
        if not isinstance(payload.get(table), list):
            raise ValidationError(f"The backup needs a {table} array.")
    if not isinstance(payload.get("roster_revisions", []), list):
        raise ValidationError("roster_revisions must be an array when supplied.")
    result = {key: [] for key in ("people", "attendance", "attendance_days", "audit", "roster_revisions")}
    result["people"] = validate_people(payload["people"])
    identities = {p["id"] for p in result["people"]}
    days, entries, audit_ids, versions = set(), set(), set(), set()
    for row in payload["attendance_days"]:
        if not isinstance(row, dict):
            raise ValidationError("Each attendance day must be an object.")
        day = validate_date(row.get("date")).isoformat()
        if day in days:
            raise ValidationError("Attendance day dates must be unique.")
        days.add(day)
        token = row.get("write_token")
        if token is not None:
            text_field(token, "Day write_token", maximum=512)
        result["attendance_days"].append({"date": day, "revision": integer(row.get("revision"), "Day revision"),
            "updated_at": timestamp_field(row.get("updated_at"), "Day updated_at", nullable=True), "write_token": token})
    for row in payload["attendance"]:
        value = _stored_entry(row, identities)
        day = validate_date(row.get("date")).isoformat()
        key = day, value["person_id"]
        if key in entries or day not in days:
            raise ValidationError("Attendance is duplicated or references a missing day revision.")
        entries.add(key)
        result["attendance"].append({"date": day, **value})
    for row in payload["audit"]:
        if not isinstance(row, dict):
            raise ValidationError("Each audit entry must be an object.")
        identity = integer(row.get("id"), "Audit ID", minimum=1)
        if identity in audit_ids:
            raise ValidationError("Audit IDs must be unique.")
        audit_ids.add(identity)
        who = person_id(row.get("person_id"))
        if who not in identities:
            raise ValidationError("Audit references an unknown person.")
        clean = {"id": identity, "date": validate_date(row.get("date")).isoformat(), "person_id": who,
                 "changed_at": timestamp_field(row.get("changed_at"), "Audit changed_at"),
                 "actor": text_field(row.get("actor"), "Audit actor", minimum=1),
                 "actor_user_id": None if row.get("actor_user_id") is None else integer(row["actor_user_id"], "Audit actor_user_id", minimum=1)}
        for key in ("previous_json", "current_json"):
            raw = row.get(key)
            if raw is not None:
                text_field(raw, key, minimum=1, maximum=5000)
                try:
                    _stored_entry(json.loads(raw), identities, expected_person=who)
                except (ValueError, TypeError):
                    raise ValidationError("Audit contains invalid attendance JSON.") from None
            clean[key] = raw
        result["audit"].append(clean)
    for row in payload.get("roster_revisions", []):
        if not isinstance(row, dict):
            raise ValidationError("Each roster revision must be an object.")
        version = integer(row.get("version"), "Roster revision", minimum=1)
        if version in versions:
            raise ValidationError("Roster revisions must be unique.")
        versions.add(version)
        result["roster_revisions"].append({"version": version,
            "applied_at": timestamp_field(row.get("applied_at"), "Roster applied_at"),
            "source_filename": text_field(row.get("source_filename"), "Roster source filename", minimum=1, maximum=255),
            "active_count": integer(row.get("active_count"), "Roster active_count")})
    return result
