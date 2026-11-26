from routes.cnc_intake_time import now_ist, ist_iso
"""What to Plan v1: current shop work and its immediate upstream stage only.

Manual planning assignments, not schedules or production execution. Scope is
provisional and supplied separately from machine category. Persisted assignments
are keyed by item AND actual job-card process-day ID, preserving repeated visits.
"""
from datetime import date, datetime

from routes.cnc_intake_capabilities import capabilities, supports, process_label

DEFAULT_SHOP_NAMES = (
    'Finish Operation', 'Coller Cutting',
    'CNC Machining', 'CNC Machining 1st Side', 'CNC Machining 2nd Side',
    'CNC Machining 2st Side', 'CNC Machining 3rd Side', 'CNC Machining 4th',
    'VMC', 'VMC Machining', 'Milling on CNC', 'Milling', 'Drilling',
    'Drilling & Tapping', 'Turning', 'Face Turning',
    'Finish Turning & Parting 2nd Side',
)

class InputError(ValueError):
    pass

class ConflictError(ValueError):
    pass

class AccessError(PermissionError):
    pass


def norm(value):
    return ' '.join(str(process_label(value) or '').strip().casefold().split())


def integer(value, name, minimum=1):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise InputError(f'{name} must be an integer >= {minimum}')
    return value


def eligible_row(item, route, shop_names=DEFAULT_SHOP_NAMES):
    """Use explicit WIP + saved route; don't infer current stage from sample data."""
    if item.get('is_deleted') or norm(item.get('final_status')) == 'completed':
        return None
    names = {norm(name) for name in shop_names}
    route = sorted(route, key=lambda r: r['id'])
    matches = [i for i, r in enumerate(route) if norm(r['process_name']) == norm(item.get('wip_status'))]
    if not norm(item.get('wip_status')) or len(matches) != 1:
        return None  # Missing or repeated current stage cannot be resolved safely.
    index = matches[0]
    current = route[index]
    if current.get('is_completed') != 0:
        return None
    if norm(current['process_name']) in names:
        target, group = current, 'CURRENT_IN_SHOP'
    elif index + 1 < len(route) and norm(route[index + 1]['process_name']) in names:
        target, group = route[index + 1], 'IMMEDIATE_PREVIOUS'
    else:
        return None
    if target.get('is_completed') != 0:
        return None
    due = item.get('delivery_date')
    if isinstance(due, datetime):
        due = due.date()
    if due is not None and not isinstance(due, date):
        raise InputError('Delivery date must be a date or NULL')
    reason = None
    if target.get('is_subcontract'):
        reason = 'This operation is marked subcontracted; review it before assigning an internal machine.'
    return {
        'job_card_item_id': item['id'], 'job_card_no': item['job_card_no'],
        'item_name': item.get('item_name'), 'item_code': item.get('child_code'),
        'work_order_no': item.get('work_order_no'),
        'job_card_quantity': item.get('job_card_qty'),
        'delivery_date': due.isoformat() if due else None,
        'delivery_date_source': 'job_card_items.delivery_date' if due else None,
        'urgent': bool(item.get('is_priority')), 'group': group,
        'current_process': current['process_name'], 'current_process_day_id': current['id'],
        'shop_process': target['process_name'], 'process_day_id': target['id'],
        'can_assign': reason is None, 'assignment_block_reason': reason,
    }


def row_key(row):
    return (not row['urgent'], row['delivery_date'] is None,
            row['delivery_date'] or '', str(row['job_card_no']), row['job_card_item_id'])


def payload_ids(payload):
    ids = {'job_card_item_id','process_day_id','machine_id','operator_master_id','expected_revision'}
    fields = ids | {'plan_date','shift_name','machine_sequence'}
    if not isinstance(payload, dict) or set(payload) != fields:
        raise InputError('Choose machine, operator, plan date, shift and sequence before saving.')
    from routes.cnc_intake_plan import plan_fields
    plan = plan_fields({k:payload[k] for k in fields - {'machine_id','operator_master_id'}})
    if plan['plan_date'] is None:
        raise InputError('Plan date, shift and sequence are required.')
    return {k:integer(payload[k],k,0 if k=='expected_revision' else 1) for k in ids} | {k:plan[k] for k in ('plan_date','shift_name','machine_sequence')}


def selected_resource(rows, key, label):
    match = next((r for r in rows if r['id'] == key and r.get('is_active')), None)
    if match is None:
        raise ConflictError(f'{label} is missing or inactive. Refresh the list.')
    return match


ITEM_SQL = '''SELECT ji.id, ji.job_card_no, ji.item_name, ji.job_card_qty,
    ji.delivery_date, ji.is_priority, ji.wip_status, ji.is_deleted,
    jc.final_status, jc.child_code, jc.work_order_no
    FROM job_card_items ji JOIN job_cards jc ON jc.job_card_no=ji.job_card_no'''


def fetch_route(cur, jc, lock=False):
    cur.execute('''SELECT id, job_card_no, process_name, is_completed, is_subcontract
                   FROM job_card_process_days WHERE job_card_no=%s ORDER BY id'''
                + (' FOR UPDATE' if lock else ''), (jc,))
    return cur.fetchall()


def list_choices(cur):
    cur.execute('''SELECT id,machine_no,machine_name,machine_category,zone,is_active
                   FROM oee_machines WHERE is_active=1 ORDER BY zone,machine_no,id''')
    machines = cur.fetchall()
    for machine in machines:
        machine['supported_processes'] = capabilities(machine['machine_no'])
    cur.execute('''SELECT id,employee_no,operator_name,is_active
                   FROM oee_operator_master WHERE is_active=1 ORDER BY operator_name,id''')
    return machines, cur.fetchall()


def batches(values, size=500):
    for index in range(0, len(values), size):
        yield values[index:index+size]


def list_rows(cur, permitted, shop_names=DEFAULT_SHOP_NAMES):
    """permitted(process_name) is supplied by the authenticated service layer."""
    cur.execute(ITEM_SQL + ''' WHERE COALESCE(ji.is_deleted,0)=0
        AND LOWER(TRIM(COALESCE(jc.final_status,''))) <> 'completed' ORDER BY ji.id''')
    items = cur.fetchall()
    jc_numbers = sorted({r['job_card_no'] for r in items})
    routes = {}
    for chunk in batches(jc_numbers):
        cur.execute('''SELECT id,job_card_no,process_name,is_completed,is_subcontract
                       FROM job_card_process_days WHERE job_card_no IN ('''
                    + ','.join(['%s']*len(chunk)) + ') ORDER BY job_card_no,id', tuple(chunk))
        for step in cur.fetchall():
            routes.setdefault(step['job_card_no'], []).append(step)
    rows = []
    for item in items:
        row = eligible_row(item, routes.get(item['job_card_no'], []), shop_names)
        if row and permitted(row['shop_process']):
            row['assignment'] = None
            row['assignment_revision'] = 0
            row['last_updated_by'] = None
            row['last_updated_at'] = None
            rows.append(row)
    by_id = {row['job_card_item_id']: row for row in rows}
    for chunk in batches(list(by_id)):
        cur.execute('''SELECT a.job_card_item_id,a.process_day_id,a.machine_id,a.operator_master_id,
                       a.plan_date,a.shift_name,a.machine_sequence,a.revision,a.assigned_by_user_id,a.assigned_at,a.is_deleted,
                       COALESCE(NULLIF(u.full_name,''),u.username) AS updated_by_name,
                       m.machine_no,m.is_active AS machine_active,
                       o.operator_name,o.employee_no,o.is_active AS operator_active
                       FROM cnc_intake_assignments a
                       LEFT JOIN users u ON u.id=a.assigned_by_user_id
                       LEFT JOIN oee_machines m ON m.id=a.machine_id
                       LEFT JOIN oee_operator_master o ON o.id=a.operator_master_id
                       WHERE a.job_card_item_id IN ('''
                    + ','.join(['%s']*len(chunk)) + ')', tuple(chunk))
        for assignment in cur.fetchall():
            row = by_id[assignment['job_card_item_id']]
            if assignment['process_day_id'] == row['process_day_id']:
                row['assignment_revision'] = assignment['revision']
                row['last_updated_by'] = assignment.get('updated_by_name') or ('User #' + str(assignment['assigned_by_user_id']))
                assignment['assigned_at'] = ist_iso(assignment.get('assigned_at'))
                row['last_updated_at'] = assignment['assigned_at']
                if assignment.get('plan_date') is not None:
                    assignment['plan_date'] = assignment['plan_date'].isoformat()
                row['assignment'] = None if assignment.get('is_deleted') else assignment
    return sorted(rows, key=row_key)


def save_assignment(conn, payload, actor_id, permitted, shop_names=DEFAULT_SHOP_NAMES, *, commit=True, original_sequence=None, require_capability=False):
    """Caller owns request authentication. Locks + revisions prevent silent overwrites.

    All changes, including bounded history JSON, commit together. Nothing updates
    job-card WIP, production quantities, OEE, existing urgency or machine state.
    """
    import json
    ids = payload_ids(payload)
    integer(actor_id, 'actor_id')
    cur = conn.cursor(dictionary=True)
    try:
        # Serialize concurrent assignment creation on the existing item row.
        cur.execute(ITEM_SQL + ' WHERE ji.id=%s FOR UPDATE', (ids['job_card_item_id'],))
        item = cur.fetchone()
        if not item:
            raise ConflictError('Job-card item no longer exists.')
        route = fetch_route(cur, item['job_card_no'], lock=True)
        row = eligible_row(item, route, shop_names)
        if not row or row['process_day_id'] != ids['process_day_id']:
            raise ConflictError('Job has moved or its route changed. Refresh before assigning.')
        if not permitted(row['shop_process']):
            raise AccessError('You do not have access to this process.')
        if not row['can_assign']:
            raise ConflictError(row['assignment_block_reason'])
        cur.execute('SELECT id,is_active FROM oee_machines WHERE id=%s FOR UPDATE', (ids['machine_id'],))
        machine = selected_resource(cur.fetchall(), ids['machine_id'], 'Machine')
        if require_capability:
            cur.execute('SELECT machine_no FROM oee_machines WHERE id=%s', (ids['machine_id'],))
            details = cur.fetchone()
            if not details or not supports(details['machine_no'], row['shop_process']):
                raise ConflictError('Selected operation is not configured for this machine. Refresh the machine view.')
        cur.execute('SELECT id,is_active FROM oee_operator_master WHERE id=%s FOR UPDATE', (ids['operator_master_id'],))
        operator = selected_resource(cur.fetchall(), ids['operator_master_id'], 'Operator')
        cur.execute('''SELECT machine_id,operator_master_id,revision,change_history,is_deleted,plan_date,shift_name,machine_sequence
                       FROM cnc_intake_assignments
                       WHERE job_card_item_id=%s AND process_day_id=%s FOR UPDATE''',
                    (ids['job_card_item_id'], ids['process_day_id']))
        previous = cur.fetchone()
        if previous and original_sequence is not None:
            previous['machine_sequence'] = original_sequence
        revision = previous['revision'] if previous else 0
        if revision != ids['expected_revision']:
            raise ConflictError('Another planner changed this assignment. Refresh and retry.')
        history = json.loads(previous['change_history']) if previous else []
        if not isinstance(history, list):
            raise ConflictError('Assignment history needs review.')
        from datetime import timezone
        event = {
            'at': now_ist().isoformat(), 'by_user_id': actor_id,
            'revision': revision+1, 'action': 'assign' if not previous or previous.get('is_deleted') else 'update',
            'old': ({k:(previous.get(k).isoformat() if isinstance(previous.get(k),(date,datetime)) else previous.get(k)) for k in ('machine_id','operator_master_id','plan_date','shift_name','machine_sequence')} if previous and not previous.get('is_deleted') else None),
            'new': {'machine_id':machine['id'], 'operator_master_id':operator['id'], **{k:ids[k] for k in ('plan_date','shift_name','machine_sequence')}},
        }
        history.append(event)
        if len(history) > 1000:
            raise ConflictError('Assignment history limit reached; archive history before further changes.')
        common = (machine['id'],operator['id'],revision+1,actor_id,json.dumps(history),ids['plan_date'],ids['shift_name'],ids['machine_sequence'])
        if previous:
            cur.execute('''UPDATE cnc_intake_assignments
                           SET is_deleted=0,machine_id=%s,operator_master_id=%s,revision=%s,
                               assigned_by_user_id=%s,change_history=%s,plan_date=%s,shift_name=%s,machine_sequence=%s,assigned_at=DATE_ADD(UTC_TIMESTAMP(), INTERVAL 330 MINUTE)
                           WHERE job_card_item_id=%s AND process_day_id=%s''',
                        common+(ids['job_card_item_id'],ids['process_day_id']))
        else:
            cur.execute('''INSERT INTO cnc_intake_assignments
                           (machine_id,operator_master_id,revision,assigned_by_user_id,change_history,plan_date,shift_name,machine_sequence,
                            job_card_item_id,process_day_id,assigned_at)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,DATE_ADD(UTC_TIMESTAMP(), INTERVAL 330 MINUTE))''',
                        common+(ids['job_card_item_id'],ids['process_day_id']))
        if commit: conn.commit()
        return {'job_card_item_id':ids['job_card_item_id'], 'process_day_id':ids['process_day_id'],
                'machine_id':machine['id'], 'operator_master_id':operator['id'], 'revision':revision+1}
    except BaseException:
        conn.rollback()
        raise
    finally:
        cur.close()


def delete_assignment(conn, payload, actor_id, permitted):
    """Remove only the allocation. Retain tombstone revision and audit history."""
    import json
    from datetime import timezone
    fields = {'job_card_item_id','process_day_id','expected_revision'}
    if not isinstance(payload,dict) or set(payload) != fields:
        raise InputError('Supply job_card_item_id, process_day_id and expected_revision')
    ids = {k:integer(payload[k], k) for k in fields}
    integer(actor_id,'actor_id')
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(ITEM_SQL + ' WHERE ji.id=%s FOR UPDATE',(ids['job_card_item_id'],))
        item = cur.fetchone()
        if not item: raise ConflictError('Job-card item no longer exists.')
        row = eligible_row(item,fetch_route(cur,item['job_card_no'],lock=True))
        if not row or row['process_day_id'] != ids['process_day_id']:
            raise ConflictError('Job has moved or its route changed. Refresh before deleting.')
        if not permitted(row['shop_process']):raise AccessError('You do not have access to this process.')
        cur.execute("""SELECT machine_id,operator_master_id,revision,change_history,is_deleted,plan_date,shift_name,machine_sequence
                       FROM cnc_intake_assignments WHERE job_card_item_id=%s AND process_day_id=%s FOR UPDATE""",
                    (ids['job_card_item_id'],ids['process_day_id']))
        previous = cur.fetchone()
        if not previous or previous.get('is_deleted') or previous['revision'] != ids['expected_revision']:
            raise ConflictError('Assignment changed or was already deleted. Refresh and retry.')
        history = json.loads(previous['change_history'])
        if not isinstance(history,list) or len(history)>=1000:raise ConflictError('Assignment history needs review.')
        revision = previous['revision']+1
        history.append({'action':'delete','at':now_ist().isoformat(),
                        'by_user_id':actor_id,'revision':revision,
                        'old':{k:previous[k] for k in ('machine_id','operator_master_id')},'new':None})
        cur.execute("""UPDATE cnc_intake_assignments SET is_deleted=1,revision=%s,
                       assigned_by_user_id=%s,assigned_at=DATE_ADD(UTC_TIMESTAMP(), INTERVAL 330 MINUTE),change_history=%s
                       WHERE job_card_item_id=%s AND process_day_id=%s""",
                    (revision,actor_id,json.dumps(history),ids['job_card_item_id'],ids['process_day_id']))
        conn.commit()
        return {'revision':revision}
    except BaseException:
        conn.rollback();raise
    finally:cur.close()
