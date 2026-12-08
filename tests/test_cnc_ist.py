import unittest,json,tempfile,sys,types,copy
from pathlib import Path
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from routes.cnc_intake_time import now_ist,ist_iso
from scripts import cnc_intake_ist_setup as migration

class TimeTests(unittest.TestCase):
 def test_new_clock_offset(self):self.assertEqual(now_ist().utcoffset(),timedelta(minutes=330))
 def test_storage_serialization(self):self.assertEqual(ist_iso(datetime(2026,11,17,14,5,16)),'2026-11-17T14:05:16+05:30')
 def test_aware_serialization(self):self.assertEqual(ist_iso(datetime(2026,11,17,8,35,16,tzinfo=timezone.utc)),'2026-11-17T14:05:16+05:30')
 def test_history_crosses_day_and_preserves_other_values(self):
  raw=json.dumps([{'at':'2026-11-17T23:00:00+00:00','new':{'plan_date':'2026-11-18'},'revision':2}]);r=json.loads(migration.convert_history(raw))[0]
  self.assertEqual(r['at'],'2026-11-18T04:30:00+05:30');self.assertEqual(r['new']['plan_date'],'2026-11-18');self.assertEqual(r['revision'],2)
 def test_ambiguous_history_stops(self):
  for stamp in ['2026-11-17T14:05:00+05:30','2026-11-17T08:35:00']:
   with self.assertRaises(RuntimeError):migration.convert_history(json.dumps([{'at':stamp}]))

class FakeDB:
 def __init__(self,fail=False):
  self.marker=False;self.fail=fail;self.updates=0;self.answer=[];self.state={t:[{'job_card_item_id':i,'process_day_id':10+i,c:datetime(2026,11,17,8,35,16),'change_history':'[{"at":"2026-11-17T08:35:16+00:00"}]'}] for i,(t,c) in enumerate([('cnc_intake_assignments','assigned_at'),('cnc_intake_readiness','updated_at')],1)};self.snapshot=None
 def cursor(self,**kwargs):return self
 def execute(self,sql,params=None):
  self.answer=[]
  if 'SELECT DATABASE()' in sql:self.answer=[{'db':'jms_demo2'}]
  elif 'GET_LOCK' in sql:self.answer=[{'locked':1}]
  elif 'information_schema.TABLES' in sql:self.answer=[{'ENGINE':'InnoDB'}]*3
  elif 'SELECT migration_key' in sql:self.answer=[{'migration_key':migration.KEY}] if self.marker else []
  elif sql.startswith('SELECT job_card_item_id'):
   self.answer=copy.deepcopy(self.state[sql.split(' FROM ')[1].split()[0]])
  elif sql.startswith('UPDATE'):
   self.updates+=1
   if self.fail and self.updates==2:raise RuntimeError('Simulated write failure')
   table=sql.split()[1];column=sql.split('SET ')[1].split('=')[0];self.state[table][0][column]=params[0];self.state[table][0]['change_history']=params[1]
  elif sql.startswith('INSERT INTO cnc_intake_migrations'):self.marker=True
 def fetchone(self):return self.answer.pop(0) if self.answer else None
 def fetchall(self):return self.answer
 def start_transaction(self):self.snapshot=(copy.deepcopy(self.state),self.marker)
 def commit(self):self.snapshot=None
 def rollback(self):
  if self.snapshot:self.state,self.marker=self.snapshot;self.snapshot=None
 def close(self):pass

class MigrationTests(unittest.TestCase):
 def run_migration(self,db,path):
  with patch.dict(sys.modules,{'db':types.SimpleNamespace(get_connection=lambda:db)}),patch.object(sys,'argv',['migration',path]):migration.main()
 def test_conversion_backup_and_rerun(self):
  db=FakeDB()
  with tempfile.TemporaryDirectory() as path:
   self.run_migration(db,path)
   self.assertEqual(db.state['cnc_intake_assignments'][0]['assigned_at'],datetime(2026,11,17,14,5,16));self.assertTrue(db.marker)
   backup=json.loads((Path(path)/'timestamps_before_ist.json').read_text());self.assertEqual(backup['cnc_intake_assignments'][0]['assigned_at'],'2026-11-17T08:35:16')
   before=copy.deepcopy(db.state);self.run_migration(db,path);self.assertEqual(db.state,before)
 def test_failure_rolls_back_all_and_marker(self):
  db=FakeDB(fail=True);before=copy.deepcopy(db.state)
  with tempfile.TemporaryDirectory() as path:
   with self.assertRaises(RuntimeError):self.run_migration(db,path)
  self.assertEqual(db.state,before);self.assertFalse(db.marker)
if __name__=='__main__':unittest.main()
