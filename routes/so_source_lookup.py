"""NMTG_SO_SOURCE_MATCH_V1: approved Sales Order Excel → FG model/size lookup.

Only explicit upload and assignment requests write to the DEV database. No
Job Card, WO, or existing SO rows are updated by this module.
"""
import csv
import io
import json
from hashlib import sha256
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from flask import Blueprint, jsonify, request, session, current_app
from db import get_connection

bp = Blueprint('dispatch_so_source_lookup', __name__)
MAX_XLSX_BYTES = 12 * 1024 * 1024
MAX_ROWS = 10000
HISTORICAL_BATCH_PREFIX = "[Historical] "


def _authorize():
    from routes.dispatch_planning import _edit_allowed
    if not session.get('user_id'):
        return jsonify(success=False, error='Login required'), 401
    if not _edit_allowed('ppc_note'):
        return jsonify(success=False, error='PPC/Admin permission required'), 403
    return None


def _admin():
    return str(session.get('role') or '').strip().lower() == 'admin'


def _norm(value):
    return re.sub(r'\s+', '', str(value or '').replace('×', 'x').replace('Ｘ', 'x')).upper()


def _product(description, size):
    """Strict, unambiguous product match; preserve model suffix and size annotations."""
    text = str(description or '').strip().replace('_x000D_', ' ')
    m = re.search(r'(?i)\bMODEL\s*:\s*([^\r\n;]+)', text)
    if not m:
        return '', '', ''
    model = re.split(r'(?i)\bSIZE\s*:', m.group(1), maxsplit=1)[0]
    family = text[:m.start()]
    st = str(size or '').replace('_x000D_', ' ').strip()
    s = re.search(r'(?i)\bSIZE\s*:\s*([^\r\n]+)', st)
    if s:
        st = s.group(1)
    # Do not treat arbitrary prose or blank sizes as matching dimensions.
    if not re.match(r'^\s*\d+(?:\.\d+)?\s*[xX×]\s*\d', st):
        return '', '', ''
    return _norm(family), _norm(model), _norm(st)


# NMTG_SO_CSV_SOURCE_V1
def _read_sales_csv(blob, *, source_records=False):
    """Read the actual 32-column Sales Order Due CSV report."""
    from routes.dispatch_so_two_file_import import _excel_date
    from routes.dispatch_so_source_fields import sales_line

    try:
        text = blob.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV must use UTF-8 encoding") from exc

    def label(value):
        return re.sub(r"[^a-z0-9]", "", str(value or "").lower())

    def positive_qty(value):
        try:
            q = Decimal(str(value).replace(",", "").strip())
            if q.is_finite() and q > 0 and q == q.to_integral_value():
                return int(q) if q <= 2147483647 else 0
        except (InvalidOperation, ValueError):
            pass
        return 0

    def valid_rate(value):
        try:
            rate = Decimal(str(value).replace(",", "").strip())
            if rate.is_finite() and Decimal(0) <= rate <= Decimal("99999999999999.9999"):
                return rate
        except (InvalidOperation, ValueError):
            pass
        return None

    records = []
    reader = csv.reader(io.StringIO(text, newline=""))

    for row_number, row in enumerate(reader, 1):
        if not row or not any(str(v).strip() for v in row):
            continue

        if (
            len(row) != 32
            or label(row[1]) != "salesorderdue"
            or label(row[2]) != "sodate"
            or label(row[3]) != "sono"
            or label(row[7]) != "dueqty"
            or label(row[8]) != "rate"
            or label(row[11]) != "deliverydate"
        ):
            raise ValueError(
                f"Unexpected Sales Order CSV format at record {row_number}"
            )

        so = row[12].strip()
        if not so:
            raise ValueError(
                f"Missing SO Number at CSV record {row_number}"
            )

        customer = row[14].strip()
        qty = positive_qty(row[15])
        rate = valid_rate(row[16])
        delivery_date = _excel_date(row[18].strip())

        description = row[21].strip()
        item_code = row[23].strip()
        size_description = row[24].strip()

        if source_records:
            records.append(sales_line({
                'so': row[12], 'customer': row[14], 'due_qty': row[15], 'rate': row[16],
                'so_date': row[19], 'delivery_date': row[18], 'unclassified_amount': row[17],
                'description': row[21], 'item_code': row[23],
                'size_description': row[24],
            }, row_number))
            if len(records) > MAX_ROWS:
                raise ValueError("CSV exceeds 10,000 SO lines")
            continue

        family, model, size = _product(
            description, size_description
        )

        records.append((
            row_number,
            so[:64],
            customer[:255],
            qty,
            delivery_date or None,
            rate,
            family,
            model,
            size,
            description[:600],
            size_description[:600],
            item_code[:100]
        ))

        if len(records) > MAX_ROWS:
            raise ValueError("CSV exceeds 10,000 SO lines")

    if not records:
        raise ValueError("No Sales Order records found in CSV")

    return records



# NMTG_SO_DATE_FROM_WO_CSV_V1
def _so_dates_from_wo_csv(raw):
    """Verified SO Number + FG Item Code dates from WO SO report."""
    from collections import defaultdict
    from routes.dispatch_so_two_file_import import (
        _excel_date, _wo_key
    )
    from routes.dispatch_import_fields import read_rows

    dates = defaultdict(set)
    valid_rows = 0
    parsed, _report = read_rows(raw, "wo")

    for row in parsed:
        if not _wo_key(row.get("wo", "")):
            continue

        valid_rows += 1
        so = str(row.get("so", "")).strip().upper()
        code = str(row.get("parent", "")).strip().upper()
        so_date = str(row.get("so_date", "")).strip()

        if not so or not code or not so_date:
            continue

        stamp = _excel_date(so_date)

        if stamp:
            dates[(so, code)].add(stamp)

    if not valid_rows:
        raise ValueError("No valid Work Orders in WO SO CSV")

    return dates


def _matches_source_item(line, fg_code, product):
    source_code = str(line.get('item_code') or '').strip().upper()
    if source_code:
        return source_code == str(fg_code or '').strip().upper()
    return all(product) and product == (line['family_key'], line['model_key'], line['size_key'])



def _latest_batch(cur):
    cur.execute('SELECT id, original_name, uploaded_at FROM dispatch_so_source_batches WHERE LEFT(original_name, 13) <> %s ORDER BY id DESC LIMIT 1', (HISTORICAL_BATCH_PREFIX,))
    return cur.fetchone()


def _identity(cur, item_id):
    from routes.dispatch_fg_traceability import _fg_identity
    group = _fg_identity(cur, item_id, lock=False)
    fg_code = str(group.get('parent_code') or '').strip()
    if not fg_code:
        raise ValueError('FG item has no parent code')
    cur.execute('SELECT item_description, size FROM items WHERE item_code=%s LIMIT 1', (fg_code,))
    product = cur.fetchone()
    product = product or {}
    return group, fg_code, *_product(product.get('item_description'), product.get('size'))



# NMTG_SO_CROSS_BATCH_LINK_V2
def _carry_forward_so_allocations(cur, new_batch_id):
    """Preserve WO allocations when an SO Excel batch changes."""
    from collections import defaultdict

    def make_key(row):
        return (
            str(row.get('so_no') or '').strip().upper(),
            str(row.get('family_key') or '').strip().upper(),
            str(row.get('model_key') or '').strip().upper(),
            str(row.get('size_key') or '').strip().upper(),
            str(row.get('delivery_date') or '').strip(),
        )

    cur.execute("""
        SELECT id, source_row, so_no, family_key,
               model_key, size_key, delivery_date,
               due_qty, unit_rate, item_code, customer_name
        FROM dispatch_so_source_lines
        WHERE batch_id=%s
        ORDER BY id
    """, (new_batch_id,))

    new_groups = defaultdict(list)

    for row in cur.fetchall() or []:
        new_groups[make_key(row)].append(row)

    cur.execute("""
        SELECT
            l.id AS old_line_id,
            l.source_row,
            l.so_no,
            l.family_key,
            l.model_key,
            l.size_key,
            l.delivery_date,
            l.due_qty,
            l.unit_rate, l.item_code, l.customer_name, jc.parent_code,
            a.id AS allocation_id,
            a.fg_item_id,
            a.qty
        FROM dispatch_wo_so_allocations a
        LEFT JOIN dispatch_so_source_allocations link ON link.allocation_id=a.id
        JOIN dispatch_so_source_lines l
          ON l.id=COALESCE(link.source_line_id,a.source_line_id)
        JOIN job_card_items ji ON ji.id=a.fg_item_id
        JOIN job_cards jc ON jc.job_card_no=ji.job_card_no
        WHERE l.batch_id<>%s
        ORDER BY a.id
        FOR UPDATE
    """, (new_batch_id,))

    old_groups = defaultdict(dict)

    for row in cur.fetchall() or []:
        key = make_key(row)
        old_id = int(row['old_line_id'])
        group = old_groups[key]

        if old_id not in group:
            group[old_id] = {
                'line': row,
                'allocations': []
            }

        group[old_id]['allocations'].append(row)

    carried = 0
    carried_qty = 0
    review = 0
    used_targets = set()

    for key, old_lines in old_groups.items():
        for old_id, old in old_lines.items():
            old_line = old['line']
            parents = {str(row['parent_code'] or '').strip().upper() for row in old['allocations']}
            old_code = str(old_line['item_code'] or '').strip().upper()
            candidates = [
                row for row in new_groups.get(key, [])
                if str(row['customer_name']).strip().casefold() == str(old_line['customer_name']).strip().casefold()
                and (str(row['item_code'] or '').strip().upper() == old_code if old_code
                     else not row['item_code'] or parents == {str(row['item_code']).strip().upper()})
            ]
            target = None

            if len(old_lines) == 1 and len(candidates) == 1:
                target = candidates[0]
            else:
                # Repeated SO/product/date: require an
                # unambiguous source-row match.
                same_new = [
                    x for x in candidates
                    if x['source_row'] == old_line['source_row']
                ]

                same_old = [
                    x for x in old_lines.values()
                    if x['line']['source_row']
                       == old_line['source_row']
                ]

                if len(same_new) == 1 and len(same_old) == 1:
                    candidate = same_new[0]

                    # Repeated rows must also retain their
                    # quantity and rate to avoid swapped lines.
                    if (
                        int(candidate['due_qty'] or 0)
                        == int(old_line['due_qty'] or 0)
                        and candidate['unit_rate']
                        == old_line['unit_rate']
                    ):
                        target = candidate

            total = sum(
                int(a['qty'])
                for a in old['allocations']
            )

            valid = (
                key[0] and key[-1]
                and (all(key[1:-1]) or old_code)
                and target is not None
                and target['unit_rate'] is not None and target['unit_rate'] == old_line['unit_rate']
                and int(target['id']) not in used_targets
                and total <= int(target['due_qty'] or 0)
            )

            if not valid:
                review += len(old['allocations'])
                continue

            new_id = int(target['id'])

            for allocation in old['allocations']:
                allocation_id = int(allocation['allocation_id'])

                cur.execute("""
                    UPDATE dispatch_wo_so_allocations
                    SET source_line_id=%s
                    WHERE id=%s AND (source_line_id=%s OR source_line_id IS NULL)
                """, (new_id, allocation_id, old_id))

                if cur.rowcount != 1:
                    raise ValueError(
                        'WO allocation changed during Excel upload'
                    )

                cur.execute("""
                    UPDATE dispatch_so_source_allocations
                    SET source_line_id=%s
                    WHERE allocation_id=%s
                      AND source_line_id=%s
                """, (new_id, allocation_id, old_id))

                if cur.rowcount != 1:
                    raise ValueError(
                        'Existing SO allocation link is inconsistent'
                    )

                carried += 1
                carried_qty += int(allocation['qty'])

            used_targets.add(new_id)

    return carried, carried_qty, review


# NMTG_SO_IMPORT_SALES_KPI_V2
def _sales_source_upload_permission():
    if not session.get('user_id'):
        return jsonify(success=False, error='Login required'), 401
    if str(session.get('role') or '').strip().lower() not in ('admin', 'sales'):
        return jsonify(success=False, error='Admin or Sales role required'), 403
    return None


def _store_wo_source(cur, name, digest, rows, actor):
    from routes.dispatch_so_source_fields import decimal_value

    cur.execute('SELECT id FROM dispatch_wo_so_source_batches WHERE source_sha256=%s ORDER BY id LIMIT 1', (digest,))
    existing = cur.fetchone()
    if existing:
        return existing['id']
    cur.execute('''
        INSERT INTO dispatch_wo_so_source_batches (original_name,source_sha256,total_rows,uploaded_by)
        VALUES (%s,%s,%s,%s)
    ''', (name, digest, len(rows), actor))
    batch = cur.lastrowid

    def stored_qty(value):
        number = decimal_value(value, allow_negative=True)
        if number is not None and abs(number) < 10**15 and number.quantize(Decimal('.001')) == number:
            return number
        return None

    cur.executemany('''
        INSERT INTO dispatch_wo_so_source_lines
        (batch_id,source_row,work_order_no,so_no,so_date,item_code,item_description,
         so_qty,pending_so_qty,wo_date,wo_qty,pending_wo_qty,source_values)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    ''', [
        (batch,r['line'],r['wo'][:64],r['so'][:64] or None,r['so_date'] or None,
         r['parent'][:100] or None,r['description'][:600] or None,stored_qty(r['so_qty']),
         stored_qty(r['pending_so_qty']),r['wo_date'] or None,stored_qty(r['wo_qty']),
         stored_qty(r['pending_wo_qty']),json.dumps(r, ensure_ascii=False))
        for r in rows
    ])

    # NMTG_JC_SO_STAMP_V1
    # Stamp job_cards from this batch when the WO resolves to a single
    # whole-number SO quantity and the SO number does not disagree.
    cur.execute("""
        UPDATE job_cards jc
        JOIN (
            SELECT TRIM(work_order_no) COLLATE utf8mb4_0900_ai_ci AS k,
                   COUNT(DISTINCT so_qty)       AS qty_variants,
                   MAX(so_qty)                  AS so_qty,
                   MAX(NULLIF(TRIM(so_no), '')) AS so_no,
                   MAX(so_date)                 AS so_date
            FROM dispatch_wo_so_source_lines
            WHERE batch_id = %s
              AND so_qty IS NOT NULL
              AND NULLIF(TRIM(work_order_no), '') IS NOT NULL
            GROUP BY 1
        ) w ON w.k = TRIM(jc.work_order_no) COLLATE utf8mb4_0900_ai_ci
        SET jc.so_report_qty        = w.so_qty,
            jc.so_date              = COALESCE(jc.so_date, w.so_date),
            jc.so_date_csv_verified = 1
        WHERE w.qty_variants = 1
          AND w.so_qty = ROUND(w.so_qty)
          AND NOT (NULLIF(TRIM(jc.so_no), '') IS NOT NULL
                   AND w.so_no <> TRIM(jc.so_no) COLLATE utf8mb4_0900_ai_ci)
    """, (batch,))
    return batch



@bp.post('/api/dispatch-planning/so-source/upload-wo')
def upload_wo_evidence():
    """Persist an explicitly selected WO report without replacing a Sales batch."""
    from routes.dispatch_so_two_file_import import _wo_report_records
    denied = _sales_source_upload_permission()
    if denied:
        return denied
    report = request.files.get('wo_file')
    if not report or not report.filename.lower().endswith('.csv'):
        return jsonify(success=False, error='Select a WO SO CSV'), 400
    raw = report.stream.read(MAX_XLSX_BYTES + 1)
    if not raw or len(raw) > MAX_XLSX_BYTES:
        return jsonify(success=False, error='WO SO CSV is empty or exceeds 12 MB'), 400
    try:
        rows = _wo_report_records(raw)
        if not rows:
            raise ValueError('WO SO CSV has no valid records')
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    locked = False
    try:
        cur.execute("SELECT GET_LOCK('jms:dispatch-so-source-upload', 10) AS acquired")
        locked = (cur.fetchone() or {}).get('acquired') == 1
        if not locked:
            return jsonify(success=False, error='Another SO source upload is active. Retry shortly.'), 409
        actor = str(session.get('full_name') or session.get('username') or session['user_id'])[:255]
        batch_id = _store_wo_source(cur, report.filename[:255], sha256(raw).hexdigest(), rows, actor)
        conn.commit()
        return jsonify(success=True, wo_batch_id=batch_id, count=len(rows))
    except Exception:
        conn.rollback()
        current_app.logger.exception('WO SO source-only upload failed')
        return jsonify(success=False, error='Unable to save WO SO source evidence'), 500
    finally:
        # The connection is dedicated to this request; closing releases its upload lock.
        cur.close()
        conn.close()


def _repair_historical_csv(cur, batch, prepared):
    """Repair provenance only after authorized resubmission of the exact saved CSV."""
    batch_id = batch['id']
    cur.execute("""
        SELECT id, source_row, so_no, item_code, customer_name, due_qty, unit_rate
        FROM dispatch_so_source_lines WHERE batch_id=%s ORDER BY source_row FOR UPDATE
    """, (batch_id,))
    saved = cur.fetchall()
    if len(saved) != len(prepared):
        return False
    for line, row in zip(saved, prepared):
        identity = tuple(line[k] for k in ('source_row','so_no','item_code','customer_name','due_qty','unit_rate'))
        if identity != (row[0], row[1], row[12], row[3], row[4], row[6]):
            return False
    cur.execute("""
        SELECT 1
        FROM dispatch_so_source_lines l
        LEFT JOIN dispatch_so_source_allocations s ON s.source_line_id=l.id
        LEFT JOIN dispatch_wo_so_allocations a ON a.source_line_id=l.id
        WHERE l.batch_id=%s AND (s.allocation_id IS NOT NULL OR a.id IS NOT NULL)
        LIMIT 1 FOR UPDATE
    """, (batch_id,))
    if cur.fetchone():
        return False
    cur.executemany("""
        UPDATE dispatch_so_source_lines SET so_date=%s, delivery_date=%s, source_values=%s WHERE id=%s
    """, [(row[2], row[5], row[13], line['id']) for row, line in zip(prepared, saved)])
    cur.execute("UPDATE dispatch_so_source_batches SET original_name=%s WHERE id=%s",
                ((HISTORICAL_BATCH_PREFIX + batch['original_name'])[:255], batch_id))
    return True


@bp.post('/api/dispatch-planning/so-source/upload')
def upload():
    from collections import defaultdict
    from routes.dispatch_so_two_file_import import _wo_report_records, _xlsx_rows
    from routes.dispatch_so_source_fields import decimal_value, operational_rate

    denied = _sales_source_upload_permission()
    if denied:
        return denied
    part = request.files.get('file')
    if not part or not part.filename or not part.filename.lower().endswith(('.csv', '.xlsx')):
        return jsonify(success=False, error='Select Sales Order Due with rate.csv or .xlsx'), 400
    content = part.stream.read(MAX_XLSX_BYTES + 1)
    if not content or len(content) > MAX_XLSX_BYTES:
        return jsonify(success=False, error='Sales file is empty or exceeds 12 MB'), 400

    mode = request.form.get('batch_mode', 'active')
    repair = request.form.get('repair_legacy_csv') == '1'
    if mode not in ('active', 'historical') or part.filename.casefold().startswith(HISTORICAL_BATCH_PREFIX.casefold()):
        return jsonify(success=False, error='Invalid Sales batch mode or filename'), 400
    if repair and (mode != 'historical' or not _admin() or not part.filename.lower().endswith('.csv')):
        return jsonify(success=False, error='Admin and an explicit historical CSV repair are required'), 403

    wo_part = request.files.get('wo_file')
    if repair and wo_part:
        return jsonify(success=False, error='Upload only the exact Sales CSV for a repair'), 400
    wo_raw = None
    wo_rows = []
    dates = defaultdict(set)
    sales_dates = defaultdict(set)
    wo_dates_by_so = defaultdict(set)
    wo_rows_by_so = defaultdict(list)
    wo_source_rows = defaultdict(list)
    try:
        rows = (_read_sales_csv(content, source_records=True) if part.filename.lower().endswith('.csv')
                else _xlsx_rows(content, max_rows=MAX_ROWS))
        for row in rows:
            if row.get('so_date'):
                sales_dates[row['so'].strip().upper()].add(row['so_date'])
        if wo_part and wo_part.filename:
            if not wo_part.filename.lower().endswith('.csv'):
                raise ValueError('WO SO report must be CSV')
            wo_raw = wo_part.stream.read(MAX_XLSX_BYTES + 1)
            if not wo_raw or len(wo_raw) > MAX_XLSX_BYTES:
                raise ValueError('WO SO CSV is empty or exceeds 12 MB')
            wo_rows = _wo_report_records(wo_raw)
            for row in wo_rows:
                if row['so'] and row['parent'] and row['so_date']:
                    key = (row['so'].upper(), row['parent'].upper())
                    dates[key].add(row['so_date'])
                    wo_source_rows[key].append(row['line'])
                    wo_dates_by_so[key[0]].add(row['so_date'])
                    wo_rows_by_so[key[0]].append(row['line'])
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    prepared = []
    matched_dates = 0
    date_conflicts = 0
    for row in rows:
        source_key = (row['so'].upper(), row['item_code'].upper())
        exact_dates = dates[source_key]
        from_report = wo_dates_by_so[source_key[0]]
        corroboration_rows = wo_source_rows[source_key] if exact_dates == from_report else wo_rows_by_so[source_key[0]]
        candidates = from_report | sales_dates[source_key[0]]
        verified_date = next(iter(candidates)) if len(candidates) == 1 else None
        if len(candidates) > 1:
            date_conflicts += 1
            row['ambiguous_fields'] = sorted(set(row['ambiguous_fields']) | {'so_date'})
        if verified_date:
            matched_dates += 1
        row['so_date_source'] = (
            'Sales file and WO report' if verified_date and row['so_date'] and from_report
            else 'Sales file' if verified_date and row['so_date']
            else 'WO report' if verified_date else None
        )
        if from_report:
            row['wo_source'] = {
                'filename': wo_part.filename,
                'rows': corroboration_rows,
                'so_dates': sorted(from_report),
            }
        quantity = decimal_value(row['due_qty'])
        due = int(quantity) if quantity is not None and 0 < quantity <= 2147483647 and quantity == quantity.to_integral_value() else 0
        rate = operational_rate(row['rate'])
        family, model, size = _product(row['description'], row['size_description'] or row['description'])
        prepared.append((
            row['source_row'],row['so'][:64],verified_date,row['customer'][:255],due,
            row['delivery_date'] or None,rate,family,model,size,row['description'][:600],
            row['size_description'][:600],row['item_code'][:100],json.dumps(row, ensure_ascii=False),
        ))

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    locked = False
    try:
        cur.execute("SELECT GET_LOCK('jms:dispatch-so-source-upload', 10) AS acquired")
        locked = (cur.fetchone() or {}).get('acquired') == 1
        if not locked:
            return jsonify(success=False, error='Another Sales upload is active. Retry shortly.'), 409
        actor = str(session.get('full_name') or session.get('username') or session['user_id'])[:255]
        wo_batch = _store_wo_source(cur, wo_part.filename[:255], sha256(wo_raw).hexdigest(), wo_rows, actor) if wo_raw else None
        digest = sha256(content).hexdigest()
        cur.execute('SELECT id, original_name FROM dispatch_so_source_batches WHERE source_sha256=%s', (digest,))
        existing = cur.fetchone()
        if repair and not existing:
            return jsonify(success=False, error='Repair requires an exact saved CSV SHA-256 match'), 409
        if existing:
            historical = existing['original_name'].startswith(HISTORICAL_BATCH_PREFIX)
            if repair and not historical:
                repaired = _repair_historical_csv(cur, existing, prepared)
                if not repaired:
                    return jsonify(success=False, error='Saved CSV identity differs or has allocation references; repair blocked'), 409
                historical = True
            if historical != (mode == 'historical'):
                return jsonify(success=False, error='This exact file is already saved in a different batch mode'), 409
            cur.execute('SELECT COUNT(*) AS count FROM dispatch_so_source_lines WHERE batch_id=%s', (existing['id'],))
            count = cur.fetchone()['count']
            conn.commit()
            return jsonify(success=True, batch_id=existing['id'], wo_batch_id=wo_batch,
                           count=count, duplicate=True, matchable=0, batch_mode=mode,
                           so_dates_matched=matched_dates, so_date_conflicts=date_conflicts,
                           reported_amounts=sum(bool(row.get('original_amount') or row.get('unclassified_amount')) for row in rows),
                           message='Sales source already saved.')
        stored_name = (HISTORICAL_BATCH_PREFIX if mode == 'historical' else '') + part.filename
        cur.execute('''
            INSERT INTO dispatch_so_source_batches (original_name,uploaded_by,source_sha256)
            VALUES (%s,%s,%s)
        ''', (stored_name[:255],actor,digest))
        batch_id = cur.lastrowid
        cur.executemany('''INSERT INTO dispatch_so_source_lines
            (batch_id,source_row,so_no,so_date,customer_name,due_qty,delivery_date,unit_rate,
             family_key,model_key,size_key,model_description,size_description,item_code,source_values)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ''', [(batch_id,) + row for row in prepared])
        carried_count, carried_qty, review_count = (
            _carry_forward_so_allocations(cur, batch_id) if mode == 'active' else (0, 0, 0)
        )
        conn.commit()
        usable = sum(1 for r in prepared if r[4] and r[5] and r[6] is not None and (r[12] or all(r[7:10])))
        return jsonify(success=True,batch_id=batch_id,wo_batch_id=wo_batch,count=len(rows),matchable=usable if mode == 'active' else 0,batch_mode=mode,
                       so_dates_matched=matched_dates,so_date_conflicts=date_conflicts,
                       reported_amounts=sum(bool(row.get('original_amount') or row.get('unclassified_amount')) for row in rows),
                       carried_allocations=carried_count,carried_qty=carried_qty,review_allocations=review_count,
                       message='Sales source saved. No WO/SO allocation created.')
    except Exception:
        conn.rollback()
        current_app.logger.exception('SO source upload failed')
        return jsonify(success=False, error='Unable to store Sales source; no changes committed'), 500
    finally:
        try:
            if locked:
                cur.execute("SELECT RELEASE_LOCK('jms:dispatch-so-source-upload')")
                cur.fetchone()
        finally:
            cur.close()
            conn.close()


# NMTG_UNALLOCATED_SO_TAB_API_V1
@bp.get('/api/dispatch-planning/so-source/unallocated')
# NMTG_UNALLOCATED_COLLATION_FIX_V1
def unallocated_so_lines():
    """Read-only remaining SO quantities not yet assigned to WOs."""
    # NMTG_SO_LINE_REMAINING_QTY_V1
    denied = _authorize()
    if denied:
        return denied

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        batch = _latest_batch(cur)

        if not batch:
            return jsonify(
                success=True,
                summary={
                    'total_sos': 0,
                    'total_lines': 0,
                    'total_pending_qty': 0,
                    'ready_lines': 0,
                    'needs_mapping': 0,
                    'overdue_lines': 0
                },
                rows=[],
                truncated=False
            )

        cur.execute("""
            WITH reservation_refs AS (
                SELECT s.allocation_id, s.source_line_id
                FROM dispatch_so_source_allocations s
                UNION DISTINCT
                SELECT a.id, a.source_line_id
                FROM dispatch_wo_so_allocations a
                WHERE a.source_line_id IS NOT NULL
            ), duplicate_lines AS (
                SELECT
                    TRIM(so_no) COLLATE utf8mb4_0900_ai_ci AS so_no,
                    TRIM(item_code) COLLATE utf8mb4_0900_ai_ci AS item_code,
                    delivery_date, due_qty
                FROM dispatch_so_source_lines
                WHERE batch_id=%s AND NULLIF(TRIM(item_code),'') IS NOT NULL
                GROUP BY 1, 2, 3, 4
                HAVING COUNT(*) > 1
            )
            SELECT
                l.id AS source_line_id,
                l.so_no,
                l.customer_name,
                l.family_key,
                l.model_key,
                l.size_key,
                l.due_qty,
                COALESCE(linked.allocated_qty,0) AS linked_qty,
                l.delivery_date,
                l.unit_rate,
                l.source_row,
                dup.so_no IS NOT NULL AS duplicate_source_line,
                EXISTS (
                    SELECT 1
                    FROM dispatch_fg_event_history e
                    JOIN dispatch_planning_approvals p
                      ON p.job_card_item_id=e.job_card_item_id AND p.is_dispatched=1
                    WHERE e.event_type IN ('SO Completed Dispatch Import', 'Actual Dispatch')
                      AND NULLIF(TRIM(l.item_code),'') IS NOT NULL
                      AND TRIM(e.so_no) COLLATE utf8mb4_0900_ai_ci =
                          TRIM(l.so_no) COLLATE utf8mb4_0900_ai_ci
                      AND TRIM(e.parent_code) COLLATE utf8mb4_0900_ai_ci =
                          TRIM(l.item_code) COLLATE utf8mb4_0900_ai_ci
                ) AS dispatch_evidence,
                CASE
                    WHEN l.delivery_date < CURDATE()
                    THEN 1 ELSE 0
                END AS is_overdue
            FROM dispatch_so_source_lines l
            LEFT JOIN (
                SELECT
                    s.source_line_id,
                    SUM(d.qty) AS allocated_qty
                FROM reservation_refs s
                JOIN dispatch_wo_so_allocations d
                  ON d.id=s.allocation_id
                GROUP BY s.source_line_id
            ) linked
              ON linked.source_line_id=l.id
            LEFT JOIN duplicate_lines dup
              ON dup.so_no=TRIM(l.so_no) COLLATE utf8mb4_0900_ai_ci
             AND dup.item_code=TRIM(l.item_code) COLLATE utf8mb4_0900_ai_ci
             AND dup.delivery_date <=> l.delivery_date
             AND dup.due_qty=l.due_qty
            WHERE l.batch_id=%s
              AND l.due_qty > 0
              AND NULLIF(TRIM(l.so_no), '') IS NOT NULL

              AND l.due_qty > COALESCE(linked.allocated_qty,0)

              -- Manual, prior-batch and contradictory references cannot
              -- establish the unreserved balance of a current ERP line.
              AND NOT EXISTS (
                  SELECT 1
                  FROM dispatch_wo_so_allocations a
                  WHERE TRIM(a.so_no) COLLATE utf8mb4_0900_ai_ci =
                        TRIM(l.so_no) COLLATE utf8mb4_0900_ai_ci
                    AND (
                        NOT EXISTS (
                            SELECT 1 FROM reservation_refs r
                            WHERE r.allocation_id=a.id
                        )
                        OR EXISTS (
                            SELECT 1 FROM reservation_refs r
                            LEFT JOIN dispatch_so_source_lines src ON src.id=r.source_line_id
                            WHERE r.allocation_id=a.id
                              AND (src.id IS NULL OR src.batch_id<>l.batch_id)
                        )
                        OR (
                            SELECT COUNT(*) FROM reservation_refs r
                            WHERE r.allocation_id=a.id
                        ) > 1
                    )
              )

              AND NOT EXISTS (
                  SELECT 1
                  FROM job_cards jc
                  WHERE TRIM(jc.so_no) COLLATE utf8mb4_0900_ai_ci = TRIM(l.so_no) COLLATE utf8mb4_0900_ai_ci
                    AND NULLIF(TRIM(jc.work_order_no),'')
                        IS NOT NULL
              )

            ORDER BY
                l.delivery_date,
                l.so_no,
                l.source_row,
                l.id

            LIMIT 10001
        """, (batch['id'], batch['id']))

        raw = cur.fetchall() or []

        truncated = len(raw) > 10000

        if truncated:
            raw = raw[:10000]

        rows = []
        sos = set()

        total_qty = 0
        ready_count = 0
        needs_mapping = 0
        overdue_count = 0
        dispatch_review_count = 0
        duplicate_review_count = 0

        for item in raw:
            source_id = int(item['source_line_id'])
            so_no = str(item['so_no'] or '').strip()
            original_qty = item['due_qty']
            allocated_qty = item['linked_qty']
            qty = original_qty - allocated_qty
            dispatch_review = bool(item['dispatch_evidence'])
            duplicate_review = bool(item['duplicate_source_line'])
            dispatch_review_count += dispatch_review
            duplicate_review_count += duplicate_review

            family = str(
                item.get('family_key') or ''
            ).strip()

            model = str(
                item.get('model_key') or ''
            ).strip()

            size = str(
                item.get('size_key') or ''
            ).strip()

            complete = bool(
                family
                and model
                and size
                and item.get('delivery_date')
                and item.get('unit_rate') is not None
                and qty == int(qty)
                and original_qty == int(original_qty)
                and not dispatch_review
                and not duplicate_review
            )

            status = (
                'Ready for Matching'
                if complete
                else 'Needs Mapping'
            )

            if complete:
                ready_count += 1
            else:
                needs_mapping += 1

            overdue = bool(item.get('is_overdue'))
            if overdue:
                overdue_count += 1

            sos.add(so_no.casefold())
            total_qty += qty

            delivery = item.get('delivery_date')

            rows.append({
                'source_line_id': source_id,
                'so_no': so_no,
                'customer_name': item.get('customer_name'),
                'family_key': family,
                'model_key': model,
                'size_key': size,
                'pending_qty': int(qty) if qty == int(qty) else str(qty),
                'original_due_qty': int(original_qty) if original_qty == int(original_qty) else str(original_qty),
                'allocated_qty': int(allocated_qty),
                'eligibility_review': (
                    'Existing SERVER dispatch evidence for this SO and item' if dispatch_review else
                    'Indistinguishable lines in the current ERP batch' if duplicate_review else None
                ),
                'allocation_status': (
                    'Partially Allocated'
                    if allocated_qty > 0 else 'Unallocated'
                ),
                'delivery_date': (
                    delivery.isoformat()
                    if delivery else None
                ),
                'source_row': item.get('source_row'),
                'match_status': status,
                'is_overdue': overdue
            })

        return jsonify(
            success=True,
            source_batch_id=batch['id'],
            source_name=batch.get('original_name'),
            summary={
                'total_sos': len(sos),
                'total_lines': len(rows),
                'total_pending_qty': int(total_qty) if total_qty == int(total_qty) else str(total_qty),
                'ready_lines': ready_count,
                'needs_mapping': needs_mapping,
                'overdue_lines': overdue_count,
                'dispatch_evidence_review_lines': dispatch_review_count,
                'duplicate_source_review_lines': duplicate_review_count
            },
            rows=rows,
            truncated=truncated
        )

    except Exception:
        current_app.logger.exception(
            'Unallocated Sales Orders API failed'
        )

        return jsonify(
            success=False,
            error='Unable to load unallocated Sales Orders'
        ), 500

    finally:
        cur.close()
        conn.close()


@bp.get('/api/dispatch-planning/so-source/matches')
def matches():
    denied = _authorize()
    if denied:
        return denied
    try:
        item_id = int(request.args.get('item_id', ''))
        if item_id <= 0:
            raise ValueError
    except (TypeError, ValueError):
        return jsonify(success=False, error='Invalid FG item ID'), 400
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        group, fg_code, family, model, size = _identity(cur, item_id)
        batch = _latest_batch(cur)
        options = []
        if batch:
            cur.execute('''SELECT l.id, l.so_no, l.so_date, l.customer_name, l.due_qty, l.delivery_date,
                               l.unit_rate, l.source_row,
                               COALESCE(SUM(live.qty),0) AS already_assigned
                           FROM dispatch_so_source_lines l
                           LEFT JOIN dispatch_so_source_allocations a ON a.source_line_id=l.id
                           LEFT JOIN dispatch_wo_so_allocations live ON live.id=a.allocation_id
                           WHERE l.batch_id=%s
                             AND (UPPER(TRIM(l.item_code))=UPPER(%s)
                                  OR (NULLIF(TRIM(l.item_code),'') IS NULL AND %s
                                      AND l.family_key=%s AND l.model_key=%s AND l.size_key=%s))
                             AND l.due_qty>0 AND l.delivery_date IS NOT NULL AND l.unit_rate IS NOT NULL
                           GROUP BY l.id,l.so_no,l.so_date,l.customer_name,l.due_qty,l.delivery_date,l.unit_rate,l.source_row
                           ORDER BY l.delivery_date, l.so_no, l.source_row
                           LIMIT 200''', (batch['id'], fg_code, bool(family and model and size), family, model, size))
            from routes.dispatch_native_so import remaining_on_line
            for line in cur.fetchall() or []:
                remaining = remaining_on_line(cur,line,fg_code,int(line['already_assigned']))
                if not remaining:
                    continue
                option = {
                    'id': line['id'], 'so_no': line['so_no'], 'customer_name': line['customer_name'],
                    'due_qty': line['due_qty'], 'available_qty': remaining,
                    # NMTG_ASSIGN_SO_DATE_DISPLAY_V1
                    'so_date': (
                        line['so_date'].isoformat()
                        if line.get('so_date') else None
                    ),
                    'delivery_date': line['delivery_date'].isoformat(), 'source_row': line['source_row'],
                }
                if _admin():
                    option['unit_rate'] = str(line['unit_rate']) if line['unit_rate'] is not None else None
                options.append(option)
        return jsonify(success=True, item_code=fg_code, model=model, size=size,
                       batch_id=batch['id'] if batch else None,
                       source_name=batch['original_name'] if batch else None, options=options,
                       truncated=len(options) >= 200)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        current_app.logger.exception('SO source matching failed')
        return jsonify(success=False, error='Could not load SO matches'), 500
    finally:
        cur.close()
        conn.close()


@bp.post('/api/dispatch-planning/so-source/assign')
def assign():
    denied = _authorize()
    if denied:
        return denied
    payload = request.get_json(silent=True) or {}
    try:
        item_id = int(payload.get('item_id'))
        source_line_id = int(payload.get('source_line_id'))
        qty = int(payload.get('qty'))
        if min(item_id, source_line_id, qty) <= 0 or qty > 2147483647:
            raise ValueError
    except (TypeError, ValueError):
        return jsonify(success=False, error='Select an SO line and valid whole quantity'), 400
    if str(payload.get('qty')).strip() != str(qty):
        return jsonify(success=False, error='Quantity must be a whole number'), 400
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        from routes.dispatch_fg_traceability import _fg_identity, _write_event
        from routes.dispatch_native_so import advance_capacity, remaining_on_line
        conn.start_transaction(isolation_level='READ COMMITTED')
        # Lock the FG to coordinate with the original allocation route.
        group = _fg_identity(cur, item_id, lock=True)
        _, fg_code, family, model, size = _identity(cur, item_id)
        cur.execute('''SELECT * FROM dispatch_so_source_lines WHERE id=%s FOR UPDATE''', (source_line_id,))
        line = cur.fetchone()
        cur.execute('SELECT id FROM dispatch_so_source_batches WHERE LEFT(original_name, 13) <> %s ORDER BY id DESC LIMIT 1 FOR UPDATE', (HISTORICAL_BATCH_PREFIX,))
        latest = (cur.fetchone() or {}).get('id')
        if not line or line['batch_id'] != latest:
            raise ValueError('SO Excel has changed; reload the dropdown')
        if not _matches_source_item(line, fg_code, (family, model, size)):
            raise ValueError('SO source item does not match the FG')
        if not line['delivery_date'] or not line['customer_name'] or line['due_qty'] <= 0 or line['unit_rate'] is None:
            raise ValueError('SO line is missing customer, due quantity or delivery date')
        cur.execute('''SELECT COALESCE(SUM(live.qty),0) AS reserved
                       FROM dispatch_so_source_allocations a
                       JOIN dispatch_wo_so_allocations live ON live.id=a.allocation_id
                       WHERE a.source_line_id=%s''', (source_line_id,))
        used = int((cur.fetchone() or {}).get('reserved') or 0)
        if qty > remaining_on_line(cur,line,fg_code,used):
            raise ValueError('Quantity exceeds remaining SO due quantity')
        cur.execute('''SELECT COALESCE(sales_status,'Not Done') AS billing,
                              COALESCE(is_dispatched,0) AS dispatched
                       FROM dispatch_planning_approvals WHERE job_card_item_id=%s''', (item_id,))
        approval = cur.fetchone() or {}
        if approval.get('billing') == 'Done' or int(approval.get('dispatched') or 0):
            raise ValueError('This WO is already billed/dispatched')
        cur.execute('''SELECT a.so_no, COALESCE(s.source_line_id, a.source_line_id) AS source_line_id, a.qty
                       FROM dispatch_wo_so_allocations a
                       LEFT JOIN dispatch_so_source_allocations s ON s.allocation_id=a.id
                       WHERE a.fg_item_id=%s FOR UPDATE''', (item_id,))
        existing = cur.fetchall() or []
        # NMTG_SO_SOURCE_LINE_ID_V2
        if any(
            a.get('source_line_id') is not None
            and int(a['source_line_id']) == source_line_id
            for a in existing
        ):
            raise ValueError('This Excel SO line is already assigned to the WO')

        if any(
            a.get('source_line_id') is None
            and str(a['so_no']).casefold() == str(line['so_no']).casefold()
            for a in existing
        ):
            raise ValueError('SO is already manually assigned to this WO')
        capacity = advance_capacity(cur,item_id,group)
        remaining = capacity - sum(int(a['qty']) for a in existing)
        if qty > remaining:
            raise ValueError('Only %s Nos. remain available for this WO' % max(0, remaining))
        actor = str(session.get('full_name') or session.get('username') or session.get('user_id'))[:255]
        cur.execute('''INSERT INTO dispatch_wo_so_allocations
                       (fg_item_id,so_no,customer_name,qty,delivery_date,unit_rate,assigned_by,source_line_id)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s)''',
                    (item_id, line['so_no'], line['customer_name'], qty, line['delivery_date'],
                     line['unit_rate'], actor, source_line_id))
        allocation_id = cur.lastrowid
        cur.execute('''INSERT INTO dispatch_so_source_allocations
                       (allocation_id,source_line_id,qty) VALUES (%s,%s,%s)''',
                    (allocation_id, source_line_id, qty))
        _write_event(cur, item_id, group, 'Advance SO Allocated (Excel)', 'PPC',
                     'Advance Plan', 'SO %s; %s Nos.; DD %s; Source Excel row %s' % (
                         line['so_no'], qty, line['delivery_date'], line['source_row']), actor)
        conn.commit()
        return jsonify(success=True, allocation_id=allocation_id,
                       remaining_qty=remaining-qty, allocated_qty=qty,
                       so_no=line['so_no'], customer_name=line['customer_name'])
    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409
    except Exception as exc:
        conn.rollback()
        if getattr(exc, 'errno', None) == 1062:
            return jsonify(success=False, error='This WO/SO already has a reservation. Refresh allocations.'), 409
        current_app.logger.exception('SO source allocation failed')
        return jsonify(success=False, error='Could not save SO allocation'), 500
    finally:
        cur.close()
        conn.close()


# NMTG_SO_WO_REMAINDER_SUGGESTIONS_DEV_V1
# NMTG_MULTI_SO_BATCH_ASSIGN_V1
@bp.post('/api/dispatch-planning/so-source/assign-batch')
def assign_source_batch():
    """Atomically allocate multiple SO lines across eligible WOs."""
    denied = _authorize()
    if denied:
        return denied

    payload = request.get_json(silent=True) or {}
    entries = payload.get('assignments') if isinstance(payload, dict) else None

    if not isinstance(entries, list) or not (1 <= len(entries) <= 100):
        return jsonify(success=False, error='Provide 1-100 allocations'), 400

    plan = []
    try:
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError('Invalid allocation entry')

            values = []
            for key in ('item_id', 'source_line_id', 'qty'):
                raw = entry.get(key)
                if (isinstance(raw, bool) or not str(raw).isascii()
                        or not str(raw).isdecimal()):
                    raise ValueError('WO, SO line and qty must be whole numbers')

                value = int(raw)
                if value < 1 or value > 2147483647:
                    raise ValueError('Invalid allocation quantity or ID')
                values.append(value)

            plan.append(tuple(values))

        if len({(item, line) for item, line, _ in plan}) != len(plan):
            raise ValueError('Combine duplicate WO/SO allocation entries')

    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        from routes.dispatch_fg_traceability import _fg_identity, _write_event
        from routes.dispatch_native_so import advance_capacity, remaining_on_line
        conn.start_transaction(isolation_level='READ COMMITTED')

        cur.execute('SELECT MAX(id) AS id FROM dispatch_so_source_batches WHERE LEFT(original_name, 13) <> %s', (HISTORICAL_BATCH_PREFIX,))
        latest = (cur.fetchone() or {}).get('id')

        if not latest:
            raise ValueError('Upload a valid SO Excel source first')

        wo_state = {}

        # Lock canonical FG records in stable order.
        for fg_id in sorted({item for item, _, _ in plan}):
            group = _fg_identity(cur, fg_id, lock=True)


            _, fg_code, family, model, size = _identity(cur, fg_id)

            cur.execute("""
                SELECT
                    COALESCE(sales_status,'Not Done') AS billing,
                    COALESCE(is_dispatched,0) AS dispatched
                FROM dispatch_planning_approvals
                WHERE job_card_item_id=%s
            """, (fg_id,))

            approval = cur.fetchone() or {}

            if (approval.get('billing') == 'Done'
                    or int(approval.get('dispatched') or 0)):
                raise ValueError('WO is already billed or dispatched')

            capacity = advance_capacity(cur,fg_id,group)

            cur.execute("""
                SELECT a.so_no, a.qty, COALESCE(s.source_line_id, a.source_line_id) AS source_line_id
                FROM dispatch_wo_so_allocations a
                LEFT JOIN dispatch_so_source_allocations s ON s.allocation_id=a.id
                WHERE a.fg_item_id=%s
                FOR UPDATE
            """, (fg_id,))

            old = cur.fetchall() or []

            wo_state[fg_id] = {
                'group': group,
                'identity': (family, model, size),
                'fg_code': fg_code,
                'balance': capacity - sum(int(a['qty']) for a in old),
                'source_lines': {
                    int(a['source_line_id'])
                    for a in old
                    if a.get('source_line_id') is not None
                },
                'manual_so_numbers': {
                    str(a['so_no']).strip().casefold()
                    for a in old
                    if a.get('source_line_id') is None
                }
            }

        line_state = {}

        # Lock source SO lines to prevent simultaneous over-allocation.
        for line_id in sorted({line for _, line, _ in plan}):
            cur.execute("""
                SELECT *
                FROM dispatch_so_source_lines
                WHERE id=%s
                FOR UPDATE
            """, (line_id,))

            line = cur.fetchone()

            cur.execute('SELECT id FROM dispatch_so_source_batches WHERE LEFT(original_name, 13) <> %s ORDER BY id DESC LIMIT 1 FOR UPDATE', (HISTORICAL_BATCH_PREFIX,))
            current = (cur.fetchone() or {}).get('id')
            if not line or line['batch_id'] != current or current != latest:
                raise ValueError('SO Excel changed; reload matches')

            if (not line.get('customer_name')
                    or not line.get('delivery_date')
                    or line.get('unit_rate') is None
                    or int(line.get('due_qty') or 0) <= 0):
                raise ValueError('SO line has incomplete source details')

            cur.execute("""
                SELECT d.qty
                FROM dispatch_so_source_allocations a
                JOIN dispatch_wo_so_allocations d
                  ON d.id=a.allocation_id
                WHERE a.source_line_id=%s
                FOR UPDATE
            """, (line_id,))

            used = sum(int(r['qty']) for r in (cur.fetchall() or []))

            codes = {wo_state[fg]['fg_code'] for fg,target,_ in plan if target == line_id}
            if len(codes) != 1:
                raise ValueError('One SO source line cannot be assigned to different FG codes.')
            line_state[line_id] = {
                'line': line,
                'balance': remaining_on_line(cur,line,codes.pop(),used)
            }

        actor = str(
            session.get('full_name')
            or session.get('username')
            or session.get('user_id')
        )[:255]

        saved = []

        for fg_id, line_id, qty in plan:
            wo = wo_state[fg_id]
            source = line_state[line_id]
            line = source['line']
            so_number = str(line['so_no'] or '').strip()

            if not _matches_source_item(line, wo['fg_code'], wo['identity']):
                raise ValueError('SO source item does not match selected WO')

            if not so_number:
                raise ValueError('SO number is missing')

            if line_id in wo['source_lines']:
                raise ValueError(
                    'This Excel SO line is already assigned to the WO'
                )

            if so_number.casefold() in wo['manual_so_numbers']:
                raise ValueError(
                    'SO is already manually assigned to this WO'
                )

            if qty > wo['balance']:
                raise ValueError(
                    'WO ' + str(wo['group']['work_order_no'])
                    + ' only has ' + str(max(0, wo['balance']))
                    + ' Nos. available'
                )

            if qty > source['balance']:
                raise ValueError(
                    'SO ' + so_number
                    + ' only needs ' + str(max(0, source['balance']))
                    + ' Nos.'
                )

            cur.execute("""
                INSERT INTO dispatch_wo_so_allocations
                (fg_item_id, so_no, customer_name, qty,
                 delivery_date, unit_rate, assigned_by, source_line_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            """, (
                fg_id, so_number, line['customer_name'],
                qty, line['delivery_date'],
                line['unit_rate'], actor, line_id
            ))

            allocation_id = cur.lastrowid

            cur.execute("""
                INSERT INTO dispatch_so_source_allocations
                (allocation_id, source_line_id, qty)
                VALUES (%s,%s,%s)
            """, (allocation_id, line_id, qty))

            _write_event(
                cur, fg_id, wo['group'],
                'Advance SO Allocated (Excel)', 'PPC',
                'Advance Plan',
                'SO %s; %s Nos.; DD %s; Source Excel row %s' % (
                    so_number, qty,
                    line['delivery_date'], line['source_row']
                ),
                actor
            )

            wo['balance'] -= qty
            source['balance'] -= qty
            wo['source_lines'].add(line_id)

            saved.append({
                'fg_item_id': fg_id,
                'work_order_no': wo['group']['work_order_no'],
                'source_line_id': line_id,
                'so_no': so_number,
                'allocated_qty': qty,
                'allocation_id': allocation_id,
                'wo_remaining_qty': wo['balance'],
                'so_remaining_qty': source['balance']
            })

        conn.commit()

        return jsonify(
            success=True,
            count=len(saved),
            assignments=saved
        )

    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409

    except Exception as exc:
        conn.rollback()
        if getattr(exc, 'errno', None) == 1062:
            return jsonify(success=False, error='A WO/SO already has a reservation. No batch entries were saved.'), 409
        current_app.logger.exception('Atomic multi-SO allocation failed')
        return jsonify(
            success=False,
            error='Multi-SO allocation could not be saved'
        ), 500

    finally:
        cur.close()
        conn.close()


# NMTG_REVERSE_SO_WO_LOOKUP_V1
@bp.get('/api/dispatch-planning/so-source/suggest-wos-for-line')
def suggest_wos_for_so_line():
    """Find eligible WOs by a source SO line's exact FG identity."""
    denied = _authorize()
    if denied:
        return denied

    try:
        line_id = int(request.args.get('source_line_id') or 0)
        if line_id < 1:
            raise ValueError
    except (TypeError, ValueError):
        return jsonify(success=False, error='Invalid SO line ID'), 400

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        from routes.dispatch_planning import _advance_whole_fg_qty

        latest = _latest_batch(cur)
        if not latest:
            raise ValueError('SO source is not uploaded')

        cur.execute("""
            SELECT id, batch_id, so_no, customer_name,
                   due_qty, item_code, family_key, model_key, size_key,
                   delivery_date
            FROM dispatch_so_source_lines
            WHERE id=%s
        """, (line_id,))

        line = cur.fetchone()

        if not line or line['batch_id'] != latest['id']:
            raise ValueError('SO source changed; refresh the SO list')

        identity = (
            str(line.get('family_key') or '').strip(),
            str(line.get('model_key') or '').strip(),
            str(line.get('size_key') or '').strip()
        )

        source_code = str(line['item_code'] or '').strip()
        if not source_code and not all(identity):
            raise ValueError(
                'SO family, model or size is incomplete; matching is unsafe'
            )

        cur.execute("""
            SELECT COALESCE(SUM(d.qty),0) AS allocated_qty
            FROM dispatch_so_source_allocations a
            JOIN dispatch_wo_so_allocations d
              ON d.id=a.allocation_id
            WHERE a.source_line_id=%s
        """, (line_id,))

        used = int(
            (cur.fetchone() or {}).get('allocated_qty') or 0
        )

        due = int(line.get('due_qty') or 0)
        remaining = max(0, due - used)

        suggestions = []

        if remaining > 0:
            if source_code:
                matching_codes = [source_code]
            else:
                cur.execute("SELECT item_code,item_description,size FROM items WHERE item_description IS NOT NULL")
                matching_codes = sorted({
                    row['item_code'] for row in cur.fetchall()
                    if _product(row['item_description'],row['size']) == identity
                })

            if matching_codes:
                placeholders = ','.join(
                    ['%s'] * len(matching_codes)
                )

                query = """
                    SELECT
                        MIN(ji.id) AS fg_item_id,
                        jc.so_no,
                        jc.work_order_no,
                        jc.customer_name,
                        jc.parent_code,
                        jc.assembly_name
                    FROM job_cards jc
                    JOIN job_card_items ji
                      ON ji.job_card_no=jc.job_card_no
                    WHERE jc.parent_code IN (""" + placeholders + """)
                      AND (
                          jc.so_no IS NULL
                          OR TRIM(jc.so_no)=''
                      )
                      AND NULLIF(TRIM(jc.work_order_no),'')
                          IS NOT NULL
                      AND NULLIF(TRIM(jc.assembly_name),'')
                          IS NOT NULL
                      AND jc.assembly_name NOT LIKE 'BOM No.:%'
                      AND jc.assembly_name <> 'WItem Desc'
                      AND COALESCE(ji.is_deleted,0)=0
                    GROUP BY
                        jc.so_no,
                        jc.work_order_no,
                        jc.customer_name,
                        jc.parent_code,
                        jc.assembly_name
                    ORDER BY jc.work_order_no
                    LIMIT 500
                """

                cur.execute(query, tuple(matching_codes))
                candidates = cur.fetchall() or []

                seen_fg_ids = set()

                for candidate in candidates:
                    fg_id = int(candidate['fg_item_id'])

                    if fg_id in seen_fg_ids:
                        continue

                    seen_fg_ids.add(fg_id)

                    try:
                        # Double-check the canonical FG identity.
                        _, fg_code, family, model, size = _identity(
                            cur, fg_id
                        )

                        if not _matches_source_item(line, fg_code, (family, model, size)):
                            continue

                        cur.execute("""
                            SELECT
                                COALESCE(sales_status,'Not Done')
                                    AS sales_status,
                                COALESCE(is_dispatched,0)
                                    AS is_dispatched
                            FROM dispatch_planning_approvals
                            WHERE job_card_item_id=%s
                        """, (fg_id,))

                        approval = cur.fetchone() or {}

                        if (
                            approval.get('sales_status') == 'Done'
                            or int(approval.get('is_dispatched') or 0)
                        ):
                            continue

                        capacity = int(
                            _advance_whole_fg_qty(cur, candidate)
                        )

                        cur.execute("""
                            SELECT COALESCE(SUM(qty),0) AS reserved
                            FROM dispatch_wo_so_allocations
                            WHERE fg_item_id=%s
                        """, (fg_id,))

                        reserved = int(
                            (cur.fetchone() or {}).get('reserved') or 0
                        )

                        available = max(0, capacity - reserved)

                        if available <= 0:
                            continue

                        suggestions.append({
                            'fg_item_id': fg_id,
                            'work_order_no': candidate['work_order_no'],
                            'fg_item_code': fg_code,
                            'wo_available_qty': available,
                            'suggested_qty': min(available, remaining)
                        })

                    except ValueError:
                        # Never suggest a WO with unverified identity
                        # or quantity.
                        continue

                suggestions.sort(key=lambda w: (
                    w['wo_available_qty'] < remaining,
                    -w['wo_available_qty'],
                    str(w['work_order_no'])
                ))

                suggestions = suggestions[:25]

        return jsonify(
            success=True,
            source_line_id=line_id,
            so_no=line['so_no'],
            customer_name=line['customer_name'],
            family_key=identity[0],
            model_key=identity[1],
            size_key=identity[2],
            delivery_date=(
                line['delivery_date'].isoformat()
                if line.get('delivery_date') else None
            ),
            so_due_qty=due,
            so_allocated_qty=used,
            so_remaining_qty=remaining,
            suggested_wos=suggestions
        )

    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 409

    except Exception:
        current_app.logger.exception(
            'Reverse SO-to-WO suggestions failed'
        )
        return jsonify(
            success=False,
            error='Unable to find matching Work Orders'
        ), 500

    finally:
        cur.close()
        conn.close()


@bp.get('/api/dispatch-planning/so-source/suggest-wos')
def suggest_wos_for_so_source():
    """Read-only WO suggestions for the remaining quantity of an SO line."""
    denied = _authorize()
    if denied:
        return denied

    try:
        item_id = int(request.args.get('item_id') or 0)
        line_id = int(request.args.get('source_line_id') or 0)
        if item_id < 1 or line_id < 1:
            raise ValueError
    except (ValueError, TypeError):
        return jsonify(success=False, error='Select an FG and SO line'), 400

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        from routes.dispatch_planning import _advance_whole_fg_qty

        group, fg_code, family, model, size = _identity(cur, item_id)

        cur.execute('SELECT MAX(id) AS id FROM dispatch_so_source_batches WHERE LEFT(original_name, 13) <> %s', (HISTORICAL_BATCH_PREFIX,))
        latest = (cur.fetchone() or {}).get('id')

        cur.execute("""
            SELECT id, batch_id, so_no, customer_name, due_qty,
                   item_code, family_key, model_key, size_key
            FROM dispatch_so_source_lines
            WHERE id=%s
        """, (line_id,))

        line = cur.fetchone()

        if not latest or not line or line['batch_id'] != latest:
            raise ValueError('SO Excel source changed; reload suggestions')

        if not _matches_source_item(line, fg_code, (family, model, size)):
            raise ValueError('SO source item does not match the FG')

        cur.execute("""
            SELECT COALESCE(SUM(d.qty),0) AS used_qty
            FROM dispatch_so_source_allocations a
            JOIN dispatch_wo_so_allocations d
              ON d.id=a.allocation_id
            WHERE a.source_line_id=%s
        """, (line_id,))

        used = int((cur.fetchone() or {}).get('used_qty') or 0)
        so_remaining = max(0, int(line['due_qty']) - used)

        suggestions = []

        if so_remaining:
            cur.execute("""
                SELECT
                    MIN(ji.id) AS fg_item_id,
                    jc.so_no,
                    jc.work_order_no,
                    jc.customer_name,
                    jc.parent_code,
                    jc.assembly_name
                FROM job_cards jc
                JOIN job_card_items ji
                  ON ji.job_card_no=jc.job_card_no
                WHERE jc.parent_code=%s
                  AND (jc.so_no IS NULL OR TRIM(jc.so_no)='')
                  AND NULLIF(TRIM(jc.work_order_no),'') IS NOT NULL
                  AND NULLIF(TRIM(jc.assembly_name),'') IS NOT NULL
                  AND jc.assembly_name NOT LIKE 'BOM No.:%'
                  AND jc.assembly_name <> 'WItem Desc'
                  AND COALESCE(ji.is_deleted,0)=0
                GROUP BY
                    jc.so_no, jc.work_order_no,
                    jc.customer_name, jc.parent_code,
                    jc.assembly_name
                ORDER BY jc.work_order_no
                LIMIT 150
            """, (fg_code,))

            candidates = cur.fetchall() or []

            for candidate in candidates:
                fg_id = int(candidate['fg_item_id'])

                # NMTG_MULTI_SO_ALLOC_V1: Current WO also remains eligible when quantity is available.

                try:
                    cur.execute("""
                        SELECT
                            COALESCE(sales_status,'Not Done') AS sales_status,
                            COALESCE(is_dispatched,0) AS is_dispatched
                        FROM dispatch_planning_approvals
                        WHERE job_card_item_id=%s
                    """, (fg_id,))

                    approval = cur.fetchone() or {}

                    if (
                        approval.get('sales_status') == 'Done'
                        or int(approval.get('is_dispatched') or 0)
                    ):
                        continue

                    capacity = _advance_whole_fg_qty(cur, candidate)

                    cur.execute("""
                        SELECT COALESCE(SUM(qty),0) AS reserved
                        FROM dispatch_wo_so_allocations
                        WHERE fg_item_id=%s
                    """, (fg_id,))

                    reserved = int(
                        (cur.fetchone() or {}).get('reserved') or 0
                    )

                    available = max(0, capacity - reserved)

                    if available > 0:
                        suggestions.append({
                            'fg_item_id': fg_id,
                            'work_order_no': candidate['work_order_no'],
                            'fg_item_code': fg_code,
                            'wo_available_qty': available,
                            'suggested_qty': min(available, so_remaining)
                        })

                except ValueError:
                    # Never suggest a WO with unverifiable quantity.
                    continue

                if len(suggestions) >= 25:
                    break

        return jsonify(
            success=True,
            so_no=line['so_no'],
            customer_name=line['customer_name'],
            source_line_id=line_id,
            fg_item_code=fg_code,
            so_remaining_qty=so_remaining,
            suggested_wos=suggestions
        )

    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 409

    except Exception:
        current_app.logger.exception('WO suggestions failed')
        return jsonify(
            success=False,
            error='Unable to retrieve eligible WOs'
        ), 500

    finally:
        cur.close()
        conn.close()
