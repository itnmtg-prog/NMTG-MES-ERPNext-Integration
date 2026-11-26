"""NMTG_SO_SOURCE_MATCH_V1: approved Sales Order Excel → FG model/size lookup.

Only explicit upload and assignment requests write to the DEV database. No
Job Card, WO, or existing SO rows are updated by this module.
"""
import io
import re
import zipfile
from datetime import date
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET

from flask import Blueprint, jsonify, request, session, current_app
from db import get_connection

bp = Blueprint('dispatch_so_source_lookup', __name__)
MAX_XLSX_BYTES = 12 * 1024 * 1024
MAX_UNZIPPED_BYTES = 80 * 1024 * 1024
MAX_ROWS = 10000
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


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


def _col_index(address):
    match = re.match(r'[A-Z]+', address)
    if not match:
        return -1
    result = 0
    for ch in match.group():
        result = result * 26 + ord(ch) - 64
    return result - 1


def _read_excel(blob):
    from routes.dispatch_so_two_file_import import _excel_date
    try:
        archive = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile as exc:
        raise ValueError('Invalid Excel workbook') from exc
    with archive:
        info = archive.infolist()
        if len(info) > 500 or sum(f.file_size for f in info) > MAX_UNZIPPED_BYTES:
            raise ValueError('Excel workbook is too large to process')
        shared = []
        if 'xl/sharedStrings.xml' in archive.namelist():
            root = ET.fromstring(archive.read('xl/sharedStrings.xml'))
            shared = [''.join((t.text or '') for t in si.iter(NS + 't'))
                      for si in root.iter(NS + 'si')]
        sheets = sorted(
            (n for n in archive.namelist() if re.fullmatch(r'xl/worksheets/sheet\d+\.xml', n)),
            key=lambda n: int(re.search(r'sheet(\d+)', n).group(1)))
        if not sheets:
            raise ValueError('Excel workbook has no worksheet')
        result = []
        saw_header = False
        for sheet_path in sheets:
            root = ET.fromstring(archive.read(sheet_path))
            headings = None
            for row in root.iter(NS + 'row'):
                cells = {}
                for cell in row.findall(NS + 'c'):
                    idx = _col_index(cell.get('r', ''))
                    if idx < 0 or idx > 40:
                        continue
                    typ = cell.get('t', '')
                    if typ == 'inlineStr':
                        value = ''.join(t.text or '' for t in cell.iter(NS + 't'))
                    else:
                        val = cell.find(NS + 'v')
                        value = val.text if val is not None and val.text else ''
                        if typ == 's':
                            try:
                                value = shared[int(value)]
                            except (ValueError, IndexError):
                                value = ''
                    cells[idx] = value.strip() if isinstance(value, str) else str(value)
                if not cells:
                    continue
                if headings is None:
                    labels = [re.sub(r'[^a-z0-9]', '', cells.get(i, '').lower()) for i in range(40)]
                    for key in ('sono', 'customername', 'dueqty', 'rate', 'deliverydate'):
                        if key not in labels:
                            break
                    else:
                        descriptions = [i for i, val in enumerate(labels) if val == 'itemdescription']
                        if len(descriptions) >= 2:
                            headings = {key: labels.index(key) for key in ('sono', 'customername', 'dueqty', 'rate', 'deliverydate')}
                            headings['model_description'] = descriptions[0]
                            headings['size_description'] = descriptions[1]
                            saw_header = True
                    continue
                if len(result) >= MAX_ROWS:
                    raise ValueError('Excel file exceeds 10,000 SO lines')
                get = lambda key: str(cells.get(headings[key], '') or '').strip()
                so = get('sono')
                if not so:
                    continue
                customer = get('customername')
                model_desc = get('model_description')
                size_desc = get('size_description')
                family, model, size = _product(model_desc, size_desc)
                try:
                    qty_value = Decimal(get('dueqty').replace(',', ''))
                    qty = int(qty_value) if qty_value.is_finite() and qty_value == int(qty_value) and qty_value > 0 else 0
                    if qty > 2147483647:
                        qty = 0
                except (InvalidOperation, ValueError, TypeError):
                    qty = 0
                try:
                    rate = Decimal(get('rate').replace(',', ''))
                    if not rate.is_finite() or not Decimal('0') <= rate <= Decimal('99999999999999.9999'):
                        rate = None
                except (InvalidOperation, ValueError):
                    rate = None
                dd = _excel_date(get('deliverydate'))
                result.append((int(row.get('r') or 0), so[:64], customer[:255], qty,
                               dd or None, rate, family, model, size,
                               model_desc[:600], size_desc[:600]))
            if saw_header:
                break
        if not saw_header:
            raise ValueError('Expected two Item Description columns (J and L) plus SO, Customer, Due Qty, Rate and Delivery Date')
        if not result:
            raise ValueError('No Sales Order lines found')
        return result


def _latest_batch(cur):
    cur.execute('SELECT id, original_name, uploaded_at FROM dispatch_so_source_batches ORDER BY id DESC LIMIT 1')
    return cur.fetchone()


def _identity(cur, item_id):
    from routes.dispatch_fg_traceability import _fg_identity
    group = _fg_identity(cur, item_id, lock=False)
    fg_code = str(group.get('parent_code') or '').strip()
    if not fg_code:
        raise ValueError('FG item has no parent code')
    cur.execute('SELECT item_description, size FROM items WHERE item_code=%s LIMIT 1', (fg_code,))
    product = cur.fetchone()
    if not product:
        raise ValueError('FG item code not found in items master')
    family, model, size = _product(product.get('item_description'), product.get('size'))
    if not all((family, model, size)):
        raise ValueError('FG model or size is missing/ambiguous in the items master')
    return group, fg_code, family, model, size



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
               due_qty, unit_rate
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
            l.unit_rate,
            a.id AS allocation_id,
            a.fg_item_id,
            a.qty
        FROM dispatch_wo_so_allocations a
        JOIN dispatch_so_source_lines l
          ON l.id=a.source_line_id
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
        candidates = new_groups.get(key, [])

        for old_id, old in old_lines.items():
            old_line = old['line']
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
                all(key)
                and target is not None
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
                    WHERE id=%s AND source_line_id=%s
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


@bp.post('/api/dispatch-planning/so-source/upload')
def upload():
    denied = _authorize()
    if denied:
        return denied
    part = request.files.get('file')
    if not part or not str(part.filename or '').lower().endswith('.xlsx'):
        return jsonify(success=False, error='Select a Sales Order Due with rate.xlsx file'), 400
    content = part.stream.read(MAX_XLSX_BYTES + 1)
    if not content or len(content) > MAX_XLSX_BYTES:
        return jsonify(success=False, error='Excel upload must be under 12 MB'), 400
    try:
        rows = _read_excel(content)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        actor = str(session.get('full_name') or session.get('username') or session.get('user_id'))[:255]
        cur.execute('INSERT INTO dispatch_so_source_batches (original_name, uploaded_by) VALUES (%s,%s)',
                    (str(part.filename)[:255], actor))
        batch_id = cur.lastrowid
        cur.executemany('''INSERT INTO dispatch_so_source_lines
            (batch_id, source_row, so_no, customer_name, due_qty, delivery_date, unit_rate,
             family_key, model_key, size_key, model_description, size_description)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
            [(batch_id,) + row for row in rows])
        carried_count, carried_qty, review_count = (
            _carry_forward_so_allocations(cur, batch_id)
        )

        current_app.logger.info(
            'SO upload: carried %s allocations, %s Nos.; '
            '%s require review',
            carried_count,
            carried_qty,
            review_count
        )

        conn.commit()
        usable = sum(1 for r in rows if r[3] > 0 and r[4] and r[5] is not None and all(r[6:9]))
        return jsonify(success=True, batch_id=batch_id, count=len(rows), matchable=usable,
                        carried_allocations=carried_count,
                        carried_qty=carried_qty,
                        review_allocations=review_count,
                       message='SO Excel saved for Advance Plan matching; no WO/SO allocation created')
    except Exception:
        conn.rollback()
        current_app.logger.exception('SO source upload failed')
        return jsonify(success=False, error='Unable to store SO Excel; no changes committed'), 500
    finally:
        cur.close()
        conn.close()


# NMTG_UNALLOCATED_SO_TAB_API_V1
@bp.get('/api/dispatch-planning/so-source/unallocated')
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
                CASE
                    WHEN l.delivery_date < CURDATE()
                    THEN 1 ELSE 0
                END AS is_overdue
            FROM dispatch_so_source_lines l
            LEFT JOIN (
                SELECT
                    s.source_line_id,
                    SUM(d.qty) AS allocated_qty
                FROM dispatch_so_source_allocations s
                JOIN dispatch_wo_so_allocations d
                  ON d.id=s.allocation_id
                GROUP BY s.source_line_id
            ) linked
              ON linked.source_line_id=l.id
            WHERE l.batch_id=%s
              AND l.due_qty > 0
              AND NULLIF(TRIM(l.so_no), '') IS NOT NULL

              AND l.due_qty > COALESCE(linked.allocated_qty,0)

              -- Preserve protection for manual SO mappings.
              AND NOT EXISTS (
                  SELECT 1
                  FROM dispatch_wo_so_allocations a
                  WHERE TRIM(a.so_no)=TRIM(l.so_no)
                    AND a.source_line_id IS NULL
              )

              AND NOT EXISTS (
                  SELECT 1
                  FROM job_cards jc
                  WHERE TRIM(jc.so_no)=TRIM(l.so_no)
                    AND NULLIF(TRIM(jc.work_order_no),'')
                        IS NOT NULL
              )

            ORDER BY
                l.delivery_date,
                l.so_no,
                l.source_row,
                l.id

            LIMIT 10001
        """, (batch['id'],))

        raw = cur.fetchall() or []

        # NMTG_UNALLOCATED_COMPLETED_DISPATCH_FILTER_V1
        # Suppress only unique, exact SO/product/quantity matches
        # explicitly marked Completed with zero remaining.
        # Historical dispatch quantities are NOT deducted.
        from collections import Counter, defaultdict
        from decimal import Decimal
        import re

        def normalize_text(value):
            value = re.sub(
                r'(?i)_x000d_', '',
                str(value or '')
            )
            return re.sub(r'\s+', '', value).upper()

        def product_key(so, model_text, size_text, qty):
            return (
                str(so or '').strip().upper(),
                normalize_text(model_text),
                normalize_text(size_text),
                Decimal(str(qty or 0))
            )

        cur.execute("""
            SELECT
                id, so_no, model_description,
                size_description, due_qty
            FROM dispatch_so_source_lines
            WHERE batch_id=%s
        """, (batch['id'],))

        source_records = cur.fetchall() or []
        source_keys = {}
        source_counts = Counter()

        for source in source_records:
            key = product_key(
                source['so_no'],
                source['model_description'],
                source['size_description'],
                source['due_qty']
            )

            source_keys[int(source['id'])] = key
            source_counts[key] += 1

        cur.execute("""
            SELECT
                so_no, item_desc, size_text, qty,
                pend_qty, so_status, line_status
            FROM so_dispatched_import
        """)

        import_groups = defaultdict(list)

        for dispatched in cur.fetchall() or []:
            key = product_key(
                dispatched['so_no'],
                dispatched['item_desc'],
                dispatched['size_text'],
                dispatched['qty']
            )
            import_groups[key].append(dispatched)

        completed_keys = set()

        for key, records in import_groups.items():
            if source_counts[key] != 1 or len(records) != 1:
                continue

            record = records[0]

            if (
                str(record['so_status'] or '').strip().upper()
                    == 'COMPLETED'
                and str(record['line_status'] or '').strip().upper()
                    == 'COMPLETED'
                and Decimal(str(record['pend_qty'] or 0)) == 0
                and key[1]
                and key[2]
                and key[3] > 0
            ):
                completed_keys.add(key)

        hidden_ids = {
            source_id
            for source_id, key in source_keys.items()
            if key in completed_keys
        }

        hidden_dispatched_lines = sum(
            int(item['source_line_id']) in hidden_ids
            for item in raw
        )

        raw = [
            item for item in raw
            if int(item['source_line_id']) not in hidden_ids
        ]
        truncated = len(raw) > 10000

        if truncated:
            raw = raw[:10000]

        rows = []
        sos = set()

        total_qty = 0
        ready_count = 0
        needs_mapping = 0
        overdue_count = 0

        for item in raw:
            source_id = int(item['source_line_id'])
            so_no = str(item['so_no'] or '').strip()
            original_qty = int(item['due_qty'] or 0)
            allocated_qty = int(item.get('linked_qty') or 0)
            qty = max(0, original_qty - allocated_qty)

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
                'pending_qty': qty,
                'original_due_qty': original_qty,
                'allocated_qty': allocated_qty,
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
                'total_pending_qty': total_qty,
                'ready_lines': ready_count,
                'needs_mapping': needs_mapping,
                'overdue_lines': overdue_count,
                'completed_dispatch_hidden_lines': hidden_dispatched_lines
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
            cur.execute('''SELECT l.id, l.so_no, l.customer_name, l.due_qty, l.delivery_date,
                               l.unit_rate, l.source_row,
                               COALESCE(SUM(live.qty),0) AS already_assigned
                           FROM dispatch_so_source_lines l
                           LEFT JOIN dispatch_so_source_allocations a ON a.source_line_id=l.id
                           LEFT JOIN dispatch_wo_so_allocations live ON live.id=a.allocation_id
                           WHERE l.batch_id=%s AND l.family_key=%s AND l.model_key=%s
                             AND l.size_key=%s AND l.due_qty>0 AND l.delivery_date IS NOT NULL AND l.unit_rate IS NOT NULL
                           GROUP BY l.id,l.so_no,l.customer_name,l.due_qty,l.delivery_date,l.unit_rate,l.source_row
                           ORDER BY l.delivery_date, l.so_no, l.source_row
                           LIMIT 200''', (batch['id'], family, model, size))
            for line in cur.fetchall() or []:
                remaining = max(0, int(line['due_qty']) - int(line['already_assigned']))
                if not remaining:
                    continue
                option = {
                    'id': line['id'], 'so_no': line['so_no'], 'customer_name': line['customer_name'],
                    'due_qty': line['due_qty'], 'available_qty': remaining,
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
        from routes.dispatch_planning import _advance_whole_fg_qty
        # Lock the FG to coordinate with the original allocation route.
        group = _fg_identity(cur, item_id, lock=True)
        if str(group.get('so_no') or '').strip():
            raise ValueError('This FG already has a Job Card SO')
        _, _, family, model, size = _identity(cur, item_id)
        cur.execute('SELECT id FROM dispatch_so_source_batches ORDER BY id DESC LIMIT 1')
        latest = (cur.fetchone() or {}).get('id')
        cur.execute('''SELECT * FROM dispatch_so_source_lines WHERE id=%s FOR UPDATE''', (source_line_id,))
        line = cur.fetchone()
        if not line or line['batch_id'] != latest:
            raise ValueError('SO Excel has changed; reload the dropdown')
        if (family, model, size) != (line['family_key'], line['model_key'], line['size_key']):
            raise ValueError('SO model/size does not match the FG item master')
        if not line['delivery_date'] or not line['customer_name'] or line['due_qty'] <= 0 or line['unit_rate'] is None:
            raise ValueError('SO line is missing customer, due quantity or delivery date')
        cur.execute('''SELECT COALESCE(SUM(live.qty),0) AS reserved
                       FROM dispatch_so_source_allocations a
                       JOIN dispatch_wo_so_allocations live ON live.id=a.allocation_id
                       WHERE a.source_line_id=%s''', (source_line_id,))
        used = int((cur.fetchone() or {}).get('reserved') or 0)
        if qty > int(line['due_qty']) - used:
            raise ValueError('Quantity exceeds remaining SO due quantity')
        cur.execute('''SELECT COALESCE(sales_status,'Not Done') AS billing,
                              COALESCE(is_dispatched,0) AS dispatched
                       FROM dispatch_planning_approvals WHERE job_card_item_id=%s''', (item_id,))
        approval = cur.fetchone() or {}
        if approval.get('billing') == 'Done' or int(approval.get('dispatched') or 0):
            raise ValueError('This WO is already billed/dispatched')
        cur.execute('''SELECT so_no,source_line_id,qty FROM dispatch_wo_so_allocations
                       WHERE fg_item_id=%s FOR UPDATE''', (item_id,))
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
        capacity = _advance_whole_fg_qty(cur, group)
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
    except Exception:
        conn.rollback()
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
        from routes.dispatch_planning import _advance_whole_fg_qty

        cur.execute('SELECT MAX(id) AS id FROM dispatch_so_source_batches')
        latest = (cur.fetchone() or {}).get('id')

        if not latest:
            raise ValueError('Upload a valid SO Excel source first')

        wo_state = {}

        # Lock canonical FG records in stable order.
        for fg_id in sorted({item for item, _, _ in plan}):
            group = _fg_identity(cur, fg_id, lock=True)

            if str(group.get('so_no') or '').strip():
                raise ValueError('WO has an original Job Card SO')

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

            capacity = _advance_whole_fg_qty(cur, group)

            cur.execute("""
                SELECT so_no, qty, source_line_id
                FROM dispatch_wo_so_allocations
                WHERE fg_item_id=%s
                FOR UPDATE
            """, (fg_id,))

            old = cur.fetchall() or []

            wo_state[fg_id] = {
                'group': group,
                'identity': (family, model, size),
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

            if not line or int(line['batch_id']) != int(latest):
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

            line_state[line_id] = {
                'line': line,
                'balance': int(line['due_qty']) - used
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

            if wo['identity'] != (
                line['family_key'],
                line['model_key'],
                line['size_key']
            ):
                raise ValueError('SO model/size does not match selected WO')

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

    except Exception:
        conn.rollback()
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
                   due_qty, family_key, model_key, size_key,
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

        if not all(identity):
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
            # Match using the same product normalization used
            # by the existing WO-to-SO allocation module.
            cur.execute("""
                SELECT item_code, item_description, size
                FROM items
                WHERE item_code IS NOT NULL
                  AND item_description IS NOT NULL
            """)

            matching_codes = []

            for product in cur.fetchall() or []:
                try:
                    product_identity = _product(
                        product.get('item_description'),
                        product.get('size')
                    )
                except (ValueError, TypeError):
                    continue

                if product_identity == identity:
                    code = str(
                        product.get('item_code') or ''
                    ).strip()

                    if code:
                        matching_codes.append(code)

            matching_codes = sorted(set(matching_codes))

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

                        if (family, model, size) != identity:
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

        cur.execute('SELECT MAX(id) AS id FROM dispatch_so_source_batches')
        latest = (cur.fetchone() or {}).get('id')

        cur.execute("""
            SELECT id, batch_id, so_no, customer_name, due_qty,
                   family_key, model_key, size_key
            FROM dispatch_so_source_lines
            WHERE id=%s
        """, (line_id,))

        line = cur.fetchone()

        if not latest or not line or line['batch_id'] != latest:
            raise ValueError('SO Excel source changed; reload suggestions')

        if (family, model, size) != (
            line['family_key'], line['model_key'], line['size_key']
        ):
            raise ValueError('SO line does not match FG model and size')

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