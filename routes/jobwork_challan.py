"""Local PPC upload, Party GST Master, and formatted challan export."""

from datetime import date
from functools import wraps
from io import BytesIO
from pathlib import Path
import re
from urllib.parse import quote

from flask import (
    Blueprint, abort, current_app, jsonify, redirect, render_template, request, send_file, send_from_directory, session,
    url_for,
)
from mysql.connector import Error
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from auth_utils import api_required, current_access, page_required
from db import DB_CONFIG, get_connection
from services.jobwork_challan import (
    GSTIN, MAX_FILE_BYTES, MAX_FILES, REPORT_FIELDS,
    enrich_jobcards, extract_annexure, one_line, party_key, report_data, report_headers, save_challan, stored_date,
    text_value,
)

bp = Blueprint("jobwork_challan", __name__, url_prefix="/ppc/job-work")
LOOPBACK = ("127.0.0.1", "::1")
MAX_BATCH_BYTES = 40 * 1024 * 1024
UPLOAD_OVERHEAD = 256 * 1024


def local_demo_database():
    return DB_CONFIG["host"] in (*LOOPBACK, "localhost") and DB_CONFIG["database"] == "jms_demo2"


# JOBWORK_CHALLAN_ACCESS_V1
# One check for the challan panel, its assets, upload, save, Excel and
# history: Plant Head never; Supervisor always; anyone else needs full
# PPC (page1) access. Party GST keeps its own page1 check.
def can_use_challan():
    if not session.get("user_id"):
        return False
    role = (session.get("role") or "").strip().lower()
    if role == "plant_head":
        return False
    return role == "supervisor" or current_access("page1") == "full"


def challan_required(page=False):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not session.get("user_id"):
                if page:
                    return redirect(url_for("auth.login"))
                return jsonify({"success": False, "error": "Login required"}), 401
            if not can_use_challan():
                if page:
                    abort(403)
                return jsonify({"success": False, "error": "Unauthorized access"}), 403
            return fn(*args, **kwargs)
        return wrapper
    return decorator




@bp.get("/assets/<path:filename>")
@challan_required(page=True)
def asset(filename):
    directory = Path(current_app.root_path) / "jobwork_assets"
    return send_from_directory(directory, filename)


@bp.post("/extract")
@challan_required()
def upload():
    if not request.mimetype == "multipart/form-data":
        return jsonify(error="Select PDF files to upload."), 400
    if request.content_length is None or request.content_length > MAX_BATCH_BYTES + UPLOAD_OVERHEAD:
        return jsonify(error="The combined upload must be 40 MiB or smaller."), 413
    files = request.files.getlist("files")
    if not 1 <= len(files) <= MAX_FILES:
        return jsonify(error=f"Select up to {MAX_FILES} PDFs at a time."), 400

    results = []
    size = 0
    for file in files:
        filename = file.filename or ""
        try:
            if not filename.lower().endswith(".pdf") or file.mimetype not in (
                "application/pdf", "application/octet-stream"
            ):
                raise ValueError("Select a PDF file.")
            raw = file.stream.read(MAX_FILE_BYTES + 1)
            size += len(raw)
            if size > MAX_BATCH_BYTES:
                return jsonify(error="The combined upload must be 40 MiB or smaller."), 413
            if len(raw) > MAX_FILE_BYTES:
                raise ValueError("Each PDF must be 10 MiB or smaller.")
            results.append({"filename": filename, "draft": extract_annexure(raw)})
        except ValueError as exc:
            results.append({"filename": filename, "error": str(exc)})
    drafts = [result["draft"] for result in results if "draft" in result]
    if drafts and local_demo_database():
        try:
            with get_connection() as conn:
                enrich_jobcards(conn, drafts)
        except Error as exc:
            current_app.logger.warning("Job Work enrichment failed (MySQL error %s)", exc.errno)
            for draft in drafts:
                draft["warnings"].append("Job Card lookup is unavailable. Review the PDF details or edit them manually.")
    return jsonify(results=results)


@bp.route("/party-gst", methods=["GET", "PUT"])
@api_required("page1")
def party_gst():
    saving = request.method == "PUT"
    body = request.get_json(silent=True) if saving else request.args
    if body is None or not hasattr(body, "get"):
        return jsonify(error="Send a party name and GSTIN."), 400
    party = one_line(text_value(body.get("party_name")))
    key = party_key(party)
    if not party or len(party) > 200 or len(key) > 255:
        return jsonify(error="Enter a party name up to 200 characters."), 400
    gstin = text_value(body.get("gstin")).upper()
    if saving and not GSTIN.fullmatch(gstin):
        return jsonify(error="Enter a valid 15-character GSTIN."), 400
    if not local_demo_database():
        return jsonify(error="Party GST Master requires the local jms_demo2 connection."), 503

    try:
        with get_connection() as conn, conn.cursor() as cursor:
            if saving:
                cursor.execute(
                    """
                    INSERT INTO jobwork_party_master (party_key, party_name, gstin)
                    VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE party_name = %s, gstin = %s
                    """,
                    (key, party, gstin, party, gstin),
                )
                conn.commit()
            else:
                cursor.execute("SELECT gstin FROM jobwork_party_master WHERE party_key = %s", (key,))
                result = cursor.fetchone()
                gstin = result[0] if result else ""
    except Error as exc:
        if exc.errno == 1146:
            return jsonify(error="Party GST Master is unavailable until its migration is applied."), 503
        current_app.logger.warning("Job Work Party GST Master failed (MySQL error %s)", exc.errno)
        return jsonify(error="Party GST Master is temporarily unavailable."), 503
    return jsonify(gstin=gstin)


@bp.post("/save")
@challan_required()
def save():
    """JOBWORK_CHALLAN_SAVE_ROUTE_V1: store the draft with the same persist
    function the Excel export uses. JSON in, JSON out, never a file."""
    if request.content_length is None or request.content_length > 8 * 1024 * 1024:
        return jsonify(success=False, error="The challan draft is too large."), 413
    draft = request.get_json(silent=True)
    try:
        report_data(draft)  # same validation as the Excel export
        with get_connection() as conn:
            save_challan(conn, draft, session.get("user_id"))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except Exception:
        current_app.logger.exception("Job Work challan save failed")
        return jsonify(success=False, error="The challan could not be saved."), 500
    return jsonify(success=True)


@bp.post("/excel")
@challan_required()
def excel():
    if request.content_length is None or request.content_length > 8 * 1024 * 1024:
        return jsonify(error="The challan draft is too large."), 413
    draft = request.get_json(silent=True)
    try:
        header, rows = report_data(draft)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400

    headers = report_headers(header["processing_type"])
    book = Workbook()
    sheet = book.active
    sheet.title = "Job Work Challan"
    sheet.sheet_view.showGridLines = False
    sheet.append(["Job Work Challan"])
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    sheet["A1"].font = Font(name="IBM Plex Sans", size=18, bold=True, color="17365D")
    sheet.row_dimensions[1].height = 28

    for index, (key, label, _) in enumerate(REPORT_FIELDS, start=2):
        value = header[key]
        # JOBWORK_EXCEL_DATE_V1: header date as DD-MM-YYYY.
        if key == "date" and stored_date(value):
            value = stored_date(value).strftime("%d-%m-%Y")
        sheet.append([label, value])
        sheet.merge_cells(start_row=index, start_column=2, end_row=index, end_column=len(headers))
        sheet.cell(index, 1).font = Font(name="IBM Plex Sans", bold=True)
        cell = sheet.cell(index, 2)
        cell.data_type = "s"
        cell.font = Font(name="IBM Plex Sans")
        cell.alignment = Alignment(vertical="top", wrap_text=True)
        sheet.row_dimensions[index].height = max(18, 16 * len(header[key].splitlines()))

    title_row = sheet.max_row + 2
    for column, (_, label, width) in enumerate(headers, start=1):
        cell = sheet.cell(title_row, column, label)
        cell.fill = PatternFill("solid", fgColor="17365D")
        cell.font = Font(name="IBM Plex Sans", bold=True, color="FFFFFF")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        sheet.column_dimensions[get_column_letter(column)].width = width
    sheet.row_dimensions[title_row].height = 28

    columns = {key: index for index, (key, _, _) in enumerate(headers, start=1)}
    qty_col = columns["qty"]
    piece_col = columns["weight_per_pc"]
    total_col = columns["total_weight"]
    qty_letter = get_column_letter(qty_col)
    piece_letter = get_column_letter(piece_col)
    total_letter = get_column_letter(total_col)
    first_item = title_row + 1
    for index, row in enumerate(rows, start=first_item):
        sheet.append(row)
        for cell in sheet[index]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
            cell.font = Font(name="IBM Plex Sans")
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = Border(bottom=Side(style="hair", color="B7C9DD"))
        qty_cell, piece_cell = f"{qty_letter}{index}", f"{piece_letter}{index}"
        sheet.cell(
            index, total_col,
            f'=IF(AND(COUNT({qty_cell}:{piece_cell})=2,MIN({qty_cell}:{piece_cell})>=0),'
            f'ROUND({qty_cell}*{piece_cell},9),"")',
        )

    last_item = sheet.max_row
    sheet.auto_filter.ref = f"A{title_row}:{get_column_letter(len(headers))}{last_item}"
    sheet.freeze_panes = f"A{first_item}"
    if rows:
        qty_range = f"{qty_letter}{first_item}:{qty_letter}{last_item}"
        total_range = f"{total_letter}{first_item}:{total_letter}{last_item}"
        qty_summary = last_item + 1
        weight_summary = qty_summary + 1
        sheet.cell(qty_summary, 1, "Total quantity")
        sheet.cell(qty_summary, qty_col, f'=IF(COUNT({qty_range}),SUM({qty_range}),"")')
        sheet.cell(weight_summary, 1,
                   f'=IF(COUNT({total_range})=0,"",IF(COUNT({total_range})<ROWS({total_range}),'
                   '"Known-weight subtotal (kg)","Total weight (kg)"))')
        sheet.cell(weight_summary, total_col,
                   f'=IF(COUNT({total_range}),ROUND(SUM({total_range}),9),"")')
        for index, column in ((qty_summary, qty_col), (weight_summary, total_col)):
            sheet.merge_cells(start_row=index, start_column=1, end_row=index, end_column=qty_col - 1)
            sheet.cell(index, 1).font = Font(name="IBM Plex Sans", bold=True)
            sheet.cell(index, column).font = Font(name="IBM Plex Sans", bold=True)
    remark = ILLEGAL_CHARACTERS_RE.sub("", text_value(draft.get("remark"))).strip()
    if remark:
        sheet.append(["Remark:", remark])
        index = sheet.max_row
        sheet.merge_cells(start_row=index, start_column=2, end_row=index, end_column=len(headers))
        sheet.cell(index, 1).font = Font(name="IBM Plex Sans", bold=True)
        cell = sheet.cell(index, 2)
        cell.data_type = "s"
        cell.font = Font(name="IBM Plex Sans")
        cell.alignment = Alignment(vertical="top", wrap_text=True)
        visible_lines = sum(max(1, (len(line) + 109) // 110) for line in remark.splitlines())
        sheet.row_dimensions[index].height = min(408, max(18, 16 * visible_lines))

    sheet.print_title_rows = f"1:{title_row}"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    output = BytesIO()
    book.save(output)
    output.seek(0)
    # JOBWORK_CHALLAN_SAVE_V1: store the challan on export. A failed save is
    # logged and never blocks the .xlsx download. Runs against whichever
    # database the app is connected to (no local jms_demo2 guard).
    try:
        with get_connection() as conn:
            save_challan(conn, draft, session.get("user_id"))
    except Exception:
        current_app.logger.exception("Job Work challan save failed for %r", header["challan_no"])
    safe_challan = "".join(char for char in header["challan_no"] if char.isalnum() or char in "-_")
    return send_file(output, as_attachment=True, download_name=f"Job Work Challan {safe_challan}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")



# JOBWORK_CHALLAN_HISTORY_V1: read-only list of saved challans.
HISTORY_LINE_COLUMNS = (
    ("job_card_no", "Jobcard No."), ("child_code", "Child Code"), ("mtc_no", "NMTG MTC No."),
    ("model_size", "Model Size"), ("part", "Part"), ("material", "Material"),
    ("rm_dia", "RM Dia (mm)"), ("cut_size_mm", "Cut Size (mm)"), ("forging_od", "OD (mm)"),
    ("forging_id", "ID (mm)"), ("forging_tl", "TL (mm)"), ("hrc", "HRC"), ("qty", "Qty"),
    ("weight_per_pc", "Weight / Pc (kg)"), ("total_weight", "Total Weight (kg)"),
    ("challan_remark", "Remarks"),
)


def history_value(value):
    if value is None:
        return ""
    if hasattr(value, "strftime"):
        return value.strftime("%d-%m-%Y")
    if hasattr(value, "normalize"):
        return format(value.normalize(), "f")
    return str(value)


@bp.get("/history")
@challan_required(page=True)
def history():
    # Same check as the challan panel (JOBWORK_CHALLAN_ACCESS_V1).
    selected_id = request.args.get("challan", type=int)
    selected, lines, columns = None, [], []
    with get_connection() as conn:
        conn.start_transaction(readonly=True)
        with conn.cursor(dictionary=True) as cursor:
            cursor.execute(
                """
                SELECT c.id, c.challan_no, c.challan_date, c.party_name, c.processing_type,
                       c.total_qty, c.total_weight,
                       COALESCE(NULLIF(u.full_name, ''), u.username) AS created_by_name
                FROM jobwork_challan AS c
                LEFT JOIN users AS u ON u.id = c.created_by
                ORDER BY c.challan_date DESC, c.id DESC
                LIMIT 500
                """
            )
            challans = [{key: history_value(value) if key != "id" else value for key, value in row.items()}
                        for row in cursor.fetchall()]
            if selected_id:
                selected = next((row for row in challans if row["id"] == selected_id), None)
                if selected is None:
                    cursor.execute(
                        """
                        SELECT c.id, c.challan_no, c.challan_date, c.party_name, c.processing_type,
                               c.total_qty, c.total_weight,
                               COALESCE(NULLIF(u.full_name, ''), u.username) AS created_by_name
                        FROM jobwork_challan AS c LEFT JOIN users AS u ON u.id = c.created_by
                        WHERE c.id = %s
                        """,
                        (selected_id,),
                    )
                    row = cursor.fetchone()
                    if row:
                        selected = {key: history_value(value) if key != "id" else value for key, value in row.items()}
            if selected:
                cursor.execute(
                    "SELECT * FROM jobwork_challan_item WHERE challan_id = %s ORDER BY line_no, id",
                    (selected["id"],),
                )
                raw = cursor.fetchall()
                # Show only columns that hold a value on this challan.
                columns = [(key, label) for key, label in HISTORY_LINE_COLUMNS
                           if any(item[key] not in (None, "") for item in raw)]
                lines = [{"line_no": item["line_no"], **{key: history_value(item[key]) for key, _ in columns}}
                         for item in raw]
        conn.rollback()
    return render_template("jobwork_challan_history.html", active_page="page1",
                           challans=challans, selected=selected, lines=lines, columns=columns)


# JOBWORK_CHALLAN_HISTORY_DATA_V1
# JSON list for the history page's Vue table. Same access check as the
# page; read-only transaction, rolled back; newest first; 500 row cap.
def history_number(value):
    if value is None:
        return None
    value = value.normalize() if hasattr(value, "normalize") else value
    number = float(value)
    return int(number) if number.is_integer() else number


# JOBWORK_CHALLAN_HISTORY_TABS_V1: optional from_date/to_date (YYYY-MM-DD)
# on challan_date, applied in SQL before the 500 row cap.
HISTORY_LIMIT = 500


def history_range():
    raw_from = (request.args.get("from_date") or "").strip()
    raw_to = (request.args.get("to_date") or "").strip()
    if not raw_from and not raw_to:
        return None, None, None
    try:
        from_date = date.fromisoformat(raw_from)
        to_date = date.fromisoformat(raw_to)
    except ValueError:
        return None, None, "Send from_date and to_date as YYYY-MM-DD."
    if from_date > to_date:
        return None, None, "from_date must not be after to_date."
    return from_date, to_date, None


def history_list(cursor, from_date, to_date):
    where, params = "", []
    if from_date:
        where, params = "WHERE c.challan_date BETWEEN %s AND %s", [from_date, to_date]
    cursor.execute(
        f"""
        SELECT c.id, c.challan_no, c.challan_date, c.party_name, c.processing_type,
               c.total_qty, c.total_weight,
               COALESCE(NULLIF(u.full_name, ''), u.username) AS created_by_name
        FROM jobwork_challan AS c
        LEFT JOIN users AS u ON u.id = c.created_by
        {where}
        ORDER BY c.challan_date DESC, c.id DESC
        LIMIT {HISTORY_LIMIT}
        """,
        params,
    )
    return cursor.fetchall()


@bp.get("/history/data")
@challan_required()
def history_data():
    from_date, to_date, error = history_range()
    if error:
        return jsonify({"success": False, "error": error}), 400
    with get_connection() as conn:
        conn.start_transaction(readonly=True)
        with conn.cursor(dictionary=True) as cursor:
            rows = [
                {
                    "id": row["id"],
                    "challan_no": history_value(row["challan_no"]),
                    "challan_date": history_value(row["challan_date"]),
                    "party_name": history_value(row["party_name"]),
                    "processing_type": history_value(row["processing_type"]),
                    "total_qty": history_number(row["total_qty"]),
                    "total_weight": history_number(row["total_weight"]),
                    "created_by_name": history_value(row["created_by_name"]),
                }
                for row in history_list(cursor, from_date, to_date)
            ]
        conn.rollback()
    return jsonify({"success": True, "rows": rows, "limit": HISTORY_LIMIT,
                    "from_date": history_value(from_date), "to_date": history_value(to_date)})


# JOBWORK_CHALLAN_HISTORY_EXCEL_V1: read-only Excel of the active date range,
# styled like the OEE Summary export (title, filter line, blue header row 4,
# green TOTAL row, frozen header, auto-filter) plus a sheet of challan lines.
HISTORY_XL_HEADER_FONT = Font(name="Arial", size=10, bold=True, color="FFFFFF")
HISTORY_XL_HEADER_FILL = PatternFill("solid", fgColor="305496")
HISTORY_XL_TOTAL_FILL = PatternFill("solid", fgColor="70AD47")
HISTORY_XL_BODY_FONT = Font(name="Arial", size=10)
HISTORY_XL_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
HISTORY_XL_THIN = Side(border_style="thin", color="B4B4B4")
HISTORY_XL_BORDER = Border(top=HISTORY_XL_THIN, bottom=HISTORY_XL_THIN, left=HISTORY_XL_THIN, right=HISTORY_XL_THIN)
HISTORY_XL_NUMERIC = {"rm_dia", "cut_size_mm", "forging_od", "forging_id", "forging_tl", "qty",
                      "weight_per_pc", "total_weight"}


def history_xl_cell(ws, row, column, value, number_format=None, font=None, fill=None):
    if isinstance(value, str):
        value = ILLEGAL_CHARACTERS_RE.sub("", value)
    cell = ws.cell(row=row, column=column, value=value)
    cell.font = font or HISTORY_XL_BODY_FONT
    cell.alignment = HISTORY_XL_CENTER
    cell.border = HISTORY_XL_BORDER
    if fill:
        cell.fill = fill
    if number_format:
        cell.number_format = number_format
    return cell


def history_xl_header(ws, row, headers):
    for column, (label, width) in enumerate(headers, start=1):
        history_xl_cell(ws, row, column, label, font=HISTORY_XL_HEADER_FONT, fill=HISTORY_XL_HEADER_FILL)
        ws.column_dimensions[get_column_letter(column)].width = width


@bp.get("/history/excel")
@challan_required()
def history_excel():
    from_date, to_date, error = history_range()
    if error:
        return jsonify({"success": False, "error": error}), 400
    with get_connection() as conn:
        conn.start_transaction(readonly=True)
        with conn.cursor(dictionary=True) as cursor:
            challans = history_list(cursor, from_date, to_date)
            items = []
            if challans:
                ids = [row["id"] for row in challans]
                cursor.execute(
                    "SELECT * FROM jobwork_challan_item WHERE challan_id IN ("
                    + ",".join(["%s"] * len(ids)) + ") ORDER BY challan_id, line_no, id",
                    ids,
                )
                items = cursor.fetchall()
        conn.rollback()

    if from_date:
        period = (history_value(from_date) if from_date == to_date
                  else f"{history_value(from_date)} to {history_value(to_date)}")
    else:
        period = "All dates"
    note = f"Period: {period}   |   {len(challans)} challans"
    if len(challans) >= HISTORY_LIMIT:
        note += f" (newest {HISTORY_LIMIT} only)"

    wb = Workbook()
    ws = wb.active
    ws.title = "Challans"
    ws.cell(row=1, column=1, value="NMTG Job Work Challan History").font = Font(name="Arial", size=12, bold=True)
    ws.cell(row=2, column=1, value=note).font = Font(name="Arial", size=9, italic=True)
    headers = [("Challan No.", 16), ("Date", 13), ("Party", 40), ("Processing Type", 20),
               ("Total Qty", 12), ("Total Weight (kg)", 18), ("Created By", 22)]
    history_xl_header(ws, 4, headers)
    r = 5
    for row in challans:
        values = [
            (history_value(row["challan_no"]), "@"), (row["challan_date"], "dd-mm-yyyy"),
            (history_value(row["party_name"]), None), (history_value(row["processing_type"]), None),
            (history_number(row["total_qty"]), "0"), (history_number(row["total_weight"]), "0.###"),
            (history_value(row["created_by_name"]), None),
        ]
        for column, (value, fmt) in enumerate(values, start=1):
            history_xl_cell(ws, r, column, value, fmt)
        r += 1
    total_font = Font(name="Arial", size=10, bold=True)
    totals = ["TOTAL", "", "", "",
              sum(history_number(row["total_qty"]) or 0 for row in challans),
              round(sum(history_number(row["total_weight"]) or 0 for row in challans), 3), ""]
    for column, value in enumerate(totals, start=1):
        history_xl_cell(ws, r, column, value, "0" if column == 5 else ("0.###" if column == 6 else None),
                        font=total_font, fill=HISTORY_XL_TOTAL_FILL)
    ws.freeze_panes = "A5"
    if challans:
        ws.auto_filter.ref = f"A4:{get_column_letter(len(headers))}{r - 1}"

    lines = wb.create_sheet("Challan Lines")
    by_id = {row["id"]: row for row in challans}
    line_headers = [("Challan No.", 16), ("Date", 13), ("Party", 34), ("Processing Type", 20), ("Line", 7)]
    line_headers += [(label, 26 if key in ("model_size", "material", "challan_remark") else 15)
                     for key, label in HISTORY_LINE_COLUMNS]
    history_xl_header(lines, 1, line_headers)
    r = 2
    for item in items:
        challan = by_id[item["challan_id"]]
        values = [
            (history_value(challan["challan_no"]), "@"), (challan["challan_date"], "dd-mm-yyyy"),
            (history_value(challan["party_name"]), None), (history_value(challan["processing_type"]), None),
            (item["line_no"], "0"),
        ]
        for key, _ in HISTORY_LINE_COLUMNS:
            if key in HISTORY_XL_NUMERIC:
                values.append((history_number(item[key]), "0.###"))
            else:
                values.append((history_value(item[key]), "@" if key == "job_card_no" else None))
        for column, (value, fmt) in enumerate(values, start=1):
            history_xl_cell(lines, r, column, value, fmt)
        r += 1
    lines.freeze_panes = "A2"
    if items:
        lines.auto_filter.ref = f"A1:{get_column_letter(len(line_headers))}{r - 1}"

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    if from_date:
        stamp = (history_value(from_date) if from_date == to_date
                 else f"{history_value(from_date)}_to_{history_value(to_date)}")
    else:
        stamp = "All"
    return send_file(buf, as_attachment=True, download_name=f"NMTG Job Work Challans {stamp}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# JOBWORK_CHALLAN_LINES_EXCEL_V1: read-only Excel of one challan's lines for
# the drill-down panel; only columns holding a value, like the panel itself.
@bp.get("/history/<int:challan_id>/excel")
@challan_required()
def history_lines_excel(challan_id):
    with get_connection() as conn:
        conn.start_transaction(readonly=True)
        with conn.cursor(dictionary=True) as cursor:
            cursor.execute(
                "SELECT id, challan_no, challan_date, party_name, processing_type "
                "FROM jobwork_challan WHERE id = %s",
                (challan_id,),
            )
            challan = cursor.fetchone()
            items = []
            if challan:
                cursor.execute(
                    "SELECT * FROM jobwork_challan_item WHERE challan_id = %s ORDER BY line_no, id",
                    (challan_id,),
                )
                items = cursor.fetchall()
        conn.rollback()
    if not challan:
        return jsonify({"success": False, "error": "Challan not found."}), 404

    columns = [(key, label) for key, label in HISTORY_LINE_COLUMNS
               if any(item[key] not in (None, "") for item in items)]
    challan_no = history_value(challan["challan_no"])
    wb = Workbook()
    ws = wb.active
    ws.title = "Challan Lines"
    ws.cell(row=1, column=1, value=f"NMTG Job Work Challan {challan_no}").font = Font(name="Arial", size=12, bold=True)
    ws.cell(row=2, column=1, value=" \u00b7 ".join([
        history_value(challan["challan_date"]), history_value(challan["party_name"]),
        history_value(challan["processing_type"]),
    ]) + f"   |   {len(items)} lines").font = Font(name="Arial", size=9, italic=True)
    headers = [("Line", 7)] + [(label, 26 if key in ("model_size", "material", "challan_remark") else 15)
                               for key, label in columns]
    history_xl_header(ws, 4, headers)
    r = 5
    for item in items:
        history_xl_cell(ws, r, 1, item["line_no"], "0")
        for column, (key, _) in enumerate(columns, start=2):
            if key in HISTORY_XL_NUMERIC:
                history_xl_cell(ws, r, column, history_number(item[key]), "0.###")
            else:
                history_xl_cell(ws, r, column, history_value(item[key]), "@" if key == "job_card_no" else None)
        r += 1
    total_font = Font(name="Arial", size=10, bold=True)
    history_xl_cell(ws, r, 1, "TOTAL", font=total_font, fill=HISTORY_XL_TOTAL_FILL)
    for column, (key, _) in enumerate(columns, start=2):
        value = ""
        if key in ("qty", "total_weight"):
            value = round(sum(history_number(item[key]) or 0 for item in items), 3)
        history_xl_cell(ws, r, column, value, "0.###" if value != "" else None,
                        font=total_font, fill=HISTORY_XL_TOTAL_FILL)
    ws.freeze_panes = "A5"
    if items:
        ws.auto_filter.ref = f"A4:{get_column_letter(len(headers))}{r - 1}"

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", challan_no) or str(challan_id)
    return send_file(buf, as_attachment=True, download_name=f"NMTG Job Work Challan {name}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# JOBWORK_CHALLAN_REPRINT_V1
# Rebuilds a saved challan's print view from jobwork_challan and
# jobwork_challan_item only. The data has the same shape the upload drawer
# hands to jobwork-export.js, so the page reuses that same layout code
# (never the Vue bundle). Read-only: nothing is written.
REPRINT_COMPANY = {
    "displayName": "NMTG Mechtrans Techniques Pvt. Ltd.",
    "legalName": "NMTG Mechtrans Techniques Private Limited",
    "registeredAddress": "A-2, GIDC Estate, Phase I, Near Systronics, Naroda, Ahmedabad, Gujarat 382330, India",
    "gstin": "24AADCN5771B1ZQ",
}
# Same columns, labels and widths as the upload drawer's print.
REPRINT_COLUMNS = (
    ("mtc_no", "NMTG MTC No.", 145), ("model_size", "Model Size", 220), ("part", "Part", 140),
    ("material", "Material", 170), ("rm_dia", "RM Dia (mm)", 110), ("cut_size_mm", "Cut Size (mm)", 110),
    ("forging_od", "OD (mm)", 95), ("forging_id", "ID (mm)", 95), ("forging_tl", "TL (mm)", 95),
    ("qty", "Qty", 90), ("weight_per_pc", "Weight / Pc (kg)", 145), ("total_weight", "Total Weight (kg)", 155),
    ("jobcard_no", "Jobcard No.", 184), ("hrc", "HRC", 70), ("challan_remark", "Remarks", 360),
)
REPRINT_OPTIONAL = {"forging_od", "forging_id", "forging_tl", "rm_dia", "cut_size_mm", "hrc", "challan_remark"}
REPRINT_HT_WIDTHS = {"part": 100, "material": 120, "qty": 60, "weight_per_pc": 95, "total_weight": 100}
REPRINT_COPIES = (("original", "Original", "Pink"), ("duplicate", "Duplicate", "Green"),
                  ("triplicate", "Triplicate", "White"))


def reprint_number(value):
    """Plain decimal, trailing zeros trimmed, no grouping: 343.000 -> 343, 5.063 -> 5.063."""
    if value is None:
        return ""
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def reprint_columns(process):
    parts = [re.sub(r"\s+", "", part).lower() for part in (process or "").split(",")]
    if any(part in ("forging", "roughturning") for part in parts):
        return [col for col in REPRINT_COLUMNS if col[0] not in ("hrc", "challan_remark")], True
    if "heattreatment" in parts:
        return [(key, label, REPRINT_HT_WIDTHS.get(key, width)) for key, label, width in REPRINT_COLUMNS
                if key not in REPRINT_OPTIONAL or key in ("hrc", "challan_remark")], False
    return [col for col in REPRINT_COLUMNS if col[0] not in REPRINT_OPTIONAL], False


def reprint_logo():
    svg = (Path(current_app.root_path) / "static" / "img" / "nmtg_logo.svg").read_text(encoding="utf-8")
    return "data:image/svg+xml;charset=utf-8," + quote(svg, safe="-_.!~*'()")


@bp.get("/history/<int:challan_id>/print")
@challan_required(page=True)
def reprint(challan_id):
    copy = (request.args.get("copy") or "original").strip().lower()
    if copy not in {key for key, _, _ in REPRINT_COPIES}:
        copy = "original"
    with get_connection() as conn:
        conn.start_transaction(readonly=True)
        with conn.cursor(dictionary=True) as cursor:
            cursor.execute(
                "SELECT challan_no, challan_date, processing_type, party_name, party_address "
                "FROM jobwork_challan WHERE id = %s", (challan_id,))
            challan = cursor.fetchone()
            items = []
            if challan:
                cursor.execute("SELECT * FROM jobwork_challan_item WHERE challan_id = %s ORDER BY line_no, id",
                               (challan_id,))
                items = cursor.fetchall()
        conn.rollback()
    if not challan:
        abort(404)

    columns, forging = reprint_columns(challan["processing_type"])
    rows, total_qty, weights = [], None, []
    for item in items:
        qty, piece = item["qty"], item["weight_per_pc"]
        weight = qty * piece if qty is not None and piece is not None else None
        if qty is not None:
            total_qty = (total_qty or 0) + qty
        if weight is not None:
            weights.append(weight)
        values = []
        for key, _, _ in columns:
            if key == "total_weight":
                values.append(reprint_number(weight))
            elif key == "jobcard_no":
                values.append(item["job_card_no"] or "")
            elif key in ("forging_od", "forging_id", "forging_tl") and item[key] is None and forging:
                values.append("—")
            elif key in ("qty", "weight_per_pc", "rm_dia", "cut_size_mm", "forging_od", "forging_id", "forging_tl"):
                values.append(reprint_number(item[key]))
            else:
                values.append((item[key] or "").strip())
        rows.append(values)

    challan_no = challan["challan_no"] or ""
    data = {
        "title": "Job Work Challan",
        "filename": ("Job Work Challan " + re.sub(r"[^a-z0-9_-]+", "", challan_no, flags=re.I)).strip() + ".pdf",
        "metadata": [["Party name", challan["party_name"] or ""], ["Address", challan["party_address"] or ""],
                     ["Original challan number", challan_no], ["Processing type", challan["processing_type"] or ""]],
        "headers": [label for _, label, _ in columns],
        "columnWidths": [width for _, _, width in columns],
        "rows": rows,
        "company": REPRINT_COMPANY,
        "logo": reprint_logo(),
        "date": challan["challan_date"].isoformat() if challan["challan_date"] else "",
        "totalQty": reprint_number(total_qty),
        "weightSummary": {"label": "Total weight" if len(weights) == len(items) else "Known-weight subtotal",
                          "value": reprint_number(sum(weights)) if weights else ""},
        "remark": "",
        "signatory": (session.get("full_name") or "").strip(),
        "copyLabel": copy,
    }
    return render_template("jobwork_challan_print.html", data=data, copies=REPRINT_COPIES, copy=copy,
                           challan_no=challan_no)
