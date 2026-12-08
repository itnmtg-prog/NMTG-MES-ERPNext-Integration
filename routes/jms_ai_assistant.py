"""JMS floating AI assistant V2.

- Read-only catalog of supported JMS queries; never runs model-generated SQL.
- Immediate JC/WO lookups use the database directly, without an AI call.
- Natural-language production summaries and optional PDF/Excel exports reuse
  validated V1 reporting queries and exports.
- Admin/Plant Head only until other JMS permissions are explicitly modeled.
"""
import logging
import re
import time
import uuid
from datetime import date
from urllib.parse import urlparse

from flask import Blueprint, current_app, jsonify, request, session
from db import get_connection
from routes import ai_reports_chat as reports

bp = Blueprint('jms_ai_assistant_v2', __name__)
log = logging.getLogger(__name__)
_last_request = {}
_ALLOWED_ROLES = {'admin', 'plant_head'}
_MAX_INPUT = 1200
_MAX_DETAILS = 80
_TIME_CUE = re.compile(
    r'\b(?:today|yesterday|tomorrow|this\s+(?:week|month|year)|'
    r'last\s+\d*\s*(?:days?|weeks?|months?|years?)|'
    r'\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|'
    r'jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|'
    r'jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b',
    re.I,
)
_DATE_BASIS = re.compile(r'\b(created|creation|uploaded|delivery|due|scheduled)\b', re.I)


def _access_error():
    if not session.get('user_id'):
        return ('Login required', 401)
    if str(session.get('role') or '').lower().strip() not in _ALLOWED_ROLES:
        return ('This assistant is available to Admin and Plant Head in V2', 403)
    origin = request.headers.get('Origin')
    if origin and urlparse(origin).netloc != request.host:
        return ('Invalid request origin', 403)
    if not request.is_json or request.headers.get('X-JMS-AI-Report') != '1':
        return ('Invalid request', 403)
    return None


def _jc_number(text):
    m = re.search(r'\b(?:job\s*card|jc)\s*(?:no\.?|number)?\s*[:#\-]?\s*(\d{6,12})\b', text, re.I)
    if m:
        return m.group(1).lstrip('0') or '0'
    if re.search(r'\b(?:wip|jc\s*status|job\s*card\s*status)\b', text, re.I):
        matches = re.findall(r'(?<!\d)\d{6,12}(?!\d)', text)
        if len(matches) == 1:
            return matches[0].lstrip('0') or '0'
    return ''


def _wo_number(text):
    m = re.search(r'\b(?:WO|W)\s*[:#\-]?\s*0*(\d{5,12})\b', text, re.I)
    return (m.group(1).lstrip('0') or '0') if m else ''


def _json_ready(rows):
    return [
        {k: (v.isoformat() if hasattr(v, 'isoformat') else v) for k, v in row.items()}
        for row in rows
    ]


def _read_jc(key):
    conn = get_connection()
    cur = None
    try:
        conn.start_transaction(readonly=True)
        cur = conn.cursor(dictionary=True)
        cur.execute('''
            SELECT jc.job_card_no AS `Job Card`, jc.work_order_no AS `WO No`,
                   jc.so_no AS `SO No`, jc.parent_code AS `FG Parent`,
                   jc.child_code AS `SFG Code`, ji.item_name AS `Item`,
                   ji.wip_status AS `WIP Status`,
                   COALESCE(ji.job_card_qty,0) AS `Planned Qty`,
                   COALESCE(ji.actual_qty,0) AS `Actual Qty`,
                   COALESCE(ji.pending_qty,0) AS `Pending Qty`,
                   COALESCE(ji.hold_qty,0) AS `Hold Qty`,
                   COALESCE(ji.rejected_qty,0) AS `Rejected Qty`,
                   ji.delivery_date AS `Delivery Date`
            FROM job_cards jc JOIN job_card_items ji
              ON ji.job_card_no = jc.job_card_no
            WHERE TRIM(LEADING '0' FROM jc.job_card_no) = %s
              AND COALESCE(ji.is_deleted,0) = 0
            ORDER BY ji.id LIMIT %s
        ''', (key, _MAX_DETAILS + 1))
        return cur.fetchall() or []
    finally:
        if cur:
            cur.close()
        try:
            conn.rollback()
        finally:
            conn.close()


def _read_wo(key):
    padded = key.zfill(9)
    forms = ['W' + padded, 'WO' + padded, key, 'W' + key, 'WO' + key]
    conn = get_connection()
    cur = None
    try:
        conn.start_transaction(readonly=True)
        cur = conn.cursor(dictionary=True)
        cur.execute('''
            SELECT jc.work_order_no AS `WO No`, jc.job_card_no AS `Job Card`,
                   jc.child_code AS `SFG Code`, jc.so_no AS `SO No`,
                   ji.wip_status AS `WIP Status`,
                   COALESCE(ji.job_card_qty,0) AS `Planned Qty`,
                   COALESCE(ji.actual_qty,0) AS `Actual Qty`,
                   COALESCE(ji.pending_qty,0) AS `Pending Qty`,
                   ji.delivery_date AS `Delivery Date`
            FROM job_cards jc JOIN job_card_items ji
              ON ji.job_card_no = jc.job_card_no
            WHERE jc.work_order_no IN (%s,%s,%s,%s,%s)
              AND COALESCE(ji.is_deleted,0) = 0
            ORDER BY jc.job_card_no, ji.id LIMIT %s
        ''', tuple(forms) + (_MAX_DETAILS + 1,))
        return cur.fetchall() or []
    finally:
        if cur:
            cur.close()
        try:
            conn.rollback()
        finally:
            conn.close()


def _detail_reply(rows, kind, term):
    if not rows:
        return dict(kind='answer', answer=f'No active {kind} record was found for {term}.', count=0, preview=[])
    if len(rows) > _MAX_DETAILS:
        return dict(kind='answer', answer=f'More than {_MAX_DETAILS} active item records match {term}. Refine your request.', count=len(rows), preview=[])
    n_jcs = len({str(r.get('Job Card')) for r in rows})
    if kind == 'JC':
        headline = f"JC {rows[0].get('Job Card')}: {len(rows)} active item record(s)."
        details = [
            f"WIP: {r.get('WIP Status') or 'Not recorded'}; planned {r.get('Planned Qty',0)}, "
            f"actual {r.get('Actual Qty',0)}, pending {r.get('Pending Qty',0)}; "
            f"SFG {r.get('SFG Code') or 'not recorded'}."
            for r in rows[:5]
        ]
    else:
        headline = f'WO {rows[0].get("WO No")}: {n_jcs} Job Card(s), {len(rows)} active item record(s).'
        details = [
            f"JC {r.get('Job Card')} — {r.get('WIP Status') or 'Unknown'} "
            f"(pending {r.get('Pending Qty',0)})"
            for r in rows[:10]
        ]
    suffix = f'\nShowing the first {len(details)} item(s).' if len(details) < len(rows) else ''
    return dict(kind='answer', answer=headline + '\n' + '\n'.join(details) + suffix,
                count=len(rows), preview=_json_ready(rows[:8]))


def _looks_like_export(text, chosen):
    if chosen in {'pdf', 'xlsx'}:
        return True
    return bool(re.search(r'\b(?:download|export|excel|spreadsheet|pdf|report\s+file)\b', text, re.I))


def _export_details(rows, kind, identifier, fmt):
    if len(rows) > (reports.MAX_PDF_ROWS if fmt == 'pdf' else reports.MAX_EXCEL_ROWS):
        raise ValueError('Too many matching item records to export; narrow your request.')
    plan = {'title': f'JMS {kind} {identifier} Status', 'format': fmt,
            'period': 'all', 'from_date': '', 'to_date': '', 'date_basis': 'current snapshot'}
    summary = {'record_count': len(rows), 'scope': 'Current JMS snapshot',
               'date_basis': 'current snapshot'}
    narrative = 'Live, read-only JC item data. Quantity totals are not unique finished goods.'
    blob = (reports._make_pdf(rows, plan, summary, narrative) if fmt == 'pdf'
            else reports._make_xlsx(rows, plan, summary, narrative))
    ident = uuid.uuid4().hex
    reports._report_store(ident, fmt, blob)
    token = reports._tokenizer().dumps({'id': ident, 'uid': str(session['user_id']), 'ext': fmt})
    return '/api/ai-reports/download/' + token


def _report_or_answer(text, fmt, history, wants_export):
    # Reuses V1's strict, parameterized SELECT catalog. The model never submits SQL.
    plan = reports._report_plan(text, fmt, history)

    # NMTG_AI_STAGE_PENDING_TOTALS_V3
    if re.search(
        r'\bstage[\s-]*wise\b|\b(?:by|per)\s+stage\b',
        text, re.I
    ):
        plan['report_type'] = 'stage_summary'
        plan['group_by'] = 'stage'

        if re.search(r'\bpending\b', text, re.I):
            plan['status'] = 'pending_qty'
    # Explicit quantity wording outranks a model's guessed status classification.
    if re.search(r'\b(?:pending\s+qty|pending\s+quantity|pending\s+job\s+cards?|pending\s+jcs?)\b', text, re.I):
        plan['status'] = 'pending_qty'
    period_words = bool(_TIME_CUE.search(text))
    explicit_basis = bool(_DATE_BASIS.search(text))
    if not period_words:
        # Current WIP snapshot must never silently become JC creation last-30-days.
        plan.update(period='all', from_date='', to_date='')
    elif plan['report_type'] in {'job_cards', 'stage_summary'} and not explicit_basis:
        return dict(kind='answer', answer=(
            'Which date should I filter by: Job Card creation date or delivery date? '
            'For current pending/WIP records, ask without a date range.'
        ))
    rows = reports._query_rows(plan)
    summary = reports._summary(rows, plan)
    if rows and 'Item Records' in rows[0]:
        summary['total_item_records'] = int(sum(int(r.get('Item Records') or 0) for r in rows))
    elif rows and 'Job Card' in rows[0]:
        summary['unique_job_cards'] = len({str(r['Job Card']) for r in rows})
    overview = f"{summary['record_count']} result row(s)/group(s) from JMS."
    if 'unique_job_cards' in summary:
        overview += f" {summary['unique_job_cards']} distinct JC(s)."
    if 'total_item_records' in summary:
        overview += f" {summary['total_item_records']} JC item records in the groups."
    if 'pending_qty' in summary:
        overview += f" Pending quantity sum: {summary['pending_qty']} (JC-item units, not unique FG)."
    preview = _json_ready(rows[:10])
    if plan.get('group_by') == 'stage' and plan.get('status') == 'pending_qty':
        overview += (
            ' Stage totals include all active JC items.'
            ' Pending JC counts include only records with pending_qty > 0.'
        )

    if not wants_export:
        return dict(kind='answer', answer=overview + ('' if rows else '\nNo records match the selected filters.'),
                    summary=summary, preview=preview, count=len(rows))
    if len(rows) > (reports.MAX_PDF_ROWS if fmt == 'pdf' else reports.MAX_EXCEL_ROWS):
        raise ValueError('Too many rows for this export. Narrow the filters or choose Excel.')
    narrative = reports._narrative(summary, plan, rows) if rows else 'No records matched. Review the requested filters.'
    blob = (reports._make_pdf(rows, plan, summary, narrative) if fmt == 'pdf'
            else reports._make_xlsx(rows, plan, summary, narrative))
    ident = uuid.uuid4().hex
    reports._report_store(ident, fmt, blob)
    token = reports._tokenizer().dumps({'id': ident, 'uid': str(session['user_id']), 'ext': fmt})
    return dict(kind='report', answer=overview + '\n' + narrative,
                summary=summary, preview=preview, count=len(rows),
                download_url='/api/ai-reports/download/' + token,
                file_type=fmt, title=plan['title'])


@bp.post('/api/jms-ai/ask')
def jms_ai_ask():
    fail = _access_error()
    if fail:
        return jsonify(success=False, error=fail[0]), fail[1]
    body = request.get_json(silent=True) or {}
    text = body.get('message')
    if not isinstance(text, str) or not text.strip() or len(text) > _MAX_INPUT:
        return jsonify(success=False, error='Enter a question (maximum 1200 characters).'), 400
    text = text.strip()
    fmt = str(body.get('format') or 'auto').lower()
    if fmt not in {'auto', 'pdf', 'xlsx'}:
        return jsonify(success=False, error='Invalid output format.'), 400
    history = body.get('history', [])
    if not isinstance(history, list):
        history = []
    identity = str(session['user_id'])
    now = time.monotonic()
    if now - _last_request.get(identity, 0) < 2:
        return jsonify(success=False, error='Please allow two seconds between messages.'), 429
    _last_request[identity] = now
    try:
        jc = _jc_number(text)
        wo = _wo_number(text)
        export = _looks_like_export(text, fmt)
        chosen = fmt if fmt != 'auto' else ('pdf' if re.search(r'\bpdf\b', text, re.I) else 'xlsx')
        if jc:
            rows = _read_jc(jc)
            result = _detail_reply(rows, 'JC', jc)
            if export and rows:
                result.update(kind='report', file_type=chosen,
                              download_url=_export_details(rows, 'JC', jc, chosen))
        elif wo:
            rows = _read_wo(wo)
            result = _detail_reply(rows, 'WO', wo)
            if export and rows:
                result.update(kind='report', file_type=chosen,
                              download_url=_export_details(rows, 'WO', wo, chosen))
        else:
            result = _report_or_answer(text, chosen, history[-3:], export)
        return jsonify(success=True, **result)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)[:260]), 400
    except RuntimeError as exc:
        return jsonify(success=False, error=str(exc)[:260]), 503
    except Exception:
        log.exception('JMS AI assistant failed')
        return jsonify(success=False, error='Unable to answer this request. Check the application log.'), 500


def register_widget_injection(app):
    """Inject one Vue widget launcher into existing authenticated HTML pages."""
    @app.after_request
    def _inject_jms_ai_widget(response):
        try:
            if request.method != 'GET' or response.status_code != 200:
                return response
            if not session.get('user_id') or str(session.get('role') or '').lower() not in _ALLOWED_ROLES:
                return response
            if response.mimetype != 'text/html' or response.direct_passthrough or response.headers.get('Content-Encoding'):
                return response
            if request.path.startswith(('/api/', '/static/', '/ai-reports')):
                return response
            data = response.get_data()
            if len(data) > 3_000_000 or b'jms-ai-widget/widget.js' in data:
                return response
            content = data.decode('utf-8')
            match = re.search(r'</body\s*>', content, re.I)
            if not match:
                return response
            script = '<script type="module" src="/static/jms-ai-widget/widget.js"></script>\n'
            response.set_data((content[:match.start()] + script + content[match.start():]).encode('utf-8'))
            response.headers['Cache-Control'] = 'private, no-store'
        except Exception:
            log.exception('Unable to inject JMS AI widget')
        return response
