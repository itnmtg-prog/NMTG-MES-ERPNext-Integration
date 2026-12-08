import unittest,json
from unittest.mock import patch
from flask import Flask
from routes import cnc_intake_readiness as r,cnc_intake_api as api
from test_cnc_intake import FakeConnection,FakeCursor,item,route

def payload(**kw):return dict(job_card_item_id=1,process_day_id=11,expected_revision=0,chip='tool',state='available')|kw

def connection(old=None,fail_write=False):return FakeConnection([[item()],route('Heat Treatment','CNC Machining'),[old] if old else []],fail_write=fail_write)

class MaterialTests(unittest.TestCase):
 def material(self,qty=20,passed=0,completed=0,ledger=True):
  steps=route('Heat Treatment','CNC Machining');steps[0]['is_completed']=completed
  return r.material_state({'process_day_id':11,'job_card_quantity':qty},steps,{'heat treatment':{'qty_moved_out':passed}} if ledger else {})
 def test_full_partial_waiting(self):
  for n,state in [(0,'waiting'),(5,'partial'),(20,'available'),(25,'available')]:self.assertEqual(self.material(passed=n)['state'],state)
 def test_partial_overrides_complete_flag(self):self.assertEqual(self.material(passed=5,completed=1)['state'],'partial')
 def test_unknown_qty_not_green(self):
  for qty in [None,0,'bad',-2,'NaN']:self.assertEqual(self.material(qty=qty,passed=20)['state'],'unchecked')
 def test_invalid_passed_not_green(self):
  for p in [None,-1,'NaN']:self.assertEqual(self.material(passed=p)['state'],'unchecked')
 def test_legacy(self):
  self.assertEqual(self.material(completed=1,ledger=False)['state'],'available');self.assertEqual(self.material(ledger=False)['state'],'waiting')
 def test_second_cnc(self):
  state=r.material_state({'process_day_id':12,'job_card_quantity':20},route('Heat Treatment','CNC Machining 1st Side','CNC Machining 2nd Side'),{'heat treatment':{'qty_moved_out':20},'cnc machining 1st side':{'qty_moved_out':7}})
  self.assertEqual(state['state'],'partial');self.assertEqual(state['previous_process'],'CNC Machining 1st Side')
 def test_repeated_and_first_process(self):
  state=r.material_state({'process_day_id':12,'job_card_quantity':20},route('Heat Treatment','Heat Treatment','CNC Machining'),{'heat treatment':{'qty_moved_out':20}})
  self.assertEqual(state['state'],'unchecked');self.assertEqual(r.material_state({'process_day_id':10},route('CNC Machining'),{})['state'],'unchecked')

class SaveTests(unittest.TestCase):
 def test_save_audit_and_production_untouched(self):
  c=connection();out=r.save_readiness(c,payload(),9,lambda p:True)
  self.assertEqual(out['revision'],1);self.assertEqual(c.commits,1)
  writes=[(q,p) for q,p in c.cur.sql if q.lstrip().startswith(('INSERT','UPDATE','DELETE'))]
  self.assertEqual(len(writes),1);self.assertIn('cnc_intake_readiness',writes[0][0]);self.assertEqual(json.loads(writes[0][1][-1])[-1]['by_user_id'],9)
 def test_update_preserves_other_checks(self):
  old={'tool_status':'available','fixture_status':'unavailable','docs_status':'unchecked','revision':1,'change_history':'[{"revision":1}]'}
  c=connection(old);out=r.save_readiness(c,payload(chip='docs',state='available',expected_revision=1),9,lambda p:True)
  self.assertEqual(out['readiness'],{'tool':'available','fixture':'unavailable','docs':'available'});self.assertEqual(len(json.loads(c.cur.sql[-1][1][-1])),2)
 def test_stale_and_denied(self):
  c=connection({'revision':2})
  with self.assertRaises(r.ConflictError):r.save_readiness(c,payload(),9,lambda p:True)
  self.assertEqual(c.rollbacks,1)
  with self.assertRaises(r.AccessError):r.save_readiness(connection(),payload(),9,lambda p:False)
 def test_moved(self):
  c=connection();c.cur.answers[0][0]['wip_status']='Store'
  with self.assertRaises(r.ConflictError):r.save_readiness(c,payload(),9,lambda p:True)
 def test_invalid(self):
  for p in [None,{},payload(chip='material'),payload(chip=[]),payload(state='green'),payload(expected_revision=True)]:
   with self.assertRaises(r.InputError):r.save_readiness(connection(),p,9,lambda p:True)
 def test_failure(self):
  c=connection(fail_write=True)
  with self.assertRaises(RuntimeError):r.save_readiness(c,payload(),9,lambda p:True)
  self.assertEqual(c.rollbacks,1)
 def test_enrichment_exact_operation(self):
  rows=[{'job_card_item_id':1,'job_card_no':'000001','process_day_id':11,'job_card_quantity':20}]
  cur=FakeCursor([[{'id':1,'so_no':'SO1','customer_name':'Customer'}],[{'job_card_item_id':1,'process_name':'Heat Treatment','qty_moved_out':5}],[{'job_card_item_id':1,'process_day_id':12,'tool_status':'available','revision':2}],route('Heat Treatment','CNC Machining')])
  result=r.enrich_rows(cur,rows)[0];self.assertEqual(result['sales_order_no'],'SO1');self.assertEqual(result['readiness']['tool'],'unchecked');self.assertEqual(result['material_readiness']['state'],'partial')

class ApiTests(unittest.TestCase):
 def setUp(self):
  app=Flask(__name__);app.secret_key='test';app.testing=True;app.register_blueprint(api.bp);self.client=app.test_client()
 def login(self,role='admin'):
  with self.client.session_transaction() as s:s['user_id']=9;s['role']=role;s['cnc_intake_csrf']='token'
 def test_login(self):self.assertEqual(self.client.post('/api/cnc-intake/readiness',json=payload()).status_code,401)
 def test_read_only_operator_csrf(self):
  for role in ['plant_head','operator']:
   self.login(role);self.assertEqual(self.client.post('/api/cnc-intake/readiness',json=payload(),headers={'X-CNC-Intake-CSRF':'token'}).status_code,403)
  self.login();self.assertEqual(self.client.post('/api/cnc-intake/readiness',json=payload()).status_code,403)
 def test_success(self):
  self.login()
  with patch.object(api,'connect',return_value=connection()),patch.object(api,'permissions',return_value=lambda p:True):
   result=self.client.post('/api/cnc-intake/readiness',json=payload(),headers={'X-CNC-Intake-CSRF':'token'})
  self.assertEqual(result.status_code,200);self.assertEqual(result.json['revision'],1)
if __name__=='__main__':unittest.main()
