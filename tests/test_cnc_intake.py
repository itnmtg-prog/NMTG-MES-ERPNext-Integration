import copy
import json
import unittest
from datetime import date
from unittest.mock import patch
from routes import cnc_intake_service as service


def item(**kw):
    return dict(id=1,job_card_no='000001',wip_status='Heat Treatment',job_card_qty=20,
                delivery_date=date(2026,11,25),is_priority=0,is_deleted=0,final_status='Open',
                item_name='Hub',**kw)


def route(*names):
    return [dict(id=i+10,job_card_no='000001',process_name=name,is_completed=0,is_subcontract=0)
            for i,name in enumerate(names)]


class ScopeTests(unittest.TestCase):
    def test_immediate_previous_included(self):
        row=service.eligible_row(item(),route('Cutting','Heat Treatment','CNC Machining 1st Side'))
        self.assertEqual(row['group'],'IMMEDIATE_PREVIOUS')
        self.assertEqual(row['process_day_id'],12)

    def test_current_included(self):
        row=service.eligible_row(item()|{'wip_status':'CNC Machining 1st Side'},route('Heat Treatment','CNC Machining 1st Side'))
        self.assertEqual(row['group'],'CURRENT_IN_SHOP')

    def test_several_stages_away_excluded(self):
        self.assertIsNone(service.eligible_row(item()|{'wip_status':'Cutting'},route('Cutting','Heat Treatment','CNC Machining')))

    def test_after_shop_excluded(self):
        self.assertIsNone(service.eligible_row(item()|{'wip_status':'Store'},route('CNC Machining','Quality Check','Store')))

    def test_completed_current_excluded(self):
        steps=route('Heat Treatment','CNC Machining');steps[0]['is_completed']=1
        self.assertIsNone(service.eligible_row(item(),steps))

    def test_deleted_and_completed_cards_excluded(self):
        for changes in ({'is_deleted':1},{'final_status':'Completed'}):
            self.assertIsNone(service.eligible_row(item()|changes,route('Heat Treatment','CNC Machining')))

    def test_missing_and_ambiguous_current_not_guessed(self):
        for steps in ([],route('Cutting','CNC Machining'),route('Heat Treatment','CNC Machining','Heat Treatment')):
            self.assertIsNone(service.eligible_row(item(),steps))

    def test_return_after_outside_stage_targets_later_shop_operation(self):
        steps=route('CNC Machining 1st Side','Heat Treatment','CNC Machining 2nd Side')
        steps[0]['is_completed']=1
        row=service.eligible_row(item(),steps)
        self.assertEqual(row['process_day_id'],12)

    def test_consecutive_shop_steps_target_current(self):
        row=service.eligible_row(item()|{'wip_status':'CNC Machining 1st Side'},route('CNC Machining 1st Side','CNC Machining 2nd Side'))
        self.assertEqual(row['process_day_id'],10)

    def test_case_and_space_normalization(self):
        self.assertIsNotNone(service.eligible_row(item()|{'wip_status':' heat   treatment '},route('Heat Treatment','CNC Machining')))

    def test_subcontract_row_visible_but_assignment_disabled(self):
        steps=route('Heat Treatment','CNC Machining');steps[1]['is_subcontract']=1
        row=service.eligible_row(item(),steps)
        self.assertFalse(row['can_assign'])

    def test_urgency_then_due_date_sort(self):
        base=service.eligible_row(item(),route('Heat Treatment','CNC Machining'))
        rows=[base|{'job_card_item_id':i,'urgent':u,'delivery_date':d} for i,u,d in
              [(1,False,'2026-11-17'),(2,True,'2026-11-30'),(3,False,'2026-11-20'),(4,False,None)]]
        self.assertEqual([r['job_card_item_id'] for r in sorted(rows,key=service.row_key)],[2,1,3,4])

    def test_quantity_is_jc_quantity_not_available(self):
        row=service.eligible_row(item(),route('Heat Treatment','CNC Machining'))
        self.assertEqual(row['job_card_quantity'],20)
        self.assertNotIn('available_quantity',row)

    def test_inputs_are_not_modified(self):
        steps=route('Heat Treatment','CNC Machining');before=copy.deepcopy(steps)
        service.eligible_row(item(),steps);self.assertEqual(steps,before)

    def test_custom_shop_scope(self):
        row=service.eligible_row(item(),route('Heat Treatment','Special Machining'),['Special Machining'])
        self.assertIsNotNone(row)


class FakeCursor:
    def __init__(self, answers, fail_write=False):
        self.answers=list(answers);self.sql=[];self.closed=False;self.fail_write=fail_write
    def execute(self, sql, params=None):
        self.sql.append((sql,params))
        if self.fail_write and sql.lstrip().startswith(('INSERT','UPDATE')):
            raise RuntimeError('Simulated DB failure')
    def fetchall(self):return self.answers.pop(0)
    def fetchone(self):
        rows=self.answers.pop(0)
        return rows[0] if rows else None
    def close(self):self.closed=True

class FakeConnection:
    def __init__(self, answers=(), fail_write=False):
        self.cur=FakeCursor(answers,fail_write);self.commits=0;self.rollbacks=0;self.closed=False
    def cursor(self,**kw):return self.cur
    def commit(self):self.commits+=1
    def rollback(self):self.rollbacks+=1
    def close(self):self.closed=True


def payload(**kw):
    return dict(job_card_item_id=1,process_day_id=11,machine_id=2,operator_master_id=3,expected_revision=0,plan_date='2026-11-18',shift_name='Shift 1',machine_sequence=1)|kw


def connection(previous=None, **kw):
    answers=[[item()],route('Heat Treatment','CNC Machining'),
             [dict(id=2,is_active=1,machine_category='VMC')],[dict(id=3,is_active=1)],
             [previous] if previous else []]
    return FakeConnection(answers,**kw)


class AssignmentTests(unittest.TestCase):
    def test_cnc_operation_assigned_to_vmc_and_actor_audited(self):
        conn=connection();result=service.save_assignment(conn,payload(),9,lambda p:True)
        self.assertEqual(result['machine_id'],2)
        self.assertEqual(result['revision'],1)
        self.assertEqual(conn.commits,1)
        history=json.loads(conn.cur.sql[-1][1][4])
        self.assertEqual(history[0]['by_user_id'],9)
        self.assertIsNone(history[0]['old'])

    def test_existing_assignment_history_preserved(self):
        old=dict(machine_id=4,operator_master_id=5,revision=1,change_history='[{"revision":1}]')
        conn=connection(old)
        result=service.save_assignment(conn,payload(expected_revision=1),9,lambda p:True)
        self.assertEqual(result['revision'],2)
        history=json.loads(conn.cur.sql[-1][1][4])
        self.assertEqual(len(history),2)
        self.assertEqual(history[1]['old']['machine_id'],4)

    def test_stale_revision_does_not_overwrite(self):
        conn=connection(dict(machine_id=4,operator_master_id=5,revision=1,change_history='[]'))
        with self.assertRaises(service.ConflictError):service.save_assignment(conn,payload(),9,lambda p:True)
        self.assertEqual(conn.commits,0);self.assertEqual(conn.rollbacks,1)
        self.assertFalse(any(s.lstrip().startswith(('INSERT','UPDATE')) for s,_ in conn.cur.sql))

    def test_moved_job_rejected(self):
        conn=connection();conn.cur.answers[0]=[item()|{'wip_status':'Cutting'}]
        with self.assertRaises(service.ConflictError):service.save_assignment(conn,payload(),9,lambda p:True)
        self.assertEqual(conn.commits,0)

    def test_inactive_machine_and_operator_rejected(self):
        for index in (2,3):
            conn=connection();conn.cur.answers[index][0]['is_active']=0
            with self.subTest(index=index),self.assertRaises(service.ConflictError):
                service.save_assignment(conn,payload(),9,lambda p:True)
            self.assertEqual(conn.rollbacks,1)

    def test_process_access_checked_on_save(self):
        conn=connection()
        with self.assertRaises(service.AccessError):service.save_assignment(conn,payload(),9,lambda p:False)
        self.assertEqual(conn.commits,0)

    def test_invalid_payloads(self):
        for value in [None,[],{},payload(machine_id=True),payload(expected_revision=-1),payload(extra='x')]:
            with self.subTest(value=value),self.assertRaises(service.InputError):service.payload_ids(value)

    def test_database_failure_rolls_back(self):
        conn=connection(fail_write=True)
        with self.assertRaises(RuntimeError):service.save_assignment(conn,payload(),9,lambda p:True)
        self.assertEqual(conn.rollbacks,1);self.assertEqual(conn.commits,0)

    def test_save_never_updates_production_tables(self):
        conn=connection();service.save_assignment(conn,payload(),9,lambda p:True)
        writes=[sql for sql,_ in conn.cur.sql if sql.lstrip().startswith(('INSERT','UPDATE','DELETE'))]
        self.assertEqual(len(writes),1)
        self.assertIn('cnc_intake_assignments',writes[0])
        self.assertTrue(conn.cur.closed)


class ListingTests(unittest.TestCase):
    def test_only_target_stage_assignment_attaches(self):
        steps=route('Heat Treatment','CNC Machining')
        old=dict(job_card_item_id=1,process_day_id=999,machine_id=2,revision=2)
        cur=FakeCursor([[item()],steps,[old]])
        rows=service.list_rows(cur,lambda p:True)
        self.assertEqual(len(rows),1);self.assertIsNone(rows[0]['assignment'])

    def test_denied_process_not_returned(self):
        cur=FakeCursor([[item()],route('Heat Treatment','CNC Machining')])
        self.assertEqual(service.list_rows(cur,lambda p:False),[])


# Flask is already a dependency of the user's JMS installation.
from flask import Flask
from routes import cnc_intake_api as api

class ApiTests(unittest.TestCase):
    def setUp(self):
        app=Flask(__name__);app.secret_key='test-only';app.testing=True
        app.register_blueprint(api.bp);self.client=app.test_client()
    def login(self,role='admin'):
        with self.client.session_transaction() as sess:
            sess['user_id']=9;sess['role']=role;sess['cnc_intake_csrf']='token'
    def test_login_required(self):
        self.assertEqual(self.client.get('/api/cnc-intake/rows').status_code,401)
    def test_operator_cannot_plan(self):
        self.login('operator');self.assertEqual(self.client.get('/api/cnc-intake/rows').status_code,403)
    def test_plant_head_cannot_save(self):
        self.login('plant_head');self.assertEqual(self.client.post('/api/cnc-intake/assign',json=payload()).status_code,403)
    def test_csrf_required(self):
        self.login();self.assertEqual(self.client.post('/api/cnc-intake/assign',json=payload()).status_code,403)
    def test_effective_page_deny_enforced(self):
        self.login()
        with patch.object(api,'connect',return_value=FakeConnection()),patch.object(api,'permissions',side_effect=service.AccessError('Denied')):
            self.assertEqual(self.client.get('/api/cnc-intake/rows').status_code,403)
    def test_successful_save(self):
        self.login();conn=connection()
        with patch.object(api,'connect',return_value=conn),patch.object(api,'permissions',return_value=lambda p:True):
            result=self.client.post('/api/cnc-intake/assign',json=payload(),headers={'X-CNC-Intake-CSRF':'token'})
        self.assertEqual(result.status_code,200);self.assertEqual(result.json['assignment']['revision'],1)
    def test_invalid_json_rejected(self):
        self.login()
        with patch.object(api,'connect',return_value=FakeConnection()),patch.object(api,'permissions',return_value=lambda p:True):
            result=self.client.post('/api/cnc-intake/assign',json=[],headers={'X-CNC-Intake-CSRF':'token'})
        self.assertEqual(result.status_code,400)
    def test_paginated_listing(self):
        self.login();row=service.eligible_row(item(),route('Heat Treatment','CNC Machining'))
        with patch.object(api,'connect',return_value=FakeConnection()),patch.object(api,'permissions',return_value=lambda p:True),patch.object(api,'list_rows',return_value=[row]),patch.object(api,'list_choices',return_value=([],[])),patch.object(api,'enrich_rows',side_effect=lambda cur,rows:rows):
            result=self.client.get('/api/cnc-intake/rows?page_size=5')
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json['counts']['IMMEDIATE_PREVIOUS'],1)
        self.assertTrue(result.json['csrf_token'])
        self.assertEqual(result.headers['Cache-Control'],'no-store')

if __name__=='__main__':unittest.main()
