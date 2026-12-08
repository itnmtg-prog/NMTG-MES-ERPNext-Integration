"""
Export all existing JMS Job Cards into a professional Excel review report.

Run from the project root with the isolated environment:

    .\export_env\Scripts\python.exe export_job_card_review_report_openpyxl.py

Output:
    exports\JMS_Job_Card_Review_Report_YYYYMMDD_HHMMSS.xlsx

The script uses the project's existing get_connection() function, so no manual
MySQL export is required.
"""

from __future__ import annotations

import importlib
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo


PROJECT_ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = PROJECT_ROOT / "exports"

HEADERS = [
    "Result",
    "Review Reason",
    "Job Card No",
    "SO No",
    "Customer Name",
    "Job Card Parent Code",
    "Job Card Child Code",
    "Assembly Name",
    "Uploaded BOM No",
    "Master BOM No",
    "Uploaded Parent Code",
    "Uploaded Child Code",
    "Uploaded Item Name",
    "Master Item Name",
    "Master Part Name",
    "Master Size",
    "Master Material",
    "Master Item Type",
    "Uploaded Process Count",
    "Master Process Count",
    "Uploaded Process Route",
    "Master Process Route",
    "Stored Review Status",
    "Stored Is Resolved",
    "Source File",
    "Final Status",
    "ERP Status",
    "Job Card Created At",
]


def normalize(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).strip().split())


def compare_key(value: Any) -> str:
    return normalize(value).casefold()


def load_get_connection() -> Callable[[], Any]:
    """
    Locate the same get_connection() function already used by the JMS project.
    """
    route_file = PROJECT_ROOT / "routes" / "job_cards.py"

    if route_file.exists():
        route_text = route_file.read_text(encoding="utf-8", errors="ignore")
        match = re.search(
            r"from\s+([\w.]+)\s+import\s+[^\n]*\bget_connection\b",
            route_text,
            flags=re.MULTILINE,
        )
        if match:
            module = importlib.import_module(match.group(1))
            get_connection = getattr(module, "get_connection", None)
            if callable(get_connection):
                return get_connection

    for module_name in (
        "database",
        "db",
        "config.database",
        "utils.database",
        "app.database",
    ):
        try:
            module = importlib.import_module(module_name)
            get_connection = getattr(module, "get_connection", None)
            if callable(get_connection):
                return get_connection
        except Exception:
            continue

    raise RuntimeError(
        "Could not locate the project's get_connection() function. "
        "The script must be placed in D:\\Het\\demo2."
    )


def fetch_all(cursor: Any, sql: str) -> list[dict[str, Any]]:
    cursor.execute(sql)
    return list(cursor.fetchall() or [])


def parse_processes(raw: Any) -> list[str]:
    if raw is None:
        return []

    if isinstance(raw, list):
        values = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            values = json.loads(text)
        except json.JSONDecodeError:
            values = [part.strip() for part in text.split(",")]
    else:
        return []

    return [normalize(value) for value in values if normalize(value)]


def build_report_rows(get_connection: Callable[[], Any]) -> list[dict[str, Any]]:
    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        job_cards = fetch_all(
            cursor,
            """
            SELECT
                id,
                job_card_no,
                so_no,
                customer_name,
                parent_code,
                child_code,
                assembly_name,
                final_status,
                erp_status,
                created_at
            FROM job_cards
            ORDER BY id
            """,
        )

        latest_reviews = fetch_all(
            cursor,
            """
            SELECT ranked.*
            FROM (
                SELECT
                    jur.*,
                    ROW_NUMBER() OVER (
                        PARTITION BY CONVERT(jur.job_card_no USING utf8mb4)
                        ORDER BY jur.id DESC
                    ) AS row_num
                FROM job_card_upload_reviews jur
            ) AS ranked
            WHERE ranked.row_num = 1
            """,
        )

        items = fetch_all(
            cursor,
            """
            SELECT
                item_code,
                item_description,
                item_type,
                material,
                size,
                part_name
            FROM items
            """,
        )

        bom_links = fetch_all(
            cursor,
            """
            SELECT
                id,
                bom_no,
                parent_code,
                child_code,
                quantity,
                uom,
                cutting_size
            FROM bom_links
            """,
        )

        master_routes = fetch_all(
            cursor,
            """
            SELECT
                ip.item_code,
                ip.step_no,
                p.process_name
            FROM item_processes ip
            INNER JOIN processes p
                ON p.id = ip.process_id
            ORDER BY ip.item_code, ip.step_no, ip.id
            """,
        )

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    latest_review_by_jc = {
        compare_key(row.get("job_card_no")): row
        for row in latest_reviews
        if normalize(row.get("job_card_no"))
    }

    item_by_code = {
        compare_key(row.get("item_code")): row
        for row in items
        if normalize(row.get("item_code"))
    }

    bom_by_parent_child: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in bom_links:
        key = (
            compare_key(row.get("parent_code")),
            compare_key(row.get("child_code")),
        )
        bom_by_parent_child.setdefault(key, []).append(row)

    route_by_item: dict[str, list[str]] = {}
    for row in master_routes:
        key = compare_key(row.get("item_code"))
        process_name = normalize(row.get("process_name"))
        if key and process_name:
            route_by_item.setdefault(key, []).append(process_name)

    output: list[dict[str, Any]] = []

    for jc in job_cards:
        job_card_no = normalize(jc.get("job_card_no"))
        jc_parent = normalize(jc.get("parent_code"))
        jc_child = normalize(jc.get("child_code"))

        review = latest_review_by_jc.get(compare_key(job_card_no))
        item = item_by_code.get(compare_key(jc_child))
        bom_candidates = bom_by_parent_child.get(
            (compare_key(jc_parent), compare_key(jc_child)),
            [],
        )
        master_processes = route_by_item.get(compare_key(jc_child), [])

        uploaded_bom = normalize(review.get("bom_no")) if review else ""
        uploaded_parent = normalize(review.get("parent_code")) if review else ""
        uploaded_child = normalize(review.get("child_code")) if review else ""
        uploaded_item_name = normalize(review.get("item_name")) if review else ""
        uploaded_processes = (
            parse_processes(review.get("uploaded_processes"))
            if review
            else []
        )

        selected_bom = None
        if uploaded_bom:
            selected_bom = next(
                (
                    row
                    for row in bom_candidates
                    if compare_key(row.get("bom_no")) == compare_key(uploaded_bom)
                ),
                None,
            )
        elif len(bom_candidates) == 1:
            selected_bom = bom_candidates[0]

        master_item_name = normalize(item.get("item_description")) if item else ""
        master_bom = normalize(selected_bom.get("bom_no")) if selected_bom else ""

        reasons: list[str] = []

        if review is None:
            reasons.append("NO UPLOAD REVIEW SNAPSHOT")

        if not jc_child:
            reasons.append("JOB CARD CHILD CODE MISSING")
        elif item is None:
            reasons.append("CHILD ITEM NOT FOUND IN PROCESS MASTER")

        if not bom_candidates:
            reasons.append("BOM / PARENT / CHILD LINK NOT FOUND")
        elif uploaded_bom and selected_bom is None:
            reasons.append("BOM NUMBER MISMATCH")

        if not master_processes:
            reasons.append("PROCESS MASTER ROUTE NOT FOUND")

        if review is not None:
            if compare_key(jc_parent) != compare_key(uploaded_parent):
                reasons.append("JOB CARD PARENT MISMATCH")

            if compare_key(jc_child) != compare_key(uploaded_child):
                reasons.append("JOB CARD CHILD MISMATCH")

            if (
                item is not None
                and compare_key(master_item_name) != compare_key(uploaded_item_name)
            ):
                reasons.append("ITEM NAME MISMATCH")

            if [compare_key(x) for x in uploaded_processes] != [
                compare_key(x) for x in master_processes
            ]:
                reasons.append("PROCESS ROUTE MISMATCH")

        reasons = list(dict.fromkeys(reasons))
        result = "CORRECT" if not reasons else "NEEDS REVIEW"

        output.append(
            {
                "Result": result,
                "Review Reason": "; ".join(reasons) if reasons else "All checked data matches",
                "Job Card No": job_card_no,
                "SO No": normalize(jc.get("so_no")),
                "Customer Name": normalize(jc.get("customer_name")),
                "Job Card Parent Code": jc_parent,
                "Job Card Child Code": jc_child,
                "Assembly Name": normalize(jc.get("assembly_name")),
                "Uploaded BOM No": uploaded_bom,
                "Master BOM No": master_bom,
                "Uploaded Parent Code": uploaded_parent,
                "Uploaded Child Code": uploaded_child,
                "Uploaded Item Name": uploaded_item_name,
                "Master Item Name": master_item_name,
                "Master Part Name": normalize(item.get("part_name")) if item else "",
                "Master Size": normalize(item.get("size")) if item else "",
                "Master Material": normalize(item.get("material")) if item else "",
                "Master Item Type": normalize(item.get("item_type")) if item else "",
                "Uploaded Process Count": len(uploaded_processes),
                "Master Process Count": len(master_processes),
                "Uploaded Process Route": " -> ".join(uploaded_processes),
                "Master Process Route": " -> ".join(master_processes),
                "Stored Review Status": normalize(review.get("review_status")) if review else "",
                "Stored Is Resolved": int(review.get("is_resolved") or 0) if review else 0,
                "Source File": normalize(review.get("source_file")) if review else "",
                "Final Status": normalize(jc.get("final_status")),
                "ERP Status": normalize(jc.get("erp_status")),
                "Job Card Created At": jc.get("created_at"),
            }
        )

    return output


def style_data_sheet(ws, rows: list[dict[str, Any]], table_name: str) -> None:
    ws.append(HEADERS)

    for row in rows:
        ws.append([row.get(header) for header in HEADERS])

    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions
    ws.sheet_view.showGridLines = False

    header_fill = PatternFill("solid", fgColor="17365D")
    header_font = Font(color="FFFFFF", bold=True)
    thin_gray = Side(style="thin", color="D9E2F3")

    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(
            horizontal="center",
            vertical="center",
            wrap_text=True,
        )
        cell.border = Border(bottom=thin_gray)

    ws.row_dimensions[1].height = 34

    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(
                vertical="top",
                wrap_text=True,
            )
            cell.border = Border(bottom=Side(style="hair", color="E7E6E6"))

    widths = {
        1: 16, 2: 38, 3: 17, 4: 15, 5: 26, 6: 21, 7: 21, 8: 30,
        9: 16, 10: 16, 11: 21, 12: 21, 13: 30, 14: 30, 15: 24,
        16: 15, 17: 20, 18: 18, 19: 14, 20: 14, 21: 46, 22: 46,
        23: 24, 24: 16, 25: 18, 26: 16, 27: 14, 28: 20,
    }

    for index, width in widths.items():
        ws.column_dimensions[get_column_letter(index)].width = width

    if rows:
        last_row = len(rows) + 1
        table = Table(
            displayName=table_name,
            ref=f"A1:{get_column_letter(len(HEADERS))}{last_row}",
        )
        table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium2",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        ws.add_table(table)

        green_fill = PatternFill("solid", fgColor="E2F0D9")
        red_fill = PatternFill("solid", fgColor="FDE9E7")
        yellow_fill = PatternFill("solid", fgColor="FFF2CC")

        ws.conditional_formatting.add(
            f"A2:A{last_row}",
            FormulaRule(
                formula=['A2="CORRECT"'],
                fill=green_fill,
                font=Font(color="006100", bold=True),
            ),
        )
        ws.conditional_formatting.add(
            f"A2:A{last_row}",
            FormulaRule(
                formula=['A2="NEEDS REVIEW"'],
                fill=red_fill,
                font=Font(color="C00000", bold=True),
            ),
        )
        ws.conditional_formatting.add(
            f"B2:B{last_row}",
            FormulaRule(
                formula=['A2="NEEDS REVIEW"'],
                fill=yellow_fill,
            ),
        )

        for cell in ws[f"AB"][1:]:
            cell.number_format = "yyyy-mm-dd hh:mm:ss"


def create_workbook(rows: list[dict[str, Any]]) -> Workbook:
    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    summary.sheet_view.showGridLines = False

    correct_rows = [row for row in rows if row["Result"] == "CORRECT"]
    review_rows = [row for row in rows if row["Result"] == "NEEDS REVIEW"]

    summary.merge_cells("A1:F1")
    summary["A1"] = "JMS Job Card Review Report"
    summary["A1"].fill = PatternFill("solid", fgColor="17365D")
    summary["A1"].font = Font(color="FFFFFF", bold=True, size=18)
    summary["A1"].alignment = Alignment(horizontal="center", vertical="center")
    summary.row_dimensions[1].height = 36

    metrics = [
        ("Report Generated", datetime.now()),
        ("Total Existing Job Cards", len(rows)),
        ("Correct Records", len(correct_rows)),
        ("Needs Review", len(review_rows)),
        (
            "Correct Percentage",
            (len(correct_rows) / len(rows)) if rows else 0,
        ),
    ]

    for row_no, (label, value) in enumerate(metrics, start=3):
        summary.cell(row=row_no, column=1, value=label)
        summary.cell(row=row_no, column=2, value=value)

    for row_no in range(3, 8):
        summary.cell(row=row_no, column=1).fill = PatternFill("solid", fgColor="D9EAF7")
        summary.cell(row=row_no, column=1).font = Font(bold=True, color="17365D")
        summary.cell(row=row_no, column=2).font = Font(bold=True)

    summary["B3"].number_format = "yyyy-mm-dd hh:mm:ss"
    summary["B7"].number_format = "0.00%"

    summary["D3"] = "Status"
    summary["E3"] = "Count"
    summary["D4"] = "CORRECT"
    summary["E4"] = len(correct_rows)
    summary["D5"] = "NEEDS REVIEW"
    summary["E5"] = len(review_rows)

    for cell in summary["3"][3:5]:
        cell.fill = PatternFill("solid", fgColor="17365D")
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(horizontal="center")

    summary["D4"].fill = PatternFill("solid", fgColor="E2F0D9")
    summary["D4"].font = Font(color="006100", bold=True)
    summary["D5"].fill = PatternFill("solid", fgColor="FDE9E7")
    summary["D5"].font = Font(color="C00000", bold=True)

    reason_counts = Counter()
    for row in review_rows:
        for reason in row["Review Reason"].split("; "):
            if reason:
                reason_counts[reason] += 1

    summary["A10"] = "Review Reason"
    summary["B10"] = "Record Count"
    for cell in summary[10][:2]:
        cell.fill = PatternFill("solid", fgColor="17365D")
        cell.font = Font(color="FFFFFF", bold=True)

    for row_no, (reason, count) in enumerate(reason_counts.most_common(), start=11):
        summary.cell(row=row_no, column=1, value=reason)
        summary.cell(row=row_no, column=2, value=count)

    summary.merge_cells("D8:F12")
    summary["D8"] = (
        "Important limitation:\n"
        "The current job_cards and upload-review data do not store a separate "
        "original Job Card size field. The report displays the current Process "
        "Master size, but cannot independently verify the original uploaded size."
    )
    summary["D8"].fill = PatternFill("solid", fgColor="FFF2CC")
    summary["D8"].font = Font(color="7F6000")
    summary["D8"].alignment = Alignment(wrap_text=True, vertical="top")

    summary.column_dimensions["A"].width = 38
    summary.column_dimensions["B"].width = 18
    summary.column_dimensions["C"].width = 4
    summary.column_dimensions["D"].width = 24
    summary.column_dimensions["E"].width = 16
    summary.column_dimensions["F"].width = 22
    summary.freeze_panes = "A2"

    needs_ws = wb.create_sheet("Needs Review")
    style_data_sheet(needs_ws, review_rows, "NeedsReviewTable")

    correct_ws = wb.create_sheet("Correct Records")
    style_data_sheet(correct_ws, correct_rows, "CorrectRecordsTable")

    all_ws = wb.create_sheet("All Records")
    style_data_sheet(all_ws, rows, "AllRecordsTable")

    return wb


def main() -> int:
    print("Connecting to the JMS database...")
    get_connection = load_get_connection()

    print("Reading and comparing existing Job Cards...")
    rows = build_report_rows(get_connection)

    if not rows:
        print("No records were found in job_cards.")
        return 1

    print(f"Found {len(rows)} existing Job Cards.")
    print("Creating Excel workbook...")

    wb = create_workbook(rows)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = OUTPUT_DIR / f"JMS_Job_Card_Review_Report_{timestamp}.xlsx"

    wb.save(output_path)

    correct_count = sum(row["Result"] == "CORRECT" for row in rows)
    review_count = len(rows) - correct_count

    print()
    print("EXPORT SUCCESS")
    print(f"Total records : {len(rows)}")
    print(f"Correct       : {correct_count}")
    print(f"Needs review  : {review_count}")
    print(f"Excel file    : {output_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print()
        print("EXPORT FAILED")
        print(str(exc))
        raise
