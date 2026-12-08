"""
Export all existing Job Cards into a professional Excel review report.

Run from the JMS project root:
    python export_job_card_review_report.py

The script:
1. Uses the project's existing get_connection() function.
2. Reads Job Cards, latest upload-review snapshots, BOM links, items,
   and Process Master routes.
3. Classifies each Job Card as CORRECT or NEEDS REVIEW.
4. Creates an Excel workbook with:
   - Summary
   - Needs Review
   - Correct Records
   - All Records

Output:
    exports/JMS_Job_Card_Review_Report_YYYYMMDD_HHMMSS.xlsx
"""

from __future__ import annotations

import importlib
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from artifact_tool import SpreadsheetFile, Workbook


PROJECT_ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = PROJECT_ROOT / "exports"


def normalize(value: Any) -> str:
    """Normalize values for reliable comparisons."""
    if value is None:
        return ""
    return " ".join(str(value).strip().split())


def compare_key(value: Any) -> str:
    return normalize(value).casefold()


def load_get_connection() -> Callable[[], Any]:
    """
    Find and import the same get_connection() function used by routes/job_cards.py.
    No database password or manual configuration is required.
    """
    route_file = PROJECT_ROOT / "routes" / "job_cards.py"

    if route_file.exists():
        route_text = route_file.read_text(encoding="utf-8", errors="ignore")

        patterns = (
            r"from\s+([\w.]+)\s+import\s+[^\n]*\bget_connection\b",
            r"import\s+([\w.]+)\s*$",
        )

        match = re.search(patterns[0], route_text, flags=re.MULTILINE)
        if match:
            module_name = match.group(1)
            module = importlib.import_module(module_name)
            get_connection = getattr(module, "get_connection", None)
            if callable(get_connection):
                return get_connection

    fallback_modules = (
        "database",
        "db",
        "config.database",
        "utils.database",
        "app.database",
    )

    errors: list[str] = []
    for module_name in fallback_modules:
        try:
            module = importlib.import_module(module_name)
            get_connection = getattr(module, "get_connection", None)
            if callable(get_connection):
                return get_connection
        except Exception as exc:
            errors.append(f"{module_name}: {exc}")

    raise RuntimeError(
        "Could not locate the project's get_connection() function.\n"
        "Checked routes/job_cards.py and common database modules.\n"
        + "\n".join(errors)
    )


def fetch_all(cursor: Any, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    cursor.execute(sql, params)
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


def process_route_text(processes: list[str]) -> str:
    return " -> ".join(processes)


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

        # Remove repeated reason text while preserving order.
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
                "Uploaded Process Route": process_route_text(uploaded_processes),
                "Master Process Route": process_route_text(master_processes),
                "Stored Review Status": normalize(review.get("review_status")) if review else "",
                "Stored Is Resolved": int(review.get("is_resolved") or 0) if review else 0,
                "Source File": normalize(review.get("source_file")) if review else "",
                "Final Status": normalize(jc.get("final_status")),
                "ERP Status": normalize(jc.get("erp_status")),
                "Job Card Created At": jc.get("created_at"),
            }
        )

    return output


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


def column_letter(number: int) -> str:
    result = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(65 + remainder) + result
    return result


def add_data_sheet(
    workbook: Workbook,
    name: str,
    rows: list[dict[str, Any]],
    table_name: str,
) -> None:
    sheet = workbook.worksheets.add(name)

    matrix = [HEADERS]
    for row in rows:
        matrix.append([row.get(header) for header in HEADERS])

    last_col = column_letter(len(HEADERS))
    last_row = max(len(matrix), 2)

    sheet.get_range(f"A1:{last_col}{len(matrix)}").values = matrix
    sheet.freeze_panes.freeze_rows(1)
    sheet.freeze_panes.freeze_columns(3)

    header = sheet.get_range(f"A1:{last_col}1")
    header.format = {
        "fill": "#17365D",
        "font": {"bold": True, "color": "#FFFFFF"},
        "horizontal_alignment": "center",
        "vertical_alignment": "center",
        "wrap_text": True,
        "row_height": 34,
    }

    if rows:
        table = sheet.tables.add(
            f"A1:{last_col}{len(matrix)}",
            True,
            table_name,
        )

        data_range = sheet.get_range(f"A2:{last_col}{len(matrix)}")
        data_range.format = {
            "vertical_alignment": "top",
            "wrap_text": True,
        }

        result_range = sheet.get_range(f"A2:A{len(matrix)}")
        result_range.conditional_formats.add_custom(
            '=A2="NEEDS REVIEW"',
            {
                "fill": "#FDE9E7",
                "font": {"color": "#C00000", "bold": True},
            },
        )
        result_range.conditional_formats.add_custom(
            '=A2="CORRECT"',
            {
                "fill": "#E2F0D9",
                "font": {"color": "#006100", "bold": True},
            },
        )

        reason_range = sheet.get_range(f"B2:B{len(matrix)}")
        reason_range.conditional_formats.add_custom(
            '=A2="NEEDS REVIEW"',
            {"fill": "#FFF2CC"},
        )

    # Practical widths; avoid extreme autofit from long process routes.
    widths = {
        "A": 16,
        "B": 34,
        "C": 17,
        "D": 15,
        "E": 26,
        "F": 20,
        "G": 20,
        "H": 28,
        "I": 16,
        "J": 16,
        "K": 20,
        "L": 20,
        "M": 30,
        "N": 30,
        "O": 24,
        "P": 15,
        "Q": 20,
        "R": 18,
        "S": 14,
        "T": 14,
        "U": 42,
        "V": 42,
        "W": 24,
        "X": 16,
        "Y": 18,
        "Z": 16,
        "AA": 14,
        "AB": 20,
    }
    for col, width in widths.items():
        sheet.get_range(f"{col}1:{col}{last_row}").format.column_width = width

    sheet.get_range(f"AB2:AB{last_row}").format.number_format = "yyyy-mm-dd hh:mm:ss"


def add_summary_sheet(
    workbook: Workbook,
    all_rows: list[dict[str, Any]],
) -> None:
    sheet = workbook.worksheets.add("Summary")

    correct_count = sum(row["Result"] == "CORRECT" for row in all_rows)
    review_count = len(all_rows) - correct_count
    reason_counts = Counter()

    for row in all_rows:
        if row["Result"] == "NEEDS REVIEW":
            for reason in row["Review Reason"].split("; "):
                if reason:
                    reason_counts[reason] += 1

    sheet.merge_cells("A1:F1")
    sheet.get_range("A1").values = [["JMS Job Card Review Report"]]
    sheet.get_range("A1:F1").format = {
        "fill": "#17365D",
        "font": {"bold": True, "color": "#FFFFFF", "size": 18},
        "horizontal_alignment": "center",
        "vertical_alignment": "center",
        "row_height": 36,
    }

    sheet.get_range("A3:B7").values = [
        ["Report Generated", datetime.now()],
        ["Total Existing Job Cards", len(all_rows)],
        ["Correct Records", correct_count],
        ["Needs Review", review_count],
        ["Correct Percentage", (correct_count / len(all_rows)) if all_rows else 0],
    ]

    sheet.get_range("A3:A7").format = {
        "fill": "#D9EAF7",
        "font": {"bold": True, "color": "#17365D"},
    }
    sheet.get_range("B3:B7").format = {
        "font": {"bold": True},
        "horizontal_alignment": "left",
    }
    sheet.get_range("B3").format.number_format = "yyyy-mm-dd hh:mm:ss"
    sheet.get_range("B7").format.number_format = "0.00%"

    sheet.get_range("D3:E3").values = [["Status", "Count"]]
    sheet.get_range("D4:E5").values = [
        ["CORRECT", correct_count],
        ["NEEDS REVIEW", review_count],
    ]
    sheet.get_range("D3:E3").format = {
        "fill": "#17365D",
        "font": {"bold": True, "color": "#FFFFFF"},
        "horizontal_alignment": "center",
    }
    sheet.get_range("D4").format = {
        "fill": "#E2F0D9",
        "font": {"bold": True, "color": "#006100"},
    }
    sheet.get_range("D5").format = {
        "fill": "#FDE9E7",
        "font": {"bold": True, "color": "#C00000"},
    }

    start_row = 10
    sheet.get_range(f"A{start_row}:B{start_row}").values = [["Review Reason", "Record Count"]]
    sheet.get_range(f"A{start_row}:B{start_row}").format = {
        "fill": "#17365D",
        "font": {"bold": True, "color": "#FFFFFF"},
    }

    reason_rows = [[reason, count] for reason, count in reason_counts.most_common()]
    if reason_rows:
        end_row = start_row + len(reason_rows)
        sheet.get_range(f"A{start_row + 1}:B{end_row}").values = reason_rows
        sheet.tables.add(
            f"A{start_row}:B{end_row}",
            True,
            "ReviewReasonSummaryTable",
        )

    sheet.merge_cells("D8:F12")
    sheet.get_range("D8").values = [[
        "Important limitation:\n"
        "The current job_cards and upload-review data do not store a separate "
        "original Job Card size field. Therefore, the report displays the "
        "current Process Master size but cannot independently verify the "
        "original uploaded size."
    ]]
    sheet.get_range("D8:F12").format = {
        "fill": "#FFF2CC",
        "font": {"color": "#7F6000"},
        "wrap_text": True,
        "vertical_alignment": "top",
        "horizontal_alignment": "left",
    }

    sheet.get_range("A1:A30").format.column_width = 36
    sheet.get_range("B1:B30").format.column_width = 18
    sheet.get_range("C1:C30").format.column_width = 4
    sheet.get_range("D1:D30").format.column_width = 23
    sheet.get_range("E1:E30").format.column_width = 16
    sheet.get_range("F1:F30").format.column_width = 22
    sheet.freeze_panes.freeze_rows(1)


def create_workbook(rows: list[dict[str, Any]]) -> Workbook:
    workbook = Workbook.create()

    needs_review = [row for row in rows if row["Result"] == "NEEDS REVIEW"]
    correct = [row for row in rows if row["Result"] == "CORRECT"]

    add_summary_sheet(workbook, rows)
    add_data_sheet(
        workbook,
        "Needs Review",
        needs_review,
        "NeedsReviewTable",
    )
    add_data_sheet(
        workbook,
        "Correct Records",
        correct,
        "CorrectRecordsTable",
    )
    add_data_sheet(
        workbook,
        "All Records",
        rows,
        "AllRecordsTable",
    )

    return workbook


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

    workbook = create_workbook(rows)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = OUTPUT_DIR / f"JMS_Job_Card_Review_Report_{timestamp}.xlsx"

    SpreadsheetFile.export_xlsx(workbook).save(str(output_path))

    correct_count = sum(row["Result"] == "CORRECT" for row in rows)
    review_count = len(rows) - correct_count

    print("")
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
        print("")
        print("EXPORT FAILED")
        print(str(exc))
        raise
