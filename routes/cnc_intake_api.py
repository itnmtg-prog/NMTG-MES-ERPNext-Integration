"""Authenticated backend for What to Plan v1. No automatic scheduling."""
import secrets
from flask import Blueprint, current_app, jsonify, request, session, render_template
from routes.cnc_intake_service import (
    AccessError, ConflictError, InputError, list_choices, list_rows, save_assignment, delete_assignment,
)

from routes import cnc_timing_master as timing
from routes.cnc_intake_capabilities import present_rows
from routes.cnc_intake_plan import list_plan, save_plan, SHIFTS
from routes.cnc_intake_readiness import enrich_rows, save_readiness

bp = Blueprint('cnc_intake', __name__)


def connect():
    from db import get_connection
    connection = get_connection()
    if connection is None:
        raise RuntimeError('Database connection unavailable')
    return connection


def session_guard(write=False):
    if not session.get('user_id'):
        return jsonify(success=False, error='Login required'), 401
    role = str(session.get('role') or '').strip().lower()
    if role not in ('admin','supervisor','plant_head'):
        return jsonify(success=False, error='Planner access required'), 403
    if write and role == 'plant_head':
        return jsonify(success=False, error='Plant Head access is read-only'), 403
    if write:
        token = session.get('cnc_intake_csrf')
        supplied = request.headers.get('X-CNC-Intake-CSRF', '')
        if not token or not secrets.compare_digest(token.encode('utf-8'), supplied.encode('utf-8')):
            return jsonify(success=False, error='Refresh the planning screen before saving'), 403
    return None


def permissions(cur):
    # Reuse the effective PPC page grant, including per-user deny overrides.
    from routes.page_access import resolve_pages
    from permission_utils import has_process_access
    uid = int(session['user_id'])
    role = str(session.get('role') or '').strip().lower()
    pages = resolve_pages(cur, uid, role)
    allowed = any(p.get('endpoint') in ('pages.index','pages.page1_vue')
                  or str(p.get('path') or '').rstrip('/') in ('/page1','/page1-vue')
                  for p in pages)
    if not allowed:
        raise AccessError('Existing PPC page access is required')
    cache = {}
    def permitted(process):
        if role in ('admin','plant_head'):
            return True
        if process not in cache:
            cache[process] = has_process_access(cur, uid, process)
        return cache[process]
    return permitted


def error_response(error):
    if getattr(error,'errno',None)==1062:
        return jsonify(success=False,error='This machine sequence is occupied on that date and shift. Change or clear the schedule first.'),409
    if isinstance(error, AccessError):
        return jsonify(success=False,error=str(error)),403
    if isinstance(error, InputError):
        return jsonify(success=False,error=str(error)),400
    if isinstance(error, ConflictError):
        return jsonify(success=False,error=str(error)),409
    current_app.logger.exception('CNC intake request failed')
    return jsonify(success=False,error='Planning request failed. Check server logs.'),500


@bp.get('/api/cnc-intake/rows')
def rows():
    denied = session_guard()
    if denied is not None:
        return denied
    conn = cur = None
    try:
        try:
            page = int(request.args.get('page','1'))
            size = int(request.args.get('page_size','50'))
        except ValueError:
            raise InputError('page and page_size must be integers') from None
        if page < 1 or not 1 <= size <= 200:
            raise InputError('Invalid page or page_size (1 to 200)')
        group = request.args.get('group','ALL')
        if group not in ('ALL','CURRENT_IN_SHOP','IMMEDIATE_PREVIOUS'):
            raise InputError('Unknown group')
        search = request.args.get('q','').strip().casefold()
        conn = connect()
        cur = conn.cursor(dictionary=True)
        permitted = permissions(cur)
        result = present_rows(enrich_rows(cur, list_rows(cur, permitted)))
        if request.args.get("item_times") == "1":
            timing.accepted(cur, result)
        counts = {name:sum(row['group']==name for row in result)
                  for name in ('CURRENT_IN_SHOP','IMMEDIATE_PREVIOUS')}
        if group != 'ALL':
            result = [row for row in result if row['group']==group]
        if search:
            result = [row for row in result if search in ' '.join(str(row.get(k) or '') for k in
                      ('job_card_no','item_name','item_code','work_order_no','sales_order_no','customer_name','current_process','shop_process')).casefold()]
        machines, operators = list_choices(cur)
        token = session.get('cnc_intake_csrf')
        if not token:
            token = secrets.token_urlsafe(32)
            session['cnc_intake_csrf'] = token
        response = jsonify(success=True,scope='PROVISIONAL_SHOP_PROCESS_LIST',counts=counts,
            total=len(result),page=page,page_size=size,rows=result if request.args.get('view') == 'table' else result[(page-1)*size:page*size],
            machines=machines,operators=operators,csrf_token=token,
            can_edit=str(session.get('role') or '').strip().lower() != 'plant_head')
        response.headers['Cache-Control'] = 'no-store'
        return response
    except Exception as error:
        return error_response(error)
    finally:
        if cur is not None:cur.close()
        if conn is not None:conn.close()


@bp.post('/api/cnc-intake/assign')
def assign():
    denied = session_guard(write=True)
    if denied is not None:
        return denied
    conn = cur = None
    try:
        payload = request.get_json(silent=True)
        conn = connect()
        cur = conn.cursor(dictionary=True)
        permitted = permissions(cur)
        saved = save_assignment(conn,payload,int(session['user_id']),permitted)
        return jsonify(success=True,assignment=saved)
    except Exception as error:
        return error_response(error)
    finally:
        if cur is not None:cur.close()
        if conn is not None:conn.close()


@bp.get('/cnc-vmc-planning')
def planning_page():
    denied = session_guard()
    if denied is not None:return denied
    conn = cur = None
    try:
        conn=connect();cur=conn.cursor(dictionary=True)
        permissions(cur)
        return render_template('cnc_intake_vue.html')
    except Exception as error:return error_response(error)
    finally:
        if cur is not None:cur.close()
        if conn is not None:conn.close()


@bp.post('/api/cnc-intake/delete')
def remove_assignment():
    denied=session_guard(write=True)
    if denied is not None:return denied
    conn=cur=None
    try:
        conn=connect();cur=conn.cursor(dictionary=True)
        result=delete_assignment(conn,request.get_json(silent=True),int(session['user_id']),permissions(cur))
        return jsonify(success=True,**result)
    except Exception as error:return error_response(error)
    finally:
        if cur is not None:cur.close()
        if conn is not None:conn.close()


@bp.post('/api/cnc-intake/readiness')
def readiness():
    denied=session_guard(write=True)
    if denied is not None:return denied
    conn=cur=None
    try:
        conn=connect();cur=conn.cursor(dictionary=True)
        result=save_readiness(conn,request.get_json(silent=True),int(session['user_id']),permissions(cur))
        return jsonify(success=True,**result)
    except Exception as error:return error_response(error)
    finally:
        if cur is not None:cur.close()
        if conn is not None:conn.close()


@bp.get('/api/cnc-intake/plan')
def plan_rows():
    denied=session_guard()
    if denied is not None:return denied
    conn=cur=None
    try:
        conn=connect();cur=conn.cursor(dictionary=True)
        result=present_rows(list_plan(cur,permissions(cur)))
        token=session.get('cnc_intake_csrf')
        if not token:token=secrets.token_urlsafe(32);session['cnc_intake_csrf']=token
        response=jsonify(success=True,rows=result,shifts=SHIFTS,csrf_token=token,can_edit=str(session.get('role') or '').strip().lower()!='plant_head')
        response.headers['Cache-Control']='no-store'
        return response
    except Exception as error:return error_response(error)
    finally:
        if cur is not None:cur.close()
        if conn is not None:conn.close()

@bp.post('/api/cnc-intake/schedule')
def schedule():
    denied=session_guard(write=True)
    if denied is not None:return denied
    conn=cur=None
    try:
        conn=connect();cur=conn.cursor(dictionary=True)
        result=save_plan(conn,request.get_json(silent=True),int(session['user_id']),permissions(cur))
        return jsonify(success=True,plan=result)
    except Exception as error:return error_response(error)
    finally:
        if cur is not None:cur.close()
        if conn is not None:conn.close()


@bp.post('/api/cnc-intake/plan-batch')
def plan_batch():
    denied = session_guard(write=True)
    if denied is not None: return denied
    conn = cur = None
    try:
        from routes.cnc_intake_batch import save_batch
        conn = connect()
        cur = conn.cursor(dictionary=True)
        result = save_batch(conn, request.get_json(silent=True), int(session['user_id']), permissions(cur))
        return jsonify(success=True, assignments=result)
    except Exception as error:
        return error_response(error)
    finally:
        if cur is not None: cur.close()
        if conn is not None: conn.close()


@bp.post('/api/cnc-intake/machine-plan')
def machine_plan():
    denied = session_guard(write=True)
    if denied is not None: return denied
    conn = cur = None
    try:
        from routes.cnc_intake_batch import save_batch
        conn = connect()
        cur = conn.cursor(dictionary=True)
        result = save_batch(conn, request.get_json(silent=True), int(session['user_id']),
                            permissions(cur), require_capability=True)
        return jsonify(success=True, assignments=result)
    except Exception as error:
        return error_response(error)
    finally:
        if cur is not None: cur.close()
        if conn is not None: conn.close()

@bp.route('/api/cnc-intake/timing',methods=['GET','POST'])
def timing_editor():
    write = request.method=='POST'
    denied = session_guard(write=write)
    if denied is not None:
        return denied
    conn = cur = None
    try:
        conn = connect()
        cur = conn.cursor(dictionary=True)
        permit = permissions(cur)
        if write:
            conn.autocommit = False
            timing.save(cur,request.get_json(),permit,int(session['user_id']))
            conn.commit()
            return jsonify(success=True)
        if 'date' in request.args:
            return jsonify(success=True,capacity=timing.capacity(cur,request.args['date']))
        ctx,_ = timing.context(cur,request.args,permit)
        return jsonify(success=True,timing=ctx)
    except Exception as error:
        if conn and write:
            conn.rollback()
        return error_response(error)
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()
