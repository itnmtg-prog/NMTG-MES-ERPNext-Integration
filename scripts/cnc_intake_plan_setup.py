from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

def main():
    from db import get_connection
    conn=get_connection()
    if conn is None:raise RuntimeError('Database connection failed')
    cur=conn.cursor()
    try:
        cur.execute('SELECT DATABASE()')
        if cur.fetchone()[0]!='jms_demo2':raise RuntimeError('Expected jms_demo2')
        cur.execute('SHOW COLUMNS FROM cnc_intake_assignments');columns={r[0]:r for r in cur.fetchall()}
        for name,definition,kind in [('plan_date','DATE NULL','date'),('shift_name','VARCHAR(16) NULL','varchar(16)'),('machine_sequence','INT NULL','int')]:
            if name not in columns:cur.execute(f'ALTER TABLE cnc_intake_assignments ADD COLUMN {name} {definition}')
            elif columns[name][1].lower() not in (kind,kind+'(11)') or columns[name][2]!='YES':raise RuntimeError('Unexpected existing column: '+name)
        cur.execute('''SELECT machine_id,plan_date,shift_name,machine_sequence,COUNT(*) FROM cnc_intake_assignments
            WHERE is_deleted=0 AND plan_date IS NOT NULL AND shift_name IS NOT NULL AND machine_sequence IS NOT NULL
            GROUP BY machine_id,plan_date,shift_name,machine_sequence HAVING COUNT(*)>1 LIMIT 1''')
        if cur.fetchone():raise RuntimeError('Duplicate scheduled positions exist. Nothing was renumbered; review existing data.')
        if 'active_plan_slot' not in columns:
            cur.execute('''ALTER TABLE cnc_intake_assignments ADD COLUMN active_plan_slot VARCHAR(100)
                GENERATED ALWAYS AS (CASE WHEN is_deleted=0 AND plan_date IS NOT NULL AND shift_name IS NOT NULL AND machine_sequence IS NOT NULL
                THEN CONCAT(machine_id,'|',plan_date,'|',shift_name,'|',machine_sequence) ELSE NULL END) STORED''')
        else:
            cur.execute("SELECT GENERATION_EXPRESSION FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='cnc_intake_assignments' AND COLUMN_NAME='active_plan_slot'")
            expression=cur.fetchone()[0]
            if not expression or not all(x in expression for x in ('is_deleted','machine_id','plan_date','shift_name','machine_sequence')):raise RuntimeError('Unexpected active_plan_slot definition.')
        cur.execute('SHOW INDEX FROM cnc_intake_assignments');indexes=cur.fetchall()
        found=[r for r in indexes if r[2]=='uq_cnc_active_plan_slot']
        if not found:cur.execute('ALTER TABLE cnc_intake_assignments ADD UNIQUE INDEX uq_cnc_active_plan_slot (active_plan_slot)')
        elif len(found)!=1 or found[0][1]!=0 or found[0][4]!='active_plan_slot':raise RuntimeError('Unexpected sequence index definition.')
        print('Plan date, shift, sequence and duplicate-position protection verified. Existing unscheduled assignments retained.')
    finally:cur.close();conn.close()
if __name__=='__main__':main()
