"""Transactional transfers and cancellations of Dispatch WO/SO reservations."""

import hashlib
import hmac
import json
import secrets
from contextlib import contextmanager
from uuid import UUID

from flask import Blueprint, current_app, jsonify, request, session

from db import get_connection


bp = Blueprint('assigned_so', __name__, url_prefix='/api/dispatch-planning')
PAGE = 'dispatch_planning'
FIELD = 'assigned_so'
UPLOAD_LOCK = 'jms:dispatch-so-source-upload'
JOB_CARD_LINK = 'The SO is linked on the Job Cards. Effective WO allocation is unavailable.'
NATIVE_DESTINATION_BLOCK = 'The destination SO already has a native Job Card allocation for this FG. Reconcile its WO balance before transferring.'
BILLING_BLOCK = 'Billing already exists for this WO/FG. Assignment changes are blocked.'
DISPATCH_BLOCK = 'Actual or historical dispatch exists for this WO/FG. Assignment changes are blocked.'
ADVANCE_BLOCK = 'This FG has a separate active Advance Plan reservation. Reconcile it first.'


class AssignmentError(ValueError):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def permissions(cur):
    allowed = bool(session.get('user_id')) and assigned_role()
    return allowed, allowed


def assigned_role():
    return str(session.get('role') or '').strip().lower() in {'admin', 'sales'}


def annotate_actions(cur, records, can_edit, fg_quantities=None, releases=None):
    """Describe the assignment model and known restrictions for the table."""
    candidates = [row for row in records if row['allocation_kind'] == 'Existing SO' or row['so_allocations']]
    protected = {}
    if can_edit:
        ids = [row['item_id'] for row in candidates if row['allocation_kind'] != 'Existing SO']
        for offset in range(0,len(ids),200):
            batch = ids[offset:offset+200]
            marks = ','.join(['%s']*len(batch))
            cur.execute(f'''
                SELECT canonical.id,
                    MAX(COALESCE(dp.sales_status='Done',0) OR EXISTS (
                        SELECT 1 FROM dispatch_so_billing_entries b
                        WHERE b.billed_qty>0 AND (b.fg_item_id=component.id OR
                           (UPPER(TRIM(b.work_order_no))=UPPER(TRIM(identity_card.work_order_no))
                            AND UPPER(TRIM(b.fg_item_code))=UPPER(TRIM(identity_card.parent_code))))
                    )) AS billed,
                    MAX(COALESCE(dp.is_dispatched,0)=1 OR dp.actual_dispatch_date IS NOT NULL OR EXISTS (
                        SELECT 1 FROM dispatch_fg_qty_movements m
                        WHERE m.job_card_item_id=component.id AND m.to_department='Dispatch'
                          AND m.source_type='FG_ACTUAL_DISPATCH' AND m.qty_moved>0)
                    ) AS dispatched,
                    MAX(EXISTS (SELECT 1 FROM advance_plan_so_allocations a
                                WHERE a.job_card_item_id=component.id AND a.status='active')) AS advance_reserved,
                    MAX(EXISTS (SELECT 1 FROM dispatch_wo_so_allocations a
                                WHERE a.fg_item_id=component.id)) AS explicit_reserved
                FROM job_card_items canonical
                JOIN job_cards identity_card ON identity_card.job_card_no=canonical.job_card_no
                JOIN job_cards jc ON jc.so_no <=> identity_card.so_no
                    AND jc.work_order_no <=> identity_card.work_order_no
                    AND jc.customer_name <=> identity_card.customer_name
                    AND jc.parent_code <=> identity_card.parent_code
                    AND jc.assembly_name <=> identity_card.assembly_name
                JOIN job_card_items component ON component.job_card_no=jc.job_card_no AND COALESCE(component.is_deleted,0)=0
                LEFT JOIN dispatch_planning_approvals dp ON dp.job_card_item_id=component.id
                WHERE canonical.id IN ({marks}) GROUP BY canonical.id
            ''',tuple(batch))
            protected.update((row['id'],row) for row in cur.fetchall())

    for row in candidates:
        native = row['allocation_kind'] == 'Existing SO'
        model = 'job_card_link' if native else 'dispatch_allocation'
        status = protected.get(row['item_id'],{})
        if not can_edit:
            reason = 'You do not have permission to edit or cancel SO assignments.'
        elif native:
            reason = ''
        elif status.get('billed'):
            reason = BILLING_BLOCK
        elif status.get('dispatched') or row.get('historical_dispatched_qty'):
            reason = DISPATCH_BLOCK
        elif status.get('advance_reserved'):
            reason = ADVANCE_BLOCK
        else:
            reason = row.get('allocation_error') or ''
        actions = {'model': model, 'disabled_reason': reason}
        if native:
            actions['cancel_disabled_reason'] = reason
        row['assignment_actions'] = actions
    return 0.0, 0.0


def _authorize(cur, write=False):
    if not session.get('user_id'):
        raise AssignmentError('Login required.', 401)
    view, edit = permissions(cur)
    if not (edit if write else view):
        raise AssignmentError('Assigned SO permission required.', 403)
    if write:
        origin = request.headers.get('Origin')
        expected = session.get('assigned_so_csrf', '')
        received = request.headers.get('X-CSRF-Token', '')
        if (not expected or not hmac.compare_digest(expected, received)
                or (origin and origin.rstrip('/') != request.host_url.rstrip('/'))
                or request.headers.get('Sec-Fetch-Site') == 'cross-site'):
            raise AssignmentError('Invalid assignment security token. Reopen the drawer.', 403)
    return edit


@contextmanager
def _connection():
    with get_connection() as conn:
        conn.start_transaction(isolation_level='READ COMMITTED')
        try:
            with conn.cursor(dictionary=True) as cur:
                yield conn, cur
        finally:
            conn.rollback()


def _text(value):
    return str(value if value is not None else '').strip()


def _key(value):
    return ' '.join(_text(value).upper().split())


def _json(value):
    return json.dumps(value, default=str, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def _load(value):
    return json.loads(value) if isinstance(value, (str, bytes)) else value


def _hash(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _positive(value, label, maximum=2**63-1):
    text = _text(value)
    if not text.isascii() or not text.isdecimal() or len(text)>19 or not 0<int(text)<=maximum:
        raise AssignmentError(f'Enter a valid positive whole number for {label}.', 400)
    return int(text)


def _component_ids(cur, group, write):
    fields = ('so_no','work_order_no','customer_name','parent_code','assembly_name')
    cur.execute('''
        SELECT ji.id FROM job_card_items ji JOIN job_cards jc ON jc.job_card_no=ji.job_card_no
        WHERE jc.so_no <=> %s AND jc.work_order_no <=> %s AND jc.customer_name <=> %s
          AND jc.parent_code <=> %s AND jc.assembly_name <=> %s AND COALESCE(ji.is_deleted,0)=0
        ORDER BY ji.id
    ''' + (' FOR UPDATE' if write else ''), tuple(group[field] for field in fields))
    return [row['id'] for row in cur.fetchall()]


def _read_current(cur, allocation_id, lock=False):
    from routes.dispatch_fg_traceability import _fg_identity
    from routes.dispatch_native_so import advance_capacity
    from routes.dispatch_so_two_file_import import _wo_key

    cur.execute('SELECT fg_item_id FROM dispatch_wo_so_allocations WHERE id=%s', (allocation_id,))
    ref = cur.fetchone()
    if not ref:
        raise AssignmentError('Assignment is inactive or changed. Check assignment history.', 404)
    item = ref['fg_item_id']
    if lock:
        # Use the same canonical item lock as Assign SO and physical operations.
        cur.execute('SELECT id FROM job_card_items WHERE id=%s FOR UPDATE', (item,))
        cur.fetchone()
    group = _fg_identity(cur, item)
    ids = _component_ids(cur, group, lock)
    if not ids or ids[0] != item:
        raise AssignmentError('The canonical FG changed. Refresh the assignment.')
    if not _text(group['assembly_name']):
        raise AssignmentError('This WO has no eligible FG identity.')
    cur.execute('''
        SELECT id,fg_item_id,source_line_id,so_no,customer_name,qty,delivery_date,unit_rate,assigned_by,assigned_at
        FROM dispatch_wo_so_allocations WHERE fg_item_id=%s ORDER BY id
    ''' + (' FOR UPDATE' if lock else ''), (item,))
    allocations = cur.fetchall()
    allocation = next((a for a in allocations if a['id']==allocation_id), None)
    if allocation is None:
        raise AssignmentError('Assignment changed. Refresh the assignment.')
    allocation_ids = tuple(a['id'] for a in allocations)
    link_marks = ','.join(['%s']*len(allocation_ids))
    cur.execute(f'''SELECT allocation_id,source_line_id,qty FROM dispatch_so_source_allocations
                    WHERE allocation_id IN ({link_marks}) ORDER BY allocation_id'''
                + (' FOR UPDATE' if lock else ''), allocation_ids)
    links = {row['allocation_id']:row for row in cur.fetchall()}
    link = links.get(allocation_id)
    source_id = allocation['source_line_id'] or (link or {}).get('source_line_id')
    source_consistent = not link or (
        link['qty']==allocation['qty'] and allocation['source_line_id'] in (None,link['source_line_id'])
    )
    cur.execute('SELECT MAX(id) AS revision FROM dispatch_so_assignment_changes WHERE allocation_id=%s', (allocation_id,))
    version = _hash([allocation, link, cur.fetchone()['revision']])
    cur.execute('SELECT item_description,size FROM items WHERE item_code=%s', (group['parent_code'],))
    product = cur.fetchone() or {}

    marks = ','.join(['%s']*len(ids))
    cur.execute(f'''
        SELECT COALESCE(MAX(sales_status='Done'),0) AS legacy,
               COALESCE(MAX(is_dispatched=1 OR actual_dispatch_date IS NOT NULL),0) AS dispatched
        FROM dispatch_planning_approvals WHERE job_card_item_id IN ({marks})
    ''', tuple(ids))
    approval = cur.fetchone()
    cur.execute(f'''
        SELECT COALESCE(SUM(billed_qty),0) AS qty FROM dispatch_so_billing_entries
        WHERE fg_item_id IN ({marks})
           OR (UPPER(TRIM(work_order_no))=%s AND UPPER(TRIM(fg_item_code))=%s)
    ''', (*ids,_key(group['work_order_no']),_key(group['parent_code'])))
    billed = int(cur.fetchone()['qty'])
    cur.execute(f'''
        SELECT COALESCE(SUM(qty_moved),0) AS qty FROM dispatch_fg_qty_movements
        WHERE job_card_item_id IN ({marks}) AND to_department='Dispatch'
          AND source_type='FG_ACTUAL_DISPATCH'
    ''', tuple(ids))
    dispatched = int(cur.fetchone()['qty'])
    cur.execute('''
        SELECT dispatched_qty FROM dispatch_wo_historical_qty WHERE normalized_wo=%s
    ''', (_wo_key(group['work_order_no']),))
    historical = (cur.fetchone() or {}).get('dispatched_qty') or 0
    cur.execute(f'''
        SELECT 1 FROM advance_plan_so_allocations
        WHERE job_card_item_id IN ({marks}) AND status='active' LIMIT 1
    ''', tuple(ids))
    separate_reservation = bool(cur.fetchone())
    reasons = []
    if billed or approval['legacy']:
        reasons.append(BILLING_BLOCK)
    if dispatched or historical or approval['dispatched']:
        reasons.append(DISPATCH_BLOCK)
    if separate_reservation:
        reasons.append(ADVANCE_BLOCK)
    if not source_consistent:
        reasons.append('The current source reservation does not agree with this allocation.')
    try:
        capacity = advance_capacity(cur,item,group)
    except ValueError as exc:
        reasons.append(str(exc))
        capacity = None
    assigned = sum(a['qty'] for a in allocations)
    free = capacity-assigned if capacity is not None else None
    if free is not None and free<0:
        reasons.append('Existing assignments exceed WO capacity. Reconcile before making changes.')
    if source_id is not None:
        cur.execute('SELECT so_no,customer_name,item_code FROM dispatch_so_source_lines WHERE id=%s', (source_id,))
        stored = cur.fetchone()
        if not stored:
            reasons.append('The original source line is unavailable. Reconcile before making changes.')
        elif (_key(stored['so_no'])!=_key(allocation['so_no'])
              or _key(stored['customer_name'])!=_key(allocation['customer_name'])
              or (_key(stored['item_code']) and _key(stored['item_code'])!=_key(group['parent_code']))):
            reasons.append('The original source line conflicts with the saved assignment. Reconcile it first.')
    allocation['original_qty'] = _original_qty(cur, allocation['so_no'], allocation['customer_name'], group['parent_code'])
    return dict(allocation=allocation, group=group, ids=ids, allocations=allocations, source_id=source_id,
                link=link, links=links, version=version, product=product, reasons=reasons,
                free=free, capacity=capacity, assigned=assigned,
                billed_qty=None if approval['legacy'] and not billed else billed,
                dispatched_qty=dispatched or (None if approval['dispatched'] and not historical else 0),
                historical_dispatched_qty=historical)


def _public(row):
    return {key:value for key,value in row.items() if key != 'unit_rate'}


def _details(state, edit):
    allocation = state['allocation']
    return dict(
        assignment=_public(allocation), work_order_no=state['group']['work_order_no'],
        fg_code=state['group']['parent_code'], description=state['product'].get('item_description') or state['group']['assembly_name'],
        size=state['product'].get('size'), source_line_id=state['source_id'],
        billed_qty=state['billed_qty'], dispatched_qty=state['dispatched_qty'],
        historical_dispatched_qty=state['historical_dispatched_qty'],
        available=state['free'],
        editable_quantity=(state['free']+allocation['qty']) if state['free'] is not None else None,
        remaining_assigned=state['assigned']-allocation['qty'],
        return_to_advance=allocation['qty'] if not state['reasons'] else 0,
        original_source_release=allocation['qty'] if state['source_id'] and not state['reasons'] else 0,
        version=state['version'], can_edit=edit, eligible=not state['reasons'], restrictions=state['reasons'])


def _product_identity(state):
    from routes.so_source_lookup import _product
    product = state['product']
    return _product(product.get('item_description'), product.get('size'))


def _uncoded_allowed(cur, state, product):
    from routes.so_source_lookup import _product
    if not all(product):
        return False
    cur.execute("SELECT item_code,item_description,size FROM items WHERE size IS NOT NULL AND item_description IS NOT NULL")
    codes = {_key(row['item_code']) for row in cur.fetchall()
             if _product(row['item_description'],row['size']) == product}
    return codes == {_key(state['group']['parent_code'])}


def _matching_item(line, state, product, uncoded):
    source_product = tuple(line[field] for field in ('family_key','model_key','size_key'))
    code = _key(line['item_code'])
    if code:
        return code == _key(state['group']['parent_code']) and (
            not all(product) or not all(source_product) or product == source_product
        )
    return uncoded and all(product) and product == source_product


def _original_qty(cur, so, customer, item):
    # Existing Sales report quantity is independent of the Sales Due report's due_qty.
    cur.execute('''
        SELECT DISTINCT so_report_qty FROM job_cards
        WHERE so_no=%s AND customer_name=%s AND parent_code=%s AND so_report_qty IS NOT NULL
    ''',(so,customer,item))
    quantities = [row['so_report_qty'] for row in cur.fetchall()]
    return quantities[0] if len(quantities)==1 else None


def _source_balances(cur, lines, state):
    if not lines:
        return {}
    ids = list({line['id'] for line in lines})
    marks = ','.join(['%s']*len(ids))
    cur.execute(f'''
        SELECT a.id,a.qty,a.source_line_id AS direct,s.source_line_id AS linked,s.qty AS linked_qty
        FROM dispatch_wo_so_allocations a
        LEFT JOIN dispatch_so_source_allocations s ON s.allocation_id=a.id
        WHERE a.source_line_id IN ({marks}) OR s.source_line_id IN ({marks})
    ''', (*ids,*ids))
    used = dict.fromkeys(ids,0)
    conflicted = set()
    for row in cur.fetchall():
        direct, linked = row['direct'], row['linked']
        if (direct and linked and direct!=linked) or (linked and row['linked_qty']!=row['qty']):
            conflicted.update([direct,linked])
        if row['id'] != state['allocation']['id'] and (effective := direct or linked) in used:
            used[effective] += row['qty']
    return {line['id']:None if line['id'] in conflicted else max(0,line['due_qty']-used[line['id']])
            for line in lines}


def _latest_batch(cur):
    from routes.so_source_lookup import _latest_batch as current_source
    return (current_source(cur) or {}).get('id')


def require_unlinked_target(cur,so):
    batch = _latest_batch(cur)
    if batch is None:
        return
    cur.execute('SELECT 1 FROM dispatch_so_source_lines WHERE batch_id=%s AND so_no=%s LIMIT 1',
                (batch,so))
    if cur.fetchone():
        raise AssignmentError('This SO has an active source. Reserve it through the verified Sales line.')


def _native_destination(cur, line, state):
    cur.execute('''
        SELECT 1 FROM job_cards jc
        JOIN job_card_items ji ON ji.job_card_no=jc.job_card_no AND COALESCE(ji.is_deleted,0)=0
        WHERE jc.so_no=%s AND jc.parent_code=%s
          AND NULLIF(TRIM(jc.work_order_no),'') IS NOT NULL
          AND NULLIF(TRIM(jc.assembly_name),'') IS NOT NULL
        LIMIT 1
    ''', (_text(line['so_no']), _text(state['group']['parent_code'])))
    return bool(cur.fetchone())


def _unresolved_reservation(cur, line, state):
    cur.execute('''
        SELECT 1 FROM dispatch_wo_so_allocations a
        JOIN job_card_items ji ON ji.id=a.fg_item_id JOIN job_cards jc ON jc.job_card_no=ji.job_card_no
        LEFT JOIN dispatch_so_source_allocations l ON l.allocation_id=a.id
        LEFT JOIN dispatch_so_source_lines src ON src.id=COALESCE(a.source_line_id,l.source_line_id)
        WHERE UPPER(TRIM(a.so_no))=%s AND UPPER(TRIM(jc.parent_code))=%s AND a.id<>%s
          AND (src.batch_id IS NULL OR src.batch_id<>%s)
        UNION ALL
        SELECT 1 FROM advance_plan_so_allocations a
        JOIN job_card_items ji ON ji.id=a.job_card_item_id JOIN job_cards jc ON jc.job_card_no=ji.job_card_no
        WHERE UPPER(TRIM(a.so_no))=%s AND UPPER(TRIM(jc.parent_code))=%s AND a.status='active'
        LIMIT 1
    ''', (_key(line['so_no']),_key(state['group']['parent_code']),state['allocation']['id'],
          line['batch_id'],_key(line['so_no']),_key(state['group']['parent_code'])))
    return bool(cur.fetchone())


def _destination_allocation(state, line):
    matches = []
    for row in state['allocations']:
        if row['id'] == state['allocation']['id'] or _key(row['so_no']) != _key(line['so_no']):
            continue
        link = state['links'].get(row['id'])
        if (row['source_line_id'] != line['id'] or _key(row['customer_name']) != _key(line['customer_name'])
                or not link or link['source_line_id'] != line['id'] or link['qty'] != row['qty']):
            return None, False
        matches.append(row)
    return (matches[0] if len(matches)==1 else None),len(matches)<=1


def _destination_version(state, line, balance, existing):
    return _hash([state['version'], line['id'], line['due_qty'], balance, existing])


def _destination(cur, state, payload, lock=False):
    line_id = _positive(payload.get('destination_id'), 'destination source line')
    qty = _positive(payload.get('qty'), 'quantity to transfer', 2147483647)
    customer = _text(payload.get('customer'))
    required_ids = sorted({line_id, *([state['source_id']] if state['source_id'] else [])})
    marks = ','.join(['%s']*len(required_ids))
    cur.execute(f"""
        SELECT id,batch_id,so_no,customer_name,item_code,due_qty,delivery_date,unit_rate,
               family_key,model_key,size_key,source_row
        FROM dispatch_so_source_lines WHERE id IN ({marks}) ORDER BY id
    """ + (' FOR UPDATE' if lock else ''), tuple(required_ids))
    line = next((row for row in cur.fetchall() if row['id']==line_id), None)
    if not line or line['batch_id']!=_latest_batch(cur):
        raise AssignmentError('The Sales source changed. Choose a line from the current batch.')
    cur.execute('SELECT DISTINCT customer_name FROM dispatch_so_source_lines WHERE batch_id=%s AND so_no=%s',
                (line['batch_id'],line['so_no']))
    customers = {_key(row['customer_name']) for row in cur.fetchall()}
    genuine_customer = customers=={_key(customer)} and bool(customer) and customer==_text(line['customer_name'])
    product = _product_identity(state)
    compatible = _matching_item(line,state,product,not line['item_code'] and _uncoded_allowed(cur,state,product))
    balance = _source_balances(cur,[line],state)[line_id]
    existing, consistent = _destination_allocation(state,line)
    unresolved = _unresolved_reservation(cur,line,state)
    native_destination = _native_destination(cur, line, state)
    current = state['allocation']
    verified = line['delivery_date'] is not None and line['unit_rate'] is not None
    checks = [
        (genuine_customer,'Destination SO belongs to the selected customer.','Destination SO does not uniquely belong to the selected customer.'),
        (compatible,'FG item is compatible.','Destination FG item does not match this WO.'),
        (qty<=current['qty'],f"Source allocation has {current['qty']} Nos. available.",f"Quantity to transfer exceeds the source allocation of {current['qty']} Nos."),
        (balance is not None and qty<=balance,f'Destination remaining quantity: {balance}.','Destination SO remaining balance is insufficient or its source link is inconsistent.'),
        (consistent and not unresolved and _key(current['so_no'])!=_key(line['so_no']),
         'No conflicting allocation.','Select another SO with an unambiguous source reservation. Reconcile unresolved manual or older-batch reservations first.'),
        (not native_destination,'No native Job Card allocation conflicts with this transfer.',NATIVE_DESTINATION_BLOCK),
        (verified,'Destination date and rate are verified.','Destination date or rate is unavailable.'),
        (not state['reasons'],'No billing or Actual Dispatch restriction.',' '.join(state['reasons'])),
    ]
    version = _destination_version(state,line,balance,existing)
    return line,qty,balance,existing,version,[dict(ok=bool(ok),message=yes if ok else no) for ok,yes,no in checks]


def _transfer_preview(state, qty, line, existing, balance):
    assigned = existing['qty'] if existing else 0
    return dict(source_before=state['allocation']['qty'], source_after=state['allocation']['qty']-qty,
                destination_so=line['so_no'], destination_customer=line['customer_name'],
                destination_before=assigned,destination_after=assigned+qty,
                wo_before=state['assigned'],wo_after=state['assigned'],destination_remaining=balance-qty)


def _reject(exc):
    if isinstance(exc, AssignmentError):
        return jsonify(success=False,error=str(exc)),exc.status
    if isinstance(exc, ValueError):
        return jsonify(success=False,error=str(exc)),409
    current_app.logger.exception('Assigned SO workflow failed')
    return jsonify(success=False,error='Assignment operation failed. No change was committed.'),500


@bp.get('/so-allocations/<int:allocation_id>/assignment')
def assigned_details(allocation_id):
    try:
        with _connection() as (_,cur):
            edit = _authorize(cur)
            result = _details(_read_current(cur,allocation_id),edit)
            if edit:
                result['csrf'] = session.setdefault('assigned_so_csrf',secrets.token_urlsafe(32))
            return jsonify(success=True,**result)
    except Exception as exc:
        return _reject(exc)


@bp.get('/so-allocations/<int:allocation_id>/destinations')
def destinations(allocation_id):
    try:
        with _connection() as (_,cur):
            _authorize(cur)
            state = _read_current(cur,allocation_id)
            product = _product_identity(state)
            uncoded = _uncoded_allowed(cur,state,product)
            cur.execute('''
                SELECT id,batch_id,so_no,customer_name,item_code,due_qty,delivery_date,unit_rate,
                       family_key,model_key,size_key,source_row
                FROM dispatch_so_source_lines
                WHERE batch_id=%s AND due_qty>0 AND delivery_date IS NOT NULL AND unit_rate IS NOT NULL
                ORDER BY customer_name,so_no,id
            ''',(_latest_batch(cur),))
            all_lines = cur.fetchall()
            customers_by_so = {}
            for line in all_lines:
                customers_by_so.setdefault(_key(line['so_no']),set()).add(_key(line['customer_name']))
            lines = [line for line in all_lines if _key(line['so_no'])!=_key(state['allocation']['so_no'])
                     and bool(_text(line['customer_name'])) and len(customers_by_so[_key(line['so_no'])])==1
                     and _matching_item(line,state,product,uncoded)]
            customer = request.args.get('customer')
            matches = [line for line in lines if line['customer_name']==customer]
            balances = _source_balances(cur,matches,state)
            return jsonify(success=True, customers=sorted({line['customer_name'] for line in lines},key=str.casefold),
                           options=[dict(id=line['id'],so_no=line['so_no'],customer=line['customer_name'],
                                         source_row=line['source_row'],remaining=balances[line['id']],
                                         original_qty=_original_qty(cur,line['so_no'],line['customer_name'],state['group']['parent_code']))
                                    for line in matches if (balances[line['id']] or 0)>0
                                    and _destination_allocation(state,line)[1]
                                    and not _unresolved_reservation(cur,line,state)
                                    and not _native_destination(cur,line,state)])
    except Exception as exc:
        return _reject(exc)


def _payload():
    payload = request.get_json(silent=True)
    if not isinstance(payload,dict):
        raise AssignmentError('A JSON assignment request is required.',400)
    return payload


@bp.post('/so-allocations/<int:allocation_id>/validate')
def validate(allocation_id):
    try:
        with _connection() as (_,cur):
            _authorize(cur,write=True)
            state = _read_current(cur,allocation_id)
            payload = _payload()
            if payload.get('version')!=state['version']:
                raise AssignmentError('Assignment changed since it was opened. Reopen it.')
            line,qty,balance,existing,version,checks = _destination(cur,state,payload)
            valid = all(check['ok'] for check in checks)
            return jsonify(success=True, valid=valid, checks=checks, destination_version=version,
                           transfer=_transfer_preview(state,qty,line,existing,balance) if valid else None)
    except Exception as exc:
        return _reject(exc)


def _write_change(cur, state, op, request_id, request_hash, reason, remarks, after, result):
    from routes.dispatch_fg_traceability import _write_event
    current = state['allocation']
    item = current['fg_item_id']
    actor = _text(session.get('full_name') or session.get('username') or session['user_id'])[:255]
    cur.execute('''
        INSERT INTO dispatch_so_assignment_changes
        (allocation_id,fg_item_id,work_order_no,operation,request_id,request_hash,changed_by_user_id,
         changed_by,reason,remarks,before_assignment,after_assignment,result)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    ''',(current['id'],item,state['group']['work_order_no'],op,request_id,request_hash,session['user_id'],
         actor,reason,remarks,_json(dict(current,source_link=state['link'],destination=result.get('destination_before'))),
         _json(after) if after else None,_json(result)))
    _write_event(cur,item,dict(state['group'],so_no=current['so_no']),'SO Allocation Quantity Transferred' if op=='transfer' else 'SO Assignment Cancelled',
                 'PPC',f"{current['so_no']} / {current['qty']} Nos.",
                 f"{result['transfer']['destination_so']} / {result['transferred_qty']} Nos. transferred" if op=='transfer' else 'Returned to Advance Plan',
                 actor, '\n'.join(filter(None,(reason,remarks))))


def change(allocation_id, op):
    try:
        with _connection() as (conn,cur):
            _authorize(cur,write=True)
            payload = _payload()
            try:
                request_id = str(UUID(_text(payload.get('request_id'))))
            except ValueError:
                raise AssignmentError('A valid request ID is required.',400)
            reason,remarks = _text(payload.get('reason')),_text(payload.get('remarks'))
            if not reason or len(reason)>160 or len(remarks)>600 or (op=='cancel' and not remarks):
                raise AssignmentError('Enter a reason (up to 160 characters); cancellation also needs remarks (up to 600).',400)
            if op=='cancel' and payload.get('confirmed') is not True:
                raise AssignmentError('Confirm the cancellation impact before saving.',400)
            request_hash = _hash([allocation_id,op,payload])
            cur.execute('SELECT GET_LOCK(%s, 8) AS acquired',(UPLOAD_LOCK,))
            if cur.fetchone()['acquired']!=1:
                raise AssignmentError('An assignment or Sales upload is in progress. Try again.')
            try:
                cur.execute('''SELECT changed_by_user_id,request_hash,result FROM dispatch_so_assignment_changes
                               WHERE request_id=%s''',(request_id,))
                replay = cur.fetchone()
                if replay:
                    if str(replay['changed_by_user_id'])!=str(session['user_id']) or replay['request_hash']!=request_hash:
                        raise AssignmentError('Request ID already used for another change.')
                    return jsonify(**_load(replay['result']),replayed=True)
                state = _read_current(cur,allocation_id,lock=True)
                if payload.get('version')!=state['version']:
                    raise AssignmentError('Assignment changed since it was opened. Reopen it.')
                if state['reasons']:
                    raise AssignmentError(' '.join(state['reasons']))
                current = state['allocation']
                old_qty = current['qty']
                after = None
                result = dict(success=True,allocation_id=allocation_id,operation=op,
                              work_order_no=state['group']['work_order_no'],returned_qty=0,remaining_qty=state['free'])
                if op=='transfer':
                    line,qty,balance,existing,version,checks = _destination(cur,state,payload,lock=True)
                    failures = [check['message'] for check in checks if not check['ok']]
                    if failures:
                        raise AssignmentError(' '.join(failures))
                    if payload.get('destination_version')!=version:
                        raise AssignmentError('Destination allocation or balance changed. Refresh the transfer preview.')
                    transfer = _transfer_preview(state,qty,line,existing,balance)
                    dest_qty = transfer['destination_after']
                    if existing:
                        dest_id = existing['id']
                        cur.execute('UPDATE dispatch_wo_so_allocations SET qty=%s WHERE id=%s',(dest_qty,dest_id))
                        cur.execute('UPDATE dispatch_so_source_allocations SET qty=%s WHERE allocation_id=%s',(dest_qty,dest_id))
                    else:
                        actor = _text(session.get('full_name') or session.get('username') or session['user_id'])[:255]
                        cur.execute("""
                            INSERT INTO dispatch_wo_so_allocations
                            (fg_item_id,source_line_id,so_no,customer_name,qty,delivery_date,unit_rate,assigned_by)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                        """,(current['fg_item_id'],line['id'],line['so_no'],line['customer_name'],qty,
                             line['delivery_date'],line['unit_rate'],actor))
                        dest_id = cur.lastrowid
                        cur.execute('INSERT INTO dispatch_so_source_allocations (allocation_id,source_line_id,qty) VALUES (%s,%s,%s)',
                                    (dest_id,line['id'],qty))
                    remaining = old_qty-qty
                    if remaining:
                        cur.execute('UPDATE dispatch_wo_so_allocations SET qty=%s WHERE id=%s',(remaining,allocation_id))
                        if state['link']:
                            cur.execute('UPDATE dispatch_so_source_allocations SET qty=%s WHERE allocation_id=%s',(remaining,allocation_id))
                    after = dict(current,qty=remaining,source_link=dict(state['link'],qty=remaining) if state['link'] and remaining else None,
                                 destination=dict(id=dest_id,so_no=line['so_no'],customer_name=line['customer_name'],
                                                  qty=dest_qty,source_line_id=line['id']))
                    previous = dict(existing,source_link=state['links'][existing['id']]) if existing else None
                    result.update(transferred_qty=qty,transfer=transfer,destination_allocation_id=dest_id,
                                  destination_before=_public(previous) if previous else None)
                else:
                    remaining = 0
                    result.update(returned_qty=old_qty,remaining_qty=state['free']+old_qty)
                    if state['source_id']:
                        cur.execute('SELECT id FROM dispatch_so_source_lines WHERE id=%s FOR UPDATE',(state['source_id'],))
                        if not cur.fetchone():
                            raise AssignmentError('The original source line is unavailable.')
                _write_change(cur,state,op,request_id,request_hash,reason,remarks,after,result)
                if not remaining:
                    cur.execute('DELETE FROM dispatch_so_source_allocations WHERE allocation_id=%s',(allocation_id,))
                    cur.execute('DELETE FROM dispatch_wo_so_allocations WHERE id=%s',(allocation_id,))
                conn.commit()
                return jsonify(**result)
            finally:
                conn.rollback()
                cur.execute('SELECT RELEASE_LOCK(%s)',(UPLOAD_LOCK,))
                cur.fetchone()
    except Exception as exc:
        return _reject(exc)


@bp.put('/so-allocations/<int:allocation_id>/assignment')
def transfer(allocation_id):
    return change(allocation_id,'transfer')


@bp.post('/so-allocations/<int:allocation_id>/cancel')
def cancel(allocation_id):
    return change(allocation_id,'cancel')


@bp.get('/so-allocations/<int:allocation_id>/history')
@bp.get('/so-assignment-history')
def history(allocation_id=None):
    try:
        with _connection() as (_,cur):
            _authorize(cur)
            clauses,args = ['1=1'],[]
            if allocation_id is not None:
                clauses.append("(allocation_id=%s OR JSON_EXTRACT(result,'$.destination_allocation_id')=%s)")
                args.extend([allocation_id,allocation_id])
            wo = _text(request.args.get('wo'))
            if wo:
                clauses.append('work_order_no=%s')
                args.append(wo)
            receipt = _text(request.args.get('request_id'))
            if receipt:
                clauses.append('request_id=%s AND changed_by_user_id=%s')
                args.extend([receipt,session['user_id']])
            cur.execute('''
                SELECT id,allocation_id,operation,work_order_no,changed_by,reason,remarks,changed_at,
                       before_assignment,after_assignment,result
                FROM dispatch_so_assignment_changes WHERE ''' + ' AND '.join(clauses) + ' ORDER BY id DESC LIMIT 100',tuple(args))
            result = []
            for row in cur.fetchall():
                for field in ('before_assignment','after_assignment'):
                    snapshot = _load(row[field])
                    row[field] = _public(snapshot) if snapshot else None
                row['result'] = _load(row['result'])
                result.append(row)
            if wo and allocation_id is None:
                from routes.dispatch_native_so import installed, native_history_row
                if installed(cur):
                    cur.execute("""SELECT id,work_order_no,actor AS changed_by,reason,
                                          result,changed_at,operation,so_no,customer_name,before_assigned
                                   FROM dispatch_native_so_releases
                                   WHERE work_order_no=%s
                                     AND (%s='' OR (request_id=%s AND actor_id=%s))
                                   ORDER BY id DESC LIMIT 100""",
                                (wo,receipt,receipt,session['user_id']))
                    result.extend(native_history_row(row) for row in cur.fetchall())
                    result.sort(key=lambda row: row['changed_at'],reverse=True)
            return jsonify(success=True,changes=result[:100])
    except Exception as exc:
        return _reject(exc)
