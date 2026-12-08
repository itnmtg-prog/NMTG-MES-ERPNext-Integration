import unittest,json
from unittest.mock import patch
from routes import cnc_intake_batch as b,cnc_intake_service as s,cnc_intake_api as api
from test_cnc_intake import FakeConnection,item,route,payload
from flask import Flask

def body():return dict(jobs=[dict(job_card_item_id=i,process_day_id=11,expected_revision=0) for i in (1,2)],machine_id=2,operator_master_id=3,plan_date='2026-11-18',shift_name='Shift 1')
def old(seq):return dict(revision=0,is_deleted=0,machine_id=2,plan_date='2026-11-18',shift_name='Shift 1',machine_sequence=seq)
def conn(a=None,c=None,last=0):return FakeConnection([[{'id':2}],[a] if a else [],[c] if c else [],[{'last_sequence':last}]])
class BatchTests(unittest.TestCase):
 def test_append_commits_once(self):
  db=conn(last=5)
  with patch.object(b,'save_assignment',return_value={}) as save:result=b.save_batch(db,body(),9,lambda _:True)
  self.assertEqual([r['machine_sequence'] for r in result],[6,7]);self.assertEqual(db.commits,1)
  self.assertTrue(all(c.kwargs['commit'] is False for c in save.call_args_list))
 def test_reorder_and_history(self):
  db=conn(old(2),old(7),last=10);data=body();data['jobs'].reverse()
  with patch.object(b,'save_assignment',return_value={}) as save:result=b.save_batch(db,data,9,lambda _:True)
  self.assertEqual([r['machine_sequence'] for r in result],[2,7])
  self.assertEqual([c.kwargs['original_sequence'] for c in save.call_args_list],[7,2]);self.assertEqual(db.commits,1)
 def test_moved_queue_appends(self):
  db=conn(dict(old(1),machine_id=3),None,last=4)
  with patch.object(b,'save_assignment',return_value={}):result=b.save_batch(db,body(),9,lambda _:True)
  self.assertEqual([r['machine_sequence'] for r in result],[5,6])
 def test_second_failure_rolls_back(self):
  db=conn(old(1),old(2),last=2)
  with patch.object(b,'save_assignment',side_effect=[{},s.ConflictError('stale')]):
   with self.assertRaises(s.ConflictError):b.save_batch(db,body(),9,lambda _:True)
  self.assertEqual(db.commits,0);self.assertGreater(db.rollbacks,0)
 def test_stale_before_release(self):
  db=conn(dict(old(1),revision=4))
  with self.assertRaises(s.ConflictError):b.save_batch(db,body(),9,lambda _:True)
  self.assertFalse(any(q.startswith('UPDATE') for q,_ in db.cur.sql))
 def test_validation(self):
  for change in [dict(jobs=[]),dict(jobs=[body()['jobs'][0]]*2),dict(jobs=body()['jobs']*101),dict(plan_date='2026-02-30'),dict(shift_name='Night'),dict(machine_id=True),dict(operator_master_id=0)]:
   with self.subTest(change=change),self.assertRaises(s.InputError):b.save_batch(conn(),body()|change,9,lambda _:True)
 def test_limit(self):
  db=conn(last=9999)
  with self.assertRaises(s.ConflictError):b.save_batch(db,body(),9,lambda _:True)
  self.assertEqual(db.commits,0)
 def test_save_no_commit_and_audit(self):
  previous=dict(old(None),machine_id=2,operator_master_id=3,change_history='[]')
  db=FakeConnection([[item()],route('Heat Treatment','CNC Machining'),[{'id':2,'is_active':1}],[{'id':3,'is_active':1}],[previous]])
  s.save_assignment(db,payload(),9,lambda _:True,commit=False,original_sequence=5)
  self.assertEqual(db.commits,0)
  history=json.loads(db.cur.sql[-1][1][4]);self.assertEqual(history[-1]['old']['machine_sequence'],5);self.assertIn('+05:30',history[-1]['at'])
 def test_api_guard(self):
  app=Flask(__name__);app.secret_key='test';app.register_blueprint(api.bp);client=app.test_client()
  with patch.object(api,'connect') as connect:
   self.assertNotEqual(client.post('/api/cnc-intake/plan-batch',json=body()).status_code,200)
   with client.session_transaction() as session:session.update(user_id=1,role='admin',cnc_intake_csrf='token')
   self.assertEqual(client.post('/api/cnc-intake/plan-batch',json=body()).status_code,403);connect.assert_not_called()
if __name__=='__main__':unittest.main()
