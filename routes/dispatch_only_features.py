"""Dispatch-only additions: JC link and Advance reservation capacity.

Standalone extension for the *existing SERVER* Dispatch code, without importing
other DEV routes. Only PPC/Admin can create links or reservations.
"""
from flask import Blueprint, jsonify, request
from db import get_connection

bp = Blueprint('dispatch_only_features', __name__)

def _advance_whole_fg_qty(cur, group):
    """Conservative min across active SFG child quantities of one FG."""
    from decimal import Decimal, InvalidOperation

    cur.execute("""
        SELECT jc.child_code,
               SUM(COALESCE(NULLIF(ji.so_qty,0), ji.job_card_qty)) AS child_qty,
               SUM(CASE
                   WHEN COALESCE(NULLIF(ji.so_qty,0), ji.job_card_qty) IS NULL
                     OR COALESCE(NULLIF(ji.so_qty,0), ji.job_card_qty) < 0
                   THEN 1 ELSE 0 END) AS bad_qty
        FROM job_cards jc
        JOIN job_card_items ji ON ji.job_card_no=jc.job_card_no
        WHERE jc.so_no <=> %s AND jc.work_order_no <=> %s
          AND jc.customer_name <=> %s AND jc.parent_code <=> %s
          AND jc.assembly_name <=> %s
          AND COALESCE(ji.is_deleted, 0)=0
        GROUP BY jc.child_code
    """, (
        group['so_no'], group['work_order_no'], group['customer_name'],
        group['parent_code'], group['assembly_name']
    ))
    children = cur.fetchall() or []
    if not children:
        raise ValueError('No active WO components to allocate')
    totals = []
    for child in children:
        if not str(child.get('child_code') or '').strip() or int(child.get('bad_qty') or 0):
            raise ValueError('WO has incomplete/invalid component quantities')
        try:
            qty = Decimal(str(child['child_qty']))
        except (TypeError, ValueError, InvalidOperation):
            raise ValueError('WO quantity cannot be verified')
        if not qty.is_finite() or qty <= 0:
            raise ValueError('WO must have a positive planned FG quantity')
        totals.append(qty)
    capacity = min(totals)
    if capacity != capacity.to_integral_value():
        raise ValueError('First draft supports whole-number FG quantities only')
    return int(capacity)


@bp.get('/api/dispatch-planning/fg-jc-candidates')
def fg_jc_candidates():
    """Locate canonical FG record from the WO shown in Production SFG.

    Never guess when multiple FG parents / assemblies share a work order.
    """
    from routes.dispatch_planning import _edit_allowed, _signed_in

    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401
    if not _edit_allowed('ppc_note'):
        return jsonify(success=False, error='PPC/Admin permission required'), 403
    wo = str(request.args.get('wo') or '').strip()
    if not 1 <= len(wo) <= 70:
        return jsonify(success=False, error='Missing or invalid WO number'), 400

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT MIN(ji.id) AS item_id,
                   jc.work_order_no,
                   jc.so_no,
                   jc.customer_name,
                   jc.parent_code,
                   jc.assembly_name,
                   COUNT(*) AS component_count
            FROM job_card_items ji
            JOIN job_cards jc ON jc.job_card_no=ji.job_card_no
            WHERE TRIM(jc.work_order_no) = %s
              AND COALESCE(ji.is_deleted, 0) = 0
            GROUP BY jc.work_order_no, jc.so_no,
                     jc.customer_name, jc.parent_code, jc.assembly_name
            ORDER BY MIN(ji.id)
            LIMIT 51
        """, (wo,))
        matches = cur.fetchall() or []
        if len(matches) > 50:
            return jsonify(success=False, error='Too many FG identities for WO; contact PPC'), 409
        return jsonify(success=True, data=matches)
    finally:
        cur.close()
        conn.close()

