"""Advance plan SO allocation. NMTG_ADV_SO_ALLOC_V2 (auto assign + review)"""
import csv
import io
import re
from datetime import datetime
from pathlib import Path

from flask import (Blueprint, jsonify, request, session,
                   render_template, send_from_directory)

from db import get_connection

bp = Blueprint('advance_so_alloc', __name__)
DIST = Path(__file__).resolve().parents[1] / 'frontend' / 'advance-so-vue' / 'dist'

ADV_WHERE = "(jc.so_no IS NULL OR TRIM(jc.so_no) = '')"
HOLD_STATUSES = "('pending', 'active')"


def _signed_in():
    return bool(session.get('user_id'))


def _actor():
    return (session.get('full_name') or session.get('username')
            or session.get('user_id') or 'system')


def _num(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return 0.0


def _parse_date(v):
    v = (v or '').strip()
    for f in ('%d/%m/%Y', '%d-%m-%Y', '%Y-%m-%d'):
        try:
            return datetime.strptime(v, f).date()
        except ValueError:
            pass
    return None


# ---------------------------------------------------------------- page

# NMTG_ADV_SO_VUE_V1
@bp.route('/advance-so-allocation')
def page():
    if not _signed_in():
        return jsonify({'success': False, 'error': 'Not signed in'}), 401
    if not (DIST / 'index.html').exists():
        return ('Advance SO Vue is not built. Run npm run build in '
                'frontend/advance-so-vue.'), 503
    build_html = (DIST / 'index.html').read_text(encoding='utf-8')
    js_match = re.search(
        r'src="(/advance-so-allocation/assets/[^"]+\.js)"', build_html)
    css_match = re.search(
        r'href="(/advance-so-allocation/assets/[^"]+\.css)"', build_html)
    if not js_match:
        return 'Advance SO Vue build assets not found.', 503
    return render_template(
        'advance_so_allocation_vue.html',
        vue_js=js_match.group(1),
        vue_css=css_match.group(1) if css_match else '',
        active_page='advance_so_allocation',
    )


@bp.get('/advance-so-allocation/assets/<path:filename>')
def assets(filename):
    if not _signed_in():
        return jsonify({'success': False, 'error': 'Not signed in'}), 401
    return send_from_directory(str(DIST / 'assets'), filename)


# ---------------------------------------------------------------- match

def _pool(cur):
    """Advance stock available, net of pending and active allocations."""
    cur.execute("""
        SELECT jc.job_card_no,
               jc.parent_code,
               jc.job_card_date,
               MIN(ji.id)         AS item_id,
               MAX(ji.actual_qty) AS fg_qty
        FROM job_cards jc
        JOIN job_card_items ji
          ON ji.job_card_no = jc.job_card_no
         AND COALESCE(ji.is_deleted, 0) = 0
        WHERE """ + ADV_WHERE + """
          AND jc.final_status = 'Completed'
          AND jc.parent_code IS NOT NULL
          AND TRIM(jc.parent_code) <> ''
        GROUP BY jc.job_card_no, jc.parent_code, jc.job_card_date
        HAVING fg_qty > 0
        ORDER BY jc.job_card_date, jc.job_card_no
    """)
    cards = cur.fetchall() or []

    cur.execute("""
        SELECT job_card_no, COALESCE(SUM(allocated_qty), 0) AS used
        FROM advance_plan_so_allocations
        WHERE status IN """ + HOLD_STATUSES + """
        GROUP BY job_card_no
    """)
    used = {}
    for r in cur.fetchall() or []:
        used[r['job_card_no']] = float(r['used'] or 0)

    pool = {}
    for c in cards:
        avail = float(c['fg_qty'] or 0) - used.get(c['job_card_no'], 0.0)
        if avail <= 0:
            continue
        pool.setdefault(c['parent_code'], []).append({
            'job_card_no': c['job_card_no'],
            'item_id': c['item_id'],
            'available': avail,
        })
    return pool


def _build_proposals(cur):
    pool = _pool(cur)
    cur.execute("""
        SELECT id, so_no, customer_code, customer_name, so_date,
               line_no, item_code, item_desc, pend_qty
        FROM so_pending_import
        ORDER BY COALESCE(so_date, '9999-12-31'), so_no, line_no, id
    """)
    lines = cur.fetchall() or []

    out = []
    for ln in lines:
        code = (ln['item_code'] or '').strip()
        cards = pool.get(code)
        if not cards:
            continue
        need = float(ln['pend_qty'] or 0)
        if need <= 0:
            continue
        for c in cards:
            if need <= 0:
                break
            if c['available'] <= 0:
                continue
            take = int(min(need, c['available']))
            if take <= 0:
                continue
            c['available'] -= take
            need -= take
            out.append({
                'job_card_item_id': c['item_id'],
                'job_card_no': c['job_card_no'],
                'so_no': (ln['so_no'] or '').strip(),
                'customer_code': (ln['customer_code'] or '').strip() or None,
                'customer_name': (ln['customer_name'] or '').strip(),
                'allocated_qty': take,
            })
    return out


# ---------------------------------------------------------------- upload

@bp.route('/api/advance-so/upload', methods=['POST'])
def upload():
    if not _signed_in():
        return jsonify({'success': False, 'error': 'Not signed in'}), 401

    f = request.files.get('file')
    if not f:
        return jsonify({'success': False, 'error': 'No file received'}), 400

    raw = f.read()
    text = None
    for enc in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            text = None
    if text is None:
        return jsonify({'success': False, 'error': 'Unreadable encoding'}), 400

    batch = datetime.now().strftime('%Y%m%d%H%M%S')
    rows = []
    for rec in csv.reader(io.StringIO(text)):
        if len(rec) < 37:
            continue
        code = (rec[31] or '').strip()
        if not code:
            continue
        pend = _num(rec[34])
        if pend <= 0:
            continue
        cust = (rec[4] or '').strip()
        ccode, cname = '', cust
        if '-' in cust:
            head, tail = cust.split('-', 1)
            if head.strip():
                ccode, cname = head.strip(), tail.strip()
        rows.append((
            batch, (rec[7] or '').strip(), ccode, cname,
            _parse_date(rec[10]), int(_num(rec[30])), code,
            (rec[32] or '').strip(), _num(rec[33]), pend,
            (rec[36] or '').strip()[:500], (rec[35] or '').strip(),
            f.filename,
        ))

    if not rows:
        return jsonify({'success': False,
                        'error': 'No usable rows found in file'}), 400

    conn = get_connection()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("DELETE FROM so_pending_import")
        cur.executemany("""
            INSERT INTO so_pending_import
              (batch_id, so_no, customer_code, customer_name, so_date,
               line_no, item_code, uom, qty, pend_qty, item_desc,
               line_status, source_file)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, rows)

        cur.execute(
            "DELETE FROM advance_plan_so_allocations WHERE status = 'pending'")
        dropped = cur.rowcount

        props = _build_proposals(cur)
        for a in props:
            if not a['so_no'] or not a['customer_name']:
                continue
            cur.execute("""
                INSERT INTO advance_plan_so_allocations
                  (job_card_item_id, job_card_no, so_no, customer_code,
                   customer_name, allocated_qty, status)
                VALUES (%s,%s,%s,%s,%s,%s,'pending')
            """, (a['job_card_item_id'], a['job_card_no'], a['so_no'],
                  a['customer_code'], a['customer_name'], a['allocated_qty']))
        conn.commit()
    finally:
        conn.close()

    return jsonify({
        'success': True,
        'loaded': len(rows),
        'proposed': len(props),
        'cleared_previous_pending': dropped,
        'batch_id': batch,
    })


# ---------------------------------------------------------------- review

@bp.route('/api/advance-so/pending')
def pending():
    if not _signed_in():
        return jsonify({'success': False, 'error': 'Not signed in'}), 401

    q = (request.args.get('q') or '').strip()
    sql = """
        SELECT a.id, a.job_card_no, a.job_card_item_id, a.so_no,
               a.customer_code, a.customer_name, a.allocated_qty,
               a.created_at, jc.parent_code, jc.job_card_date,
               i.item_description, i.size
        FROM advance_plan_so_allocations a
        LEFT JOIN job_cards jc ON jc.job_card_no = a.job_card_no
        LEFT JOIN items i      ON i.item_code    = jc.parent_code
        WHERE a.status = 'pending'
    """
    params = []
    if q:
        sql += """ AND (a.so_no LIKE %s OR a.customer_name LIKE %s
                        OR a.job_card_no LIKE %s OR jc.parent_code LIKE %s
                        OR i.item_description LIKE %s) """
        like = '%' + q + '%'
        params = [like, like, like, like, like]
    sql += " ORDER BY a.so_no, a.job_card_no LIMIT 2000"

    conn = get_connection()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, tuple(params))
        rows = cur.fetchall() or []
        cur.execute("""
            SELECT COUNT(*) AS n, COALESCE(SUM(allocated_qty),0) AS q,
                   COUNT(DISTINCT so_no) AS so_n
            FROM advance_plan_so_allocations WHERE status = 'pending'
        """)
        tot = cur.fetchone() or {}
    finally:
        conn.close()

    for r in rows:
        if r.get('created_at'):
            r['created_at'] = r['created_at'].isoformat(sep=' ')
        if r.get('job_card_date'):
            r['job_card_date'] = r['job_card_date'].isoformat()
        r['allocated_qty'] = int(r['allocated_qty'] or 0)

    return jsonify({
        'success': True,
        'rows': rows,
        'shown': len(rows),
        'total_pending': int(tot.get('n') or 0),
        'total_qty': int(tot.get('q') or 0),
        'total_so': int(tot.get('so_n') or 0),
    })


def _stamp_card(cur, job_card_no):
    """Stamp SO + customer when one SO took the card's whole quantity."""
    cur.execute("""
        SELECT MAX(ji.actual_qty) AS cap
        FROM job_card_items ji
        WHERE ji.job_card_no = %s AND COALESCE(ji.is_deleted, 0) = 0
    """, (job_card_no,))
    row = cur.fetchone() or {}
    cap = float(row.get('cap') or 0)
    if cap <= 0:
        return False

    cur.execute("""
        SELECT so_no, customer_name, SUM(allocated_qty) AS q
        FROM advance_plan_so_allocations
        WHERE job_card_no = %s AND status = 'active'
        GROUP BY so_no, customer_name
    """, (job_card_no,))
    groups = cur.fetchall() or []
    if len(groups) != 1:
        return False
    if float(groups[0]['q'] or 0) < cap:
        return False

    cur.execute("""
        UPDATE job_cards
           SET so_no = %s, customer_name = %s
         WHERE job_card_no = %s
           AND (so_no IS NULL OR TRIM(so_no) = '')
    """, (groups[0]['so_no'], groups[0]['customer_name'], job_card_no))
    return cur.rowcount > 0


@bp.route('/api/advance-so/approve', methods=['POST'])
def approve():
    if not _signed_in():
        return jsonify({'success': False, 'error': 'Not signed in'}), 401

    payload = request.get_json(silent=True) or {}
    ids = [int(x) for x in (payload.get('ids') or []) if str(x).isdigit()]
    take_all = bool(payload.get('all'))
    if not ids and not take_all:
        return jsonify({'success': False, 'error': 'Nothing selected'}), 400

    actor = _actor()
    conn = get_connection()
    try:
        cur = conn.cursor(dictionary=True)
        if take_all:
            cur.execute("""
                SELECT DISTINCT job_card_no FROM advance_plan_so_allocations
                WHERE status = 'pending'
            """)
            cards = [r['job_card_no'] for r in (cur.fetchall() or [])]
            cur.execute("""
                UPDATE advance_plan_so_allocations
                   SET status='active', reviewed_by=%s, reviewed_at=NOW()
                 WHERE status='pending'
            """, (actor,))
            changed = cur.rowcount
        else:
            ph = ','.join(['%s'] * len(ids))
            cur.execute("""
                SELECT DISTINCT job_card_no FROM advance_plan_so_allocations
                WHERE status='pending' AND id IN (""" + ph + ")", tuple(ids))
            cards = [r['job_card_no'] for r in (cur.fetchall() or [])]
            cur.execute("""
                UPDATE advance_plan_so_allocations
                   SET status='active', reviewed_by=%s, reviewed_at=NOW()
                 WHERE status='pending' AND id IN (""" + ph + ")",
                tuple([actor] + ids))
            changed = cur.rowcount

        stamped = 0
        for jcn in cards:
            if _stamp_card(cur, jcn):
                stamped += 1
        conn.commit()
    finally:
        conn.close()

    return jsonify({'success': True, 'approved': changed,
                    'cards_stamped': stamped})


@bp.route('/api/advance-so/reject', methods=['POST'])
def reject():
    if not _signed_in():
        return jsonify({'success': False, 'error': 'Not signed in'}), 401

    payload = request.get_json(silent=True) or {}
    ids = [int(x) for x in (payload.get('ids') or []) if str(x).isdigit()]
    reason = (payload.get('reason') or '').strip()
    if not ids:
        return jsonify({'success': False, 'error': 'Nothing selected'}), 400
    if not reason:
        return jsonify({'success': False, 'error': 'Reason is required'}), 400

    conn = get_connection()
    try:
        cur = conn.cursor(dictionary=True)
        ph = ','.join(['%s'] * len(ids))
        cur.execute("""
            UPDATE advance_plan_so_allocations
               SET status='rejected', reviewed_by=%s, reviewed_at=NOW(),
                   reject_reason=%s
             WHERE status='pending' AND id IN (""" + ph + ")",
            tuple([_actor(), reason[:500]] + ids))
        changed = cur.rowcount
        conn.commit()
    finally:
        conn.close()

    return jsonify({'success': True, 'rejected': changed})

# ---------------------------------------------------- assigned SO view
# NMTG_ADV_SO_ASSIGNED_VIEW_V1
@bp.route('/api/advance-so/assigned')
def assigned_view():
    if not _signed_in():
        return jsonify({'success': False, 'error': 'Not signed in'}), 401

    q = (request.args.get('q') or '').strip()
    sql = """
        SELECT a.so_no,
               a.customer_name,
               jc.parent_code                AS fg_item_code,
               i.item_description            AS fg_item_desc,
               jc.work_order_no              AS adv_wo_no,
               a.job_card_no,
               jc.child_code,
               ji.item_name                  AS sfg_item_name,
               ji.job_card_qty               AS adv_jo_qty,
               ji.actual_qty                 AS adv_done_qty,
               a.allocated_qty               AS assign_job_qty,
               a.status,
               a.id                          AS alloc_id
        FROM advance_plan_so_allocations a
        JOIN job_cards jc      ON jc.job_card_no = a.job_card_no
        LEFT JOIN job_card_items ji ON ji.id     = a.job_card_item_id
        LEFT JOIN items i      ON i.item_code    = jc.parent_code
        WHERE a.status IN ('pending', 'active')
          AND jc.work_order_no IS NOT NULL
          AND TRIM(jc.work_order_no) <> ''
    """
    params = []
    if q:
        sql += """ AND (a.so_no LIKE %s OR a.customer_name LIKE %s
                        OR jc.parent_code LIKE %s OR jc.work_order_no LIKE %s
                        OR a.job_card_no LIKE %s) """
        like = '%' + q + '%'
        params = [like] * 5
    sql += " ORDER BY a.so_no, jc.work_order_no, a.job_card_no LIMIT 3000"

    conn = get_connection()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, tuple(params))
        flat = cur.fetchall() or []

        # NMTG_ADV_SO_WO_EXPAND_V1
        wo_list = sorted({r['adv_wo_no'] for r in flat if r['adv_wo_no']})
        siblings = {}
        if wo_list:
            ph = ','.join(['%s'] * len(wo_list))
            cur.execute("""
                SELECT jc.work_order_no, jc.job_card_no, jc.child_code,
                       MIN(ji.id)          AS item_id,
                       MAX(ji.item_name)   AS sfg_item_name,
                       MAX(ji.job_card_qty) AS adv_jo_qty,
                       MAX(ji.actual_qty)  AS adv_done_qty
                FROM job_cards jc
                JOIN job_card_items ji ON ji.job_card_no = jc.job_card_no
                                      AND COALESCE(ji.is_deleted, 0) = 0
                WHERE jc.work_order_no IN (""" + ph + """)
                GROUP BY jc.work_order_no, jc.job_card_no, jc.child_code
                ORDER BY jc.work_order_no, jc.job_card_no
            """, tuple(wo_list))
            for r in cur.fetchall() or []:
                siblings.setdefault(r['work_order_no'], []).append(r)
        # NMTG_ADV_SO_BOM_QTY_V1
        parents = sorted({r['fg_item_code'] for r in flat if r['fg_item_code']})
        bom = {}
        if parents:
            ph = ','.join(['%s'] * len(parents))
            cur.execute("""
                SELECT parent_code, child_code, quantity, uom
                FROM bom_links
                WHERE parent_code IN (""" + ph + """)
                  AND COALESCE(is_alternate, 0) = 0
            """, tuple(parents))
            for r in cur.fetchall() or []:
                bom[(r['parent_code'], r['child_code'])] = {
                    'qty': float(r['quantity'] or 0),
                    'uom': (r['uom'] or '').strip().lower(),
                }
        cur.execute("""
            SELECT so_no, item_code, SUM(qty) AS so_qty,
                   SUM(pend_qty) AS pend_qty
            FROM so_pending_import
            GROUP BY so_no, item_code
        """)
        demand = {}
        for r in cur.fetchall() or []:
            demand[(r['so_no'], r['item_code'])] = r
    finally:
        conn.close()

    sos = {}
    for r in flat:
        key = (r['so_no'], r['fg_item_code'])
        so = sos.get(key)
        if so is None:
            d = demand.get(key) or {}
            so = {
                'so_no': r['so_no'],
                'customer_name': r['customer_name'],
                'fg_item_code': r['fg_item_code'],
                'fg_item_desc': r['fg_item_desc'],
                'so_qty': float(d.get('so_qty') or 0),
                'pend_qty': float(d.get('pend_qty') or 0),
                'so_assigned_qty': 0,
                'wos': {},
            }
            sos[key] = so

        wo = so['wos'].get(r['adv_wo_no'])
        if wo is None:
            wo = {'adv_wo_no': r['adv_wo_no'], 'assigned_wo_qty': 0, 'cards': []}
            so['wos'][r['adv_wo_no']] = wo
            buildable = None
            for s in siblings.get(r['adv_wo_no'], []):
                link = bom.get((r['fg_item_code'], s['child_code']))
                if not link:
                    continue
                if not link['uom'].startswith('nos'):
                    continue
                per = link['qty']
                if per <= 0:
                    continue
                can = int(float(s['adv_done_qty'] or 0) // per)
                if buildable is None or can < buildable:
                    buildable = can
            wo['adv_wo_qty'] = buildable if buildable is not None else 0

        qty = int(r['assign_job_qty'] or 0)
        wo['assigned_wo_qty'] += qty
        so['so_assigned_qty'] += qty
        # NMTG_ADV_SO_WO_CARDS_V1
        if not wo['cards']:
            for s in siblings.get(r['adv_wo_no'], []):
                wo['cards'].append({
                    'alloc_id': r['alloc_id'] if s['job_card_no'] == r['job_card_no'] else None,
                    'job_card_no': s['job_card_no'],
                    'child_code': s['child_code'],
                    'sfg_item_name': s['sfg_item_name'],
                    'adv_jo_qty': int(s['adv_jo_qty'] or 0),
                    'adv_done_qty': int(s['adv_done_qty'] or 0),
                    'assign_job_qty': qty,
                    'status': r['status'],
                })
            if not wo['cards']:
                wo['cards'].append({
                    'alloc_id': r['alloc_id'],
                    'job_card_no': r['job_card_no'],
                    'child_code': r['child_code'],
                    'sfg_item_name': r['sfg_item_name'],
                    'adv_jo_qty': int(r['adv_jo_qty'] or 0),
                    'adv_done_qty': int(r['adv_done_qty'] or 0),
                    'assign_job_qty': qty,
                    'status': r['status'],
                })
        else:
            for c in wo['cards']:
                if c['job_card_no'] == r['job_card_no']:
                    c['assign_job_qty'] = qty
                    c['alloc_id'] = r['alloc_id']

    out = []
    for so in sos.values():
        wos = list(so['wos'].values())
        so.pop('wos', None)
        so['wos'] = wos
        so['rowspan'] = sum(len(w['cards']) for w in wos) or 1
        so['balance_qty'] = max(so['so_qty'] - so['so_assigned_qty'], 0)
        out.append(so)
    out.sort(key=lambda s: (s['so_no'], s['fg_item_code'] or ''))

    return jsonify({'success': True, 'count': len(out), 'sos': out})
