"""Native Job Card SO releases and their dispatch planning balances."""

import re
import secrets
from uuid import UUID

from flask import Blueprint, g, has_request_context, jsonify, request, session

from routes import dispatch_assigned_so as assigned


bp = Blueprint('native_so', __name__, url_prefix='/api/dispatch-planning')
TABLE = 'dispatch_native_so_releases'
GROUP_FIELDS = ('work_order_no', 'parent_code', 'so_no', 'customer_name')
UNKNOWN_BASELINE = 'The WO quantity cannot be reconciled with the ordered quantity and verified commitments for this SO line.'
NO_OUTSTANDING = 'The verified WO/SO source reports zero outstanding SO quantity.'
AMBIGUOUS_HISTORY = 'Billed and dispatched quantities overlap or cannot be attributed to the same units.'


def installed(cur):
    if has_request_context() and hasattr(g, '_native_so_release_installed'):
        return g._native_so_release_installed
    cur.execute("""SELECT 1 FROM information_schema.tables
                   WHERE table_schema=DATABASE() AND table_name=%s""", (TABLE,))
    exists = bool(cur.fetchone())
    if has_request_context():
        g._native_so_release_installed = exists
    return exists


def identity(group):
    fields = [assigned._key(group[field]) for field in GROUP_FIELDS]
    if not fields[0] or not fields[1]:
        fields.append(group.get('item_id'))
    return assigned._hash(fields)


def _product_label(line):
    return tuple(re.sub(r'\s+', '', assigned._key(line[field]).replace('_X000D_', ''))
                 for field in ('model_description', 'size_description'))


def _sales_line(cur, group):
    """Match the latest line by exact code, unique item signature or coded history."""
    from routes.so_source_lookup import _product

    cur.execute("""SELECT * FROM dispatch_so_source_lines WHERE so_no=%s AND customer_name=%s
                   ORDER BY batch_id DESC,id""", (group['so_no'], group['customer_name']))
    candidates = cur.fetchall()
    latest = assigned._latest_batch(cur)
    cur.execute("SELECT item_description,size FROM items WHERE item_code=%s", (group['parent_code'],))
    product = cur.fetchone() or {}
    signature = _product(product.get('item_description'), product.get('size'))
    return _match_sales_line(group,candidates,latest,signature,
                             lambda: assigned._uncoded_allowed(cur,{'group':group},signature))


def _match_sales_line(group,candidates,latest,signature,uncoded_allowed):
    coded = {_product_label(line) for line in candidates
             if assigned._key(line['item_code']) == assigned._key(group['parent_code'])}
    incompatible = {_product_label(line) for line in candidates
                    if assigned._text(line['item_code'])
                    and assigned._key(line['item_code']) != assigned._key(group['parent_code'])}
    matches = [line for line in candidates if line['batch_id'] == latest and (
        assigned._key(line['item_code']) == assigned._key(group['parent_code'])
        or (not assigned._text(line['item_code']) and _product_label(line) not in incompatible and (
            _product_label(line) in coded
            or (all(signature) and signature == tuple(line[key] for key in ('family_key','model_key','size_key'))
                and uncoded_allowed())
        ))
    )]
    return matches[0] if len(matches) == 1 else None


def source_matches_fg(cur,line,fg_code,product,native):
    signature = tuple(line[field] for field in ('family_key','model_key','size_key'))
    if not native:
        return product == signature
    if assigned._text(line['item_code']):
        return assigned._key(line['item_code']) == assigned._key(fg_code)
    sales = _sales_line(cur,{'so_no':line['so_no'],'parent_code':fg_code,'customer_name':line['customer_name']})
    return bool(sales and sales['id'] == line['id'])


def _positive_whole(value):
    return value is not None and 0 < value <= 2147483647 and int(value) == value


def _native_quantity(cur,group):
    from routes.dispatch_planning import _dispatch_fg_batch

    key = tuple(assigned._text(group[field]) for field in ('so_no','work_order_no','parent_code'))
    return _dispatch_fg_batch(cur,[group]).get(key,{}).get('calculated_fg_qty')


def _commitments(cur, group):
    """A WO import row establishes a commitment only when the line balances across all its WOs."""

    cur.execute("""
        SELECT id,work_order_no,so_qty,pending_so_qty,wo_qty
        FROM dispatch_wo_so_source_lines
        WHERE batch_id=(SELECT MAX(id) FROM dispatch_wo_so_source_batches)
          AND so_no=%s AND item_code=%s
        ORDER BY id
    """, (group['so_no'], group['parent_code']))
    source = cur.fetchall()
    cur.execute("""
        SELECT jc.work_order_no,jc.so_no,jc.customer_name,jc.parent_code,jc.assembly_name,
               MIN(ji.id) AS item_id,
               MIN(CASE WHEN jc.so_date_csv_verified=1 AND jc.so_date IS NOT NULL
                        THEN jc.so_report_qty END) AS ordered,
               COUNT(DISTINCT CASE WHEN jc.so_date_csv_verified=1 AND jc.so_date IS NOT NULL
                                   THEN jc.so_report_qty END) AS quantities
        FROM job_cards jc JOIN job_card_items ji ON ji.job_card_no=jc.job_card_no AND COALESCE(ji.is_deleted,0)=0
        WHERE jc.so_no=%s AND jc.parent_code=%s AND NULLIF(TRIM(jc.work_order_no),'') IS NOT NULL
        GROUP BY jc.work_order_no,jc.so_no,jc.customer_name,jc.parent_code,jc.assembly_name
    """, (group['so_no'], group['parent_code']))
    native = cur.fetchall()
    return _validate_commitments(group,source,native,lambda member: _native_quantity(cur,member))


def _validate_commitments(group,source,native,quantity):
    rows = {assigned._key(row['work_order_no']): row for row in source}
    live = {assigned._key(row['work_order_no']): row for row in native}
    if not source or len(rows) != len(source) or len(live) != len(native) or rows.keys() != live.keys():
        return None
    ordered = source[0]['so_qty']
    outstanding = source[0]['pending_so_qty']
    if (not _positive_whole(ordered) or outstanding is None or not 0 <= outstanding <= ordered
            or int(outstanding) != outstanding
            or any(row['so_qty'] != ordered or row['pending_so_qty'] != outstanding
                   or not _positive_whole(row['wo_qty']) for row in source)
            or sum(row['wo_qty'] for row in source) != ordered):
        return None
    for key, member in live.items():
        if (assigned._key(member['customer_name']) != assigned._key(group['customer_name'])
                or not assigned._text(member['assembly_name']) or member['quantities'] != 1
                or member['ordered'] != ordered):
            return None
        if quantity(member) != rows[key]['wo_qty']:
            return None
    return live, rows, int(ordered), int(outstanding)


def _released(cur, group, ready=None):
    if ready is None:
        ready = installed(cur)
    if not ready:
        return None
    cur.execute(f"""SELECT id,fg_item_id,baseline_qty,after_assigned,wo_source_line_id,
                           after_advance,so_line_id
                    FROM {TABLE} WHERE source_key=%s ORDER BY id DESC LIMIT 1""", (identity(group),))
    return cur.fetchone()


def advance_capacity(cur, item_id, group):
    """Return native released capacity for the normal Advance Plan writers."""
    if not assigned._text(group['so_no']):
        from routes.dispatch_planning import _advance_whole_fg_qty
        return _advance_whole_fg_qty(cur, group)
    ledger = _released(cur, group)
    if not ledger or ledger['fg_item_id'] != item_id:
        raise assigned.AssignmentError('This WO has no verified native SO release available for assignment.')
    if _native_quantity(cur,group) != ledger['baseline_qty']:
        raise assigned.AssignmentError('Original WO quantity changed. Reconcile its native release.')
    return ledger['baseline_qty'] - ledger['after_assigned']


def remaining_on_line(cur, line, fg_code, explicit_used, clamp=True):
    """Subtract active native commitments once from current source-line demand."""
    group = {'so_no':line['so_no'], 'customer_name':line['customer_name'], 'parent_code':fg_code}
    cur.execute("""SELECT 1 FROM job_cards jc JOIN job_card_items ji ON ji.job_card_no=jc.job_card_no
                   WHERE jc.so_no=%s AND jc.parent_code=%s AND COALESCE(ji.is_deleted,0)=0
                     AND NULLIF(TRIM(jc.work_order_no),'') IS NOT NULL LIMIT 1""", (line['so_no'], fg_code))
    if not cur.fetchone():
        return max(0, int(line['due_qty']) - explicit_used)
    sales = _sales_line(cur, group)
    commitments = _commitments(cur, group)
    if not sales or sales['id'] != line['id'] or not commitments:
        return 0 if clamp else None
    live, rows, ordered, outstanding = commitments
    if outstanding != line['due_qty']:
        return 0 if clamp else None
    active = 0
    for key, member in live.items():
        original = int(rows[key]['wo_qty'])
        ledger = _released(cur, member)
        if ledger and (ledger['baseline_qty'] != original or ledger['fg_item_id'] != member['item_id']):
            return 0 if clamp else None
        active += ledger['after_assigned'] if ledger else original
    fulfilled = ordered - outstanding
    if fulfilled:
        if len(live) != 1:
            return 0 if clamp else None
        member = next(iter(live.values()))
        billed,dispatched,restrictions = _history_protection(cur,member,assigned._component_ids(cur,member,False))
        if restrictions or max(billed,dispatched) < fulfilled:
            return 0 if clamp else None
        active = max(0,active-fulfilled)
    remainder = int(line['due_qty']) - active - explicit_used
    return max(0,remainder) if clamp else remainder


def _explicit(cur, item_id, line_id, wo_used=None):
    if wo_used is None:
        cur.execute("""SELECT COALESCE(SUM(qty),0) AS qty FROM dispatch_wo_so_allocations
                       WHERE fg_item_id=%s""", (item_id,))
        wo_used = int(cur.fetchone()['qty'])
    line_used = 0
    if line_id:
        cur.execute("""SELECT COALESCE(SUM(a.qty),0) AS qty FROM dispatch_wo_so_allocations a
                       LEFT JOIN dispatch_so_source_allocations l ON l.allocation_id=a.id
                       WHERE a.source_line_id=%s OR l.source_line_id=%s""", (line_id,line_id))
        line_used = int(cur.fetchone()['qty'])
    return wo_used, line_used


def _history_protection(cur, group, ids):
    from routes.dispatch_so_two_file_import import _wo_key

    marks = ','.join(['%s'] * len(ids))
    cur.execute(f"""SELECT COALESCE(MAX(sales_status='Done'),0) billed,
                            COALESCE(MAX(is_dispatched=1 OR actual_dispatch_date IS NOT NULL),0) dispatched
                     FROM dispatch_planning_approvals WHERE job_card_item_id IN ({marks})""", tuple(ids))
    flags = cur.fetchone()
    cur.execute(f"""SELECT fg_item_id,so_no,work_order_no,fg_item_code,customer_name,billed_qty
                    FROM dispatch_so_billing_entries WHERE billed_qty>0 AND
                      (fg_item_id IN ({marks}) OR (work_order_no=%s AND fg_item_code=%s))""",
                (*ids,group['work_order_no'],group['parent_code']))
    bills = cur.fetchall()
    cur.execute(f"""SELECT COALESCE(SUM(qty_moved),0) qty FROM dispatch_fg_qty_movements
                    WHERE job_card_item_id IN ({marks}) AND to_department='Dispatch'
                      AND source_type='FG_ACTUAL_DISPATCH' AND qty_moved>0""", tuple(ids))
    dispatched = int(cur.fetchone()['qty'])
    cur.execute("SELECT dispatched_qty FROM dispatch_wo_historical_qty WHERE normalized_wo=%s",
                (_wo_key(group['work_order_no']),))
    historic = (cur.fetchone() or {}).get('dispatched_qty') or 0
    cur.execute(f"""SELECT 1 FROM advance_plan_so_allocations
                     WHERE job_card_item_id IN ({marks}) AND status IN ('pending','active') LIMIT 1""", tuple(ids))
    separate_advance = bool(cur.fetchone())
    return _history_rules(group,ids,flags,bills,dispatched,historic,separate_advance)


def _history_rules(group,ids,flags,bills,dispatched,historic,separate_advance):
    billed = sum(row['billed_qty'] for row in bills if row['fg_item_id'] in ids
                 and all(assigned._key(row[field]) == assigned._key(group[other]) for field, other in (
                     ('so_no','so_no'),('work_order_no','work_order_no'),
                     ('fg_item_code','parent_code'),('customer_name','customer_name'))))
    reasons = []
    if flags['billed'] or billed != sum(row['billed_qty'] for row in bills):
        reasons.append('Billing history cannot be attributed precisely to this native WO/SO assignment.')
    if flags['dispatched'] or historic:
        reasons.append('Dispatch approval or historical dispatch does not identify releasable units for this assignment.')
    if billed and dispatched:
        reasons.append(AMBIGUOUS_HISTORY)
    if separate_advance:
        reasons.append(assigned.ADVANCE_BLOCK)
    return int(billed), dispatched, reasons


def state(cur,item_id,lock=False,ready=None):
    cur.execute("""SELECT ji.id AS item_id,ji.so_qty,ji.delivery_date,jc.so_no,jc.work_order_no,
                          jc.parent_code,jc.customer_name,jc.assembly_name,jc.so_delivery_date,jc.wo_delivery_date
                   FROM job_card_items ji JOIN job_cards jc ON jc.job_card_no=ji.job_card_no
                   WHERE ji.id=%s AND COALESCE(ji.is_deleted,0)=0""",(item_id,))
    group = cur.fetchone()
    if not group or not assigned._text(group['so_no']):
        raise assigned.AssignmentError('This Job Card has no current SO assignment.',404)
    grouped = bool(assigned._text(group['work_order_no']) and assigned._text(group['parent_code']))
    ids = assigned._component_ids(cur,group,False) if grouped else [item_id]
    if not ids:
        raise assigned.AssignmentError('The Job Card group changed. Reload Records.')
    anchor = ids[0]
    group['item_id'] = anchor
    if lock:
        cur.execute("""SELECT ji.so_qty,jc.so_no,jc.work_order_no,jc.parent_code,jc.customer_name,jc.assembly_name
                       FROM job_card_items ji JOIN job_cards jc ON jc.job_card_no=ji.job_card_no
                       WHERE ji.id=%s AND COALESCE(ji.is_deleted,0)=0 FOR UPDATE""",(anchor,))
        current = cur.fetchone()
        fields = (*GROUP_FIELDS,'assembly_name')
        if not current or any(current[field] != group[field] for field in fields):
            raise assigned.AssignmentError('The primary Job Card item changed. Reload Records.')
        if grouped and assigned._component_ids(cur,group,True) != ids:
            raise assigned.AssignmentError('The Job Card group changed. Reload Records.')
        group['so_qty'] = current['so_qty']
    ledger = _released(cur,group,ready)
    quantity = _native_quantity(cur,group) if grouped else group['so_qty']
    baseline = int(quantity) if _positive_whole(quantity) else None
    qty = ledger['after_assigned'] if ledger else baseline
    used,_ = _explicit(cur,anchor,None)
    billed,dispatched,restrictions = _history_protection(cur,group,ids)
    advance = None
    releasable = None
    if quantity is None:
        restrictions.append('JMS assigned quantity is missing on the Job Card.')
    elif quantity == 0:
        qty = 0 if not ledger else qty
        restrictions.append('JMS assigned quantity is zero on the Job Card.')
    elif baseline is None:
        restrictions.append('JMS assigned quantity is not a positive whole number.')
    elif ledger and (ledger['baseline_qty'] != baseline or ledger['fg_item_id'] != anchor):
        restrictions.append('The JMS Job Card quantity or identity changed after an assignment update.')
    else:
        advance = baseline-qty-used
        if advance < 0:
            restrictions.append('Existing JMS allocations overlap this Job Card assignment.')
        if max(billed,dispatched) > qty:
            restrictions.append('Recorded billing or dispatch exceeds this JMS assignment.')
        if not restrictions:
            releasable = qty-max(billed,dispatched)
            if not releasable:
                restrictions.append('No unprotected JMS assignment quantity remains.')
    if installed(cur):
        cur.execute(f'SELECT 1 FROM {TABLE} WHERE fg_item_id=%s AND source_key<>%s LIMIT 1',
                    (anchor,identity(group)))
        if cur.fetchone():
            restrictions.append('The Job Card assignment identity changed after an earlier update.')
    version = assigned._hash([identity(group),ids,qty,advance,releasable,billed,dispatched,
                             (ledger or {}).get('id'),restrictions])
    return dict(source_key=identity(group),item_id=anchor,work_order_no=group['work_order_no'] or '',
                fg_code=group['parent_code'] or '',so_no=group['so_no'],customer_name=group['customer_name'] or '',
                assigned_qty=qty,releasable_qty=releasable,baseline_qty=baseline,original_qty=None,
                billed_qty=billed,dispatched_qty=dispatched,advance_qty=advance,other_assigned_qty=used,
                planning_date=group['so_delivery_date'] or group['wo_delivery_date'] or group['delivery_date'],
                eligible=not restrictions,restrictions=restrictions,version=version)


def records_releases(cur,rows):
    keys = {row['item_id']:identity(row) for row in rows if assigned._text(row.get('so_no'))}
    latest = {}
    changed = set()
    ids = sorted(keys)
    for start in range(0,len(ids),200):
        batch = ids[start:start+200]
        marks = ','.join(['%s']*len(batch))
        cur.execute(f"""
            SELECT id,fg_item_id,source_key,baseline_qty,after_assigned
            FROM {TABLE}
            WHERE source_key IN ({marks}) OR fg_item_id IN ({marks})
            ORDER BY id
        """, tuple(keys[item_id] for item_id in batch) + tuple(batch))
        for ledger in cur.fetchall():
            key = ledger['source_key']
            item_id = ledger['fg_item_id']
            if key not in latest or ledger['id'] > latest[key]['id']:
                latest[key] = ledger
            if item_id in keys and key != keys[item_id]:
                changed.add(item_id)
    return {item_id:(latest.get(key),item_id in changed) for item_id,key in keys.items()}


def projection(item_id,ledger):
    if not ledger:
        return None
    if ledger['fg_item_id'] != item_id:
        raise assigned.AssignmentError('Canonical WO item changed. Reconcile its native SO release.')
    return {'assigned_qty':ledger['after_assigned'],
            'released_qty':ledger['baseline_qty']-ledger['after_assigned']}


def decorate_job_cards(cur,rows):
    """Show effective JMS assignments while leaving the imported Job Card identity intact."""
    if not rows or not installed(cur):
        return
    cur.execute(f"""WITH latest AS (
        SELECT fg_item_id,baseline_qty,after_assigned,
               ROW_NUMBER() OVER (PARTITION BY fg_item_id ORDER BY id DESC) AS revision
        FROM {TABLE}
    )
    SELECT affected.job_card_no,l.fg_item_id,l.baseline_qty,l.after_assigned,
           a.so_no,a.customer_name,a.qty,a.id AS allocation_id
    FROM latest l
    JOIN job_card_items anchor ON anchor.id=l.fg_item_id
    JOIN job_cards original ON original.job_card_no=anchor.job_card_no
    JOIN job_cards affected ON affected.job_card_no=original.job_card_no OR (
        NULLIF(TRIM(original.work_order_no),'') IS NOT NULL
        AND NULLIF(TRIM(original.parent_code),'') IS NOT NULL
        AND affected.work_order_no <=> original.work_order_no
        AND affected.parent_code <=> original.parent_code
        AND affected.so_no <=> original.so_no
        AND affected.customer_name <=> original.customer_name
        AND affected.assembly_name <=> original.assembly_name
    )
    LEFT JOIN dispatch_wo_so_allocations a ON a.fg_item_id=l.fg_item_id
    WHERE l.revision=1 ORDER BY affected.job_card_no,l.fg_item_id,a.id""")
    groups = {}
    for entry in cur.fetchall():
        groups.setdefault(entry['job_card_no'],{}).setdefault(entry['fg_item_id'],[]).append(entry)
    for row in rows:
        assignments = []
        for entries in groups.get(row.get('job_card_no'),{}).values():
            first = entries[0]
            if first['after_assigned']:
                assignments.append(dict(so_no=row['so_no'],customer_name=row['customer_name'],
                                        qty=first['after_assigned']))
            moved = [dict(so_no=a['so_no'],customer_name=a['customer_name'],qty=a['qty'])
                     for a in entries if a['allocation_id'] is not None]
            assignments.extend(moved)
            available = first['baseline_qty']-first['after_assigned']-sum(a['qty'] for a in moved)
            if available > 0:
                assignments.append(dict(so_no='',customer_name='Advance Plan',qty=available))
        if assignments:
            row['jms_so_assignments'] = assignments
            if len(assignments) == 1:
                row['original_so_no'] = row['so_no']
                row['original_customer_name'] = row['customer_name']
                row.update(so_no=assignments[0]['so_no'],customer_name=assignments[0]['customer_name'])


def _unlinked_destination(cur,info,target,lock):
    # A current but conflicting import must still be reconciled. The fallback
    # is for a JMS SO whose Sales Due import is absent.
    batch = assigned._latest_batch(cur)
    cur.execute('SELECT customer_name,item_code FROM dispatch_so_source_lines WHERE batch_id=%s AND so_no=%s',
                (batch,target['so_no']))
    source_lines = cur.fetchall()
    customer = assigned._key(target['customer_name'])
    fg = assigned._key(info['fg_code'])
    if any(assigned._key(row['customer_name']) != customer for row in source_lines):
        raise assigned.AssignmentError('The destination SO does not uniquely belong to the selected customer.')
    if any(assigned._key(row['item_code']) in ('',fg) for row in source_lines):
        raise assigned.AssignmentError('Destination customer and FG need one verified current Sales Due line.')

    cur.execute('SELECT customer_name,parent_code FROM job_cards WHERE so_no=%s'
                + (' FOR UPDATE' if lock else ''),(target['so_no'],))
    identities = cur.fetchall()
    if {assigned._key(row['customer_name']) for row in identities if row['customer_name']} != {customer}:
        raise assigned.AssignmentError('The destination SO does not uniquely belong to the selected customer.')
    if not any(assigned._key(row['customer_name']) == customer
               and assigned._key(row['parent_code']) == fg
               for row in identities):
        raise assigned.AssignmentError('The destination SO does not have this JMS FG item.')

    cur.execute('''SELECT a.id,a.qty,a.customer_name,a.source_line_id,l.source_line_id AS linked_source
                   FROM dispatch_wo_so_allocations a
                   LEFT JOIN dispatch_so_source_allocations l ON l.allocation_id=a.id
                   WHERE a.fg_item_id=%s AND a.so_no=%s'''
                + (' FOR UPDATE' if lock else ''),(info['item_id'],target['so_no']))
    allocations = cur.fetchall()
    if len(allocations) > 1 or any(
        row['source_line_id'] is not None or row['linked_source'] is not None
        or assigned._key(row['customer_name']) != customer for row in allocations
    ):
        raise assigned.AssignmentError('The existing destination link conflicts with the JMS assignment.')
    return target | {'source_line_id':None,'unit_rate':None,'delivery_date':None,
                     'sales_due':None}, allocations[0] if allocations else None


def _destination(cur,info,data,qty,lock):
    if not assigned._text(info['fg_code']):
        raise assigned.AssignmentError('Cannot verify a destination balance without a JMS FG item code.')
    target_id = assigned._positive(data.get('destination_id'),'destination SO')
    cur.execute("""SELECT so_no,customer_name FROM job_cards WHERE id=%s
                   AND NULLIF(TRIM(so_no),'') IS NOT NULL
                   AND NULLIF(TRIM(customer_name),'') IS NOT NULL"""
                + (' FOR UPDATE' if lock else ''),(target_id,))
    target = cur.fetchone()
    if not target or assigned._key(data.get('customer')) != assigned._key(target['customer_name']):
        raise assigned.AssignmentError('Select an existing JMS SO and customer.',400)
    if assigned._key(target['so_no']) == assigned._key(info['so_no']) and (
            assigned._key(target['customer_name']) == assigned._key(info['customer_name'])):
        raise assigned.AssignmentError('Select a different SO or customer.')
    group = {'so_no':target['so_no'],'customer_name':target['customer_name'],'parent_code':info['fg_code']}
    line = _sales_line(cur,group)
    if not line:
        return _unlinked_destination(cur,info,target,lock)
    if lock:
        cur.execute('SELECT id FROM dispatch_so_source_lines WHERE id=%s FOR UPDATE',(line['id'],))
        if not cur.fetchone() or line['batch_id'] != assigned._latest_batch(cur):
            raise assigned.AssignmentError('Destination source changed. Reload the drawer.')
        refreshed = _sales_line(cur,group)
        if not refreshed or refreshed['id'] != line['id']:
            raise assigned.AssignmentError('Destination source changed. Reload the drawer.')
        line = refreshed
    cur.execute('SELECT DISTINCT customer_name FROM dispatch_so_source_lines WHERE batch_id=%s AND so_no=%s',
                (line['batch_id'],line['so_no']))
    if {assigned._key(r['customer_name']) for r in cur.fetchall()} != {assigned._key(target['customer_name'])}:
        raise assigned.AssignmentError('The destination SO does not uniquely belong to the selected customer.')
    scope = {'group':group,'allocation':{'id':0}}
    visible = assigned._source_balances(cur,[line],scope)[line['id']]
    if visible is None or assigned._unresolved_reservation(cur,line,scope):
        raise assigned.AssignmentError('Destination reservations must be reconciled before transferring.')
    balance = remaining_on_line(cur,line,info['fg_code'],line['due_qty']-visible)
    if qty > balance:
        raise assigned.AssignmentError(f'Only {balance} verified destination units remain.')
    cur.execute('''SELECT a.id,a.qty,a.customer_name,l.source_line_id AS linked_source,l.qty AS linked_qty
                   FROM dispatch_wo_so_allocations a
                   LEFT JOIN dispatch_so_source_allocations l ON l.allocation_id=a.id
                   WHERE a.fg_item_id=%s AND a.source_line_id=%s''',(info['item_id'],line['id']))
    existing = cur.fetchone()
    if existing and (assigned._key(existing['customer_name']) != assigned._key(target['customer_name'])
                     or existing['linked_source'] != line['id'] or existing['linked_qty'] != existing['qty']):
        raise assigned.AssignmentError('The existing destination link conflicts with the verified source.')
    return target | {'source_line_id':line['id'],'unit_rate':line['unit_rate'],
                     'delivery_date':line['delivery_date'] or info['planning_date'],
                     'sales_due':{'quantity':line['due_qty'],'remaining':balance,
                                  'delivery_date':line['delivery_date'].isoformat() if line['delivery_date'] else None}},existing


@bp.get('/native-so-assignments/<int:item_id>/destinations')
def destinations(item_id):
    try:
        with assigned._connection() as (_,cur):
            assigned._authorize(cur)
            info = state(cur,item_id)
            cur.execute("""SELECT DISTINCT customer_name FROM job_cards
                           WHERE NULLIF(TRIM(customer_name),'') IS NOT NULL
                             AND NULLIF(TRIM(so_no),'') IS NOT NULL ORDER BY customer_name""")
            customers = [row['customer_name'] for row in cur.fetchall()]
            cur.execute("""SELECT MIN(id) AS id,so_no FROM job_cards WHERE customer_name=%s
                             AND NULLIF(TRIM(so_no),'') IS NOT NULL AND NOT (so_no=%s AND customer_name=%s)
                           GROUP BY so_no ORDER BY so_no""",
                        (request.args.get('customer'),info['so_no'],info['customer_name']))
            return jsonify(success=True,customers=customers,options=cur.fetchall())
    except Exception as exc:
        return assigned._reject(exc)


def _impact(cur,info,data,qty,transfer,lock=False):
    result = dict(assigned_before=info['assigned_qty'],assigned_after=info['assigned_qty']-qty,
                  advance_before=info['advance_qty'],advance_after=info['advance_qty']+(0 if transfer else qty))
    if transfer:
        target,existing = _destination(cur,info,data,qty,lock)
        before = existing['qty'] if existing else 0
        move = dict(source_before=info['assigned_qty'],source_after=result['assigned_after'],
                    destination_before=before,destination_after=before+qty,
                    destination_customer=target['customer_name'],destination_so=target['so_no'],
                    sales_due=target['sales_due'],
                    wo_before=info['assigned_qty']+info['other_assigned_qty'],
                    wo_after=info['assigned_qty']+info['other_assigned_qty'])
        result.update(valid=True,transfer=move)
        return result,target,existing
    return result,None,None


def _move(cur,info,target,existing,qty):
    if existing:
        cur.execute('UPDATE dispatch_wo_so_allocations SET qty=qty+%s WHERE id=%s',(qty,existing['id']))
        if target['source_line_id'] is not None:
            cur.execute('UPDATE dispatch_so_source_allocations SET qty=qty+%s WHERE allocation_id=%s',(qty,existing['id']))
        return existing['id']
    cur.execute('''INSERT INTO dispatch_wo_so_allocations
                   (fg_item_id,so_no,customer_name,qty,delivery_date,assigned_by,source_line_id,unit_rate)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)''',
                (info['item_id'],target['so_no'],target['customer_name'],qty,target['delivery_date'],
                 _actor(),target['source_line_id'],target['unit_rate']))
    allocation_id = cur.lastrowid
    if target['source_line_id'] is not None:
        cur.execute('''INSERT INTO dispatch_so_source_allocations (allocation_id,source_line_id,qty)
                       VALUES (%s,%s,%s)''',(allocation_id,target['source_line_id'],qty))
    return allocation_id


def _actor():
    return assigned._text(session.get('full_name') or session.get('username') or session['user_id'])[:255]


@bp.get('/native-so-assignments/<int:item_id>/assignment')
@bp.get('/native-so-assignments/<int:item_id>/cancellation')
def details(item_id):
    try:
        with assigned._connection() as (_,cur):
            assigned._authorize(cur)
            info = state(cur,item_id)
            info['csrf'] = session.setdefault('assigned_so_csrf', secrets.token_urlsafe(32))
            return jsonify(success=True, **info)
    except Exception as exc:
        return assigned._reject(exc)


@bp.post('/native-so-assignments/<int:item_id>/validate')
@bp.post('/native-so-assignments/<int:item_id>/cancel')
@bp.put('/native-so-assignments/<int:item_id>/assignment')
def change(item_id):
    preview = request.path.endswith('/validate')
    try:
        with assigned._connection() as (conn,cur):
            assigned._authorize(cur,write=True)
            data = assigned._payload()
            transfer = request.method == 'PUT' or (preview and 'destination_id' in data)
            qty = assigned._positive(data.get('qty'),'JMS assignment quantity',2147483647)
            reason = assigned._text(data.get('reason'))
            if not (preview and transfer) and not 1 <= len(reason) <= 160:
                raise assigned.AssignmentError('Enter a reason up to 160 characters.',400)
            if preview:
                info = state(cur,item_id)
                _validate(info,data,qty)
                impact,_,_ = _impact(cur,info,data,qty,transfer)
                return jsonify(success=True,**impact)
            try:
                request_id = str(UUID(assigned._text(data.get('request_id'))))
            except ValueError:
                raise assigned.AssignmentError('A valid request ID is required.',400) from None
            if not transfer and data.get('confirmed') is not True:
                raise assigned.AssignmentError('Confirm the release before saving.',400)
            if not installed(cur):
                raise assigned.AssignmentError('The native SO assignment migration must be applied before confirmation.',503)
            operation = 'transfer' if transfer else 'native_cancel'
            request_hash = assigned._hash([item_id,session['user_id'],operation,qty,reason,data.get('version'),
                                            data.get('destination_id'),data.get('customer')])
            cur.execute('SELECT GET_LOCK(%s,8) AS acquired',(assigned.UPLOAD_LOCK,))
            if cur.fetchone()['acquired'] != 1:
                raise assigned.AssignmentError('SO planning is busy. Retry the assignment change.')
            try:
                cur.execute(f'SELECT request_hash,result FROM {TABLE} WHERE request_id=%s',(request_id,))
                previous = cur.fetchone()
                if previous:
                    if previous['request_hash'] != request_hash:
                        raise assigned.AssignmentError('Request ID already belongs to another assignment change.')
                    return jsonify(assigned._load(previous['result']))
                info = state(cur,item_id,lock=True,ready=True)
                _validate(info,data,qty)
                impact,target,existing = _impact(cur,info,data,qty,transfer,lock=True)
                result = dict(success=True,operation=operation,returned_qty=0 if transfer else qty,
                              remaining_qty=impact['advance_after'],work_order_no=info['work_order_no'],
                              source_so=info['so_no'],source_customer=info['customer_name'],**impact)
                if transfer:
                    result['destination_allocation_id'] = _move(cur,info,target,existing,qty)
                    result['transferred_qty'] = qty
                _audit(cur,info,impact,result,qty,reason,request_id,request_hash)
                conn.commit()
                return jsonify(result)
            finally:
                conn.rollback()
                cur.execute('SELECT RELEASE_LOCK(%s)',(assigned.UPLOAD_LOCK,))
                cur.fetchone()
    except Exception as exc:
        return assigned._reject(exc)


def _validate(info,data,qty):
    if not info['eligible']:
        raise assigned.AssignmentError(' '.join(info['restrictions']))
    if data.get('version') != info['version']:
        raise assigned.AssignmentError('Assignment changed since preview. Reload the drawer.')
    if qty > info['releasable_qty']:
        raise assigned.AssignmentError(f"Only {info['releasable_qty']} units are available.")


def _audit(cur,info,impact,result,qty,reason,request_id,request_hash):
    cur.execute(f"""INSERT INTO {TABLE}
        (source_key,fg_item_id,work_order_no,so_no,fg_code,customer_name,
         baseline_qty,released_qty,before_assigned,after_assigned,before_advance,after_advance,
         request_id,request_hash,actor_id,actor,reason,result,operation)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", (
        info['source_key'],info['item_id'],info['work_order_no'],info['so_no'],info['fg_code'],
        info['customer_name'],info['baseline_qty'],qty,impact['assigned_before'],impact['assigned_after'],
        impact['advance_before'],impact['advance_after'],request_id,request_hash,session['user_id'],
        _actor(),reason,assigned._json(result),result['operation']))


def native_history_row(row):
    return dict(row,result=assigned._load(row['result']),
                before_assignment=dict(so_no=row['so_no'],customer_name=row['customer_name'],
                                       qty=row['before_assigned']))


@bp.get('/native-so-assignments/<int:item_id>/history')
def history(item_id):
    try:
        with assigned._connection() as (_,cur):
            assigned._authorize(cur)
            request_id = request.args.get('request_id')
            changes = []
            if installed(cur):
                cur.execute(f"""SELECT id,actor AS changed_by,reason,result,changed_at,
                                       operation,work_order_no,so_no,customer_name,before_assigned
                                FROM {TABLE} WHERE fg_item_id=%s AND (%s IS NULL OR (request_id=%s AND actor_id=%s))
                                ORDER BY id DESC LIMIT 100""",(item_id,request_id,request_id,session['user_id']))
                changes = [native_history_row(row) for row in cur.fetchall()]
            return jsonify(success=True,changes=changes)
    except Exception as exc:
        return assigned._reject(exc)
