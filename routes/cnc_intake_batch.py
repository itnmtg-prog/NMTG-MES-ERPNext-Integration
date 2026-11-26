"""Atomic panel save. Existing selected slots can be reordered without collisions."""
from routes.cnc_intake_service import InputError, ConflictError, integer, save_assignment
from routes.cnc_intake_plan import plan_fields

def save_batch(conn, payload, actor, permitted, *, require_capability=False):
    if not isinstance(payload, dict) or set(payload) != {'jobs','machine_id','operator_master_id','plan_date','shift_name'}:
        raise InputError('Supply jobs, machine, operator, date and shift.')
    jobs = payload['jobs']
    if not isinstance(jobs,list) or not 1 <= len(jobs) <= 200:
        raise InputError('Select between 1 and 200 job-card operations.')
    machine = integer(payload['machine_id'],'machine_id')
    operator = integer(payload['operator_master_id'],'operator_master_id')
    checked=[]
    for job in jobs:
        if not isinstance(job,dict) or set(job) != {'job_card_item_id','process_day_id','expected_revision'}:
            raise InputError('Invalid selected job.')
        checked.append(plan_fields(dict(job,plan_date=payload['plan_date'],shift_name=payload['shift_name'],machine_sequence=1)))
    if not checked[0]['plan_date']: raise InputError('Choose a plan date and shift.')
    keys=[(j['job_card_item_id'],j['process_day_id']) for j in checked]
    if len(set(keys))!=len(keys): raise InputError('A job operation was selected twice.')
    if getattr(conn,'autocommit',False): conn.autocommit=False
    cur=conn.cursor(dictionary=True)
    try:
        # Lock target machine for consistent queue allocation, even for an empty queue.
        cur.execute('SELECT id FROM oee_machines WHERE id=%s FOR UPDATE',(machine,))
        if not cur.fetchone(): raise ConflictError('Machine no longer exists.')
        old={}
        for key in sorted(keys):
            cur.execute('SELECT revision,is_deleted,machine_id,plan_date,shift_name,machine_sequence FROM cnc_intake_assignments WHERE job_card_item_id=%s AND process_day_id=%s FOR UPDATE',key)
            old[key]=cur.fetchone()
        for job,key in zip(checked,keys):
            if (old[key]['revision'] if old[key] else 0)!=job['expected_revision']:
                raise ConflictError('A selected assignment changed. Close the panel, refresh and retry.')
        retained=sorted(o['machine_sequence'] for o in old.values() if o and not o['is_deleted'] and o['machine_id']==machine and str(o['plan_date'])==payload['plan_date'] and o['shift_name']==payload['shift_name'] and o['machine_sequence'])
        cur.execute('SELECT COALESCE(MAX(machine_sequence),0) AS last_sequence FROM cnc_intake_assignments WHERE is_deleted=0 AND machine_id=%s AND plan_date=%s AND shift_name=%s FOR UPDATE',(machine,payload['plan_date'],payload['shift_name']))
        last=int(cur.fetchone()['last_sequence'])
        slots=retained+list(range(last+1,last+1+len(jobs)-len(retained)))
        if max(slots)>9999: raise ConflictError('Machine queue exceeds 9999 positions.')
        for key in sorted(keys):
            if old[key]:
                cur.execute('UPDATE cnc_intake_assignments SET machine_sequence=NULL WHERE job_card_item_id=%s AND process_day_id=%s',key)
        result=[]
        for job,key,sequence in zip(checked,keys,slots):
            data=dict(job,machine_id=machine,operator_master_id=operator,machine_sequence=sequence)
            saved=save_assignment(conn,data,actor,permitted,commit=False,original_sequence=old[key]['machine_sequence'] if old[key] else None, **({'require_capability': True} if require_capability else {}))
            result.append(dict(saved,machine_sequence=sequence))
        conn.commit()
        return result
    except BaseException:
        conn.rollback()
        raise
    finally:
        cur.close()
