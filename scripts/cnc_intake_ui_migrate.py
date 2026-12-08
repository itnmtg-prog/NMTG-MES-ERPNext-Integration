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
        if cur.fetchone()[0]!='jms_demo2':raise RuntimeError('Expected jms_demo2; nothing changed')
        cur.execute("SHOW TABLES LIKE 'cnc_intake_assignments'")
        if not cur.fetchone():raise RuntimeError('Install the What to Plan backend first.')
        cur.execute("SHOW COLUMNS FROM cnc_intake_assignments LIKE 'is_deleted'")
        existing=cur.fetchone()
        if not existing:
            cur.execute('ALTER TABLE cnc_intake_assignments ADD COLUMN is_deleted TINYINT(1) NOT NULL DEFAULT 0')
        elif existing[1].lower() not in ('tinyint(1)','tinyint') or existing[2]!='NO' or str(existing[4])!='0':
            raise RuntimeError('Unexpected is_deleted definition; no automatic change attempted.')
        cur.execute('SELECT id,username,full_name FROM users LIMIT 0')
        cur.fetchall()
        print('Verified assignment deletion flag and user-name fields. No production records changed.')
    finally:cur.close();conn.close()
if __name__=='__main__':main()
