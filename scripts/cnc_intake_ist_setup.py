from pathlib import Path
from datetime import datetime,timedelta
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from routes.cnc_intake_time import IST,now_ist
KEY='timestamps_utc_to_ist_v1'

def convert_history(raw):
    events=json.loads(raw) if isinstance(raw,(str,bytes,bytearray)) else json.loads(json.dumps(raw))
    if not isinstance(events,list):raise RuntimeError('Unexpected audit history; nothing migrated.')
    for event in events:
        if not isinstance(event,dict):raise RuntimeError('Unexpected audit event; nothing migrated.')
        if event.get('at'):
            stamp=datetime.fromisoformat(event['at'].replace('Z','+00:00'))
            if stamp.tzinfo is None or stamp.utcoffset()!=timedelta(0):
                raise RuntimeError('Unmarked non-UTC audit timestamp found. Review before converting; no automatic shift attempted.')
            event['at']=stamp.astimezone(IST).isoformat()
    return json.dumps(events)

def main():
    from db import get_connection
    conn=get_connection()
    if conn is None:raise RuntimeError('Database connection failed')
    cur=conn.cursor(dictionary=True);locked=False
    try:
        cur.execute('SELECT DATABASE() AS db')
        if cur.fetchone()['db']!='jms_demo2':raise RuntimeError('Expected jms_demo2')
        cur.execute("SELECT GET_LOCK('cnc_intake_ist_migration',10) AS locked")
        locked=cur.fetchone()['locked']==1
        if not locked:raise RuntimeError('Another IST migration is running.')
        cur.execute('''CREATE TABLE IF NOT EXISTS cnc_intake_migrations (
            migration_key VARCHAR(100) PRIMARY KEY,completed_at DATETIME NOT NULL,details TEXT NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4''')
        cur.execute("SELECT TABLE_NAME,ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN ('cnc_intake_assignments','cnc_intake_readiness','cnc_intake_migrations')")
        engines=cur.fetchall()
        if len(engines)!=3 or any(r['ENGINE'].lower()!='innodb' for r in engines):raise RuntimeError('Transactional InnoDB tables required.')
        conn.commit();conn.start_transaction()
        cur.execute('SELECT migration_key FROM cnc_intake_migrations WHERE migration_key=%s FOR UPDATE',(KEY,))
        if cur.fetchone():
            conn.rollback();print('IST migration already applied; timestamps were not shifted again.');return
        snapshot={};updates=[]
        for table,column in [('cnc_intake_assignments','assigned_at'),('cnc_intake_readiness','updated_at')]:
            cur.execute(f'SELECT job_card_item_id,process_day_id,{column},change_history FROM {table} FOR UPDATE')
            records=cur.fetchall();snapshot[table]=records
            for row in records:
                old=row[column]
                if not isinstance(old,datetime) or old.tzinfo is not None:raise RuntimeError('Unexpected stored timestamp; nothing migrated.')
                updates.append((table,column,old+timedelta(minutes=330),convert_history(row['change_history']),row['job_card_item_id'],row['process_day_id']))
        backup=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parents[1]/'backups'/('cnc-ist-data-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
        backup.mkdir(parents=True,exist_ok=True)
        target=backup/'timestamps_before_ist.json'
        with target.open('x',encoding='utf-8') as f:json.dump(snapshot,f,default=lambda v:v.isoformat() if isinstance(v,datetime) else str(v),indent=2)
        # Verify snapshot is readable before touching timestamps.
        restored=json.loads(target.read_text(encoding='utf-8'))
        if sum(map(len,restored.values()))!=len(updates):raise RuntimeError('Timestamp backup verification failed.')
        for table,column,value,history,item_id,process_id in updates:
            cur.execute(f'UPDATE {table} SET {column}=%s,change_history=%s WHERE job_card_item_id=%s AND process_day_id=%s',(value,history,item_id,process_id))
        cur.execute('INSERT INTO cnc_intake_migrations (migration_key,completed_at,details) VALUES (%s,%s,%s)',(KEY,now_ist().replace(tzinfo=None),json.dumps({'rows':len(updates),'backup':str(target),'timezone':'+05:30'})))
        conn.commit()
        print(f'IST migration committed: {len(updates)} timestamp records. Snapshot: {target}')
    except BaseException:
        conn.rollback();raise
    finally:
        if locked:
            try:cur.execute("SELECT RELEASE_LOCK('cnc_intake_ist_migration')");cur.fetchone()
            except Exception:pass
        cur.close();conn.close()
if __name__=='__main__':main()
