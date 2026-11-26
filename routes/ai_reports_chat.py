"""NMTG JMS AI Reports V1: limited read-only production reports.

This blueprint never executes model-generated SQL. Report planning is restricted to
an allowlist and all SQL values are bound parameters. Export files are restricted
to the requesting account. Use only after testing on DEV.
"""
import io
import json
import logging
import os
import re
import tempfile
import time
import uuid
from collections import Counter
from datetime import date, timedelta
from html import escape as html_escape
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from flask import Blueprint, current_app, jsonify, redirect, request, send_from_directory, session, url_for
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from db import get_connection

bp = Blueprint("jms_ai_reports_v1", __name__)
LOG = logging.getLogger(__name__)
MODEL = os.environ.get("JMS_AI_REPORT_MODEL", "gpt-4.1-mini")
MAX_EXCEL_ROWS = 2000
MAX_PDF_ROWS = 350
MAX_PROMPT_LENGTH = 1200
DOWNLOAD_TTL_SECONDS = 1800
ALLOWED_ROLES = {"admin", "plant_head"}
_LAST_CALL = {}


def _authorize():
    if not session.get("user_id"):
        return "Login required"
    if str(session.get("role") or "").lower() not in ALLOWED_ROLES:
        return "AI reporting is limited to Admin and Plant Head in V1"
    return None


def _origin_allowed():
    origin = request.headers.get("Origin", "")
    if origin and urlparse(origin).netloc != request.host:
        return False
    return request.headers.get("X-JMS-AI-Report") == "1" and request.is_json


def _tokenizer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="nmtg-ai-reports-v1")


def _get_output_dir():
    path = Path(current_app.instance_path) / "ai_report_exports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _extract_text(resp):
    parts = []
    for item in resp.get("output", []):
        if item.get("type") == "message":
            for content in item.get("content", []):
                if content.get("type") == "output_text":
                    parts.append(content.get("text", ""))
    return "\n".join(parts).strip()


def _responses_api(prompt, max_tokens=450):
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("OPENAI_API_KEY is not configured")
    payload = {
        "model": MODEL,
        "input": prompt,
        "store": False,
        "max_output_tokens": max_tokens,
    }
    req = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=50) as res:
            result = json.load(res)
    except HTTPError as exc:
        LOG.warning("AI Reports model HTTP error: %s", exc.code)
        raise RuntimeError("OpenAI request failed (HTTP %s)" % exc.code) from None
    except (URLError, TimeoutError):
        raise RuntimeError("Unable to contact OpenAI right now") from None
    text = _extract_text(result)
    if not text:
        raise RuntimeError("OpenAI did not return report instructions")
    return text


_ALLOWED_TYPES = {"job_cards", "stage_summary", "overdue", "process_delays"}
_ALLOWED_GROUPS = {"none", "stage", "customer", "model", "work_order"}
_ALLOWED_STATUS = {"all", "pending_qty", "in_progress", "completed"}
_ALLOWED_DATE = {"created", "delivery"}
_ALLOWED_FORMAT = {"pdf", "xlsx"}


def _report_plan(user_text, requested_format, history):
    context = [str(x)[:500] for x in history if isinstance(x, str)][-3:]
    today = date.today().isoformat()
    instructions = (
        "You are a report request interpreter. Interpret the latest user's NMTG JMS production "
        "report request, using earlier user requests only as context for follow-up edits. "
        "Return ONLY a JSON object, no Markdown, with these exact keys: "
        "report_type (job_cards|stage_summary|overdue|process_delays|unsupported), "
        "group_by (none|stage|customer|model|work_order), "
        "status (all|pending_qty|in_progress|completed), "
        "date_basis (created|delivery), period (all|last_30_days|range), "
        "from_date (YYYY-MM-DD or empty), to_date (YYYY-MM-DD or empty), "
        "stage, customer, work_order_no, so_no, model (strings, empty if no constraint), "
        "title (short), note (empty unless unsupported). "
        "No unsupported filters. 'pending quantity' means pending_qty > 0; "
        "'in progress' means not Store/Completed; 'overdue' means delivery date before today and not Store/Completed. "
        "For a request asking about a time period of actual production output or machine OEE, "
        "mark unsupported; V1 only analyzes JC item snapshot, JC creation dates, delivery dates, "
        "and process duration delays. Do not imply WIP snapshots are event production for a date. "
        "When date omitted use last_30_days; when user explicitly requests all records use all. "
        "When the request is to group, choose stage_summary with corresponding group. "
        "Unknown or non-production areas (dispatch, OEE, financial) are unsupported. "
        "Today is " + today + ". Requested export format is " + requested_format + "."
    )
    answer = _responses_api(instructions + "\nRecent user instructions: " + json.dumps(context)
                            + "\nLatest instruction: " + user_text, 550)
    try:
        obj = json.loads(answer)
    except ValueError:
        found = re.search(r"\{[\s\S]*\}", answer)
        if not found:
            raise ValueError("Could not interpret this request; try mentioning a stage and date range")
        try:
            obj = json.loads(found.group())
        except ValueError:
            raise ValueError("Could not interpret this request; try a shorter report instruction") from None
    if not isinstance(obj, dict):
        raise ValueError("Invalid report instruction")
    rtype = str(obj.get("report_type", ""))
    if rtype == "unsupported" or rtype not in _ALLOWED_TYPES:
        raise ValueError(str(obj.get("note") or "V1 supports Job Cards, WIP stage summaries, overdue JCs and process delays only")[:240])
    plan = {
        "report_type": rtype,
        "group_by": str(obj.get("group_by", "none")),
        "status": str(obj.get("status", "all")),
        "date_basis": str(obj.get("date_basis", "created")),
        "period": str(obj.get("period", "last_30_days")),
        "format": requested_format,
        "title": str(obj.get("title") or "JMS Production Report")[:90],
    }
    for key, choices in (("group_by", _ALLOWED_GROUPS), ("status", _ALLOWED_STATUS),
                         ("date_basis", _ALLOWED_DATE), ("format", _ALLOWED_FORMAT)):
        if plan[key] not in choices:
            raise ValueError("Unsupported option: " + key)
    if plan["period"] not in {"all", "last_30_days", "range"}:
        raise ValueError("Unsupported date range")
    for key in ("stage", "customer", "work_order_no", "so_no", "model"):
        plan[key] = str(obj.get(key) or "").strip()[:100]
    if plan["period"] == "all":
        plan["from_date"], plan["to_date"] = "", ""
    elif plan["period"] == "last_30_days":
        plan["from_date"] = (date.today() - timedelta(days=29)).isoformat()
        plan["to_date"] = date.today().isoformat()
    else:
        try:
            start, end = date.fromisoformat(str(obj.get("from_date"))), date.fromisoformat(str(obj.get("to_date")))
        except ValueError:
            raise ValueError("Please specify a valid start and end date") from None
        if end < start or (end - start).days > 3660:
            raise ValueError("Date range must be ordered and within ten years")
        plan["from_date"], plan["to_date"] = start.isoformat(), end.isoformat()
    if rtype == "overdue":
        plan["status"] = "in_progress"
        plan["date_basis"] = "delivery"
    if rtype == "process_delays":
        plan["group_by"] = "none"
    return plan


def _filters(plan, is_process=False):
    # All identifiers below are hard-coded expressions, never model-supplied SQL.
    cond = ["COALESCE(ji.is_deleted, 0) = 0"]
    args = []
    stage_field = "pd.process_name" if is_process else "ji.wip_status"
    if plan["stage"]:
        cond.append("LOWER(TRIM(" + stage_field + ")) LIKE LOWER(%s)")
        args.append("%" + plan["stage"].replace("%", "\\%").replace("_", "\\_") + "%")
    for field, expr in (("customer", "jc.customer_name"), ("work_order_no", "jc.work_order_no"),
                        ("so_no", "jc.so_no"), ("model", "jc.assembly_name")):
        if plan[field]:
            cond.append("LOWER(COALESCE(" + expr + ",'')) LIKE LOWER(%s)")
            args.append("%" + plan[field].replace("%", "\\%").replace("_", "\\_") + "%")
    status = plan["status"]
    if status == "pending_qty":
        cond.append("COALESCE(ji.pending_qty, 0) > 0")
    elif status == "in_progress":
        cond.append("LOWER(TRIM(COALESCE(ji.wip_status,''))) NOT IN ('store', 'completed')")
    elif status == "completed":
        cond.append("LOWER(TRIM(COALESCE(ji.wip_status,''))) IN ('store', 'completed')")
    if plan["report_type"] == "overdue":
        cond.append("ji.delivery_date < CURDATE()")
    if plan["from_date"]:
        expr = ("DATE(jc.created_at)" if plan["date_basis"] == "created"
                else "ji.delivery_date")
        if is_process and plan["date_basis"] == "delivery":
            expr = "DATE(COALESCE(pd.out_time, pd.in_time))"
        cond.append(expr + " BETWEEN %s AND %s")
        args.extend((plan["from_date"], plan["to_date"]))
    return " AND ".join(cond), args


def _query_rows(plan):
    is_process = plan["report_type"] == "process_delays"
    # NMTG_AI_STAGE_PENDING_TOTALS_V3
    stage_pending = (
        plan["group_by"] == "stage"
        and plan["status"] == "pending_qty"
        and plan["report_type"] in {"stage_summary", "job_cards"}
    )

    report_filter = dict(plan)

    if stage_pending:
        report_filter["status"] = "all"

    where, params = _filters(
        report_filter, is_process=is_process
    )
    common = " FROM job_card_items ji JOIN job_cards jc ON jc.job_card_no = ji.job_card_no "
    if is_process:
        sql = """
            SELECT jc.job_card_no AS `Job Card`, jc.work_order_no AS `WO No`,
                   jc.parent_code AS `FG Parent`, pd.process_name AS `Process`,
                   DATE_FORMAT(pd.in_time, '%%Y-%%m-%%d') AS `Start Date`,
                   DATE_FORMAT(pd.out_time, '%%Y-%%m-%%d') AS `Finish Date`,
                   COALESCE(pd.days,0) AS `Planned Days`,
                   GREATEST(TIMESTAMPDIFF(DAY,pd.in_time,COALESCE(pd.out_time,NOW())),0) AS `Elapsed Days`,
                   GREATEST(TIMESTAMPDIFF(DAY,pd.in_time,COALESCE(pd.out_time,NOW())),0)-pd.days AS `Delay Days`,
                   CASE WHEN pd.is_completed=1 THEN 'Completed' ELSE 'In progress' END AS `Process Status`
        """ + common + " JOIN job_card_process_days pd ON pd.job_card_no = jc.job_card_no WHERE " + where + " AND pd.in_time IS NOT NULL AND COALESCE(pd.days,0) > 0 AND GREATEST(TIMESTAMPDIFF(DAY,pd.in_time,COALESCE(pd.out_time,NOW())),0) > pd.days ORDER BY `Delay Days` DESC, jc.job_card_no LIMIT %s"
    elif plan["report_type"] == "stage_summary" or plan["group_by"] != "none":
        groups = {
            "stage": "COALESCE(NULLIF(TRIM(ji.wip_status),''),'Unknown')",
            "customer": "COALESCE(NULLIF(TRIM(jc.customer_name),''),'Not recorded')",
            "model": "COALESCE(NULLIF(TRIM(jc.assembly_name),''), 'Not recorded')",
            "work_order": "COALESCE(NULLIF(TRIM(jc.work_order_no),''), 'Not recorded')",
            "none": "COALESCE(NULLIF(TRIM(ji.wip_status),''),'Unknown')",
        }
        expr = groups[plan["group_by"]]
        sql = ("SELECT " + expr + " AS `Group`, COUNT(*) AS `Item Records`, "
               "COUNT(DISTINCT jc.job_card_no) AS `Job Cards`, "
               "SUM(COALESCE(ji.job_card_qty,0)) AS `Planned Qty`, "
               "SUM(COALESCE(ji.actual_qty,0)) AS `Actual Qty`, "
               "SUM(COALESCE(ji.pending_qty,0)) AS `Pending Qty`, "
               "SUM(CASE WHEN COALESCE(ji.pending_qty,0)>0 THEN 1 ELSE 0 END) AS `Pending Item Records`, "
               "COUNT(DISTINCT CASE WHEN COALESCE(ji.pending_qty,0)>0 THEN jc.job_card_no END) AS `Pending Job Cards`, "
               "SUM(COALESCE(ji.rejected_qty,0)) AS `Rejected Qty`, "
               "SUM(COALESCE(ji.hold_qty,0)) AS `Hold Qty` " + common +
               " WHERE " + where + " GROUP BY " + expr
               + (" HAVING SUM(COALESCE(ji.pending_qty,0)) > 0" if stage_pending else "")
               + " ORDER BY `Pending Qty` DESC LIMIT %s")
    else:
        sql = """
            SELECT jc.job_card_no AS `Job Card`, jc.work_order_no AS `WO No`,
                   jc.so_no AS `SO No`, jc.customer_name AS `Customer`,
                   jc.assembly_name AS `Model / Assembly`, ji.item_name AS `Item`,
                   ji.wip_status AS `WIP Stage`,
                   COALESCE(ji.job_card_qty,0) AS `Planned Qty`,
                   COALESCE(ji.actual_qty,0) AS `Actual Qty`,
                   COALESCE(ji.pending_qty,0) AS `Pending Qty`,
                   COALESCE(ji.rejected_qty,0) AS `Rejected Qty`,
                   COALESCE(ji.hold_qty,0) AS `Hold Qty`,
                   DATE_FORMAT(ji.delivery_date,'%%Y-%%m-%%d') AS `Delivery Date`,
                   DATE_FORMAT(jc.created_at,'%%Y-%%m-%%d') AS `JC Created`
        """ + common + " WHERE " + where + " ORDER BY ji.delivery_date IS NULL, ji.delivery_date, ji.id LIMIT %s"
    conn = get_connection()
    cur = None
    try:
        # Transactional read; the SQL is pre-authored and only SELECTs JMS tables.
        conn.start_transaction(readonly=True)
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, tuple(params) + (MAX_EXCEL_ROWS + 1,))
        results = cur.fetchall() or []
    finally:
        if cur:
            cur.close()
        try:
            conn.rollback()
        finally:
            conn.close()
    if len(results) > MAX_EXCEL_ROWS:
        raise ValueError("More than 2,000 rows match. Please narrow the date range or filters for an accurate export.")
    return [dict(row) for row in results]


def _summary(rows, plan):
    summary = {"record_count": len(rows)}
    def total(col):
        return int(sum((r.get(col) or 0) for r in rows))
    if rows and "Planned Qty" in rows[0]:
        summary.update(planned_qty=total("Planned Qty"), actual_qty=total("Actual Qty"),
                       pending_qty=total("Pending Qty"), rejected_qty=total("Rejected Qty"),
                       hold_qty=total("Hold Qty"))
    if rows and "Delay Days" in rows[0]:
        summary["max_delay_days"] = max(int(r.get("Delay Days") or 0) for r in rows)
    summary["scope"] = ("All history" if plan["period"] == "all" else
                        (plan["from_date"] + " to " + plan["to_date"]))
    summary["date_basis"] = plan["date_basis"]
    return summary


def _narrative(summary, plan, rows):
    # No customer names, WO IDs or JC IDs leave the JMS server for commentary.
    evidence = {"plan": {k: v for k, v in plan.items() if k not in
                         {"customer", "work_order_no", "so_no", "model"}},
                "computed_summary": summary}
    if rows and "WIP Stage" in rows[0]:
        evidence["stage_record_counts"] = Counter(str(r.get("WIP Stage") or "Unknown")
                                                   for r in rows).most_common(12)
    elif rows and plan["group_by"] == "stage":
        evidence["stage_record_counts"] = [(str(r.get("Group")), int(r.get("Item Records", 0)))
                                            for r in rows[:12]]
    text = (
        "Write a concise, professional, plain-text JMS production report interpretation "
        "based ONLY on the computed values in this JSON. 3 to 6 short bullet points, "
        "followed by 2 operational follow-ups. Do not infer bottlenecks as proven causes, "
        "don't invent numbers. For stage-wise pending reports, Planned Qty and Actual Qty "
        "cover all active JC items in each stage. Pending Item Records and Pending Job Cards "
        "count only records with pending_qty greater than zero. "
        "Store and Completed may retain pending values; flag these for data review rather "
        "than claiming they are active production bottlenecks. "
        "Data is a snapshot of JC item-level records, "
        "not daily output or FG/dispatch totals. Avoid Markdown tables.\n" +
        json.dumps(evidence, default=str)
    )
    try:
        return _responses_api(text, max_tokens=400)
    except RuntimeError:
        LOG.warning("AI narrative unavailable; returning calculated summary")
        return "Report generated from verified JMS aggregates. AI commentary is temporarily unavailable."


def _report_store(report_id, kind, bytes_):
    root = _get_output_dir()
    # Keep disk usage bounded; signed links also expire after 30 minutes.
    cutoff = time.time() - 86400
    for old in root.glob('*'):
        if old.suffix in {'.xlsx', '.pdf'} and old.is_file():
            try:
                if old.stat().st_mtime < cutoff:
                    old.unlink()
            except OSError:
                pass
    path = root / (report_id + "." + kind)
    with path.open("xb") as f:
        f.write(bytes_)


def _xlsx_column_name(index):
    value = ""
    while index >= 0:
        value = chr(65 + index % 26) + value
        index = index // 26 - 1
    return value


def _make_xlsx(rows, plan, summary, narrative):
    # Generates a standard OOXML spreadsheet using only the Python standard library.
    # All text is written as inline strings (including formula-like values).
    from xml.sax.saxutils import escape as xml_escape
    from zipfile import ZipFile, ZIP_DEFLATED

    columns = list(rows[0].keys()) if rows else ["Information"]
    data = rows if rows else [{"Information": "No matching records"}]
    def cell(col, r, val, style=0):
        ref = _xlsx_column_name(col) + str(r)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return f'<c r="{ref}" s="{style}"><v>{val}</v></c>'
        text = xml_escape(re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F]", "", str(val if val is not None else "")))
        return f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'
    def row_xml(n, values, style=0):
        return f'<row r="{n}">' + ''.join(cell(j, n, v, style) for j, v in enumerate(values)) + '</row>'
    header = row_xml(1, columns, 1)
    records = ''.join(row_xml(i, [row.get(k) for k in columns]) for i, row in enumerate(data, 2))
    note = (
        "JMS JC item-level report; quantities are not unique finished goods. "
        "Date basis: " + plan["date_basis"] + ". Scope: " + summary["scope"]
    )
    info = [("Report", plan["title"]), ("Date scope", summary["scope"]),
            ("Date basis", plan["date_basis"]), ("Record count", summary["record_count"])]
    info += [(k.replace('_', ' ').title(), v) for k, v in summary.items()
             if k not in {"scope", "date_basis", "record_count"}]
    info += [("Interpretation", narrative), ("Definition", note)]
    info_rows = ''.join(row_xml(i, values, 1 if i == 1 else 0) for i, values in
                        enumerate([["Metric", "Value"]] + info, 1))
    def worksheet(content, last_col, last_row):
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f'<dimension ref="A1:{_xlsx_column_name(last_col)}{last_row}"/>'
                '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
                '<sheetFormatPr defaultRowHeight="17"/><cols>' +
                ''.join(f'<col min="{i+1}" max="{i+1}" width="{min(34,max(14,len(k)+3))}" customWidth="1"/>'
                        for i, k in enumerate(columns if last_col > 1 else columns[:1])) +
                '</cols><sheetData>' + content + '</sheetData>' +
                f'<autoFilter ref="A1:{_xlsx_column_name(last_col)}{last_row}"/>'
                '</worksheet>')
    sheet1 = worksheet(header + records, len(columns) - 1, len(data) + 1)
    sheet2 = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<sheetFormatPr defaultRowHeight="17"/><cols><col min="1" max="1" width="28" customWidth="1"/>'
              '<col min="2" max="2" width="110" customWidth="1"/></cols><sheetData>' + info_rows +
              '</sheetData></worksheet>')
    content_types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '</Types>')
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
       '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
       '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
       '<font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Calibri"/></font></fonts>'
       '<fills count="3"><fill><patternFill patternType="none"/></fill>'
       '<fill><patternFill patternType="gray125"/></fill>'
       '<fill><patternFill patternType="solid"><fgColor rgb="FF17345B"/><bgColor indexed="64"/></patternFill></fill></fills>'
       '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
       '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
       '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
       '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs>'
       '</styleSheet>')
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Report Data" sheetId="1" r:id="rId1"/>'
        '<sheet name="Summary" sheetId="2" r:id="rId2"/></sheets></workbook>')
    b = io.BytesIO()
    with ZipFile(b, 'w', ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', content_types)
        z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8"?>'
           '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
           '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
           '</Relationships>')
        z.writestr('xl/workbook.xml', workbook)
        z.writestr('xl/_rels/workbook.xml.rels', '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            '</Relationships>')
        z.writestr('xl/styles.xml', styles)
        z.writestr('xl/worksheets/sheet1.xml', sheet1)
        z.writestr('xl/worksheets/sheet2.xml', sheet2)
    return b.getvalue()


def _make_pdf(rows, plan, summary, narrative):
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.enums import TA_LEFT
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether
    except ImportError:
        raise RuntimeError("PDF export requires reportlab. Run: python -m pip install reportlab") from None
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=26, rightMargin=26,
                            topMargin=26, bottomMargin=26, title=plan['title'])
    styles = getSampleStyleSheet()
    title = ParagraphStyle('JMS_Title', parent=styles['Heading1'], fontName='Helvetica-Bold', fontSize=17,
                           textColor=colors.HexColor('#17345b'), spaceAfter=10)
    body = ParagraphStyle('JMS_Text', parent=styles['BodyText'], fontSize=9, leading=13, spaceAfter=7)
    small = ParagraphStyle('JMS_Cell', parent=styles['BodyText'], fontSize=6.8, leading=8)
    white_header = ParagraphStyle('JMS_White', parent=small, textColor=colors.white, fontName='Helvetica-Bold')
    flow = [Paragraph(html_escape(plan['title']), title),
            Paragraph('JMS Production Report | ' + html_escape(summary['scope']) +
                      ' | Date basis: ' + html_escape(summary['date_basis']), body)]
    bits = [f'{k.replace("_"," ").title()}: {v}' for k, v in summary.items()
            if k not in {'scope','date_basis'}]
    flow.extend([Paragraph(html_escape('  |  '.join(bits)), body), Spacer(1, 10)])
    flow.append(Paragraph('AI observations (based on verified aggregates)', styles['Heading3']))
    for text in narrative.split('\n'):
        if text.strip():
            flow.append(Paragraph(html_escape(text.strip()), body))
    flow.append(Spacer(1, 9))
    flow.append(Paragraph('Data source: active JMS Job Card items. Item quantities are not unique finished-goods quantities.', small))
    if rows:
        flow.append(Spacer(1, 12))
        flow.append(Paragraph('Report data', styles['Heading3']))
        columns = list(rows[0].keys())
        # Wide detail reports have many columns; keep the first eight in PDF and indicate full export in Excel.
        shown_columns = columns if len(columns) <= 9 else columns[:8]
        if len(columns) > len(shown_columns):
            flow.append(Paragraph('PDF includes the first 8 columns; export Excel for all fields.', small))
        table_data = [[Paragraph(html_escape(str(col)), white_header) for col in shown_columns]]
        for record in rows:
            table_data.append([Paragraph(html_escape(str(record.get(col) if record.get(col) is not None else ''))[:160], small)
                               for col in shown_columns])
        usable = landscape(A4)[0] - 52
        tab = Table(table_data, colWidths=[usable / len(shown_columns)] * len(shown_columns),
                    repeatRows=1, hAlign='LEFT')
        tab.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#17345b')),
            ('TEXTCOLOR', (0,0), (-1,0), colors.white),
            ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, colors.HexColor('#f3f7fb')]),
            ('VALIGN', (0,0), (-1,-1), 'TOP'),
            ('LEFTPADDING', (0,0), (-1,-1), 5), ('RIGHTPADDING', (0,0), (-1,-1), 5),
            ('TOPPADDING', (0,0), (-1,-1), 5), ('BOTTOMPADDING', (0,0), (-1,-1), 5),
            ('LINEBELOW', (0,0), (-1,0), 0.6, colors.HexColor('#cbd5e1')),
        ]))
        flow.append(tab)
    doc.build(flow)
    return buffer.getvalue()


@bp.get('/ai-reports')
@bp.get('/ai-reports/')
def ai_reports_page():
    reason = _authorize()
    if reason:
        if not session.get('user_id'):
            return redirect(url_for('auth.login'))
        return reason, 403
    return send_from_directory(str(Path(current_app.root_path)/'static'/'ai-reports'), 'ai-reports.html')


@bp.post('/api/ai-reports/generate')
def ai_reports_generate():
    reason = _authorize()
    if reason:
        return jsonify(success=False, error=reason), 403 if session.get('user_id') else 401
    if not _origin_allowed():
        return jsonify(success=False, error='Invalid request origin or content type'), 403
    data = request.get_json(silent=True) or {}
    prompt = data.get('message')
    export_format = str(data.get('format') or 'xlsx')
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_LENGTH:
        return jsonify(success=False, error='Enter a report request (up to 1200 characters)'), 400
    if export_format not in _ALLOWED_FORMAT:
        return jsonify(success=False, error='Choose PDF or Excel'), 400
    history = data.get('history', [])
    if not isinstance(history, list):
        history = []
    identity = str(session['user_id'])
    now = time.monotonic()
    if now - _LAST_CALL.get(identity, 0) < 10:
        return jsonify(success=False, error='Please allow 10 seconds between reports'), 429
    _LAST_CALL[identity] = now
    try:
        plan = _report_plan(prompt.strip(), export_format, history)
        rows = _query_rows(plan)
        if plan['format'] == 'pdf' and len(rows) > MAX_PDF_ROWS:
            return jsonify(success=False, error='This PDF exceeds 350 rows. Narrow your filters, or choose Excel.'), 400
        summary = _summary(rows, plan)
        if rows and 'Item Records' in rows[0]:
            summary['total_item_records'] = int(sum(int(r.get('Item Records') or 0) for r in rows))
        narrative = _narrative(summary, plan, rows)
        body = (_make_xlsx(rows, plan, summary, narrative) if plan['format'] == 'xlsx'
                else _make_pdf(rows, plan, summary, narrative))
        report_id = uuid.uuid4().hex
        _report_store(report_id, plan['format'], body)
        token = _tokenizer().dumps({'id': report_id, 'uid': identity, 'ext': plan['format']})
        preview = []
        for row in rows[:30]:
            preview.append({key: (val.isoformat() if hasattr(val, 'isoformat') else val)
                            for key, val in row.items()})
        return jsonify(success=True, plan=plan, summary=summary, narrative=narrative,
                       columns=list(rows[0]) if rows else [], preview=preview,
                       preview_count=min(len(rows), 30), download_url='/api/ai-reports/download/' + token)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)[:300]), 400
    except RuntimeError as exc:
        return jsonify(success=False, error=str(exc)[:250]), 503
    except Exception:
        LOG.exception('AI report generation failed')
        return jsonify(success=False, error='Could not generate this report. Check server logs.'), 500


@bp.get('/api/ai-reports/download/<token>')
def ai_reports_download(token):
    reason = _authorize()
    if reason:
        return reason, 403
    try:
        data = _tokenizer().loads(token, max_age=DOWNLOAD_TTL_SECONDS)
    except (BadSignature, SignatureExpired):
        return 'Download link expired or invalid', 403
    if str(data.get('uid')) != str(session['user_id']):
        return 'Unauthorized report download', 403
    report_id = str(data.get('id') or '')
    extension = str(data.get('ext') or '')
    if not re.fullmatch(r'[0-9a-f]{32}', report_id) or extension not in _ALLOWED_FORMAT:
        return 'Invalid report reference', 400
    resp = send_from_directory(str(_get_output_dir()), report_id + '.' + extension,
                               as_attachment=True, download_name='NMTG_AI_Report.' + extension,
                               max_age=0)
    resp.headers['Cache-Control'] = 'no-store'
    return resp
