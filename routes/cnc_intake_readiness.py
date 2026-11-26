from routes.cnc_intake_time import now_ist, ist_iso
"""Planning readiness. Production quantities are read-only."""
import json
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
from routes.cnc_intake_service import (
    InputError, ConflictError, AccessError, integer, norm, batches,
    ITEM_SQL, fetch_route, eligible_row,
)

DDL = '''CREATE TABLE IF NOT EXISTS cnc_intake_readiness (
    job_card_item_id INT NOT NULL,
    process_day_id INT NOT NULL,
    tool_status VARCHAR(16) NOT NULL DEFAULT 'unchecked',
    fixture_status VARCHAR(16) NOT NULL DEFAULT 'unchecked',
    docs_status VARCHAR(16) NOT NULL DEFAULT 'unchecked',
    revision INT NOT NULL DEFAULT 0,
    updated_by_user_id INT NOT NULL,
    updated_at DATETIME NOT NULL,
    change_history LONGTEXT NOT NULL,
    PRIMARY KEY(job_card_item_id,process_day_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4'''
FIELDS = {'tool': 'tool_status', 'fixture': 'fixture_status', 'docs': 'docs_status'}
STATES = ('unchecked', 'available', 'unavailable')

def number(value):
    try:
        n = Decimal(str(value))
        return n if n.is_finite() and n >= 0 else None
    except (InvalidOperation, ValueError, TypeError):
        return None

def material_state(row, route, ledger):
    """Ledger counts good quantity passed forward, not raw stock or rejected pieces."""
    route = sorted(route, key=lambda r:r['id'])
    index = next((i for i,r in enumerate(route) if r['id']==row['process_day_id']), None)
    result = {'state':'unchecked','passed_qty':None,'previous_process':None,'reason':'Previous operation cannot be verified.'}
    if index is None or index == 0:
        return result
    previous = route[index-1]
    name = norm(previous['process_name'])
    result['previous_process'] = previous['process_name']
    if sum(norm(r['process_name']) == name for r in route) != 1:
        result['reason'] = 'Repeated previous process name: ledger cannot identify its occurrence.'
        return result
    if name in ledger:
        passed = number(ledger[name].get('qty_moved_out'))
        required = number(row.get('job_card_quantity'))
        result['passed_qty'] = str(passed) if passed is not None else None
        if passed is None or required is None or required <= 0:
            result['reason'] = 'Quantity is missing or invalid; material cannot be confirmed.'
        else:
            result['state'] = 'available' if passed >= required else 'partial' if passed > 0 else 'waiting'
            result['reason'] = f'{passed} / {required} good pieces passed from {previous["process_name"]}.'
    elif not ledger and previous.get('is_completed') == 1:
        result.update(state='available', reason='Previous operation marked completed (legacy entry; no quantity ledger).')
    else:
        result.update(state='waiting', reason='Waiting for completion/quantity from the previous operation.')
    return result

def enrich_rows(cur, rows):
    if not rows:return rows
    ids = [r['job_card_item_id'] for r in rows]
    metadata, ledgers, checks, routes = {}, {}, {}, {}
    for chunk in batches(ids):
        ph=','.join(['%s']*len(chunk))
        cur.execute('SELECT ji.id,jc.so_no,jc.customer_name FROM job_card_items ji JOIN job_cards jc ON jc.job_card_no=ji.job_card_no WHERE ji.id IN ('+ph+')',tuple(chunk))
        metadata.update({r['id']:r for r in cur.fetchall()})
        cur.execute('SELECT job_card_item_id,process_name,qty_moved_out FROM job_card_stage_qty WHERE job_card_item_id IN ('+ph+') ORDER BY id',tuple(chunk))
        for r in cur.fetchall():ledgers.setdefault(r['job_card_item_id'],{})[norm(r['process_name'])]=r
        cur.execute('''SELECT r.*,COALESCE(NULLIF(u.full_name,''),u.username) AS updated_by_name
            FROM cnc_intake_readiness r LEFT JOIN users u ON u.id=r.updated_by_user_id
            WHERE r.job_card_item_id IN ('''+ph+')',tuple(chunk))
        for r in cur.fetchall():checks[(r['job_card_item_id'],r['process_day_id'])]=r
    for chunk in batches(sorted({r['job_card_no'] for r in rows})):
        cur.execute('SELECT id,job_card_no,process_name,is_completed FROM job_card_process_days WHERE job_card_no IN ('+','.join(['%s']*len(chunk))+') ORDER BY id',tuple(chunk))
        for r in cur.fetchall():routes.setdefault(r['job_card_no'],[]).append(r)
    for row in rows:
        meta=metadata.get(row['job_card_item_id'],{})
        row.update(sales_order_no=meta.get('so_no'),customer_name=meta.get('customer_name'))
        check=checks.get((row['job_card_item_id'],row['process_day_id']),{})
        row['material_readiness']=material_state(row,routes.get(row['job_card_no'],[]),ledgers.get(row['job_card_item_id'],{}))
        row['readiness']={k:check.get(v,'unchecked') for k,v in FIELDS.items()}
        row['readiness_revision']=check.get('revision',0)
        row['readiness_updated_by']=check.get('updated_by_name')
        row['readiness_updated_at']=ist_iso(check.get('updated_at'))
    return rows

def save_readiness(conn, payload, actor_id, permitted):
    required={'job_card_item_id','process_day_id','expected_revision','chip','state'}
    if not isinstance(payload,dict) or set(payload)!=required:raise InputError('Supply item, operation, expected revision, chip and state.')
    ids={k:integer(payload[k],k,0 if k=='expected_revision' else 1) for k in ('job_card_item_id','process_day_id','expected_revision')}
    chip,state=payload['chip'],payload['state']
    if not isinstance(chip,str) or chip not in FIELDS or not isinstance(state,str) or state not in STATES:raise InputError('Invalid manual readiness check.')
    integer(actor_id,'actor_id')
    cur=conn.cursor(dictionary=True)
    try:
        cur.execute(ITEM_SQL+' WHERE ji.id=%s FOR UPDATE',(ids['job_card_item_id'],))
        item=cur.fetchone()
        row=eligible_row(item,fetch_route(cur,item['job_card_no'],lock=True)) if item else None
        if not row or row['process_day_id']!=ids['process_day_id']:raise ConflictError('Job moved or route changed. Refresh first.')
        if not permitted(row['shop_process']):raise AccessError('You do not have access to this process.')
        if not row['can_assign']:raise ConflictError(row['assignment_block_reason'])
        cur.execute('SELECT * FROM cnc_intake_readiness WHERE job_card_item_id=%s AND process_day_id=%s FOR UPDATE',(ids['job_card_item_id'],ids['process_day_id']))
        old=cur.fetchone() or {}
        revision=old.get('revision',0)
        if revision!=ids['expected_revision']:raise ConflictError('Another planner updated readiness. Refresh and retry.')
        history=json.loads(old.get('change_history','[]'))
        if not isinstance(history,list) or len(history)>=1000:raise ConflictError('Readiness history needs review.')
        history.append({'at':now_ist().isoformat(),'by_user_id':actor_id,'chip':chip,'old':old.get(FIELDS[chip],'unchecked'),'new':state,'revision':revision+1})
        values={k:old.get(v,'unchecked') for k,v in FIELDS.items()};values[chip]=state
        cur.execute('''INSERT INTO cnc_intake_readiness
            (job_card_item_id,process_day_id,tool_status,fixture_status,docs_status,revision,updated_by_user_id,updated_at,change_history)
            VALUES (%s,%s,%s,%s,%s,%s,%s,DATE_ADD(UTC_TIMESTAMP(), INTERVAL 330 MINUTE),%s)
            ON DUPLICATE KEY UPDATE tool_status=VALUES(tool_status),fixture_status=VALUES(fixture_status),docs_status=VALUES(docs_status),
            revision=VALUES(revision),updated_by_user_id=VALUES(updated_by_user_id),updated_at=DATE_ADD(UTC_TIMESTAMP(), INTERVAL 330 MINUTE),change_history=VALUES(change_history)''',
            (ids['job_card_item_id'],ids['process_day_id'],values['tool'],values['fixture'],values['docs'],revision+1,actor_id,json.dumps(history)))
        conn.commit()
        return {'revision':revision+1,'readiness':values}
    except BaseException:
        conn.rollback();raise
    finally:cur.close()
