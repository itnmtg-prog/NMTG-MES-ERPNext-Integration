from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from routes.cnc_intake_readiness import DDL

def main():
    from db import get_connection
    conn=get_connection()
    if conn is None:raise RuntimeError('Database connection failed')
    cur=conn.cursor()
    try:
        cur.execute('SELECT DATABASE()')
        if cur.fetchone()[0]!='jms_demo2':raise RuntimeError('Expected jms_demo2')
        # Verify source columns before creating anything. Never seed or change production data.
        for sql in ['SELECT job_card_item_id,process_name,qty_moved_out,id FROM job_card_stage_qty LIMIT 0',
                    'SELECT so_no,customer_name FROM job_cards LIMIT 0',
                    'SELECT id,username,full_name FROM users LIMIT 0']:
            cur.execute(sql);cur.fetchall()
        cur.execute(DDL)
        cur.execute('SELECT job_card_item_id,process_day_id,tool_status,fixture_status,docs_status,revision,updated_by_user_id,updated_at,change_history FROM cnc_intake_readiness LIMIT 0');cur.fetchall()
        print('Verified cnc_intake_readiness. No production quantities or assignments changed.')
    finally:cur.close();conn.close()
if __name__=='__main__':main()
