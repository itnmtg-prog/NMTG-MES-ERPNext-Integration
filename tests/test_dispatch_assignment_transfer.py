import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from flask import Flask
from db import DB_CONFIG, get_connection
from dispatch_assignment_transfer_fixtures import seed
from routes.dispatch_planning import bp

PREFIX = '/api/dispatch-planning/so-allocations/'


@unittest.skipUnless(os.environ.get('JMS_ASSIGNMENT_DISPOSABLE') == '1', 'requires disposable MySQL')
class AssignmentTransferTests(unittest.TestCase):
    case = 0

    def setUp(self):
        self.assertEqual(DB_CONFIG['port'],43436)
        self.assertTrue(DB_CONFIG['database'].startswith('dispatch_transfer_test_'))
        AssignmentTransferTests.case += 1
        self.fixture = seed(self.sql,AssignmentTransferTests.case)
        self.app = Flask(__name__)
        self.app.secret_key = 'disposable-assignment-test'
        self.app.register_blueprint(bp)
        self.client = self.login()
        self.url = PREFIX + str(self.fixture['source_id'])
        self.details = self.client.get(self.url+'/assignment').json
        self.assertTrue(self.details['success'],self.details)

    def sql(self, query, params=()):
        with get_connection() as conn,conn.cursor(dictionary=True) as cur:
            cur.execute(query,params)
            rows = cur.fetchall() if cur.with_rows else []
            conn.commit()
            return rows

    def login(self, role='admin', user=1):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session.update(user_id=user,role=role,full_name='Fixture Operator')
        return client

    def headers(self):
        return {'X-CSRF-Token':self.details['csrf']}

    def payload(self, qty, target='destination', valid=True):
        line=self.fixture[target]
        data=dict(destination_id=line['line'],customer=line['customer'],qty=qty,version=self.details['version'],
                  request_id=str(uuid4()),reason='Fixture change')
        if valid:
            preview=self.client.post(self.url+'/validate',json=data,headers=self.headers()).json
            self.assertTrue(preview['valid'],preview)
            data['destination_version']=preview['destination_version']
            return data,preview['transfer']
        return data

    def put(self, data, client=None, headers=None):
        return (client or self.client).put(self.url+'/assignment',json=data,headers=self.headers() if headers is None else headers)

    def allocation(self, name):
        return self.sql('SELECT * FROM dispatch_wo_so_allocations WHERE id=%s',(self.fixture[name],))

    def masters(self):
        return (self.sql('SELECT * FROM dispatch_so_source_lines WHERE batch_id=%s ORDER BY id',(self.fixture['base'],)),
                self.sql('SELECT * FROM job_cards WHERE work_order_no=%s ORDER BY id',(self.fixture['wo'],)))

    def history(self):
        return self.client.get(self.url+'/history').json['changes']

    def test_partial_different_customer_preserves_masters_wo_and_other_reservations(self):
        before,other=self.masters(),self.allocation('other_id')
        source=self.allocation('source_id')[0]
        destination=self.allocation('destination_id')[0]
        payload,preview=self.payload(15)
        self.assertEqual([preview[k] for k in ('source_before','source_after','destination_before','destination_after','wo_before','wo_after')],[40,25,10,25,50,50])
        self.assertEqual(self.details['assignment']['original_qty'],100)
        params={'customer':self.fixture['destination']['customer']}
        self.assertEqual(self.client.get(self.url+'/destinations',query_string=params).json['options'][0]['original_qty'],60)
        response=self.put(payload)
        self.assertTrue(response.json['success'],response.json)
        self.assertEqual(self.masters(),before)
        self.assertEqual(self.allocation('source_id'),[dict(source,qty=25)])
        self.assertEqual(self.allocation('destination_id'),[dict(destination,qty=25)])
        self.assertEqual(self.allocation('other_id'),other)
        self.assertEqual(self.history()[0]['before_assignment']['destination']['qty'],10)
        self.assertEqual(self.history()[0]['after_assignment']['destination']['qty'],25)

    def test_full_same_customer_creates_destination_and_preserves_source_master(self):
        before=self.masters()
        payload,preview=self.payload(40,'same')
        self.assertEqual(preview['source_after'],0)
        response=self.put(payload)
        self.assertTrue(response.json['success'],response.json)
        self.assertEqual(self.masters(),before)
        self.assertEqual(self.allocation('source_id'),[])
        self.assertEqual(self.allocation('destination_id')[0]['qty'],10)
        link=self.sql('SELECT * FROM dispatch_so_source_allocations WHERE allocation_id=%s',(response.json['destination_allocation_id'],))[0]
        self.assertEqual((link['source_line_id'],link['qty']),(self.fixture['same']['line'],40))
        self.assertEqual(self.history()[0]['before_assignment']['qty'],40)

    def test_caps_customer_fg_and_stale_destination(self):
        for data,text in ((self.payload(41,'same',False),'source allocation'),
                          (self.payload(21,valid=False),'remaining balance'),
                          (self.payload(3,'wrong',False),'FG item'),
                          (dict(self.payload(4,valid=False),customer='Wrong customer'),'customer')):
            response=self.put(data)
            self.assertEqual(response.status_code,409,response.json)
            self.assertIn(text,response.json['error'])
        data,_=self.payload(15)
        self.sql('UPDATE dispatch_wo_so_allocations SET qty=9 WHERE id=%s',(self.fixture['other_id'],))
        self.sql('UPDATE dispatch_so_source_allocations SET qty=9 WHERE allocation_id=%s',(self.fixture['other_id'],))
        response=self.put(data)
        self.assertIn('balance changed',response.json['error'])
        self.assertEqual(self.history(),[])

    def test_cancel_returns_wos_preserves_existing_so_and_other_allocation(self):
        master,other=self.masters(),self.allocation('destination_id')
        payload=dict(request_id=str(uuid4()),version=self.details['version'],reason='Cancelled',remarks='Reviewed',confirmed=True)
        response=self.client.post(self.url+'/cancel',json=payload,headers=self.headers())
        self.assertTrue(response.json['success'],response.json)
        self.assertEqual((response.json['returned_qty'],response.json['remaining_qty']),(40,70))
        self.assertEqual(self.masters(),master)
        self.assertEqual(self.allocation('destination_id'),other)
        self.assertEqual(self.allocation('source_id'),[])
        self.assertEqual(self.history()[0]['before_assignment']['source_link']['qty'],40)
        self.assertEqual(self.history()[0]['remarks'],'Reviewed')
        destination_url=PREFIX+str(self.fixture['destination_id'])
        options=self.client.get(destination_url+'/destinations',query_string={'customer':self.fixture['source']['customer']}).json['options']
        original=next(line for line in options if line['id']==self.fixture['source']['line'])
        self.assertEqual(original['remaining'],75)
        rows=self.client.get('/api/dispatch-planning/rows',query_string={'period':'advance','search':self.fixture['wo']}).json['data']
        matching=next(item for item in rows if item['item_id']==self.fixture['item'])
        self.assertEqual(matching['allocation_available'],70)

    def test_sales_role_allows_authorized_non_admin_transfer(self):
        scoped=self.login('sales',72)
        info=scoped.get(self.url+'/assignment').json
        self.assertTrue(info['can_edit'],info)
        headers={'X-CSRF-Token':info['csrf']}
        data=self.payload(2,valid=False)
        preview=scoped.post(self.url+'/validate',json=data,headers=headers).json
        self.assertTrue(preview['valid'],preview)
        data['destination_version']=preview['destination_version']
        self.assertTrue(self.put(data,client=scoped,headers=headers).json['success'])
        self.assertEqual(self.history()[0]['changed_by'],'Fixture Operator')

    def test_planning_rows_distinguish_job_card_links_and_protected_explicit_allocations(self):
        item=self.fixture['item']
        existing_wo=f'W{item+9:09d}'
        existing_so=f'S{item+9}'
        self.sql("""INSERT INTO job_cards (job_card_no,so_no,work_order_no,parent_code,child_code,assembly_name,so_report_qty)
                    VALUES ('TEST-ORIGINAL-LINK',%s,%s,%s,'TEST-PART','Locking Assembly QA',12)""",
                 (existing_so,existing_wo,self.fixture['fg']))
        self.sql("""INSERT INTO job_card_items (job_card_no,item_name,job_card_qty,delivery_date)
                    VALUES ('TEST-ORIGINAL-LINK','Fixture',12,CURRENT_DATE)""")

        def planning_row(client, wo):
            response=client.get('/api/dispatch-planning/rows',query_string={'search':wo})
            self.assertEqual(response.status_code,200,response.json)
            return next(row for row in response.json['data'] if row['work_order_no']==wo)

        existing=planning_row(self.client,existing_wo)
        self.assertEqual(existing['allocation_kind'],'Existing SO')
        self.assertEqual(existing['so_allocations'],[])
        self.assertEqual(existing['assignment_actions']['model'],'job_card_link')
        self.assertEqual(existing['assignment_actions']['disabled_reason'],'')
        self.assertEqual(self.client.get(PREFIX+str(existing['item_id'])+'/assignment').status_code,404)

        eligible=planning_row(self.client,self.fixture['wo'])
        self.assertEqual(eligible['assignment_actions'],{'model':'dispatch_allocation','disabled_reason':''})
        denied=planning_row(self.login('ppc',44),self.fixture['wo'])
        self.assertIn('permission',denied['assignment_actions']['disabled_reason'])

        self.sql('INSERT INTO dispatch_planning_approvals (job_card_item_id,is_dispatched) VALUES (%s,1)',(item,))
        locked=planning_row(self.client,self.fixture['wo'])
        self.assertIn('dispatch exists',locked['assignment_actions']['disabled_reason'])

        self.sql("UPDATE dispatch_planning_approvals SET is_dispatched=0,sales_status='Done' WHERE job_card_item_id=%s",(item,))
        locked=planning_row(self.client,self.fixture['wo'])
        self.assertIn('Billing already exists',locked['assignment_actions']['disabled_reason'])

    def test_transfer_rejects_destination_already_reserved_on_native_job_cards(self):
        payload, _ = self.payload(15)
        dest = self.fixture['destination']
        card = f"NATIVE-{self.fixture['base']}"
        self.sql("""INSERT INTO job_cards
                    (job_card_no,so_no,customer_name,work_order_no,parent_code,child_code,
                     assembly_name,so_report_qty,so_date,so_date_csv_verified)
                    VALUES (%s,%s,%s,%s,%s,'TEST-PART','Locking Assembly QA',42,'2026-11-20',1)""",
                 (card, dest['so'], dest['customer'], f"W{self.fixture['item'] + 9:09d}", self.fixture['fg']))
        self.sql('''INSERT INTO job_card_items (job_card_no,item_name,job_card_qty,so_qty,delivery_date)
                    VALUES (%s,'Native fixture',50,50,CURRENT_DATE)''', (card,))
        result = self.client.get(self.url+'/destinations', query_string={'customer': dest['customer']})
        self.assertNotIn(dest['line'], [option['id'] for option in result.json['options']])
        preview = self.client.post(self.url+'/validate', json=payload, headers=self.headers())
        self.assertFalse(preview.json['valid'])
        self.assertTrue(any('native Job Card allocation' in c['message'] for c in preview.json['checks']))
        response = self.put(payload)
        self.assertEqual(response.status_code, 409, response.json)
        self.assertIn('native Job Card allocation', response.json['error'])
        self.assertEqual(self.allocation('source_id')[0]['qty'], 40)
        self.assertEqual(self.allocation('destination_id')[0]['qty'], 10)
        self.assertEqual(self.history(), [])

        rows = self.client.get('/api/dispatch-planning/rows', query_string={'search': dest['so']}).json['data']
        native = next(row for row in rows if row['allocation_kind'] == 'Existing SO')
        self.assertEqual(native['assignment_actions']['disabled_reason'],'')
        self.sql('INSERT INTO dispatch_planning_approvals (job_card_item_id,is_dispatched) VALUES (%s,1)',
                 (native['item_id'],))
        rows = self.client.get('/api/dispatch-planning/rows', query_string={'search': dest['so']}).json['data']
        native = next(row for row in rows if row['allocation_kind'] == 'Existing SO')
        self.assertEqual(native['assignment_actions']['cancel_disabled_reason'],'')

    def test_billing_dispatch_and_user33_csrf_protections(self):
        data,_=self.payload(3)
        self.assertEqual(self.put(data,headers={}).status_code,403)
        self.assertEqual(self.put(data,client=self.login('ppc',33)).status_code,403)
        viewer=self.login('ppc',42)
        self.sql("INSERT INTO user_field_permissions (user_id,page_name,field_name,can_view,can_edit) VALUES (42,'dispatch_planning','assigned_so',1,0)")
        self.assertEqual(viewer.get(self.url+'/assignment').status_code,403)
        self.assertEqual(self.put(data,client=viewer).status_code,403)
        cancel=dict(request_id=str(uuid4()),version=self.details['version'],reason='Fixture',remarks='Fixture',confirmed=True)
        self.sql('INSERT INTO dispatch_planning_approvals (job_card_item_id,is_dispatched) VALUES (%s,1)',(self.fixture['item'],))
        self.assertIn('Actual or historical dispatch',self.put(data).json['error'])
        self.assertEqual(self.client.post(self.url+'/cancel',json=cancel,headers=self.headers()).status_code,409)
        self.sql('DELETE FROM dispatch_planning_approvals WHERE job_card_item_id=%s',(self.fixture['item'],))
        self.sql("""INSERT INTO dispatch_so_billing_entries (so_no,work_order_no,fg_item_code,fg_item_id,customer_name,
                   billing_term,bill_no,bill_date,so_qty,billed_qty,unit_rate,billed_amount,billed_by)
                   VALUES (%s,%s,%s,%s,%s,'CR','FIXTURE-1',CURRENT_DATE,100,3,4.125,12.375,'Fixture')""",
                 (self.fixture['source']['so'],self.fixture['wo'],self.fixture['fg'],self.fixture['item'],self.fixture['source']['customer']))
        billing=self.sql('SELECT * FROM dispatch_so_billing_entries WHERE fg_item_id=%s',(self.fixture['item'],))
        self.assertIn('Billing already exists',self.put(data).json['error'])
        self.assertEqual(self.client.post(self.url+'/cancel',json=cancel,headers=self.headers()).status_code,409)
        self.assertEqual(self.sql('SELECT * FROM dispatch_so_billing_entries WHERE fg_item_id=%s',(self.fixture['item'],)),billing)
        self.assertEqual(self.history(),[])

    def test_concurrent_and_replay(self):
        one,_=self.payload(15)
        two,_=self.payload(5,'same')
        barrier=Barrier(2)
        def submit(payload):
            client=self.login()
            with client.session_transaction() as session:
                session['assigned_so_csrf']=self.details['csrf']
            barrier.wait(timeout=5)
            return self.put(payload,client=client)
        with ThreadPoolExecutor(2) as task:
            results=list(task.map(submit,(one,two)))
        self.assertEqual(sorted(r.status_code for r in results),[200,409],[r.json for r in results])
        winner=one if results[0].status_code==200 else two
        self.assertTrue(self.put(winner).json['replayed'])
        self.assertEqual(len(self.history()),1)

    def test_audit_failure_rolls_back_both_allocation_projections(self):
        from routes.dispatch_assigned_so import _write_change
        payload,_=self.payload(15)
        source,destination=self.allocation('source_id'),self.allocation('destination_id')
        links=self.sql('SELECT * FROM dispatch_so_source_allocations WHERE allocation_id IN (%s,%s) ORDER BY allocation_id',
                       (self.fixture['source_id'],self.fixture['destination_id']))
        def fail(*args):
            _write_change(*args)
            raise RuntimeError('Forced failure after audit insert')
        with patch('routes.dispatch_assigned_so._write_change',side_effect=fail):
            self.assertEqual(self.put(payload).status_code,500)
        self.assertEqual((self.allocation('source_id'),self.allocation('destination_id')),(source,destination))
        self.assertEqual(self.sql('SELECT * FROM dispatch_so_source_allocations WHERE allocation_id IN (%s,%s) ORDER BY allocation_id',
                                  (self.fixture['source_id'],self.fixture['destination_id'])),links)
        self.assertEqual(self.history(),[])
