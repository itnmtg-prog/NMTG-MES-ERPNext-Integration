from routes.cnc_intake_time import now_ist, ist_iso
"""One saved assignment is shared by intake, plan list and print."""
import json
from datetime import date,datetime,timezone
from routes.cnc_intake_service import InputError,ConflictError,AccessError,integer,ITEM_SQL,fetch_route,eligible_row,batches
SHIFTS=('Shift 1','Shift 2')

def plan_fields(payload):
    fields={'job_card_item_id','process_day_id','expected_revision','plan_date','shift_name','machine_sequence'}
    if not isinstance(payload,dict) or set(payload)!=fields:raise InputError('Supply item, operation, revision, plan date, shift and sequence.')
    result={k:integer(payload[k],k,0 if k=='expected_revision' else 1) for k in ('job_card_item_id','process_day_id','expected_revision')}
    if all(payload[k] is None for k in ('plan_date','shift_name','machine_sequence')):
        return result|dict(plan_date=None,shift_name=None,machine_sequence=None)
    value=payload['plan_date']
    if not isinstance(value,str):raise InputError('Choose a plan date.')
    try:parsed=date.fromisoformat(value)
    except ValueError:raise InputError('Invalid plan date.') from None
    if parsed.isoformat()!=value or parsed.year<2000:raise InputError('Invalid plan date.')
    if payload['shift_name'] not in SHIFTS:raise InputError('Choose Shift 1 or Shift 2.')
    sequence=integer(payload['machine_sequence'],'machine_sequence')
    if sequence>9999:raise InputError('Sequence must be between 1 and 9999.')
    return result|dict(plan_date=value,shift_name=payload['shift_name'],machine_sequence=sequence)

def save_plan(conn,payload,actor_id,permitted):
    data=plan_fields(payload);integer(actor_id,'actor_id');cur=conn.cursor(dictionary=True)
    try:
        cur.execute(ITEM_SQL+' WHERE ji.id=%s FOR UPDATE',(data['job_card_item_id'],))
        item=cur.fetchone()
        if not item:raise ConflictError('Job-card item no longer exists.')
        route=fetch_route(cur,item['job_card_no'],lock=True)
        target=next((r for r in route if r['id']==data['process_day_id']),None)
        if not target:raise ConflictError('Operation no longer exists.')
        if not permitted(target['process_name']):raise AccessError('You do not have access to this process.')
        row=eligible_row(item,route)
        # Removing a schedule is allowed even after a job moves, so obsolete slots can be released.
        if data['plan_date'] is not None and (not row or row['process_day_id']!=data['process_day_id'] or not row['can_assign']):
            raise ConflictError('Job moved, completed or is subcontracted. Refresh the plan.')
        cur.execute('SELECT * FROM cnc_intake_assignments WHERE job_card_item_id=%s AND process_day_id=%s FOR UPDATE',(data['job_card_item_id'],data['process_day_id']))
        old=cur.fetchone()
        if not old or old.get('is_deleted') or old['revision']!=data['expected_revision']:raise ConflictError('Assignment changed or was deleted. Refresh and retry.')
        if data['plan_date'] is not None:
            cur.execute('SELECT id,is_active FROM oee_machines WHERE id=%s FOR UPDATE',(old['machine_id'],));machine=cur.fetchone()
            cur.execute('SELECT id,is_active FROM oee_operator_master WHERE id=%s FOR UPDATE',(old['operator_master_id'],));operator=cur.fetchone()
            if not machine or not machine['is_active'] or not operator or not operator['is_active']:raise ConflictError('Assigned machine or operator is inactive.')
            cur.execute('''SELECT job_card_item_id FROM cnc_intake_assignments WHERE is_deleted=0 AND machine_id=%s
                AND plan_date=%s AND shift_name=%s AND machine_sequence=%s
                AND NOT (job_card_item_id=%s AND process_day_id=%s) LIMIT 1 FOR UPDATE''',
                (old['machine_id'],data['plan_date'],data['shift_name'],data['machine_sequence'],data['job_card_item_id'],data['process_day_id']))
            if cur.fetchone():raise ConflictError('That machine sequence is already occupied for this date and shift. Choose another number.')
        history=json.loads(old['change_history'])
        if not isinstance(history,list) or len(history)>=1000:raise ConflictError('Assignment history needs review.')
        previous={k:str(old[k]) if old.get(k) is not None else None for k in ('plan_date','shift_name','machine_sequence')}
        values={k:data[k] for k in ('plan_date','shift_name','machine_sequence')}
        history.append({'action':'schedule' if data['plan_date'] else 'unschedule','at':now_ist().isoformat(),'by_user_id':actor_id,'revision':old['revision']+1,'old':previous,'new':values})
        cur.execute('''UPDATE cnc_intake_assignments SET plan_date=%s,shift_name=%s,machine_sequence=%s,
            revision=%s,assigned_by_user_id=%s,assigned_at=DATE_ADD(UTC_TIMESTAMP(), INTERVAL 330 MINUTE),change_history=%s
            WHERE job_card_item_id=%s AND process_day_id=%s''',
            (data['plan_date'],data['shift_name'],data['machine_sequence'],old['revision']+1,actor_id,json.dumps(history),data['job_card_item_id'],data['process_day_id']))
        conn.commit();return values|{'revision':old['revision']+1}
    except BaseException as error:
        conn.rollback()
        if getattr(error,'errno',None)==1062:raise ConflictError('Machine sequence occupied. Refresh and choose another number.') from None
        raise
    finally:cur.close()

def list_plan(cur,permitted):
    cur.execute('''SELECT a.job_card_item_id,a.process_day_id,a.machine_id,a.operator_master_id,a.revision,
        a.plan_date,a.shift_name,a.machine_sequence,a.assigned_at,
        ji.job_card_no,ji.item_name,ji.job_card_qty AS job_card_quantity,ji.delivery_date,ji.is_priority AS urgent,
        ji.wip_status,ji.is_deleted,jc.final_status,jc.work_order_no,jc.so_no AS sales_order_no,jc.child_code AS item_code,
        p.process_name AS shop_process,p.is_completed,p.is_subcontract,
        m.machine_no,m.zone,m.is_active AS machine_active,o.operator_name,o.employee_no,o.is_active AS operator_active,
        COALESCE(NULLIF(u.full_name,''),u.username) AS last_updated_by
        FROM cnc_intake_assignments a JOIN job_card_items ji ON ji.id=a.job_card_item_id
        JOIN job_cards jc ON jc.job_card_no=ji.job_card_no
        JOIN job_card_process_days p ON p.id=a.process_day_id AND p.job_card_no=ji.job_card_no
        LEFT JOIN oee_machines m ON m.id=a.machine_id LEFT JOIN oee_operator_master o ON o.id=a.operator_master_id
        LEFT JOIN users u ON u.id=a.assigned_by_user_id WHERE a.is_deleted=0 ORDER BY a.plan_date,m.zone,m.machine_no,a.shift_name,a.machine_sequence,ji.id''')
    rows=[r for r in cur.fetchall() if permitted(r['shop_process'])];routes={}
    for chunk in batches(sorted({r['job_card_no'] for r in rows})):
        cur.execute('SELECT id,job_card_no,process_name,is_completed,is_subcontract FROM job_card_process_days WHERE job_card_no IN ('+','.join(['%s']*len(chunk))+') ORDER BY id',tuple(chunk))
        for step in cur.fetchall():routes.setdefault(step['job_card_no'],[]).append(step)
    for r in rows:
        item=dict(id=r['job_card_item_id'],job_card_no=r['job_card_no'],wip_status=r['wip_status'],job_card_qty=r['job_card_quantity'],delivery_date=r['delivery_date'],is_priority=r['urgent'],is_deleted=r['is_deleted'],final_status=r['final_status'])
        current=eligible_row(item,routes.get(r['job_card_no'],[]))
        r['assigned_at']=ist_iso(r.get('assigned_at'))
        r['can_schedule']=bool(current and current['process_day_id']==r['process_day_id'] and current['can_assign'] and r['machine_active'] and r['operator_active'])
        r['plan_status']='Scheduled' if r['plan_date'] else 'Unscheduled'
        if not r['can_schedule']:r['plan_status']='Needs review'
        for key in ('plan_date','delivery_date'):
            if r[key] is not None:r[key]=r[key].isoformat()
    return rows
