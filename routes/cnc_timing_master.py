import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from routes.cnc_intake_capabilities import process_label
from routes.cnc_intake_service import InputError, AccessError, ConflictError

DDL = (
"""CREATE TABLE IF NOT EXISTS cnc_time_standard (
 timing_key CHAR(64) PRIMARY KEY,
 part VARCHAR(180) NOT NULL,
 model VARCHAR(240) NOT NULL,
 size_label VARCHAR(180) NOT NULL,
 operation VARCHAR(180) NOT NULL,
 cycle DECIMAL(10,3) NOT NULL,
 handling DECIMAL(10,3) NOT NULL,
 actor BIGINT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
"""CREATE TABLE IF NOT EXISTS cnc_run_time (
 item_id BIGINT NOT NULL,
 step_id BIGINT NOT NULL,
 machine_id BIGINT NOT NULL,
 part VARCHAR(180) NOT NULL,
 model VARCHAR(240) NOT NULL,
 size_label VARCHAR(180) NOT NULL,
 cycle DECIMAL(10,3) NOT NULL,
 handling DECIMAL(10,3) NOT NULL,
 setup DECIMAL(10,3) NOT NULL,
 setup_source VARCHAR(8) NOT NULL,
 revision INT NOT NULL,
 actor BIGINT NOT NULL,
 PRIMARY KEY(item_id,step_id,machine_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""
)

def norm(value):
    return ' '.join(str(value or '').casefold().split())

def key(part, model, size, operation):
    size = re.sub(r'\\s*[x×]\\s*', 'x', norm(size))
    parts = [norm(part), norm(model), size, norm(operation)]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()

def minutes(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise InputError('Enter minutes in each timing field.')
    if (not number.is_finite() or not 0 <= number <= 9999999
            or number != number.quantize(Decimal('.001'))):
        raise InputError('Use nonnegative minutes with at most three decimal places.')
    return number

def context(cur, data, permit, write=False):
    ids = tuple(int(data[k]) for k in ('item', 'step', 'machine'))
    cur.execute("""
        SELECT ji.item_name, ji.part, ji.size, ji.job_card_qty,
               jc.child_code, p.process_name, m.machine_no
        FROM job_card_items ji
        JOIN job_cards jc ON jc.job_card_no=ji.job_card_no
        JOIN job_card_process_days p
          ON p.job_card_no=ji.job_card_no AND p.id=%s
        JOIN oee_machines m ON m.id=%s AND m.is_active=1
        WHERE ji.id=%s AND COALESCE(ji.is_deleted,0)=0
    """ + (' FOR UPDATE' if write else ''), (ids[1],ids[2],ids[0]))
    job = cur.fetchone()
    if not job:
        raise ConflictError('Job or machine changed. Refresh the drawer.')
    if not permit(job['process_name']):
        raise AccessError('Process access required.')

    op = process_label(job['process_name'])
    cur.execute("""
        SELECT * FROM cnc_run_time
        WHERE item_id=%s AND step_id=%s AND machine_id=%s
    """, ids)
    run = cur.fetchone() or {}

    name = str(job['item_name'] or '').strip()
    part = str(job['part'] or '').strip()
    size = str(job['size'] or '').strip()
    cur.execute("""
        SELECT DISTINCT model_name, part_name, size
        FROM process_master WHERE model_name=%s
    """, (name,))
    candidates = [
        p for p in cur.fetchall()
        if (not part or norm(p['part_name']) == norm(part))
        and (not size or norm(p['size']) == norm(size))
    ]
    if len(candidates) == 1:
        part = part or str(candidates[0]['part_name'] or '').strip()
        size = size or str(candidates[0]['size'] or '').strip()

    model = name
    if size and norm(name).endswith(norm(size)):
        model = name[:len(name)-len(size)].rstrip(' :-') or name

    def field(k, default, limit):
        value = str(data.get(k, run.get(k, default)) or '').strip()
        if len(value) > limit:
            raise InputError(k + ' is too long.')
        return value

    part = field('part', part, 180)
    model = field('model', model, 240)
    size = field('size_label', size, 180)

    keys = [key(part,model,size,op), key(part,model,'',op)]
    cur.execute("""
        SELECT timing_key,cycle,handling FROM cnc_time_standard
        WHERE timing_key IN (%s,%s)
    """, tuple(keys))
    standards = {r['timing_key']:r for r in cur.fetchall()}
    best = standards.get(keys[0]) or standards.get(keys[1]) or {}
    source = 'Enter timing'
    if best:
        source = 'Size standard' if size and keys[0] in standards else 'Model default'

    cur.execute("""
        SELECT SUM(l.loss_minutes) AS setup FROM oee_entries e
        JOIN job_cards jc
          ON jc.job_card_no=(e.job_card_no COLLATE utf8mb4_unicode_ci)
        JOIN oee_entry_losses l
          ON l.oee_entry_id=e.id AND l.loss_code_snapshot='A7'
        WHERE jc.child_code=%s AND e.machine_id=%s
          AND LOWER(TRIM(e.process_name)) IN (%s,%s)
        GROUP BY e.id,e.entry_date
        ORDER BY e.entry_date DESC,e.id DESC LIMIT 1
    """, (job['child_code'], ids[2], norm(op),
          'cnc machining' if norm(op)=='finish operation' else norm(op)))
    a7 = (cur.fetchone() or {}).get('setup')

    use_run = bool(run) and all(
        norm(run[k]) == norm(v)
        for k,v in [('part',part),('model',model),('size_label',size)]
    )
    saved = run if use_run else best
    return dict(
        part=part, model=model, size_label=size, operation=op,
        qty=job['job_card_qty'], cycle=saved.get('cycle'),
        handling=saved.get('handling'), setup=run.get('setup',a7),
        a7=a7, source='Accepted for run' if use_run else source,
        revision=run.get('revision',0)
    ), ids

def save(cur, data, permit, actor):
    ctx, ids = context(cur,data,permit,True)
    if data.get('revision') != ctx['revision']:
        raise ConflictError('Timing changed. Reopen the editor.')
    scope = data.get('scope')
    if scope not in ('run','size','model'):
        raise InputError('Choose a timing scope.')

    part,model,size,op = (
        ctx[k] for k in ('part','model','size_label','operation')
    )
    if scope!='run' and (not part or not model or (scope=='size' and not size)):
        raise InputError('Enter part and model, and a size for a size standard.')

    cycle,handling = (minutes(data.get(k)) for k in ('cycle','handling'))
    if cycle == 0:
        raise InputError('Cycle must be greater than zero.')
    setup = minutes(ctx['a7'] if ctx['a7'] is not None else data.get('setup'))

    if scope != 'run':
        variant = size if scope=='size' else ''
        cur.execute("""
            INSERT INTO cnc_time_standard
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE
              cycle=VALUES(cycle), handling=VALUES(handling), actor=VALUES(actor)
        """, (key(part,model,variant,op),part,model,variant,op,cycle,handling,actor))

    cur.execute("""
        INSERT INTO cnc_run_time
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
          part=VALUES(part), model=VALUES(model), size_label=VALUES(size_label),
          cycle=VALUES(cycle), handling=VALUES(handling), setup=VALUES(setup),
          setup_source=VALUES(setup_source), revision=VALUES(revision),
          actor=VALUES(actor)
    """, (*ids,part,model,size,cycle,handling,setup,
          'A7' if ctx['a7'] is not None else 'manual',ctx['revision']+1,actor))

def accepted(cur, rows):
    by_job = {(j['job_card_item_id'],j['process_day_id']):j for j in rows}
    ids = sorted({k[0] for k in by_job})
    for i in range(0,len(ids),400):
        batch = ids[i:i+400]
        cur.execute(
            'SELECT * FROM cnc_run_time WHERE item_id IN ('
            + ','.join(['%s']*len(batch)) + ')',tuple(batch)
        )
        for record in cur.fetchall():
            job = by_job.get((record['item_id'],record['step_id']))
            if job is not None:
                job.setdefault('item_times',{})[str(record['machine_id'])] = {
                    k:float(record[k]) for k in ('cycle','handling','setup')
                }

def capacity(cur, date):
    cur.execute("""
        SELECT a.machine_id, a.shift_name, COUNT(*) AS jobs,
          SUM(CASE WHEN t.item_id IS NULL OR j.job_card_qty IS NULL
                   THEN 1 ELSE 0 END) AS pending,
          SUM(j.job_card_qty*(t.cycle+t.handling)+t.setup) AS used
        FROM cnc_intake_assignments a
        JOIN job_card_items j ON j.id=a.job_card_item_id
        LEFT JOIN cnc_run_time t ON t.item_id=a.job_card_item_id
          AND t.step_id=a.process_day_id AND t.machine_id=a.machine_id
        WHERE a.is_deleted=0 AND a.plan_date=%s
        GROUP BY a.machine_id,a.shift_name
    """, (date,))
    return cur.fetchall()
