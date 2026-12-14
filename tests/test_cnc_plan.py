import json,unittest
from datetime import date
from unittest.mock import patch
from flask import Flask
from routes import cnc_intake_plan as p,cnc_intake_api as api
from test_cnc_intake import FakeConnection,FakeCursor,item,route

def payload(**kw):return dict(job_card_item_id=1,process_day_id=11,expected_revision=1,plan_date='2026-11-18',shift_name='Shift 1',machine_sequence=1)|kw

def old(**kw):return dict(job_card_item_id=1,process_day_id=11,machine_id=2,operator_master_id=3,revision=1,is_deleted=0,change_history='[]',plan_date=None,shift_name=None,machine_sequence=None)|kw

def connection(previous=None,conflict=False,fail_write=False):
 return FakeConnection([[item()],route('Heat Treatment','CNC Machining'),[previous or old()],[{'id':2,'is_active':1}],[{'id':3,'is_active':1}],[{'job_card_item_id':7}] if conflict else []],fail_write=fail_write)

class ValidationTests(unittest.TestCase):
 def test_date_shift_sequence(self):
  self.assertEqual(p.plan_fields(payload())['machine_sequence'],1)
  for changes in [{'plan_date':'2026-02-30'},{'plan_date':'20261118'},{'plan_date':None},{'shift_name':'Night'},{'machine_sequence':0},{'machine_sequence':True},{'machine_sequence':1.1},{'machine_sequence':10000},{'expected_revision':True}]:
   with self.subTest(changes=changes),self.assertRaises(p.InputError):p.plan_fields(payload(**changes))
 def test_clear_requires_all_null(self):
  self.assertIsNone(p.plan_fields(payload(plan_date=None,shift_name=None,machine_sequence=None))['plan_date'])
  with self.assertRaises(p.InputError):p.plan_fields(payload(plan_date=None))

class SaveTests(unittest.TestCase):
 def test_success_audit_only_plan_table(self):
  conn=connection();result=p.save_plan(conn,payload(),9,lambda x:True)
  self.assertEqual(result['revision'],2);self.assertEqual(conn.commits,1)
  writes=[(q,a) for q,a in conn.cur.sql if q.lstrip().startswith(('UPDATE','INSERT','DELETE'))]
  self.assertEqual(len(writes),1);self.assertIn('cnc_intake_assignments',writes[0][0]);self.assertEqual(json.loads(writes[0][1][5])[-1]['action'],'schedule')
 def test_duplicate_slot(self):
  conn=connection(conflict=True)
  with self.assertRaises(p.ConflictError):p.save_plan(conn,payload(),9,lambda x:True)
  self.assertEqual(conn.rollbacks,1);self.assertEqual(conn.commits,0)
 def test_stale_or_deleted(self):
  for prev in [old(revision=2),old(is_deleted=1)]:
   with self.assertRaises(p.ConflictError):p.save_plan(connection(prev),payload(),9,lambda x:True)
 def test_permission(self):
  with self.assertRaises(p.AccessError):p.save_plan(connection(),payload(),9,lambda x:False)
 def test_moved_rejected_but_clear_allowed(self):
  conn=connection();conn.cur.answers[0][0]['wip_status']='Store'
  with self.assertRaises(p.ConflictError):p.save_plan(conn,payload(),9,lambda x:True)
  conn=connection(old(plan_date=date(2026,11,18),shift_name='Shift 1',machine_sequence=1));conn.cur.answers[0][0]['wip_status']='Store'
  result=p.save_plan(conn,payload(plan_date=None,shift_name=None,machine_sequence=None),9,lambda x:True)
  self.assertIsNone(result['plan_date']);self.assertIn('unschedule',conn.cur.sql[-1][1][5])
 def test_inactive_resources(self):
  for idx in [3,4]:
   conn=connection();conn.cur.answers[idx][0]['is_active']=0
   with self.assertRaises(p.ConflictError):p.save_plan(conn,payload(),9,lambda x:True)
 def test_failure_rolls_back(self):
  conn=connection(fail_write=True)
  with self.assertRaises(RuntimeError):p.save_plan(conn,payload(),9,lambda x:True)
  self.assertEqual(conn.rollbacks,1)
 def test_unique_race_maps_conflict(self):
  conn=connection()
  execute=conn.cur.execute
  class Duplicate(Exception):errno=1062
  def fail(sql,args=None):
   if sql.lstrip().startswith('UPDATE'):raise Duplicate()
   execute(sql,args)
  conn.cur.execute=fail
  with self.assertRaises(p.ConflictError):p.save_plan(conn,payload(),9,lambda x:True)

class ListTests(unittest.TestCase):
 def row(self,**kw):return dict(job_card_item_id=1,process_day_id=11,job_card_no='000001',shop_process='CNC Machining',job_card_quantity=20,delivery_date=date(2026,11,25),urgent=False,wip_status='Heat Treatment',is_deleted=0,final_status='Open',machine_active=1,operator_active=1,plan_date=date(2026,11,18),shift_name='Shift 1',machine_sequence=1)|kw
 def test_live_schedule(self):
  result=p.list_plan(FakeCursor([[self.row()],route('Heat Treatment','CNC Machining')]),lambda x:True)[0]
  self.assertTrue(result['can_schedule']);self.assertEqual(result['plan_date'],'2026-11-18');self.assertEqual(result['plan_status'],'Scheduled')
 def test_old_moved_schedule_visible_for_review(self):
  result=p.list_plan(FakeCursor([[self.row(wip_status='Store')],route('Heat Treatment','CNC Machining')]),lambda x:True)[0]
  self.assertFalse(result['can_schedule']);self.assertEqual(result['plan_status'],'Needs review')
 def test_denied_rows_excluded(self):self.assertEqual(p.list_plan(FakeCursor([[self.row()]]),lambda x:False),[])
 def test_unscheduled(self):
  result=p.list_plan(FakeCursor([[self.row(plan_date=None)],route('Heat Treatment','CNC Machining')]),lambda x:True)[0]
  self.assertEqual(result['plan_status'],'Unscheduled')

class ApiTests(unittest.TestCase):
 def setUp(self):
  app=Flask(__name__);app.secret_key='test';app.testing=True;app.register_blueprint(api.bp);self.client=app.test_client()
 def login(self,role='admin'):
  with self.client.session_transaction() as s:s['user_id']=9;s['role']=role;s['cnc_intake_csrf']='token'
 def test_auth_and_csrf(self):
  self.assertEqual(self.client.get('/api/cnc-intake/plan').status_code,401)
  self.login();self.assertEqual(self.client.post('/api/cnc-intake/schedule',json=payload()).status_code,403)
  self.login('plant_head');self.assertEqual(self.client.post('/api/cnc-intake/schedule',json=payload(),headers={'X-CNC-Intake-CSRF':'token'}).status_code,403)
 def test_save(self):
  self.login()
  with patch.object(api,'connect',return_value=connection()),patch.object(api,'permissions',return_value=lambda x:True):
   result=self.client.post('/api/cnc-intake/schedule',json=payload(),headers={'X-CNC-Intake-CSRF':'token'})
  self.assertEqual(result.status_code,200);self.assertEqual(result.json['plan']['revision'],2)
 def test_list_readonly(self):
  self.login('plant_head')
  with patch.object(api,'connect',return_value=FakeConnection()),patch.object(api,'permissions',return_value=lambda x:True),patch.object(api,'list_plan',return_value=[]):result=self.client.get('/api/cnc-intake/plan')
  self.assertEqual(result.status_code,200);self.assertFalse(result.json['can_edit']);self.assertEqual(result.headers['Cache-Control'],'no-store')
if __name__=='__main__':unittest.main()
