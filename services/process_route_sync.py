"""Guarded master edit synchronization, V1. Caller owns transaction.
No schema changes; no writes on import. Pending JC suffixes only.
"""
import json
import re
from services.process_route_service import (
    MasterRoute, MasterStep, RouteError, build_execution_route,
    child_c_policy, load_master_route, process_key, SYSTEM_KEYS, incoming_process_name,
)


def key(name):
    # Match legacy name-based ledger uniqueness more strictly than display casing.
    return re.sub(r'[^a-z0-9]+', '', process_key(name).replace('ø','dia'))


def keys(names):
    return tuple(process_key(x) for x in names)


def validate(names):
    if not isinstance(names, (tuple, list)) or not names:
        raise RouteError('A nonempty Process Master route is required.')
    if any(not isinstance(n, str) or not n.strip() or len(n.strip()) > 100 for n in names):
        raise RouteError('Invalid process name (blank or longer than 100 characters).')
    names = tuple(n.strip() for n in names)
    # Allow repeated occurrences of the same process.
    identities = {}
    for name in names:
        k = key(name)
        identity = process_key(name)
        if not k or (k in identities and identities[k] != identity):
            raise RouteError('Invalid or ambiguous process name.')
        identities[k] = identity
    return names


def desired_for(code, names, item_names):
    if not names:
        return ()
    route = MasterRoute(code, tuple(MasterStep(i, i, n, i) for i, n in enumerate(names, 1)))
    return build_execution_route(route, child_c=child_c_policy(item_names))


def protected(row):
    return bool(row.get('is_completed') or row.get('is_subcontract') or row.get('vendor_name') or
                row.get('subcontract_lead_days') or any(row.get(k) is not None for k in
                ('in_time', 'out_time', 'end_date', 'actual_days', 'lead_date',
                 'subcontract_start_date', 'subcontract_expected_date')))


def plan_suffix(old, new, rows, items, status, *, preserve_active=False):
    """Pure plan: exact common prefix preserved; never move/rename an ID."""
    if str(status or '').casefold() == 'completed':
        return {'status': 'historical'}
    actual = keys(r['process_name'] for r in rows)
    target = keys(new)
    if actual == target:
        return {'status': 'match'}
    if not old or actual != keys(old):
        return {'status': 'legacy_mismatch'}
    if str(status or '').casefold() != 'pending' or not items:
        raise RouteError('Only Pending JCs with active items can be synchronized in V1.')
    # R1 hotfix: keep started JC execution routes on their original sequence.
    # Only defer with positive execution evidence, not arbitrary guard failures.
    if preserve_active:
        execution_stages = set(actual) - {'drawing', 'raw material'}
        if (any(process_key(r.get('wip_status')) in execution_stages or
                any(r.get(k) for k in ('actual_qty','rejected_qty','hold_qty','revoked_qty','merged_qty','rework_qty'))
                for r in items) or
                any(process_key(r['process_name']) in execution_stages and
                    (r.get('is_completed') or r.get('in_time') is not None or r.get('out_time') is not None)
                    for r in rows)):
            return {'status': 'active_preserved'}
    if any(process_key(r.get('wip_status')) not in ('drawing','raw material') or
           any(r.get(k) for k in ('actual_qty','rejected_qty','hold_qty','revoked_qty','merged_qty','rework_qty')) for r in items):
        raise RouteError('Manufacturing WIP or execution quantities exist.')
    if len(set(map(key, actual))) != len(actual) or len(set(map(key,target))) != len(target):
        raise RouteError('Repeated execution stages require occurrence-aware migration.')
    if any(protected(r) for r in rows if process_key(r['process_name']) not in ('drawing','raw material')):
        raise RouteError('Manufacturing execution or planning metadata exists.')
    prefix = 0
    for a,b in zip(actual,target):
        if a != b: break
        prefix += 1
    if prefix < 2 or any(protected(r) for r in rows[prefix:]):
        raise RouteError('The changed suffix contains a protected stage.')
    # Cutting Plan is not yet integrated; keep its existing process ID if any.
    if 'cutting' in actual[prefix:] or 'cutting' in target[prefix:]:
        raise RouteError('Cutting addition/removal/repositioning requires Cutting Plan integration.')
    return {'status':'sync','prefix':prefix,'delete_ids':[r['id'] for r in rows[prefix:]],'new_suffix':tuple(new[prefix:])}


def read(cursor, sql, args=()):
    cursor.execute(sql, args)
    return cursor.fetchall()


def identifier(s):
    return '`' + s.replace('`','``') + '`'


def dependency_columns(cursor):
    """Inspect live schema including non-FK references. Historical backups excluded."""
    result = {}
    for r in read(cursor, '''SELECT c.TABLE_NAME AS t, c.COLUMN_NAME AS c
      FROM information_schema.COLUMNS c JOIN information_schema.TABLES t
      ON t.TABLE_SCHEMA=c.TABLE_SCHEMA AND t.TABLE_NAME=c.TABLE_NAME
      WHERE c.TABLE_SCHEMA=DATABASE() AND t.TABLE_TYPE='BASE TABLE'
      AND c.COLUMN_NAME IN ('job_card_no','source_job_card_no','job_card_item_id','source_item_id',
        'process_day_id','source_process_day_id','old_process_id','next_process_id')'''):
        result.setdefault(r['t'],set()).add(r['c'])
    for r in read(cursor, '''SELECT TABLE_NAME AS t,COLUMN_NAME AS c,REFERENCED_TABLE_NAME AS parent
       FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA=DATABASE()
       AND REFERENCED_TABLE_SCHEMA=DATABASE() AND REFERENCED_TABLE_NAME='job_card_process_days'
       AND REFERENCED_COLUMN_NAME='id' '''):
        result.setdefault(r['t'],set()).add(r['c'])
    return result


EXCLUDE = {'job_cards','job_card_items','job_card_process_days','job_card_upload_reviews',
           'process_master_route_drafts','delivery_date_change_log','advance_plan_so_allocations',
           'dispatch_wo_so_allocations','dispatch_fg_jc_links'}


def check_dependencies(cursor, columns, jc, items, plan):
    ids = [r['id'] for r in items]
    deleted = plan['delete_ids']
    for table, cols in sorted(columns.items()):
        # Immutable backups are not operational dependencies. Unknown live tables fail closed.
        if table.startswith(('bak_','tmp_')) or '_bak_' in table or '_snapshot_' in table:
            continue
        # Excluded tables have no execution-stage references in the supplied schema.
        if table in EXCLUDE and not (cols - {'job_card_no','source_job_card_no','job_card_item_id','source_item_id'}):
            continue
        conditions, args = [], []
        for col in sorted(cols):
            vals = [jc] if col in ('job_card_no','source_job_card_no') else ids if col in ('job_card_item_id','source_item_id') else deleted
            if vals:
                conditions.append(identifier(col)+' IN ('+','.join(['%s']*len(vals))+')')
                args.extend(vals)
        if not conditions:
            continue
        query = 'SELECT * FROM '+identifier(table)+' WHERE '+' OR '.join(conditions)
        if table == 'cutting_plans':
            for r in read(cursor,query+' FOR UPDATE',tuple(args)):
                if not (r.get('source_type')=='AUTO' and r.get('status')=='Draft' and r.get('plan_batch_no') is None and
                        not r.get('completed_qty') and r.get('released_at') is None and r.get('actual_completed_at') is None and
                        r.get('last_actual_at') is None and r.get('source_process_day_id') not in deleted):
                    raise RouteError('Protected Cutting Plan dependency for '+jc)
            continue
        if read(cursor,query+' LIMIT 1 FOR UPDATE',tuple(args)):
            raise RouteError('Dependent records in '+table+' for '+jc)


def assert_safe_schema(cursor):
    # DDL auto-commits. Audit table must already exist and all written tables transactional.
    names = ('items','processes','item_processes','job_card_process_days','job_card_items','job_card_upload_reviews','process_master_change_log')
    rows = read(cursor, 'SELECT TABLE_NAME AS t,ENGINE AS e FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN ('+','.join(['%s']*len(names))+')',names)
    if {r['t'] for r in rows if str(r['e']).lower()=='innodb'} != set(names):
        raise RouteError('Required transactional schema is missing or changed.')
    # Allow the known material-update trigger only when updating total_days; reject any other relevant trigger.
    for r in read(cursor, '''SELECT TRIGGER_NAME AS n, EVENT_OBJECT_TABLE AS t, EVENT_MANIPULATION AS e,
            ACTION_STATEMENT AS body FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=DATABASE()'''):
        if r['t'] not in names: continue
        if r['t']=='job_card_items' and r['e']=='UPDATE' and r['n']=='trg_sync_cutting_plan_material' and re.sub(r'\s+', '', r['body']).lower() == re.sub(r'\s+', '', '''BEGIN IF NOT (NEW.material <=> OLD.material) THEN UPDATE cutting_plans SET material_spec = NEW.material WHERE source_type = 'AUTO' AND status = 'Draft' AND plan_batch_no IS NULL AND source_item_id = NEW.id; END IF; END''').lower():
            continue
        raise RouteError('Unverified trigger on route-write table: '+r['n'])


def update_master_route(cursor, item_code, names, *, actor, remark, origin, oee_context=False):
    """Same transaction for both entry points. No commits/DDL in service."""
    names = validate(tuple(incoming_process_name(n) for n in validate(names)))
    assert_safe_schema(cursor)
    if not read(cursor,'SELECT item_code FROM items WHERE item_code=%s FOR UPDATE',(item_code,)):
        raise RouteError('Item not found: '+item_code)
    read(cursor,'SELECT id FROM item_processes WHERE item_code=%s ORDER BY step_no,id FOR UPDATE',(item_code,))
    try:
        old = tuple(s.process_name for s in load_master_route(cursor,item_code).steps)
    except RouteError as e:
        if not str(e).startswith('PROCESS_ROUTE_NOT_FOUND:'): raise
        old = ()
    result = {'synced':[], 'legacy_deferred':[], 'active_preserved':[], 'completed_preserved':[], 'matching':[], 'removed':0,'added':0}
    if keys(old)==keys(names):
        return result
    if oee_context:
        raise RouteError('OEE active-route editing requires the upcoming active-operation reconciliation step. No route was changed.')
    columns=dependency_columns(cursor)
    cards=read(cursor,'SELECT job_card_no,final_status FROM job_cards WHERE child_code=%s ORDER BY job_card_no FOR UPDATE',(item_code,))
    plans=[]
    for card in cards:
        jc=card['job_card_no']
        if str(card['final_status'] or '').casefold()=='completed':
            result['completed_preserved'].append(jc); continue
        items=read(cursor,'SELECT * FROM job_card_items WHERE job_card_no=%s AND COALESCE(is_deleted,0)=0 ORDER BY id FOR UPDATE',(jc,))
        if not items:
            result['legacy_deferred'].append(jc); continue
        item_names=[r['item_name'] for r in items]
        rows=read(cursor,'SELECT * FROM job_card_process_days WHERE job_card_no=%s ORDER BY id FOR UPDATE',(jc,))
        # Allow repeated master routes for new JCs only.
        # Do not migrate existing execution histories.
        if len(set(keys(names))) != len(names):
            desired = desired_for(item_code,names,item_names)
            actual = keys(r['process_name'] for r in rows)
            if actual == keys(desired):
                result['matching'].append(jc)
            else:
                result['legacy_deferred'].append(jc)
            continue
        try:
            plan=plan_suffix(desired_for(item_code,old,item_names),desired_for(item_code,names,item_names),rows,items,card['final_status'],
                             preserve_active=origin in ('JC_REVIEW','PROCESS_MASTER'))
            if plan['status']=='sync':
                check_dependencies(cursor,columns,jc,items,plan)
                plans.append((jc,rows,plan))
            else:
                result[{'match':'matching','legacy_mismatch':'legacy_deferred','active_preserved':'active_preserved','historical':'completed_preserved'}[plan['status']]].append(jc)
        except RouteError as exc:
            raise RouteError('JC '+jc+': '+str(exc)+' No Process Master change saved.') from exc
    # Resolve canonical process IDs without creating ambiguous names.
    pids=[]
    for n in names:
        rows=read(cursor,'SELECT id,process_name FROM processes WHERE LOWER(TRIM(process_name))=LOWER(TRIM(%s)) FOR UPDATE',(n,))
        if len(rows)>1 or (rows and process_key(rows[0]['process_name'])!=process_key(n)):
            raise RouteError('Ambiguous process identity: '+n)
        if rows: pids.append(rows[0]['id'])
        else:
            cursor.execute('INSERT INTO processes (process_name) VALUES (%s)',(n,)); pids.append(cursor.lastrowid)
    cursor.execute('DELETE FROM item_processes WHERE item_code=%s',(item_code,))
    for i,pid in enumerate(pids,1):
        cursor.execute('INSERT INTO item_processes (item_code,step_no,process_id) VALUES (%s,%s,%s)',(item_code,i,pid))
    master=load_master_route(cursor,item_code)
    if keys(s.process_name for s in master.steps)!=keys(names):
        raise RouteError('Master route readback failed.')
    defaults={key(r['process_name']):int(r['default_days'] or 0) for r in read(cursor,'SELECT process_name,default_days FROM process_default_days')}
    for jc,rows,plan in plans:
        ids=plan['delete_ids']; prefix=plan['prefix']; old_days={key(r['process_name']):int(r['days'] or 0) for r in rows}
        if ids:
            cursor.execute('DELETE FROM job_card_process_days WHERE job_card_no=%s AND id IN ('+','.join(['%s']*len(ids))+') AND COALESCE(is_completed,0)=0 AND in_time IS NULL',(jc,*ids))
            if cursor.rowcount!=len(ids): raise RouteError('Concurrent stage change: '+jc)
        for n in plan['new_suffix']:
            cursor.execute('INSERT INTO job_card_process_days (job_card_no,process_name,days,is_completed) VALUES (%s,%s,%s,0)',(jc,n,old_days.get(key(n),defaults.get(key(n),0))))
        actual=read(cursor,'SELECT id,process_name,days FROM job_card_process_days WHERE job_card_no=%s ORDER BY id',(jc,))
        expected=tuple(r['process_name'] for r in rows[:prefix])+plan['new_suffix']
        if keys(r['process_name'] for r in actual)!=keys(expected) or [r['id'] for r in actual[:prefix]]!=[r['id'] for r in rows[:prefix]]:
            raise RouteError('Execution route readback failed: '+jc)
        cursor.execute('UPDATE job_card_items SET total_days=%s WHERE job_card_no=%s AND COALESCE(is_deleted,0)=0',(sum(int(r['days'] or 0) for r in actual),jc))
        result['synced'].append(jc); result['removed']+=len(ids); result['added']+=len(plan['new_suffix'])
    cursor.execute('''INSERT INTO process_master_change_log (item_code,action_type,old_data,new_data,change_remark,changed_by)
        VALUES (%s,%s,%s,%s,%s,%s)''',(item_code,'CENTRAL_ROUTE_SYNC_V1',json.dumps({'route':old}),json.dumps({'route':names,'origin':origin,'sync':result}),remark,actor))
    return result


def sync_message(result):
    return ('Process Master saved. Synced %d JC(s); %d historical mismatches deferred; %d active JCs preserved; %d completed JCs preserved.' %
            (len(result['synced']),len(result['legacy_deferred']),len(result.get('active_preserved', [])),len(result['completed_preserved'])))
