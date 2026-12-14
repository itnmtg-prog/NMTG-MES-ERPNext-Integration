"""NMTG_IMPORT_FIELDS_V1
One declarative reader for the ERP CSV exports.
Layouts are data, not code: add a dict to LAYOUTS for a new format.
"""
import csv
import io
import re


def label(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


LAYOUTS = (
    {
        "name": "wo_45col",
        "kind": "wo",
        "length": 45,
        "match": {11: "itemcode", 25: "wono"},
        "fields": {
            "parent": 13, "description": 16, "so": 29, "so_date": 30,
            "so_qty": 31, "wo": 33, "wo_qty": 35,
        },
    },
    {
        "name": "wo_legacy",
        "kind": "wo",
        "min_length": 22,
        "not_length": 45,
        "match": {4: "wono", 5: "sono"},
        "fields": {
            "parent": 13, "so": 14, "so_date": 15, "so_qty": 16,
            "pending_so_qty": 17, "description": 18, "wo": 19,
            "wo_date": 20, "wo_qty": 21, "pending_wo_qty": 22,
            "size_description": 24,
        },
    },
    {
        "name": "sales_due_32col",
        "kind": "so",
        "length": 32,
        "match": {1: "salesorderdue", 3: "sono", 7: "dueqty", 8: "rate"},
        "fields": {
            "so": 12, "customer": 14, "due_qty": 15, "rate": 16,
            "amount": 17, "delivery_date": 18, "so_date": 19,
            "description": 21, "item_code": 23, "size_description": 24,
        },
    },
)


def _fits(fields, layout):
    n = len(fields)
    if layout.get("length") is not None and n != layout["length"]:
        return False
    if layout.get("min_length") is not None and n < layout["min_length"]:
        return False
    if layout.get("not_length") is not None and n == layout["not_length"]:
        return False
    for index, expected in layout["match"].items():
        if index >= n or label(fields[index]) != expected:
            return False
    return True


def match_layout(fields, kind=None):
    """First layout whose signature fits this row, else None."""
    for layout in LAYOUTS:
        if kind and layout["kind"] != kind:
            continue
        if _fits(fields, layout):
            return layout
    return None


def extract(fields, layout):
    out = {}
    for key, index in layout["fields"].items():
        out[key] = str(fields[index]).strip() if index < len(fields) else ""
    return out


def read_rows(raw, kind=None):
    """Return (records, report). A single odd row is skipped, not fatal."""
    if isinstance(raw, bytes):
        text = raw.decode("utf-8-sig", errors="replace")
    else:
        text = str(raw)
    records = []
    report = {"total": 0, "skipped": 0, "layouts": {}}
    reader = csv.reader(io.StringIO(text, newline=""))
    for number, fields in enumerate(reader, 1):
        if not fields or not any(str(v).strip() for v in fields):
            continue
        report["total"] += 1
        layout = match_layout(fields, kind)
        if layout is None:
            report["skipped"] += 1
            continue
        row = extract(fields, layout)
        row["line"] = number
        row["layout"] = layout["name"]
        name = layout["name"]
        report["layouts"][name] = report["layouts"].get(name, 0) + 1
        records.append(row)
    return records, report
