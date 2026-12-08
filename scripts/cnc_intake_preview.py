"""Local developer read-only preview; no public endpoint or saved assignments."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from routes.cnc_intake_service import list_rows,list_choices


def main():
    from db import get_connection
    conn=get_connection()
    if conn is None:raise RuntimeError('Database connection failed')
    cur=conn.cursor(dictionary=True)
    try:
        rows=list_rows(cur,lambda process:True)
        machines,operators=list_choices(cur)
        print('\n=== WHAT TO PLAN: SCREEN 1 ===')
        print('Current in shop:',sum(r['group']=='CURRENT_IN_SHOP' for r in rows))
        print('Immediate previous:',sum(r['group']=='IMMEDIATE_PREVIOUS' for r in rows))
        print('Total eligible:',len(rows))
        print('Active machines:',len(machines),'| Active operators:',len(operators))
        print('Priority: urgent first, then earliest item delivery; missing dates last within each group.')
        for row in rows[:15]:
            print(f"{row['job_card_no']} | {row['group']} | urgent={row['urgent']} | DD={row['delivery_date']} | {row['current_process']} -> {row['shop_process']} | JC qty={row['job_card_quantity']} | assigned={bool(row['assignment'])}")
        print('READ-ONLY PREVIEW COMPLETE; quantities shown are JC quantities, not confirmed available quantities.')
    finally:
        cur.close();conn.close()

if __name__=='__main__':main()
