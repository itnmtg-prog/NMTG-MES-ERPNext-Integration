import json
import unittest
from unittest.mock import patch
from flask import Flask
from test_cnc_intake import FakeConnection,FakeCursor,item,route,connection,payload
from routes import cnc_intake_service as s
from routes import cnc_intake_api as api

def previous(**kw):return dict(machine_id=2,operator_master_id=3,revision=1,is_deleted=0,change_history='[{"revision":1,"action":"assign"}]')|kw
def deletion_conn(old=None,fail_write=False):return FakeConnection([[item()],route('Heat Treatment','CNC Machining'),[old or previous()]],fail_write=fail_write)
def deletion_payload(**kw):return dict(job_card_item_id=1,process_day_id=11,expected_revision=1)|kw
class DeleteTests(unittest.TestCase):
 def test_delete_retains_audit_and_only_updates_assignment(self):
  c=deletion_conn();out=s.delete_assignment(c,deletion_payload(),9,lambda p:True)
  self.assertEqual(out['revision'],2);self.assertEqual(c.commits,1)
  sql,args=c.cur.sql[-1];self.assertIn('UPDATE cnc_intake_assignments SET is_deleted=1',sql)
  h=json.loads(args[2]);self.assertEqual(h[-1]['action'],'delete');self.assertEqual(h[-1]['by_user_id'],9);self.assertIsNone(h[-1]['new']);self.assertEqual(len(h),2)
  self.assertFalse(any(q.lstrip().startswith('DELETE ') for q,_ in c.cur.sql))
 def test_stale_or_already_deleted_rejected(self):
  for old in [previous(revision=2),previous(is_deleted=1)]:
   c=deletion_conn(old)
   with self.assertRaises(s.ConflictError):s.delete_assignment(c,deletion_payload(),9,lambda p:True)
   self.assertEqual(c.commits,0);self.assertEqual(c.rollbacks,1)
 def test_delete_denied_process(self):
  c=deletion_conn()
  with self.assertRaises(s.AccessError):s.delete_assignment(c,deletion_payload(),9,lambda p:False)
  self.assertEqual(c.commits,0)
 def test_delete_moved_job(self):
  c=deletion_conn();c.cur.answers[0]=[item()|{'wip_status':'Store'}]
  with self.assertRaises(s.ConflictError):s.delete_assignment(c,deletion_payload(),9,lambda p:True)
 def test_delete_bad_inputs(self):
  for p in [{},None,deletion_payload(expected_revision=0),deletion_payload(job_card_item_id=True),deletion_payload(extra='x')]:
   with self.assertRaises(s.InputError):s.delete_assignment(deletion_conn(),p,9,lambda p:True)
 def test_delete_failure_rolls_back(self):
  c=deletion_conn(fail_write=True)
  with self.assertRaises(RuntimeError):s.delete_assignment(c,deletion_payload(),9,lambda p:True)
  self.assertEqual(c.rollbacks,1);self.assertEqual(c.commits,0)
 def test_reassign_after_delete_preserves_revision(self):
  c=connection(previous(is_deleted=1,revision=2));out=s.save_assignment(c,payload(expected_revision=2),9,lambda p:True)
  self.assertEqual(out['revision'],3);self.assertIn('is_deleted=0',c.cur.sql[-1][0]);self.assertEqual(json.loads(c.cur.sql[-1][1][4])[-1]['action'],'assign')
 def test_old_client_cannot_overwrite_deleted_assignment(self):
  c=connection(previous(is_deleted=1,revision=2))
  with self.assertRaises(s.ConflictError):s.save_assignment(c,payload(expected_revision=0),9,lambda p:True)
 def test_deleted_assignment_hidden_but_updater_retained(self):
  a=previous(is_deleted=1)|dict(job_card_item_id=1,process_day_id=11,assigned_by_user_id=9,updated_by_name='Planner A',assigned_at='2026-11-16')
  r=s.list_rows(FakeCursor([[item()],route('Heat Treatment','CNC Machining'),[a]]),lambda p:True)[0]
  self.assertIsNone(r['assignment']);self.assertEqual(r['assignment_revision'],1);self.assertEqual(r['last_updated_by'],'Planner A')
 def test_active_assignment_updater_name(self):
  a=previous()|dict(job_card_item_id=1,process_day_id=11,assigned_by_user_id=9,updated_by_name=None,assigned_at='2026-11-16')
  r=s.list_rows(FakeCursor([[item()],route('Heat Treatment','CNC Machining'),[a]]),lambda p:True)[0]
  self.assertIsNotNone(r['assignment']);self.assertEqual(r['last_updated_by'],'User #9')
class NewApiTests(unittest.TestCase):
 def setUp(self):
  app=Flask(__name__);app.secret_key='test-only';app.testing=True;app.register_blueprint(api.bp);self.client=app.test_client()
 def login(self,role='admin'):
  with self.client.session_transaction() as session:session.update(user_id=9,role=role,cnc_intake_csrf='token')
 def test_delete_requires_login_csrf_and_write_role(self):
  self.assertEqual(self.client.post('/api/cnc-intake/delete',json=deletion_payload()).status_code,401)
  self.login();self.assertEqual(self.client.post('/api/cnc-intake/delete',json=deletion_payload()).status_code,403)
  self.login('plant_head');self.assertEqual(self.client.post('/api/cnc-intake/delete',json=deletion_payload(),headers={'X-CNC-Intake-CSRF':'token'}).status_code,403)
 def test_delete_http_success(self):
  self.login()
  with patch.object(api,'connect',return_value=deletion_conn()),patch.object(api,'permissions',return_value=lambda p:True):r=self.client.post('/api/cnc-intake/delete',json=deletion_payload(),headers={'X-CNC-Intake-CSRF':'token'})
  self.assertEqual(r.status_code,200);self.assertEqual(r.json['revision'],2)
 def test_table_returns_full_permitted_dataset_for_filters(self):
  self.login();row=s.eligible_row(item(),route('Heat Treatment','CNC Machining'))
  with patch.object(api,'connect',return_value=FakeConnection()),patch.object(api,'permissions',return_value=lambda p:True),patch.object(api,'list_rows',return_value=[row]*251),patch.object(api,'list_choices',return_value=([],[])),patch.object(api,'enrich_rows',side_effect=lambda cur,rows:rows):
   r=self.client.get('/api/cnc-intake/rows?view=table');paginated=self.client.get('/api/cnc-intake/rows?page_size=50')
  self.assertEqual(len(r.json['rows']),251);self.assertEqual(len(paginated.json['rows']),50)
 def test_screen_requires_effective_page_access(self):
  self.login()
  with patch.object(api,'connect',return_value=FakeConnection()),patch.object(api,'permissions',side_effect=s.AccessError('Denied')):self.assertEqual(self.client.get('/cnc-vmc-planning').status_code,403)
 def test_screen_renders_after_access_check(self):
  self.login()
  with patch.object(api,'connect',return_value=FakeConnection()),patch.object(api,'permissions',return_value=lambda p:True),patch.object(api,'render_template',return_value='screen') as render:
   self.assertEqual(self.client.get('/cnc-vmc-planning').status_code,200);render.assert_called_once_with('cnc_intake_vue.html')
