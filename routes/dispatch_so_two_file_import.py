"""NMTG_TWO_FILE_SO_IMPORT_V1: read-only preview + explicit 5-WO pilot commit.

This blueprint does NOT modify job_cards or job_card_items. It creates only
planning reservations, using the same lock, capacity and audit helpers as the
existing manual Advance SO allocation endpoint.
"""

import csv
import io
import itertools
import json
import os
import posixpath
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
    """NMTG_WO_SO_45COL_V1: support new and original WO CSV exports."""
    text = raw.decode('utf-8-sig', errors='replace')
    rows = []

    for index, fields in enumerate(
        csv.reader(io.StringIO(text, newline='')), 1
    ):
        if (
            len(fields) == 45
            and fields[11].strip().lower() == 'item code'
            and fields[25].strip().lower() == 'w.o no.'
        ):
            # Current 45-column Item Wise Work Order List.
            parent = fields[13].strip()
            description = fields[16].strip()
            so = fields[29].strip()
            so_date = fields[30].strip()
            so_qty = fields[31].strip()
            wo = fields[33].strip()
            wo_qty = fields[35].strip()
            pending_so_qty = wo_date = pending_wo_qty = ''
            size_description = ''

        elif len(fields) >= 22 and len(fields) != 45:
            # Preserve the previous WO SO CSV format.
            parent = fields[13].strip()
            description = fields[18].strip()
            so = fields[14].strip()
            so_date = fields[15].strip()
            so_qty = fields[16].strip()
            wo = fields[19].strip()
            wo_qty = fields[21].strip()
            pending_so_qty = fields[17].strip()
            wo_date = fields[20].strip()
            pending_wo_qty = fields[22].strip() if len(fields) > 22 else ''
            size_description = fields[24].strip() if len(fields) > 24 else ''

        else:
            continue

        wo_key = _wo_key(wo)

        if not wo_key:
            continue

        if len(rows) >= MAX_PREVIEW:
            raise ValueError(
                'WO report exceeds %s records' % MAX_PREVIEW
            )

        rows.append({
            'line': index,
            'wo': wo,
            'wo_key': wo_key,
            'so': so,
            # NMTG_SO_PREVIEW_TWO_DATES_V1
            'so_date': _excel_date(so_date) if so_date else '',
            'so_qty': so_qty,
            'wo_qty': wo_qty,
            'parent': parent,
            'description': description,
            'size_description': size_description,
            'pending_so_qty': pending_so_qty,
            'wo_date': _excel_date(wo_date) if wo_date else '',
            'pending_wo_qty': pending_wo_qty,
            'raw_so_date': so_date,
            'raw_wo_date': wo_date,
        })

    if not rows:
        raise ValueError(
            'No valid WOs found in either supported WO SO CSV format'
        )

    return rows




_EXCEL_ESCAPE = re.compile(r'_x([0-9A-Fa-f]{4})_')


def _excel_text(value):
    """Decode Excel _xHHHH_ escapes in one left-to-right pass; tidy each line.

    A single pass makes _x005F_x000D_ decode to the literal text _x000D_: _x005F_
    becomes the underscore and the scan resumes after it, at x000D_. Line breaks
    are kept as a single \\n because _product() ends MODEL and SIZE at a break.
    """
    value = _EXCEL_ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), value)
    lines = (' '.join(line.split()) for line in re.split(r'\r\n|\r|\n', value))
    return '\n'.join(line for line in lines if line)


def _column_index(letters):
    """Spreadsheet column order: A=1 ... Z=26, AA=27, so AA sorts after Z."""
    index = 0
    for char in letters.upper():
        index = index * 26 + (ord(char) - 64)
    return index


def _size_like(value):
    compact = re.sub(r'\s+', '', value.lower().replace('mm', '').replace('\u00f8', ''))
    if not compact or len(value) > 25 or not re.search(r'\d', compact):
        return False
    return sum(c.isdigit() or c in 'x/-.*\u00d7' for c in compact) / len(compact) >= 0.7


def _description_like(value):
    letters = sum(c.isalpha() for c in value)
    return len(value) >= 8 and ' ' in value.strip() and letters / len(value) >= 0.5


def _column_profile(values):
    """Fractions of non-blank values that look like sizes and like descriptions."""
    values = [v for v in values if v]
    if not values:
        return 0.0, 0.0
    return (sum(map(_size_like, values)) / len(values),
            sum(map(_description_like, values)) / len(values))


def _xlsx_rows(raw, max_rows=MAX_PREVIEW, *, limit=None):
    """Locate a single Sales Order table by its headers in the workbook."""
    from routes.dispatch_so_source_fields import sales_line

    if limit is not None:
        max_rows = limit
    aliases = {
        'so': ('SO No', 'SO Number', 'Sales Order No', 'Sales Order Number'),
        'customer': ('Customer Name', 'Customer', 'Party Name', 'Customer Name & Item Description'),
        'due_qty': ('Due Qty', 'Due Quantity', 'Pending Qty', 'Pending Quantity', 'Pend SO Qty'),
        'ordered_qty': ('SO Qty', 'SO Quantity', 'Order Qty', 'Order Quantity', 'Sales Order Quantity', 'Ordered Qty', 'Original SO Qty'),
        'legacy_qty': ('Qty', 'Quantity'),
        'rate': ('Rate', 'Unit Rate', 'Item Rate', 'Unit Price'),
        'original_amount': ('Original SO Amount', 'SO Amount', 'Sales Order Amount', 'Order Amount',
                            'Original Order Amount', 'Order Line Amount', 'SO Line Amount',
                            'Original SO Line Amount', 'Total SO Amount', 'Original Order Total'),
        'unclassified_amount': ('Amount', 'Amout', 'Amnt', 'Line Amount'),
        'delivery_date': ('Delivery Date', 'Delivery Dt', 'DelDate', 'Del Date', 'Due Date', 'Scheduled Delivery Date'),
        'so_date': ('SO Date', 'SO Dt', 'Sales Order Date', 'Order Date'),
        'item_code': ('Item Code', 'FG Item Code', 'Product Code', 'Item No'),
        'description': ('Item Description', 'Item Desc', 'Product Description', 'Model Description', 'Model'),
        'size_description': ('Size', 'Item Size', 'Size Description', 'Item Details'),
    }
    def label(value):
        return re.sub(r'[^a-z0-9]', '', value.lower())

    by_label = {label(alias): key for key, values in aliases.items() for alias in values}
    aliases_normalized_so = {label(alias) for alias in aliases['so']}
    required = ('so', 'customer', 'rate', 'delivery_date')
    alternatives = (('due_qty', 'ordered_qty', 'legacy_qty'), ('item_code', 'description'))
    try:
        book = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise ValueError('Sales Order file is not a valid .xlsx workbook') from exc
    try:
        with book:
            files = book.namelist()
            if len(files) > 500 or sum(f.file_size for f in book.infolist()) > 80 * 1024 * 1024:
                raise ValueError('Workbook exceeds safe parsing limits')
            shared = []
            if 'xl/sharedStrings.xml' in files:
                root = ET.fromstring(book.read('xl/sharedStrings.xml'))
                shared = [_excel_text(''.join(t.text or '' for t in si.iter(EXCEL_NS + 't')))
                          for si in root.findall(EXCEL_NS + 'si')]
            book_xml = ET.fromstring(book.read('xl/workbook.xml'))
            props = book_xml.find(EXCEL_NS + 'workbookPr')
            date_1904 = props is not None and props.get('date1904') in ('1', 'true')
            relationships = ET.fromstring(book.read('xl/_rels/workbook.xml.rels'))
            worksheets = {
                link.get('Id'): posixpath.normpath(
                    target.lstrip('/') if target.startswith('/') else 'xl/' + target
                )
                for link in relationships
                if link.get('Type', '').endswith('/worksheet')
                and link.get('TargetMode') != 'External'
                and (target := link.get('Target'))
            }

            def cells(row):
                values = {}
                for cell in row.findall(EXCEL_NS + 'c'):
                    address = re.match(r'[A-Z]+', cell.get('r', ''))
                    if not address:
                        continue
                    kind = cell.get('t')
                    value = cell.findtext(EXCEL_NS + 'v', '')
                    if kind == 'inlineStr':
                        value = _excel_text(''.join(t.text or '' for t in cell.iter(EXCEL_NS + 't')))
                    elif kind == 's':
                        value = shared[int(value)]
                    elif kind == 'e':
                        value = ''
                    values[address.group()] = value.strip()
                return values

            missing_best = None
            candidates = []
            for sheet in book_xml.iter(EXCEL_NS + 'sheet'):
                path = worksheets.get(sheet.get(REL_NS + 'id'))
                if not path:
                    continue
                name = sheet.get('name', path)
                rows = ET.fromstring(book.read(path)).iter(EXCEL_NS + 'row')
                for index, row in enumerate(rows, 1):
                    heading = defaultdict(list)
                    header = cells(row)
                    for col, value in header.items():
                        field = by_label.get(label(value))
                        if field:
                            heading[field].append(col)
                    if 'so' not in heading:
                        continue
                    missing = [aliases[key][0] for key in required if key not in heading]
                    missing.extend(' or '.join(aliases[key][0] for key in group)
                                   for group in alternatives if not any(key in heading for key in group))
                    location = '%s, row %s' % (name, row.get('r', index))
                    if missing:
                        if missing_best is None or len(missing) < len(missing_best[1]):
                            missing_best = (location, missing)
                        continue
                    # Some exports label the model and size fields identically. With
                    # exactly two such columns, the left one is the description and the
                    # right one the size, unless the data clearly says the reverse.
                    if len(heading['description']) == 2 and not heading['size_description']:
                        left, right = sorted(heading['description'], key=_column_index)
                        sample = list(itertools.islice(rows, 50))
                        rows = itertools.chain(sample, rows)
                        sampled = [cells(r) for r in sample]
                        left_size, left_desc = _column_profile([v.get(left, '') for v in sampled])
                        right_size, right_desc = _column_profile([v.get(right, '') for v in sampled])
                        if (left_size >= 0.6 and left_size > left_desc
                                and right_desc >= 0.6 and right_desc > right_size):
                            left, right = right, left
                        heading['description'], heading['size_description'] = [left], [right]
                    ambiguous = ['%s (%s)' % (aliases[key][0], ', '.join(cols))
                                 for key, cols in heading.items() if len(cols) > 1
                                 and key not in ('original_amount', 'unclassified_amount')]
                    if ambiguous:
                        raise ValueError('Ambiguous Sales Order columns in %s: %s' %
                                         (location, ', '.join(ambiguous)))
                    combined_customer = label(header[heading['customer'][0]]) == 'customernameitemdescription'
                    amount_columns = heading.get('original_amount', [])
                    amount_label = label(header[amount_columns[0]]) if len(amount_columns) == 1 else ''
                    amount_scope = ('line' if 'lineamount' in amount_label else
                                    'order total' if 'total' in amount_label else
                                    'original amount, scope unspecified' if amount_label else None)
                    candidates.append((location, index, dict(heading), rows, combined_customer, name, amount_scope))
                    break
            if len(candidates) > 1:
                raise ValueError('Multiple Sales Order worksheets match: ' +
                                 '; '.join(candidate[0] for candidate in candidates))
            if not candidates:
                if missing_best:
                    location, missing = missing_best
                    raise ValueError('Missing Sales Order columns in %s: %s' %
                                     (location, ', '.join(missing)))
                raise ValueError('No Sales Order header row found; expected an SO Number column')

            location, header_index, heading, rows, combined_customer, sheet_name, amount_scope = candidates[0]
            records = []
            for index, row in enumerate(rows, header_index + 1):
                values = cells(row)
                fields = {key: values.get(cols[0], '') for key, cols in heading.items() if len(cols) == 1}
                so = fields.get('so', '')
                if not so or label(so) in aliases_normalized_so:
                    continue
                if len(records) >= max_rows:
                    raise ValueError('Sales Order workbook exceeds %s lines' % max_rows)
                customer = fields.get('customer', '')
                description = fields.get('description', '')
                # The combined legacy heading still contains a standalone customer
                # in the supplied export. Strip only an exact description suffix.
                if combined_customer and customer and description:
                    customer = re.sub(r'\s+' + re.escape(description) + r'$', '', customer).strip()
                raw_fields = fields.copy()
                if 'due_qty' not in fields:
                    fields['due_qty'] = fields.get('legacy_qty', fields.get('ordered_qty', ''))
                fields['customer'] = customer
                ambiguous = {key: {col: values.get(col, '') for col in cols}
                             for key, cols in heading.items() if len(cols) > 1}
                line = sales_line(fields, int(row.get('r', index)), sheet_name, ambiguous,
                                  date_1904=date_1904)
                line.update(raw=raw_fields, raw_candidates=ambiguous,
                            original_amount_scope=amount_scope,
                            so_qty=line['ordered_qty'] or '',
                            amount=line['original_amount'] or line['unclassified_amount'] or '')
                records.append(line)
    except (ET.ParseError, KeyError, IndexError, zipfile.BadZipFile) as exc:
        raise ValueError('Sales Order workbook contains unreadable Excel data') from exc
    if not records:
        raise ValueError('No Sales Order lines found after the header in ' + location)
    return records


def _excel_date(value, date_1904=False):
    text = str(value or '').strip()
    if not text:
        return ''
    try:
        serial = Decimal(text)
        if serial.is_finite() and 20000 <= serial <= 90000:
            epoch = date(1904, 1, 1) if date_1904 else date(1899, 12, 30)
            return (epoch + timedelta(days=int(serial))).isoformat()
    except (ValueError, InvalidOperation):
        pass
    try:
        return datetime.fromisoformat(text).date().isoformat()
    except ValueError:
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


def _excel_fg_lines(source, record, chosen):
    from routes.so_source_lookup import _product

    parent = record['parent'].strip().casefold()
    jms_parent = str((chosen or {}).get('parent_code') or '').strip().casefold()
    if parent and jms_parent and parent != jms_parent:
        return []
    fg_code = jms_parent or parent
    exact = [line for line in source if fg_code and line['item_code'].casefold() == fg_code]
    if exact:
        return exact

    description = record['description']
    product = _product(description, record.get('size_description') or description)
    if not all(product):
        return []
    return [line for line in source
            if (not fg_code or not line['item_code'])
            and _product(line['description'], line['size_description'] or line['description']) == product]


def _excel_preview(source, lines):
    if not source:
        return 'missing_so', None
    if not lines:
        return 'review', None

    from routes.dispatch_so_source_fields import preview_detail

    status, detail = preview_detail(lines)
    if not {'original_amount', 'unclassified_amount'}.intersection(detail['conflicts']):
        amount = detail.get('original_amount') or detail.get('unclassified_amount')
        if amount is not None:
            detail['amount'] = amount
    return status, detail


def _existing_so_lines(source, groups, record):
    """Find display details for an existing SO. Never use this for reservations."""
    from routes.so_source_lookup import _product

    report_parent = record['parent'].strip().casefold()
    parent_codes = {str(group.get('parent_code') or '').strip().casefold() for group in groups}
    if len(parent_codes) > 1:
        if not report_parent or report_parent not in parent_codes:
            return []
        parent_codes = {report_parent}
    parent = next(iter(parent_codes), '')
    exact = [line for line in source if parent and line['item_code'].casefold() == parent]
    if exact:
        return exact
    if parent and report_parent == parent:
        matching_product = _excel_fg_lines(source, record, groups[0] if len(groups) == 1 else None)
        if matching_product:
            return matching_product
        report_product = _product(record['description'], record.get('size_description') or record['description'])
        if len(source) == 1 and all(report_product):
            line = source[0]
            sales_product = _product(line['description'], line['size_description'] or line['description'])
            if all(sales_product) and sales_product != report_product:
                return []
    if len(source) == 1 and (not parent or not source[0]['item_code']):
        return source
    return []


def _matching(rows, excel, by_wo, allocated=None):
    from routes.dispatch_so_source_fields import operational_rate

    allocated = allocated or {}
    excel_by_so = defaultdict(list)
    for entry in excel:
        excel_by_so[entry['so'].strip().casefold()].append(entry)
    jms_by_so = defaultdict(list)
    for groups in by_wo.values():
        for group in groups:
            if so := str(group.get('so') or '').strip().casefold():
                jms_by_so[so].append(group)
    reported_by_wo = defaultdict(set)
    for record in rows:
        if record['so']:
            reported_by_wo[record['wo_key']].add(record['so'].casefold())
    duplicates = Counter((r['wo_key'], r['so'].casefold()) for r in rows)
    preview = []
    staged = {}
    for ix, record in enumerate(rows):
        matches = by_wo.get(record['wo_key'], [])
        status, explanation = 'wo_not_found', 'WO is not in current JMS active Job Cards'
        chosen = matches[0] if len(matches) == 1 else None
        original_so = str((chosen or {}).get('so') or '').strip()
        reported_so = record['so']
        reported_key = reported_so.casefold()
        qty = _numeric(record['so_qty'])
        if len(matches) > 1:
            status, explanation = 'multiple_groups', 'Multiple FG identities under this WO; review manually'
        elif chosen is not None and not reported_so:
            status, explanation = 'missing_so', 'SO number is blank in the WO report'

        # Enrichment and reservation use separate identities. For an exact JMS WO
        # the saved JMS SO wins even when the WO report lists a different SO.
        existing_groups = [chosen] if original_so else jms_by_so.get(reported_key, []) if not matches else []
        lookup_so = original_so or reported_so
        source = excel_by_so.get(lookup_so.casefold(), [])
        verified_report_pair = bool(
            chosen and not original_so and reported_so
            and len(reported_by_wo[record['wo_key']]) == 1
        )
        fg_lines = _excel_fg_lines(source, record, chosen) if verified_report_pair else []
        if existing_groups:
            excel_status, excel_detail = _excel_preview(
                source, _existing_so_lines(source, existing_groups, record)
            )
            basis = 'jms_wo_so' if original_so else 'jms_so_other_wo'
        elif verified_report_pair:
            excel_status, excel_detail = _excel_preview(source, fg_lines)
            basis = 'verified_wo_report'
        elif not matches and len(reported_by_wo[record['wo_key']]) == 1 and record['parent'].strip():
            # An exact item-coded match between the two source files establishes
            # display evidence even when the WO does not exist in JMS.
            parent = record['parent'].strip().casefold()
            report_lines = [line for line in source if line['item_code'].strip().casefold() == parent]
            if report_lines:
                excel_status, excel_detail = _excel_preview(source, report_lines)
                basis = 'source_files_only'
            else:
                excel_status, excel_detail = 'missing_so', None
                basis = None
        else:
            excel_status, excel_detail = ('review' if len(matches) > 1 else 'missing_so'), None
            basis = None

        missing_fields = [field for field in ('so_date', 'amount', 'delivery_date', 'customer', 'rate')
                          if excel_detail is not None and not excel_detail.get(field)]
        if excel_status == 'review' and excel_detail is not None:
            enrichment_status = 'ambiguous'
        elif excel_detail is not None:
            enrichment_status = 'missing_fields' if missing_fields or excel_status == 'incomplete' else 'enriched'
        elif status == 'multiple_groups' or (excel_status == 'review' and source):
            enrichment_status = 'ambiguous'
        elif existing_groups:
            enrichment_status = 'jms_so_not_in_excel'
        elif verified_report_pair:
            enrichment_status = 'so_not_in_excel'
        else:
            enrichment_status = 'wo_so_unverified'

        details = []
        if chosen is not None and reported_so:
            if original_so:
                status = 'already_has_so' if original_so.casefold() == reported_key else 'so_conflict'
                explanation = ('SO already exists in JMS; no reservation will be created'
                               if status == 'already_has_so'
                               else 'JMS SO differs from the WO report; showing details for the existing JMS SO only')
            elif not verified_report_pair:
                status, explanation = 'so_conflict', 'WO report lists multiple SOs for this blank-SO JMS WO'
                enrichment_status = 'ambiguous'
            elif record['so'].casefold() in allocated.get(int(chosen['item_id']), set()):
                status, explanation = 'already_allocated', 'This SO already has a reservation on this WO'
            elif not qty:
                status, explanation = 'invalid_qty', 'Missing or invalid whole-number SO quantity'
            elif duplicates[(record['wo_key'], record['so'].casefold())] > 1:
                status, explanation = 'duplicate_csv', 'Same WO/SO appears more than once in report'
            else:
                unique = {}
                for entry in fg_lines:
                    key = (entry['customer'].strip(), entry['delivery_date'], entry['rate'],
                           entry['description'], entry['size_description'], entry['due_qty'],
                           entry.get('so_qty'), entry.get('so_date'), entry.get('amount'))
                    date_conflict = bool(record.get('so_date') and entry.get('so_date')
                                         and record['so_date'] != entry['so_date'])
                    if all(key[:3]) and operational_rate(entry['rate']) is not None and not date_conflict:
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
        if basis == 'jms_so_other_wo':
            explanation = 'WO not found in JMS; SO lookup uses the existing JMS SO on another WO for display only'

        if basis == 'source_files_only':
            explanation = 'WO not found in JMS; the two uploaded reports match on SO and item for display only'

        excel_date = (excel_detail or {}).get('so_date')
        wo_date = record.get('so_date')
        token = str(ix)
        record_out = {
            'id': token, 'wo': record['wo'], 'so': record['so'], 'so_qty': record['so_qty'],
            'parent': record['parent'], 'fg_item_id': int(chosen['item_id']) if chosen else None,
            'db_so': str(chosen.get('so') or '') if chosen else '',
            'jms_customer': str(chosen.get('customer_name') or '').strip() if chosen else '',
            'excel_status': excel_status,
            'excel_detail': excel_detail,
            'excel_so': lookup_so if basis else None,
            'excel_match_basis': basis,
            'enrichment_status': enrichment_status,
            'missing_excel_fields': missing_fields,
            'so_date': excel_date or None,
            'wo_report_so_date': wo_date or None,
            'so_date_conflict': bool(excel_date and wo_date and original_so.casefold() in ('', reported_key)
                                     and excel_date != wo_date),
            'status': status, 'message': explanation,
            'options': [
                {'id': j, 'customer': line['customer'], 'delivery_date': line['delivery_date'],
                 'rate': line['rate'], 'due_qty': line['due_qty'], 'description': line['description'][:160],
                 'source_row': line.get('source_row'), 'source_sheet': line.get('source_sheet'), 'so_date': line.get('so_date') or None,
                 'so_qty': line.get('so_qty') or None, 'amount': line.get('amount') or None,
                 'original_amount': line.get('original_amount'), 'original_amount_scope': line.get('original_amount_scope'),
                 'unclassified_amount': line.get('unclassified_amount'), 'pending_line_value': line.get('pending_line_value')}
                for j, line in enumerate(details[:50])
            ],
        }
        preview.append(record_out)
        if status in ('ready', 'choose_so_line') and chosen:
            staged[token] = {'id': token, 'item_id': int(chosen['item_id']),
                             'wo_key': record['wo_key'], 'so': record['so'],
                             'qty': qty, 'options': record_out['options']}
    return preview, staged



# NMTG_SO_CSV_PREVIEW_V1
def _sales_csv_rows(raw):
    from routes.so_source_lookup import _read_sales_csv

    return _read_sales_csv(raw, source_records=True)


def _enrichment_counts(results, source):
    fields = ('so_date', 'amount', 'delivery_date')
    statuses = Counter(row['enrichment_status'] for row in results)
    matched = statuses['enriched'] + statuses['missing_fields']
    ambiguous = statuses['ambiguous']
    return {
        'matched': matched,
        'unmatched': len(results) - matched - ambiguous,
        'ambiguous': ambiguous,
        'enriched': statuses['enriched'],
        'missing_fields': statuses['missing_fields'],
        'wo_so_mismatches': sum(row['status'] == 'so_conflict'
                               or row['excel_match_basis'] == 'jms_so_other_wo' for row in results),
        'jms_so_not_in_excel': statuses['jms_so_not_in_excel'],
        'source_fields_present': {field: sum(bool(line.get(field)) for line in source) for field in fields},
    }


# NMTG_SO_IMPORT_SALES_KPI_V2
def _sales_preview_permission():
    if not session.get('user_id'):
        return jsonify(success=False, error='Login required'), 401
    if str(session.get('role') or '').strip().lower() not in ('admin', 'sales'):
        return jsonify(success=False, error='Admin or Sales role required'), 403
    return None


@bp.post('/api/dispatch-planning/so-import/preview')
def preview():
    rejection = _sales_preview_permission()
    if rejection:
        return rejection
    try:
        csv_raw = _read_file(request.files.get('wo_file'), '.csv')

        sales_part = request.files.get('sales_file')
        if not sales_part or not sales_part.filename:
            raise ValueError('Select the Sales Order file')

        sales_extension = Path(sales_part.filename).suffix.lower()

        if sales_extension not in ('.csv', '.xlsx'):
            raise ValueError('Sales Order file must be CSV or XLSX')

        sales_raw = _read_file(sales_part, sales_extension)

        rows = _wo_report_records(csv_raw)

        excel = (
            _sales_csv_rows(sales_raw)
            if sales_extension == '.csv'
            else _xlsx_rows(sales_raw)
        )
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
        for result in results:
            if result['excel_detail'] is not None:
                result['excel_detail']['source_filename'] = sales_part.filename
        for entry in staged.values():
            for option in entry['options']:
                option['source_filename'] = sales_part.filename
        enrichment = _enrichment_counts(results, excel)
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
        return jsonify(success=True, token=token, counts=count, enrichment=enrichment,
                       total_csv=len(rows), total_excel=len(excel), rows=results,
                       pilot_limit=MAX_CONFIRM, preview_only=preview_only,
                       can_confirm=_authorized()[0] and not preview_only)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except Exception:
        current_app.logger.exception('WO/SO two-file preview failed')
        return jsonify(success=False, error='Cannot preview these files. Check server logs'), 500


@bp.post('/api/dispatch-planning/so-import/confirm')
def confirm():
    rejection = _reject_if_unauthorized()
    if rejection:
        return rejection
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(success=False, error='Invalid confirmation payload'), 400
    token = str(payload.get('token') or '')
    selections = payload.get('selected')
    if not isinstance(selections, list) or not 1 <= len(selections) <= MAX_CONFIRM:
        return jsonify(success=False, error='Select 1-%s WOs per batch' % MAX_CONFIRM), 400
    try:
        path = _stage_path(token)
        if not path.exists():
            raise ValueError('Preview expired. Upload the files again')
        stage = json.loads(path.read_text(encoding='utf-8'))
        if stage.get('user_id') != str(session.get('user_id')) or time.time() - stage.get('created', 0) > PREVIEW_TTL:
            raise ValueError('Preview expired or belongs to another user')
        if stage.get('preview_only'):
            raise ValueError('Sample data is preview only.')
        selected = []
        used = set()
        for selection in selections:
            if not isinstance(selection, dict):
                raise ValueError('Invalid preview selection')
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
                from routes.dispatch_so_source_fields import operational_rate
                rate = operational_rate(detail['rate'])
                if rate is None:
                    raise ValueError('Source rate cannot be represented at transaction precision; preview again')
                dd = date.fromisoformat(detail['delivery_date'])
                cur.execute("""INSERT INTO dispatch_wo_so_allocations
                              (fg_item_id, so_no, customer_name, qty, delivery_date, unit_rate, assigned_by)
                              VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                            (fg_id, entry['so'], detail['customer'], entry['qty'], dd, rate, actor))
                source_details = ', '.join(
                    '%s: %s' % (label, detail[key])
                    for key, label in (('source_filename', 'Sales file'), ('source_sheet', 'Worksheet'),
                                       ('source_row', 'Excel row'), ('so_date', 'Excel SO Date'),
                                       ('so_qty', 'Excel SO Quantity'), ('amount', 'Excel SO Amount'),
                                       ('original_amount_scope', 'Amount scope'), ('pending_line_value', 'Pending line value'))
                    if detail.get(key)
                )
                _write_event(cur, fg_id, group, 'WO/SO Import Allocated', 'PPC',
                             'Advance WO', 'SO %s / %s Nos. / DD %s / Rate %s' % (
                                 entry['so'], entry['qty'], dd, rate), actor, remark=source_details[:1000])
                done.append({'wo': group['work_order_no'], 'so': entry['so'],
                             'qty': entry['qty'], 'customer': detail['customer'],
                             'delivery_date': dd.isoformat(), 'rate': format(rate, 'f'),
                             'so_date': detail.get('so_date'), 'amount': detail.get('amount')})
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

# NMTG_DISPATCH_ONLY_RECENT_V1 - verify saved reservations without DEV Advance Plan UI.
@bp.get('/api/dispatch-planning/so-import/recent')
def recent_allocations():
    rejection = _reject_if_unauthorized()
    if rejection:
        return rejection
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT a.id, jc.work_order_no, a.so_no, a.customer_name,
                   a.qty, a.delivery_date, a.unit_rate,
                   a.assigned_by, a.assigned_at
            FROM dispatch_wo_so_allocations a
            JOIN job_card_items ji ON ji.id = a.fg_item_id
            JOIN job_cards jc ON jc.job_card_no = ji.job_card_no
            ORDER BY a.id DESC LIMIT 50
        """)
        rows = cur.fetchall() or []
        for row in rows:
            for key in ('delivery_date', 'unit_rate', 'assigned_at'):
                row[key] = str(row[key]) if row.get(key) is not None else ''
        return jsonify(success=True, data=rows)
    finally:
        cur.close()
        conn.close()
