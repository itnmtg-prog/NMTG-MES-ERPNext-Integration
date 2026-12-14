"""Create only the manual-assignment table for What to Plan v1."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

DDL = '''CREATE TABLE IF NOT EXISTS cnc_intake_assignments (
    job_card_item_id INT NOT NULL,
    process_day_id INT NOT NULL,
    machine_id INT NOT NULL,
    operator_master_id INT NOT NULL,
    revision INT NOT NULL,
    assigned_by_user_id INT NOT NULL,
    assigned_at DATETIME NOT NULL,
    change_history JSON NOT NULL,
    PRIMARY KEY (job_card_item_id,process_day_id),
    INDEX ix_cnc_intake_machine (machine_id),
    INDEX ix_cnc_intake_operator (operator_master_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4'''


def main():
    from db import get_connection
    conn=get_connection()
    if conn is None:raise RuntimeError('Database connection failed')
    cur=conn.cursor()
    try:
        cur.execute('SELECT DATABASE()')
        database=cur.fetchone()[0]
        if database != 'jms_demo2':raise RuntimeError('Expected development database jms_demo2; nothing changed')
        cur.execute('''SELECT COLUMN_NAME,COLUMN_TYPE,IS_NULLABLE,COLUMN_KEY
                       FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s
                       AND TABLE_NAME='cnc_intake_assignments' ORDER BY ORDINAL_POSITION''',(database,))
        before=cur.fetchall()
        expected=[(name,'int','NO','PRI' if name in ('job_card_item_id','process_day_id') else
                   'MUL' if name in ('machine_id','operator_master_id') else '') for name in
                  ('job_card_item_id','process_day_id','machine_id','operator_master_id','revision','assigned_by_user_id')]
        expected += [('assigned_at','datetime','NO',''),('change_history','json','NO','')]
        if before and before != expected:raise RuntimeError('Existing assignment table differs; no ALTER will be attempted')
        cur.execute(DDL)
        cur.execute('''SELECT COLUMN_NAME,COLUMN_TYPE,IS_NULLABLE,COLUMN_KEY
                       FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s
                       AND TABLE_NAME='cnc_intake_assignments' ORDER BY ORDINAL_POSITION''',(database,))
        if cur.fetchall() != expected:raise RuntimeError('Table validation failed; share the error')
        print('Verified cnc_intake_assignments. No sample assignments inserted.')
        print('No existing job-card, machine, operator or production records changed.')
    finally:
        cur.close();conn.close()

if __name__=='__main__':main()
