"""NMTG_TWO_FILE_SO_IMPORT_V1: read-only preview + explicit 5-WO pilot commit.

This blueprint does NOT modify job_cards or job_card_items. It creates only
planning reservations, using the same lock, capacity and audit helpers as the
existing manual Advance SO allocation endpoint.
"""

import csv
import io
import json
import os
import re
import secrets
import tempfile
import time
import zipfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET

from flask import Blueprint, current_app, jsonify, request, session
from db import get_connection

bp = Blueprint('dispatch_so_two_file_import', __name__)
LIMIT_BYTES = 12 * 1024 * 1024
MAX_CONFIRM = 20  # Maximum allocations per confirmed batch.
MAX_PREVIEW = 5000
PREVIEW_TTL = 2 * 60 * 60
EXCEL_NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
REL_NS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PKG_REL_NS = '{http://schemas.openxmlformats.org/package/2006/relationships}'


def _authorized():
    if not session.get('user_id'):
        return (False, 401, 'Login required')
    from routes.dispatch_planning import _edit_allowed
    if not _edit_allowed('ppc_note'):
        return (False, 403, 'PPC/Admin permission required')
    return (True, 200, '')


def _reject_if_unauthorized():
    authorized, code, message = _authorized()
    if authorized:
        return None
    return jsonify(success=False, error=message), code


def _wo_key(value):
    """W000066459 and WO000066459 resolve to the same WO ID."""
    text = re.sub(r'\s+', '', str(value or '')).upper()
    match = re.fullmatch(r'(?:WO|W)?0*(\d+)', text)
    if not match:
        return ''
    return str(int(match.group(1)))


def _numeric(value):
    try:
        qty = Decimal(str(value or '').replace(',', '').strip())
        if not qty.is_finite() or qty <= 0 or qty != qty.to_integral_value():
            return None
        amount = int(qty)
        return amount if 0 < amount <= 2147483647 else None
    except (InvalidOperation, ValueError):
        return None


def _read_file(part, expected):
    if not part or not part.filename:
        raise ValueError('Upload both required files')
    extension = Path(part.filename).suffix.lower()
    if extension != expected:
        raise ValueError('Expected a %s file: %s' % (expected, part.filename))
    data = part.stream.read(LIMIT_BYTES + 1)
    if len(data) > LIMIT_BYTES:
        raise ValueError('Each uploaded file must be 12 MB or smaller')
    if not data:
        raise ValueError('Uploaded file is empty')
    return data


def _wo_report_records(raw):
    """Repeated-heading ERP WO export, with CSV quoted multiline fields.

    Physical fields: 0 company, 1 report, 2..12 repeated column labels,
    13 parent, 14 SO, 15 SO date, 16 SO quantity, 18 item description,
    19 WO number, 20 WO date, 21 WO quantity.
    """
    text = raw.decode('utf-8-sig', errors='replace')
    rows = []
    for index, f in enumerate(csv.reader(io.StringIO(text, newline='')), 1):
        if len(f) < 22:
            continue
        wo = str(f[19]).strip()
        if not _wo_key(wo):
            continue
        if len(rows) >= MAX_PREVIEW:
            raise ValueError('WO report exceeds %s records' % MAX_PREVIEW)
        rows.append({
            'line': index, 'wo': wo, 'wo_key': _wo_key(wo),
            'so': str(f[14]).strip(), 'so_qty': str(f[16]).strip(),
            'wo_qty': str(f[21]).strip(), 'parent': str(f[13]).strip(),
            'description': str(f[18]).strip(),
        })
    if not rows:
        raise ValueError('No valid WOs found. Expected the WO SO report format')
    return rows


def _xlsx_rows(raw):
    """Read the Sales Order Excel using stdlib only; no Excel driver needed."""
    try:
        book = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise ValueError('Sales Order file is not a valid .xlsx workbook') from exc
    with book:
        files = book.namelist()
        if len(files) > 500 or sum(f.file_size for f in book.infolist()) > 80 * 1024 * 1024:
            raise ValueError('Workbook exceeds safe parsing limits')
        names = []
        if 'xl/sharedStrings.xml' in files:
            root = ET.fromstring(book.read('xl/sharedStrings.xml'))
            for si in root.findall(EXCEL_NS + 'si'):
                names.append(''.join(t.text or '' for t in si.iter(EXCEL_NS + 't')))
        sheets = sorted(f for f in files if re.fullmatch(r'xl/worksheets/sheet\d+\.xml', f))
        if not sheets:
            raise ValueError('No worksheet found in Sales Order workbook')
        records = []
        header_found = False
        for path in sheets:
            sheet = ET.fromstring(book.read(path))
            matrix = []
            for row in sheet.iter(EXCEL_NS + 'row'):
                d = {}
                for cell in row.findall(EXCEL_NS + 'c'):
                    col = re.match(r'[A-Z]+', cell.get('r', ''))
                    if not col:
                        continue
                    colindex = 0
                    for ch in col.group():
                        colindex = colindex * 26 + ord(ch) - 64
                    colindex -= 1
                    kind = cell.get('t', '')
                    v = cell.find(EXCEL_NS + 'v')
                    inline = cell.find(EXCEL_NS + 'is')
                    if kind == 'inlineStr' and inline is not None:
                        value = ''.join(t.text or '' for t in inline.iter(EXCEL_NS + 't'))
                    else:
                        value = v.text if v is not None and v.text is not None else ''
                        if kind == 's':
                            try:
                                value = names[int(value)]
                            except (ValueError, IndexError):
                                value = ''
                    d[colindex] = value
                if d:
                    matrix.append(d)
            if not matrix:
                continue
            def norm(value):
                return re.sub(r'[^a-z0-9]', '', str(value or '').lower())
            labels = {norm(value): col for col, value in matrix[0].items()}
            required = ('sono', 'customername', 'deliverydate', 'rate')
            if not all(k in labels for k in required):
                continue
            header_found = True
            for record in matrix[1:]:
                def get(name):
                    return str(record.get(labels[name], '') or '').strip()
                so = get('sono')
                if not so:
                    continue
                dd = _excel_date(get('deliverydate'))
                if not dd:
                    # Keep the line visible but unassignable until a real DD exists.
                    dd = ''
                rate = get('rate')
                try:
                    parsed_rate = Decimal(rate.replace(',', ''))
                    valid_rate = parsed_rate.is_finite() and parsed_rate >= 0
                except (ValueError, InvalidOperation):
                    valid_rate = False
                records.append({
                    'so': so, 'customer': get('customername'),
                    'delivery_date': dd,
                    'rate': format(parsed_rate, 'f') if valid_rate else '',
                    'due_qty': get('dueqty') if 'dueqty' in labels else '',
                    'description': get('itemdescription') if 'itemdescription' in labels else '',
                })
                if len(records) > MAX_PREVIEW:
                    raise ValueError('Sales Order workbook exceeds %s lines' % MAX_PREVIEW)
            break
        if not header_found:
            raise ValueError('Expected SO No, Customer Name, Delivery Date and Rate columns in Excel')
        if not records:
            raise ValueError('Sales Order workbook has no valid SO lines')
        return records


def _excel_date(value):
    text = str(value or '').strip()
    if not text:
        return ''
    try:
        serial = Decimal(text)
        if serial.is_finite() and 20000 <= serial <= 90000:
            return (date(1899, 12, 30) + timedelta(days=int(serial))).isoformat()
    except (ValueError, InvalidOperation):
        pass
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%d-%b-%y', '%d-%b-%Y'):
        try:
            return datetime.strptime(text[:19], fmt).date().isoformat()
        except ValueError:
            pass
    return ''


def _stage_path(token):
    if not re.fullmatch(r'[A-Za-z0-9_-]{24,60}', str(token or '')):
        raise ValueError('Invalid import preview token')
    folder = Path(tempfile.gettempdir()) / 'nmtg_dispatch_so_upload_v1'
    folder.mkdir(parents=True, exist_ok=True)
    return folder / (token + '.json')


def _db_groups(cur):
    cur.execute("""
        SELECT jc.work_order_no AS wo, jc.so_no AS so, jc.customer_name,
               jc.parent_code, jc.assembly_name, MIN(ji.id) AS item_id
        FROM job_cards jc
        JOIN job_card_items ji ON ji.job_card_no=jc.job_card_no
        WHERE COALESCE(ji.is_deleted,0)=0
          AND NULLIF(TRIM(jc.work_order_no),'') IS NOT NULL
        GROUP BY jc.work_order_no, jc.so_no, jc.customer_name,
                 jc.parent_code, jc.assembly_name
    """)
    by_wo = defaultdict(list)
    for g in cur.fetchall() or []:
        key = _wo_key(g['wo'])
        if key:
            by_wo[key].append(g)
    return by_wo


def _matching(rows, excel, by_wo, allocated=None):
    allocated = allocated or {}
    excel_by_so = defaultdict(list)
    for entry in excel:
        excel_by_so[entry['so'].strip().casefold()].append(entry)
    duplicates = Counter((r['wo_key'], r['so'].casefold()) for r in rows)
    preview = []
    staged = {}
    for ix, record in enumerate(rows):
        matches = by_wo.get(record['wo_key'], [])
        status, explanation = 'wo_not_found', 'WO is not in current JMS active Job Cards'
        chosen = None
        details = []
        qty = _numeric(record['so_qty'])
        if not record['so']:
            status, explanation = 'missing_so', 'SO number is blank in the WO report'
        elif len(matches) > 1:
            # Prefer the truly SO-less FG; never invent a grouping when ambiguous.
            blank = [x for x in matches if not str(x.get('so') or '').strip()]
            status, explanation = 'multiple_groups', 'Multiple FG identities under this WO; review manually'
        elif len(matches) == 1:
            chosen = matches[0]
        if chosen is not None:
            original_so = str(chosen.get('so') or '').strip()
            if original_so:
                status = 'already_has_so' if original_so.casefold() == record['so'].casefold() else 'so_conflict'
                explanation = ('SO already exists in JMS; do not assign twice' if status == 'already_has_so'
                               else 'JMS SO differs from uploaded WO report')
            elif record['so'].casefold() in allocated.get(int(chosen['item_id']), set()):
                status, explanation = 'already_allocated', 'This SO already has a reservation on this WO'
            elif not qty:
                status, explanation = 'invalid_qty', 'Missing or invalid whole-number SO quantity'
            elif duplicates[(record['wo_key'], record['so'].casefold())] > 1:
                status, explanation = 'duplicate_csv', 'Same WO/SO appears more than once in report'
            else:
                source = excel_by_so.get(record['so'].casefold(), [])
                unique = {}
                for entry in source:
                    key = (entry['customer'].strip(), entry['delivery_date'], entry['rate'],
                           entry['description'].strip(), entry['due_qty'])
                    if all(key[:3]):
                        unique[key] = entry
                details = list(unique.values())
                if len(details) > 50:
                    status, explanation = 'too_many_so_lines', 'SO has over 50 delivery lines; review manually'
                    details = []
                elif not details:
                    status, explanation = 'so_not_in_excel', 'SO has no complete Customer, DD and Rate in Excel'
                elif len(details) == 1:
                    status, explanation = 'ready', 'Ready for capacity check and confirmation'
                else:
                    status, explanation = 'choose_so_line', 'Select the correct Excel delivery line before confirmation'
        token = str(ix)
        record_out = {
            'id': token, 'wo': record['wo'], 'so': record['so'], 'so_qty': record['so_qty'],
            'parent': record['parent'], 'fg_item_id': int(chosen['item_id']) if chosen else None,
            'db_so': str(chosen.get('so') or '') if chosen else '',
            'status': status, 'message': explanation,
            'options': [
                {'id': j, 'customer': line['customer'], 'delivery_date': line['delivery_date'],
                 'rate': line['rate'], 'due_qty': line['due_qty'], 'description': line['description'][:160]}
                for j, line in enumerate(details[:50])
            ],
        }
        preview.append(record_out)
        if status in ('ready', 'choose_so_line') and chosen:
            staged[token] = {'id': token, 'item_id': int(chosen['item_id']),
                             'wo_key': record['wo_key'], 'so': record['so'],
                             'qty': qty, 'options': record_out['options']}
    return preview, staged


@bp.post('/api/dispatch-planning/so-import/preview')
def preview():
    rejection = _reject_if_unauthorized()
    if rejection:
        return rejection
    try:
        csv_raw = _read_file(request.files.get('wo_file'), '.csv')
        excel_raw = _read_file(request.files.get('sales_file'), '.xlsx')
        rows = _wo_report_records(csv_raw)
        excel = _xlsx_rows(excel_raw)
        conn = get_connection()
        try:
            cur = conn.cursor(dictionary=True)
            try:
                by_wo = _db_groups(cur)
                cur.execute('SELECT fg_item_id, so_no FROM dispatch_wo_so_allocations')
                allocated = defaultdict(set)
                for allocation in cur.fetchall() or []:
                    allocated[int(allocation['fg_item_id'])].add(str(allocation['so_no']).casefold())
            finally:
                cur.close()
            conn.rollback()  # Preview must never change the DB.
        finally:
            conn.close()
        results, staged = _matching(rows, excel, by_wo, allocated)
        count = dict(Counter(row['status'] for row in results))
        token = secrets.token_urlsafe(24)
        preview_only = any(
            'TEST_COPY' in (request.files.get(field).filename or '').upper()
            for field in ('wo_file', 'sales_file')
        )
        stage = {'user_id': str(session['user_id']),
                 'created': time.time(), 'rows': staged,
                 'preview_only': preview_only}
        path = _stage_path(token)
        path.write_text(json.dumps(stage, ensure_ascii=False), encoding='utf-8')
        return jsonify(success=True, token=token, counts=count,
                       total_csv=len(rows), total_excel=len(excel), rows=results,
                       pilot_limit=MAX_CONFIRM, preview_only=preview_only)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except Exception:
        current_app.logger.exception('WO/SO two-file preview failed')
        return jsonify(success=False, error='Cannot preview these files. Check server logs'), 500


@bp.post('/api/dispatch-planning/so-import/confirm')
def confirm():
    # NMTG_SO_IMPORT_NO_REVIEW_V2: bulk review/confirm workflow retired.
    return jsonify(success=False, error='Bulk SO allocation has been retired; import the Excel as SO lookup data and use + Assign SO'), 410
    rejection = _reject_if_unauthorized()
    if rejection:
        return rejection
    payload = request.get_json(silent=True) or {}
    token = str(payload.get('token') or '')
    selections = payload.get('selected')
    if not isinstance(selections, list) or not 1 <= len(selections) <= MAX_CONFIRM:
        return jsonify(success=False, error='Select 1-%s WOs per pilot batch' % MAX_CONFIRM), 400
    try:
        path = _stage_path(token)
        if not path.exists():
            raise ValueError('Preview expired. Upload the files again')
        stage = json.loads(path.read_text(encoding='utf-8'))
        if stage.get('user_id') != str(session.get('user_id')) or time.time() - stage.get('created', 0) > PREVIEW_TTL:
            raise ValueError('Preview expired or belongs to another user')
        selected = []
        used = set()
        for selection in selections:
            key = str(selection.get('id'))
            entry = stage['rows'].get(key)
            if not entry or key in used:
                raise ValueError('Invalid or duplicated preview selection')
            used.add(key)
            # NMTG_SO_IMPORT_PRIMEVUE_V2: sample files are preview-only.
            if str(entry.get('so') or '').upper().startswith('TESTSO-'):
                raise ValueError('TESTSO sample data cannot be saved. Preview only.')
            option = selection.get('option')
            if not isinstance(option, int) or option < 0 or option >= len(entry['options']):
                raise ValueError('Choose a valid Sales Order line for each WO')
            detail = entry['options'][option]
            if not detail['customer'] or not detail['rate'] or not detail['delivery_date']:
                raise ValueError('Customer, delivery date and rate are all required')
            selected.append((entry, detail))
        # Deterministic order helps avoid row-lock deadlocks in concurrent sessions.
        selected.sort(key=lambda pair: pair[0]['item_id'])
        if len({entry['item_id'] for entry, _ in selected}) < len(selected):
            raise ValueError('Multiple entries target one FG in the same batch; import separately')
        conn = get_connection()
        cur = conn.cursor(dictionary=True)
        try:
            from routes.dispatch_fg_traceability import _fg_identity, _write_event
            from routes.dispatch_planning import _advance_whole_fg_qty
            actor = str(session.get('full_name') or session.get('username')
                        or session.get('user_id'))[:255]
            done = []
            for entry, detail in selected:
                fg_id = int(entry['item_id'])
                # Lock the canonical FG item even when the assembly name is blank.
                # This imports planning reservations only; it does not advance
                # production, billing or dispatch stages.
                cur.execute('SELECT id FROM job_card_items WHERE id=%s FOR UPDATE', (fg_id,))
                if not cur.fetchone():
                    raise ValueError('FG item no longer exists')
                group = _fg_identity(cur, fg_id, lock=False)
                if _wo_key(group.get('work_order_no')) != entry['wo_key']:
                    raise ValueError('WO identity changed; upload again')
                if str(group.get('so_no') or '').strip():
                    raise ValueError('WO already has SO in JMS: ' + str(group['work_order_no']))
                cur.execute("""SELECT COALESCE(sales_status,'Not Done') AS billing,
                                  COALESCE(is_dispatched,0) AS dispatched
                               FROM dispatch_planning_approvals
                               WHERE job_card_item_id=%s""", (fg_id,))
                billing = cur.fetchone() or {}
                if billing.get('billing') == 'Done' or int(billing.get('dispatched') or 0):
                    raise ValueError('WO is billed/dispatched: ' + str(group['work_order_no']))
                cur.execute("""SELECT so_no, qty FROM dispatch_wo_so_allocations
                               WHERE fg_item_id=%s FOR UPDATE""", (fg_id,))
                existing = cur.fetchall() or []
                if any(str(item['so_no']).casefold() == entry['so'].casefold() for item in existing):
                    raise ValueError('SO already allocated: ' + entry['so'])
                reserved = sum(int(item['qty']) for item in existing)
                capacity = _advance_whole_fg_qty(cur, group)
                if entry['qty'] > capacity - reserved:
                    raise ValueError('Insufficient WO quantity for ' + str(group['work_order_no']))
                rate = Decimal(str(detail['rate']))
                if not rate.is_finite() or not Decimal(0) <= rate <= Decimal('99999999999999.9999'):
                    raise ValueError('Rate outside supported range')
                dd = date.fromisoformat(detail['delivery_date'])
                cur.execute("""INSERT INTO dispatch_wo_so_allocations
                              (fg_item_id, so_no, customer_name, qty, delivery_date, unit_rate, assigned_by)
                              VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                            (fg_id, entry['so'], detail['customer'], entry['qty'], dd, rate, actor))
                _write_event(cur, fg_id, group, 'WO/SO Import Allocated', 'PPC',
                             'Advance WO', 'SO %s / %s Nos. / DD %s / Rate %s' % (
                                 entry['so'], entry['qty'], dd, rate), actor)
                done.append({'wo': group['work_order_no'], 'so': entry['so'],
                             'qty': entry['qty'], 'customer': detail['customer']})
            conn.commit()
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            return jsonify(success=True, allocated=done, count=len(done))
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()
            conn.close()
    except (ValueError, InvalidOperation) as exc:
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        current_app.logger.exception('WO/SO two-file import confirmation failed')
        return jsonify(success=False, error='Could not save import. No entries were committed'), 500
