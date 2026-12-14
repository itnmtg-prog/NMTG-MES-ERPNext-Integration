"""Native SO release integration tests. Only run on isolated MySQL fixtures."""

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from flask import Flask

from db import DB_CONFIG, get_connection
from routes import dispatch_native_so
from routes.dispatch_planning import bp
from routes.so_source_lookup import bp as source_bp


def sql(statement, args=()):
    with get_connection() as conn, conn.cursor(dictionary=True) as cur:
        cur.execute(statement,args)
        rows = cur.fetchall() if cur.with_rows else []
        conn.commit()
        return rows


def seed_native(base, quantities=(40,), ordered=None, pending=None, unmeasured=False):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT @@port,DATABASE(),@@event_scheduler')
        port,schema,scheduler=cur.fetchone()
        if (DB_CONFIG['host'] != '127.0.0.1' or port != 43436
                or not schema.startswith('dispatch_transfer_test_') or scheduler != 'OFF'):
            raise RuntimeError('Native fixtures require a disposable loopback MySQL schema.')
    fg, so, customer = f'NATIVE-FG-{base}', f'S{base}', f'Native Customer {base}'
    ordered = sum(quantities) if ordered is None else ordered
    pending = ordered if pending is None else pending
    if unmeasured:
        sql("INSERT INTO items (item_code,item_description,size) VALUES (%s,'TENSIONER NUT MODEL:R1','')",(fg,))
        model, size, keys = 'TENSIONER NUT MODEL:R1', 'As per approved drawing', ('','','')
    else:
        sql("INSERT INTO items (item_code,item_description,size) VALUES (%s,'LOCKING ASSEMBLY MODEL:R1','20x50')",(fg,))
        model, size, keys = 'LOCKING ASSEMBLY MODEL:R1', '20x50', ('LOCKINGASSEMBLY','R1','20X50')
    sql("""INSERT INTO dispatch_wo_so_source_batches (id,original_name,source_sha256,total_rows,uploaded_by)
           VALUES (%s,'Native fixture.csv',%s,%s,'fixture')""",(base,uuid4().hex*2,len(quantities)))
    wos = []
    for ix, qty in enumerate(quantities):
        item_id = base + ix*2
        wo = f'W{item_id:09d}'
        wos.append(wo)
        for component in range(2):
            card = f'NATIVE-{item_id}-{component}'
            sql("""INSERT INTO job_cards (job_card_no,so_no,customer_name,work_order_no,parent_code,child_code,
                       assembly_name,so_report_qty,so_date,so_date_csv_verified)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,CURRENT_DATE,1)""",
                (card,so,customer,wo,fg,f'NATIVE-PART-{component}',model,ordered))
            sql("""INSERT INTO job_card_items (id,job_card_no,item_name,job_card_qty,so_qty,delivery_date)
                   VALUES (%s,%s,'Fixture',%s,%s,CURRENT_DATE)""",(item_id+component,card,qty,qty))
        sql("""INSERT INTO dispatch_wo_so_source_lines
                 (batch_id,source_row,work_order_no,so_no,item_code,so_qty,pending_so_qty,wo_qty,pending_wo_qty)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",(base,ix+1,wo,so,fg,ordered,pending,qty,qty))
    for batch in (base-1,base):
        sql("""INSERT INTO dispatch_so_source_batches (id,original_name,uploaded_by)
               VALUES (%s,'Native fixture.xlsx','Fixture')""",(batch,))
    for offset,batch,number,code,due in ((10,base-1,so,fg,pending),(11,base,so,'' if unmeasured else fg,pending),
                                         (12,base,f'S{base+1}',fg,50)):
        sql("""INSERT INTO dispatch_so_source_lines (id,batch_id,source_row,so_no,customer_name,item_code,due_qty,
                    delivery_date,unit_rate,family_key,model_key,size_key,model_description,size_description)
               VALUES (%s,%s,%s,%s,%s,%s,%s,CURRENT_DATE,4.125,%s,%s,%s,%s,%s)""",
            (base+offset,batch,offset,number,customer,code,due,*keys,model,size))
    return dict(item=base,wo=wos[0],wos=wos,so=so,fg=fg,customer=customer,line=base+11,target=base+12)


@unittest.skipUnless(os.environ.get('JMS_ASSIGNMENT_DISPOSABLE')=='1','requires disposable MySQL')
class NativeReleaseTests(unittest.TestCase):
    case=0

    def setUp(self):
        self.assertEqual(DB_CONFIG['host'],'127.0.0.1')
        self.assertEqual(DB_CONFIG['port'],43436)
        self.assertTrue(DB_CONFIG['database'].startswith('dispatch_transfer_test_'))
        NativeReleaseTests.case+=1
        self.base=940000+NativeReleaseTests.case*100
        self.app=Flask(__name__)
        self.app.secret_key='native-disposable-tests'
        self.app.register_blueprint(bp)
        self.app.register_blueprint(source_bp)
        self.client=self.login()
        self.rows_url='/api/dispatch-planning/rows'
        self.source_url='/api/dispatch-planning/so-source'

    def login(self,role='admin'):
        client=self.app.test_client()
        with client.session_transaction() as s:
            s.update(user_id=1,role=role,full_name='Fixture Operator')
        return client

    def path(self,item=None):
        return '/api/dispatch-planning/native-so-assignments/'+str(item or self.base)

    def detail(self,item=None,client=None):
        response=(client or self.client).get(self.path(item)+'/cancellation')
        self.assertEqual(response.status_code,200,response.json)
        return response.json

    def build(self,qty,item=None,client=None):
        info=self.detail(item,client)
        return dict(qty=qty,version=info['version'],reason='Confirmed by planning',
                    request_id=str(uuid4()),confirmed=True),{'X-CSRF-Token':info['csrf']}

    def post(self,data,headers,item=None,client=None,action='cancel'):
        return (client or self.client).post(self.path(item)+'/'+action,json=data,headers=headers)

    def rows(self, wo, advance=False):
        params={'period':'advance'} if advance else {'search':wo}
        response=self.client.get(self.rows_url,query_string=params)
        self.assertEqual(response.status_code,200,response.json)
        return [row for row in response.json['data'] if row['work_order_no']==wo]

    def test_transfer_uses_jms_quantity_and_keeps_job_card_identity(self):
        f=seed_native(self.base,quantities=(50,),ordered=42)
        self.client=self.login('sales')
        info=self.detail()
        self.assertEqual(info['assigned_qty'],50)
        sql("""INSERT INTO job_cards (job_card_no,so_no,customer_name)
               VALUES (%s,%s,'JMS Transfer Customer')""",(f"TARGET-{self.base}",f"S{self.base+50}"))
        target=f"S{self.base+50}"
        options=self.client.get(self.path()+'/destinations',
              query_string={'customer':'JMS Transfer Customer'}).json['options']
        destination=next(row['id'] for row in options if row['so_no']==target)
        data,headers=self.build(17)
        data.update(destination_id=destination,customer='JMS Transfer Customer')
        preview=self.post(data,headers,action='validate')
        self.assertEqual(preview.json['transfer']['source_after'],33,preview.json)
        saved=self.client.put(self.path()+'/assignment',json=data,headers=headers)
        self.assertEqual(saved.status_code,200,saved.json)
        self.assertEqual((saved.json['transferred_qty'],saved.json['advance_after']),(17,0))
        self.assertEqual(self.client.put(self.path()+'/assignment',json=data,headers=headers).json,saved.json)
        resulting=sql('SELECT so_no,customer_name,qty FROM dispatch_wo_so_allocations WHERE fg_item_id=%s',(f['item'],))
        self.assertEqual(resulting,[{'so_no':target,'customer_name':'JMS Transfer Customer','qty':17}])
        audit=self.client.get(self.path()+'/history').json['changes'][0]
        self.assertEqual((audit['operation'],audit['before_assignment']['so_no'],audit['changed_by']),
                         ('transfer',f['so'],'Fixture Operator'))
        self.assertEqual(self.detail()['assigned_qty'],33)
        data,headers=self.build(33)
        data.update(destination_id=destination,customer='JMS Transfer Customer')
        full=self.client.put(self.path()+'/assignment',json=data,headers=headers)
        self.assertEqual(full.status_code,200,full.json)
        self.assertEqual((full.json['assigned_after'],full.json['advance_after']),(0,0))
        original=sql('SELECT * FROM job_cards WHERE work_order_no=%s ORDER BY id',(f['wo'],))
        self.assertTrue(all(row['so_no']==f['so'] for row in original))
        self.assertTrue(all((row['so_no'],row['customer_name'])==(target,'JMS Transfer Customer')
                            for row in self.cards(original)))

    def test_full_and_partial_cancellation_with_zero_sales_outstanding(self):
        f=seed_native(self.base,quantities=(40,),pending=0)
        before=sql('SELECT * FROM job_cards WHERE work_order_no=%s ORDER BY id',(f['wo'],))
        data,headers=self.build(15)
        response=self.post(data,headers)
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual((response.json['assigned_after'],response.json['advance_after']),(25,15))
        self.assertEqual(self.cards(before)[0]['jms_so_assignments'],[
            {'so_no':f['so'],'customer_name':f['customer'],'qty':25},
            {'so_no':'','customer_name':'Advance Plan','qty':15}])
        data,headers=self.build(25)
        response=self.post(data,headers)
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(response.json['advance_after'],40)
        self.assertEqual(self.rows(f['wo'],advance=True)[0]['allocation_available'],40)
        self.assertEqual(sql('SELECT * FROM job_cards WHERE work_order_no=%s ORDER BY id',(f['wo'],)),before)
        for card in self.cards(before):
            self.assertEqual((card['so_no'],card['customer_name']),('','Advance Plan'))

    def cards(self,rows):
        from routes.dispatch_native_so import decorate_job_cards
        with get_connection() as conn,conn.cursor(dictionary=True) as cur:
            cards=[dict(row) for row in rows]
            decorate_job_cards(cur,cards)
            return cards

    def test_missing_or_zero_jms_quantity_can_open_both_drawers(self):
        f=seed_native(self.base)
        for value,reason in ((None,'missing'),(0,'zero')):
            sql('UPDATE job_card_items SET so_qty=%s WHERE id IN (%s,%s)',(value,f['item'],f['item']+1))
            for mode in ('assignment','cancellation'):
                response=self.client.get(self.path()+'/'+mode)
                self.assertEqual(response.status_code,200,response.json)
                self.assertIn(reason,' '.join(response.json['restrictions']))
                self.assertFalse(response.json['eligible'])
        denied=self.login('ppc')
        for path,method in (('assignment','GET'),('cancellation','GET'),('destinations','GET'),
                            ('assignment','PUT'),('cancel','POST'),('validate','POST')):
            self.assertEqual(denied.open(self.path()+'/'+path,method=method,json={}).status_code,403)

    def test_partial_billing_protects_units_and_overlap_is_blocked(self):
        f=seed_native(self.base)
        sql("""INSERT INTO dispatch_so_billing_entries (so_no,work_order_no,fg_item_code,fg_item_id,customer_name,
                   billing_term,bill_no,bill_date,so_qty,billed_qty,unit_rate,billed_amount,billed_by)
               VALUES (%s,%s,%s,%s,%s,'CR',%s,CURRENT_DATE,40,10,1,10,'Fixture')""",
            (f['so'],f['wo'],f['fg'],f['item'],f['customer'],f['so']))
        self.assertEqual(self.detail()['releasable_qty'],30)
        data,headers=self.build(31)
        self.assertEqual(self.post(data,headers,action='validate').status_code,409)
        self.assertEqual(self.post(data,headers).status_code,409)
        movement = """INSERT INTO dispatch_fg_qty_movements
                   (job_card_item_id,from_department,to_department,qty_moved,movement_route,
                    source_type,changed_by_user_id,changed_by,remarks)
                    VALUES (%s,'Store','Dispatch',10,'FG_STORE_TO_DISPATCH',
                            'FG_ACTUAL_DISPATCH',1,'Fixture','Overlap fixture')"""
        sql(movement,(f['item'],))
        self.assertIn('overlap',self.post(data,headers).json['error'])
        sql('DELETE FROM dispatch_fg_qty_movements WHERE job_card_item_id=%s',(f['item'],))
        data,headers=self.build(30)
        self.assertEqual(self.post(data,headers).json['assigned_after'],10)
        self.assertEqual(sql('SELECT billed_qty FROM dispatch_so_billing_entries WHERE fg_item_id=%s',(f['item'],)),
                         [{'billed_qty':10}])

    def test_competing_release_and_advance_writer_conserve_quantity(self):
        f=seed_native(self.base)
        data,headers=self.build(15)
        self.assertEqual(self.post(data,headers).status_code,200)
        data,headers=self.build(10)
        barrier=Barrier(2)

        def release():
            barrier.wait(timeout=8)
            return self.post(data,headers).status_code

        def reassign():
            client=self.login()
            barrier.wait(timeout=8)
            return client.post(self.source_url+'/assign-batch',json={'assignments':[
                {'item_id':f['item'],'source_line_id':f['target'],'qty':10}]}).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            release_result=pool.submit(release)
            reassign_result=pool.submit(reassign)
            self.assertIn(release_result.result(timeout=20),(200,409))
            self.assertEqual(reassign_result.result(timeout=20),200)

        row=self.rows(f['wo'])[0]
        self.assertEqual(sum(a['qty'] for a in row['so_allocations']),10)
        self.assertEqual(row['native_release']['assigned_qty'] + row['allocation_available'] + 10,40)

    def test_permissions_csrf_and_transaction_rollback(self):
        f=seed_native(self.base)
        denied=self.login('ppc')
        self.assertEqual(denied.get(self.path()+'/cancellation').status_code,403)
        data,headers=self.build(10)
        self.assertEqual(self.post(data,{},action='validate').status_code,403)
        self.assertEqual(self.post(data,headers,client=denied).status_code,403)
        audit=dispatch_native_so._audit
        def fail(*args):
            audit(*args)
            raise RuntimeError('forced rollback after ledger insert')
        with patch.object(dispatch_native_so,'_audit',side_effect=fail):
            self.assertEqual(self.post(data,headers).status_code,500)
        self.assertEqual(self.detail()['assigned_qty'],40)
        self.assertEqual(self.rows(f['wo'],advance=True),[])
        self.assertEqual(self.client.get(self.path()+'/history').json['changes'],[])
        self.assertEqual(self.post(data,headers).status_code,200)

    def test_concurrent_changes_and_idempotent_replay(self):
        seed_native(self.base)
        barrier=Barrier(2)
        def submit():
            client=self.login()
            data,headers=self.build(20,client=client)
            barrier.wait(timeout=8)
            response=self.post(data,headers,client=client)
            return response.status_code,data,headers,client
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=[job.result(timeout=20) for job in [pool.submit(submit),pool.submit(submit)]]
        self.assertEqual(sorted(result[0] for result in results),[200,409])
        _,data,headers,client=next(result for result in results if result[0]==200)
        self.assertEqual(self.post(data,headers,client=client).json['returned_qty'],20)
        self.assertEqual(self.detail()['assigned_qty'],20)
        self.assertEqual(len(self.client.get(self.path()+'/history').json['changes']),1)
