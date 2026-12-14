"""Exact Sales source values and the provenance used by Dispatch and Billing."""

import json
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation, localcontext


def decimal_value(raw, *, allow_negative=False):
    token = str(raw if raw is not None else '').strip().replace(',', '')
    if not token or len(token) > 96:
        return None
    try:
        value = Decimal(token)
    except InvalidOperation:
        return None
    if not value.is_finite() or abs(value.adjusted()) > 40:
        return None
    if value < 0 and not allow_negative:
        return None
    return value


def decimal_text(value):
    return format(value, 'f') if value is not None else None


def pending_value(due_qty, rate):
    if due_qty is None or rate is None:
        return None
    with localcontext() as ctx:
        ctx.prec = len(due_qty.as_tuple().digits) + len(rate.as_tuple().digits)
        return due_qty * rate


def operational_rate(raw):
    rate = decimal_value(raw)
    if rate is None or rate > Decimal('99999999999999.9999'):
        return None
    fixed = rate.quantize(Decimal('0.0001'))
    return fixed if fixed == rate else None


def sales_line(raw, row, sheet=None, ambiguous=(), *, date_1904=False):
    from routes.dispatch_so_two_file_import import _excel_date

    clean = {key: value.strip() for key, value in raw.items()}
    rate = decimal_value(clean.get('rate'))
    due = decimal_value(clean.get('due_qty'))
    original = decimal_value(clean.get('original_amount'), allow_negative=True)
    order_qty = decimal_value(clean.get('ordered_qty'))
    # A generic Amount/Amout/AMNT heading does not identify its scope.
    return {
        **clean, 'source_row': row, 'source_sheet': sheet, 'raw': raw,
        'ambiguous_fields': sorted(ambiguous),
        'due_qty': decimal_text(due) or '',
        'ordered_qty': decimal_text(order_qty),
        'rate': decimal_text(rate) or '',
        'so_date': _excel_date(clean.get('so_date'), date_1904) or None,
        'delivery_date': _excel_date(clean.get('delivery_date'), date_1904) or '',
        'original_amount': decimal_text(original),
        'unclassified_amount': decimal_text(decimal_value(clean.get('unclassified_amount'), allow_negative=True)),
        'pending_line_value': decimal_text(pending_value(due, rate)),
        'description': clean.get('description', ''),
        'size_description': clean.get('size_description', ''),
        'item_code': clean.get('item_code', ''),
    }


def preview_detail(lines):
    fields = ('customer', 'delivery_date', 'rate', 'due_qty', 'ordered_qty',
              'so_date', 'original_amount', 'original_amount_scope', 'unclassified_amount', 'pending_line_value')
    numeric = {'rate', 'due_qty', 'ordered_qty', 'original_amount', 'unclassified_amount', 'pending_line_value'}
    values = {
        key: {decimal_value(line.get(key), allow_negative=True) if key in numeric else line.get(key)
              for line in lines}
        for key in fields
    }
    first = lines[0]
    detail = {
        key: first.get(key) if len(options) == 1 else None for key, options in values.items()
    }
    conflicts = sorted({key for key, options in values.items() if len(options) > 1}
                       | {key for line in lines for key in line.get('ambiguous_fields', ())})
    detail.update(
        source_rows=[{'row': line.get('source_row'), 'sheet': line.get('source_sheet')} for line in lines],
        item_code=first.get('item_code'), description=first.get('description'),
        conflicts=conflicts, line_count=len(lines),
        rate_billing_supported=operational_rate(detail['rate']) is not None,
    )
    if conflicts or len(lines) > 1:
        return 'review', detail
    complete = all(detail.get(key) for key in ('customer', 'delivery_date', 'rate'))
    return ('matched' if complete else 'incomplete'), detail


def _norm(value):
    return ' '.join(str(value or '').strip().upper().split())


def _decode(line):
    raw = line.get('source_values')
    return json.loads(raw) if isinstance(raw, (str, bytes)) else raw or {}


_CUSTOMER_CODE = re.compile(r'^([A-Z][0-9]{4,})\s*-\s*(.+)$')


def _customer_matches(source, customer, *, codes_for_name, order_customers):
    source = _norm(source)
    if source == customer:
        return True
    # A bare name may stand for a unique ERP code only when both the master
    # and this exact SO/item mapping corroborate it. Never reconcile two
    # different explicit codes or non-customer names via a guessed alias.
    coded = _CUSTOMER_CODE.fullmatch(source)
    return bool(coded and coded[2] == customer
                and codes_for_name.get(customer) == {coded[1]}
                and order_customers == {source})


def sales_contexts(cur, rows):
    """Resolve the newest relevant SO/item batch without crossing ambiguous FG identities."""
    from routes.so_source_lookup import HISTORICAL_BATCH_PREFIX, _product

    requests = {(_norm(row.get('so_no')), _norm(row.get('parent_code')), _norm(row.get('customer_name')))
                for row in rows}
    requests = {identity for identity in requests if all(identity)}
    found = {}
    names = sorted({name for _, _, name in requests if not _CUSTOMER_CODE.fullmatch(name)})
    codes_for_name = defaultdict(set)
    for offset in range(0, len(names), 150):
        subset = names[offset:offset + 150]
        marks = ','.join(['%s'] * len(subset))
        cur.execute(f"""
            SELECT customer_name,customer_code FROM customer_master
            WHERE UPPER(TRIM(customer_name)) IN ({marks})
        """, tuple(subset))
        for customer in cur.fetchall():
            codes_for_name[_norm(customer['customer_name'])].add(_norm(customer['customer_code']))
    orders = sorted({so for so, _, _ in requests})
    filters = defaultdict(set)
    for so, fg, customer in requests:
        filters[so].add((fg, customer))
    for offset in range(0, len(orders), 150):
        subset = orders[offset:offset + 150]
        marks = ','.join(['%s'] * len(subset))
        cur.execute(f"""
            SELECT DISTINCT UPPER(TRIM(jc.so_no)) AS so, i.item_code, i.item_description, i.size
            FROM job_cards jc
            JOIN items i ON i.item_code=jc.parent_code
            JOIN job_card_items ji ON ji.job_card_no=jc.job_card_no AND COALESCE(ji.is_deleted,0)=0
            WHERE UPPER(TRIM(jc.so_no)) IN ({marks})
        """, tuple(subset))
        products = defaultdict(set)
        for item in cur.fetchall():
            product = _product(item['item_description'], item['size'])
            if all(product):
                products[(_norm(item['so']), product)].add(_norm(item['item_code']))

        cur.execute(f"""
            SELECT l.batch_id, l.source_row, l.so_no, l.item_code, l.customer_name,
                   l.unit_rate, l.due_qty, l.so_date, l.delivery_date, l.family_key,
                   l.model_key, l.size_key, l.source_values, b.original_name
            FROM dispatch_so_source_lines l
            JOIN dispatch_so_source_batches b ON b.id=l.batch_id
            WHERE UPPER(TRIM(l.so_no)) IN ({marks})
            ORDER BY l.batch_id DESC, l.id ASC
        """, tuple(subset))
        sales_lines = cur.fetchall()
        source_orders = {_norm(line['so_no']) for line in sales_lines}
        order_customers = defaultdict(set)
        mapped_products = defaultdict(set)
        mapped_item_products = defaultdict(set)
        if sales_lines:
            cur.execute(f"""
                SELECT so_no,parent_code,customer_name,parent_item_desc,size
                FROM so_mapping_master
                WHERE UPPER(TRIM(so_no)) IN ({marks})
            """, tuple(subset))
            for mapping in cur.fetchall():
                so, fg, customer = (_norm(mapping[field]) for field in ('so_no','parent_code','customer_name'))
                if not all((so, fg, customer)):
                    continue
                order_customers[(so, fg)].add(customer)
                product = _product(mapping['parent_item_desc'], mapping['size'])
                if all(product):
                    mapped_products[(so, customer, product)].add(fg)
                    mapped_item_products[(so, customer, fg)].add(product)

        candidates = defaultdict(list)
        for line in sales_lines:
            so = _norm(line['so_no'])
            code = _norm(line['item_code'])
            source_customer = _norm(line['customer_name'])
            product = tuple(line[k] for k in ('family_key', 'model_key', 'size_key'))
            inferred = products[(so, product)] if not code and all(product) else set()
            mapped = mapped_products[(so, source_customer, product)] if not code and all(product) else set()
            for fg, customer in filters[so]:
                if code == fg or fg in inferred:
                    # Explicit item codes always take priority. A catalog
                    # product remains ambiguous if it resolves to multiple FGs.
                    method = 'SO and FG item code' if code else 'SO and catalog model/size'
                    unique = code == fg or inferred == {fg}
                elif (not inferred and mapped == {fg}
                      and order_customers[(so, fg)] == {source_customer}
                      and mapped_item_products[(so, source_customer, fg)] == {product}
                      and _customer_matches(source_customer, customer,
                                            codes_for_name=codes_for_name,
                                            order_customers=order_customers[(so, fg)])):
                    method = 'SO mapping, customer and model/size'
                    unique = True
                else:
                    continue
                evidence = dict(_decode(line), rate_match_method=method)
                candidates[(so, fg, customer)].append((line, evidence, unique))
        for identity, lines in candidates.items():
            so, fg, customer = identity
            lines.sort(key=lambda entry: entry[0]['original_name'].startswith(HISTORICAL_BATCH_PREFIX))
            found[identity] = _summarize(
                lines, customer,
                customer_matches=lambda source: _customer_matches(
                    source, customer, codes_for_name=codes_for_name,
                    order_customers=order_customers[(so, fg)]
                )
            )
        for so in subset:
            for fg, customer in filters[so]:
                found.setdefault((so, fg, customer), {
                    'rate_resolution': 'No unambiguous Sales item match' if so in source_orders
                    else 'SO is absent from uploaded Sales sources',
                })
    return found


def _summarize(lines, customer, customer_matches=None):
    if customer_matches is None:
        customer_matches = lambda value: _norm(value) == customer
    first = lines[0][0]
    latest = [entry for entry in lines if entry[0]['batch_id'] == first['batch_id']]
    conflicts = set()

    def get(entry, field):
        line, data, _ = entry
        if field == 'rate':
            return decimal_value(data['rate'] if 'rate' in data else line['unit_rate'])
        if field in ('original_amount', 'unclassified_amount', 'ordered_qty', 'pending_line_value'):
            if field == 'pending_line_value' and 'pending_line_value' not in data:
                return pending_value(decimal_value(line['due_qty']), decimal_value(line['unit_rate']))
            return decimal_value(data.get(field), allow_negative=True)
        if (field == 'delivery_date' and line['original_name'].lower().endswith('.csv')
                and 'raw' in data and 'so_date' not in data['raw']):
            # Earlier CSV parser used the SO Date payload as Delivery Date.
            return None
        value = line.get(field)
        return value.isoformat() if value is not None else None

    if any(not unique or not customer_matches(line['customer_name']) for line, _, unique in latest):
        conflicts.add('item or customer')
    fields = {}
    for key in ('rate', 'so_date', 'delivery_date', 'original_amount', 'unclassified_amount', 'ordered_qty', 'pending_line_value'):
        current = {get(entry, key) for entry in latest}
        prior = {get(entry, key) for entry in lines if entry not in latest
                 and entry[2] and customer_matches(entry[0]['customer_name'])}
        prior.discard(None)
        # A pending balance can change with fulfillment. Keep it scoped to one current line.
        if key == 'pending_line_value':
            if len(latest) != 1:
                conflicts.add(key)
        elif key == 'so_date':
            current = (current | prior) - {None}
            if len(current) > 1:
                conflicts.add(key)
        elif key == 'delivery_date':
            if len(current) > 1:
                conflicts.add(key)
        elif len(current | prior) > 1 or (None in current and prior):
            conflicts.add(key)
        if any(key in data.get('ambiguous_fields', ()) for _, data, _ in latest):
            conflicts.add(key)
        fields[key] = next(iter(current)) if len(current) == 1 else None

    if len(latest) > 1 and fields['ordered_qty'] is not None:
        conflicts.add('ordered_qty')
    amount_scopes = {data.get('original_amount_scope') for _, data, _ in latest}
    if len(amount_scopes) > 1:
        conflicts.add('original_amount')
    original_scope = next(iter(amount_scopes)) if fields['original_amount'] is not None and 'original_amount' not in conflicts else None
    if 'item or customer' in conflicts:
        original_scope = None
        fields = dict.fromkeys(fields)
    for key in conflicts.intersection(fields):
        fields[key] = None
    fields['pending_line_value'] = (
        pending_value(decimal_value(latest[0][1].get('due_qty', latest[0][0]['due_qty'])), fields['rate'])
        if len(latest) == 1 and 'pending_line_value' not in conflicts else None
    )
    billable_rate = operational_rate(fields['rate'])
    if 'item or customer' in conflicts:
        rate_resolution = 'Sales item or customer identity is ambiguous'
    elif 'rate' in conflicts:
        rate_resolution = 'Verified Sales source lines disagree on unit rate'
    elif fields['rate'] is None:
        rate_resolution = 'Matched Sales source has no valid unit rate'
    elif billable_rate is None:
        rate_resolution = 'Source rate exceeds billing precision'
    else:
        rate_resolution = 'Verified unit rate'
    return {
        **{key: decimal_text(value) if isinstance(value, Decimal) else value for key, value in fields.items()},
        'billable_rate': billable_rate,
        'rate_resolution': rate_resolution,
        'original_amount_scope': original_scope,
        'wo_date_sources': [data['wo_source'] for _, data, _ in latest if data.get('wo_source')],
        'so_date_sources': sorted({data['so_date_source'] for _, data, _ in latest if data.get('so_date_source')}),
        'source_filename': first['original_name'],
        'batch_id': first['batch_id'],
        'source_rows': [dict(row=line['source_row'], sheet=data.get('source_sheet'),
                             match_method=data.get('rate_match_method'))
                        for line, data, _ in latest],
        'conflicts': sorted(conflicts),
    }


def context_key(row):
    return tuple(_norm(row.get(field)) for field in ('so_no', 'parent_code', 'customer_name'))

def verified_wo_evidence(cur, keys):
    """Read exact WO/SO/FG evidence; verify quantity independently of its date."""
    from routes.dispatch_so_two_file_import import _db_groups, _wo_key

    if not keys:
        return {}, {}
    marks = ','.join(['(%s,%s)'] * len(keys))
    params = tuple(v for key in sorted(keys) for v in key)
    cur.execute(f"""
        SELECT so_no,item_code,work_order_no,so_date,so_qty,wo_qty
        FROM dispatch_wo_so_source_lines
        WHERE (UPPER(TRIM(so_no)),UPPER(TRIM(item_code))) IN ({marks})
          AND source_values IS NOT NULL
    """, params)
    source_rows = cur.fetchall()
    if not source_rows:
        return {}, {}
    groups = _db_groups(cur)
    cur.execute(f"""
        SELECT jc.so_no,jc.parent_code,jc.work_order_no,jc.child_code,ji.job_card_qty
        FROM job_cards jc
        JOIN job_card_items ji ON ji.job_card_no=jc.job_card_no AND COALESCE(ji.is_deleted,0)=0
        WHERE (UPPER(TRIM(jc.so_no)),UPPER(TRIM(jc.parent_code))) IN ({marks})
    """, params)
    plans = defaultdict(lambda: defaultdict(int))
    invalid = set()
    for row in cur.fetchall():
        scope = (_norm(row['so_no']),_norm(row['parent_code']),_wo_key(row['work_order_no']))
        if not scope[2] or not row['child_code'] or not row['job_card_qty'] or row['job_card_qty'] < 0:
            invalid.add(scope)
        else:
            plans[scope][_norm(row['child_code'])] += row['job_card_qty']
    quantities = defaultdict(set)
    dates = defaultdict(set)
    for row in source_rows:
        so,fg,wo = (_norm(row['so_no']),_norm(row['item_code']),_wo_key(row['work_order_no']))
        scope = (so,fg,wo)
        matches = groups.get(wo, [])
        if (len(matches) != 1 or _norm(matches[0]['so']) != so
                or _norm(matches[0]['parent_code']) != fg):
            continue
        if row['so_date'] is not None:
            dates[scope].add(str(row['so_date']))
        if (scope not in invalid and plans[scope] and row['so_qty'] is not None
                and row['wo_qty'] == min(plans[scope].values())):
            quantities[(so,fg)].add(row['so_qty'])
    return quantities, dates


def with_verified_wo_date(source, row, dates, saved_date=None, saved_conflict=False):
    from routes.dispatch_so_two_file_import import _wo_key

    scope = (*context_key(row)[:2], _wo_key(row.get('work_order_no')))
    candidates = set(dates.get(scope, ()))
    conflicts = set(source.get('conflicts', ()))
    if source.get('so_date'):
        candidates.add(source['so_date'])
    if saved_date:
        candidates.add(str(saved_date)[:10])
    if saved_conflict or len(candidates) > 1:
        conflicts.add('so_date')
    source = dict(source, conflicts=sorted(conflicts))
    source['so_date'] = next(iter(candidates)) if candidates and 'so_date' not in conflicts else None
    if dates.get(scope) and source['so_date']:
        source['so_date_sources'] = sorted(set(source.get('so_date_sources', ())) | {'Verified WO report'})
    return source
