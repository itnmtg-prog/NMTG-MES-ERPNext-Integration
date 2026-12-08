import unittest
from services.process_route_service import (RouteError, load_master_route, load_job_card_master,
    build_execution_route, compare_uploaded, route_position, neighbors, child_c_policy, preview_reconciliation)

class Cursor:
    def __init__(self, responses): self.responses = iter(responses); self.calls = []
    def execute(self, sql, params):
        assert sql.lstrip().upper().startswith('SELECT')
        self.calls.append((sql, params)); self.rows = next(self.responses)
    def fetchone(self): return self.rows[0] if self.rows else None
    def fetchall(self): return self.rows

def master(names):
    return load_master_route(Cursor([[('CC123',)], [(i,i,n,i+50) for i,n in enumerate(names,1)]]), 'CC123')

class Tests(unittest.TestCase):
    def test_order(self):
        c=Cursor([[{'item_code':'CC123'}],[{'step_no':2,'process_id':7,'process_name':'Turning','item_process_id':9},{'step_no':5,'process_id':8,'process_name':'Drilling','item_process_id':10}]])
        r=load_master_route(c,'CC123'); self.assertEqual([s.step_no for s in r.steps],[2,5]); self.assertIn('ORDER BY ip.step_no, ip.id',c.calls[-1][0]); self.assertEqual(c.calls[-1][1],('CC123',))
    def test_jc(self): self.assertEqual(load_job_card_master(Cursor([[('CC123',)],[('CC123',)],[(1,2,'Turning',3)]]),'0001').item_code,'CC123')
    def test_missing(self):
        with self.assertRaisesRegex(RouteError,'PROCESS_ROUTE_NOT_FOUND'): master([])
    def test_item_missing(self):
        with self.assertRaisesRegex(RouteError,'ITEM_NOT_FOUND'): load_master_route(Cursor([[]]),'CC123')
    def test_blank_code(self):
        with self.assertRaisesRegex(RouteError,'CHILD_CODE_REQUIRED'): load_master_route(Cursor([]),' ')
    def test_orphan(self):
        with self.assertRaisesRegex(RouteError,'INVALID_MASTER_STEP'): master([None])
    def test_cutting(self):
        self.assertNotIn('Cutting',build_execution_route(master(['Turning'])))
        self.assertEqual(build_execution_route(master(['Turning','Cutting'])),('Drawing','Raw Material','Turning','Cutting','Quality Check','Store'))
    def test_system_stages(self): self.assertEqual(build_execution_route(master(['Drawing','RM','Turning','Assembly','QC','Store'])),('Drawing','Raw Material','Turning','Quality Check','Store'))
    def test_child_c(self):
        self.assertTrue(child_c_policy(['Inner Ring - C'])); self.assertNotIn('Store',build_execution_route(master(['Turning']),child_c=True))
        with self.assertRaises(RouteError): child_c_policy(['Part-C','Part'])
    def test_long_route(self): self.assertEqual(len(build_execution_route(master(['Step '+str(i) for i in range(30)]))),34)
    def test_duplicate(self):
        r=build_execution_route(master(['Turning','Drilling','Turning'])); self.assertEqual(r.count('Turning'),2)
        with self.assertRaisesRegex(RouteError,'AMBIGUOUS'): route_position(r,'Turning')
        self.assertEqual(route_position(r,'Turning',occurrence=2),5)
    def test_neighbors(self):
        self.assertEqual(neighbors(('A','B','C'),2),{'previous':'A','current':'B','next':'C'}); self.assertIsNone(neighbors(('A',),1)['next'])
    def test_comparison(self):
        r=master(['A','B','A']); self.assertTrue(compare_uploaded(r,['A','B','A'])['match']); self.assertTrue(compare_uploaded(r,['A','A','B'])['order_mismatch']); self.assertEqual(compare_uploaded(r,['A','C'])['missing'],['a','b']); self.assertEqual(compare_uploaded(r,['A','C'])['extra'],['c'])
    def test_signature(self):
        self.assertEqual(master(['A','B']).signature,master(['A','B']).signature); self.assertNotEqual(master(['A','B']).signature,master(['B','A']).signature)
    def test_preview(self):
        rows=[{'id':5,'process_name':'Turning','is_completed':1},{'id':2,'process_name':'Drawing','in_time':'2026-11-01'}]; original=[dict(r) for r in rows]; p=preview_reconciliation(master(['Turning','Grinding']),rows,final_status='Completed'); self.assertEqual(rows,original); self.assertEqual(p['existing_ids'],[2,5]); self.assertEqual(p['protected_ids'],[2,5]); self.assertFalse(p['writes_authorized']); self.assertIn('COMPLETED_JC_HISTORY_PROTECTED',p['warnings']); self.assertIn('grinding',p['missing'])
    def test_preview_match(self):
        r=master(['Turning']); p=preview_reconciliation(r,[{'id':i,'process_name':n} for i,n in enumerate(build_execution_route(r),1)]); self.assertTrue(p['match']); self.assertFalse(p['writes_authorized'])
    def test_bad_position(self):
        with self.assertRaises(RouteError): neighbors(('A',),0)
        with self.assertRaises(RouteError): route_position(('A',),'B')
if __name__=='__main__': unittest.main(verbosity=2)
