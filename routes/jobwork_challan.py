"""Local PPC upload, Party GST Master, and formatted challan export."""

from io import BytesIO
from pathlib import Path

from flask import Blueprint, abort, current_app, jsonify, request, send_file, send_from_directory
from mysql.connector import Error
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from auth_utils import api_required, page_required
from db import DB_CONFIG, get_connection
from services.jobwork_challan import (
    GSTIN, MAX_FILE_BYTES, MAX_FILES, REPORT_FIELDS,
    enrich_jobcards, extract_annexure, one_line, party_key, report_data, report_headers, text_value,
)

bp = Blueprint("jobwork_challan", __name__, url_prefix="/ppc/job-work")
LOOPBACK = ("127.0.0.1", "::1")
MAX_BATCH_BYTES = 40 * 1024 * 1024
UPLOAD_OVERHEAD = 256 * 1024


def local_demo_database():
    return DB_CONFIG["host"] in (*LOOPBACK, "localhost") and DB_CONFIG["database"] == "jms_demo2"


@bp.before_request
def require_local_request():
    if request.remote_addr not in LOOPBACK:
        abort(404)


@bp.get("/assets/<path:filename>")
@page_required("page1")
def asset(filename):
    directory = Path(current_app.root_path) / ".local-build" / "frontend" / "page1-vue"
    return send_from_directory(directory, filename)


@bp.post("/extract")
@api_required("page1")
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


@bp.post("/excel")
@api_required("page1")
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
        sheet.append([label, header[key]])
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
    safe_challan = "".join(char for char in header["challan_no"] if char.isalnum() or char in "-_")
    return send_file(output, as_attachment=True, download_name=f"Job Work Challan {safe_challan}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

