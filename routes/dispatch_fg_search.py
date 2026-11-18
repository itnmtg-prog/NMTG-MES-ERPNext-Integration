# NMTG_FG_JOURNEY_SEARCH_V1
# Canonical FG search, read-only.

from flask import Blueprint, jsonify, request, session
from db import get_connection

bp = Blueprint("dispatch_fg_search", __name__)


@bp.get("/api/dispatch-planning/fg-search")
def fg_search():
    if not session.get("user_id"):
        return jsonify(
            success=False, error="Login required"
        ), 401

    term = str(request.args.get("q") or "").strip()

    if len(term) < 2:
        return jsonify(
            success=True, data=[],
            message="Enter at least 2 characters"
        )

    if len(term) > 100:
        return jsonify(
            success=False, error="Search term too long"
        ), 400

    like = "%" + term.replace(
        "\\", "\\\\"
    ).replace(
        "%", "\\%"
    ).replace(
        "_", "\\_"
    ) + "%"

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        cur.execute("""
            SELECT
                MIN(ji.id) AS item_id,
                jc.so_no,
                jc.work_order_no,
                jc.customer_name,
                jc.parent_code,
                jc.assembly_name,
                MIN(ji.delivery_date) AS delivery_date,
                COUNT(*) AS item_count
            FROM job_cards jc
            JOIN job_card_items ji
              ON ji.job_card_no = jc.job_card_no
            WHERE COALESCE(ji.is_deleted, 0) = 0
              AND NULLIF(TRIM(jc.so_no), '') IS NOT NULL
              AND NULLIF(TRIM(jc.work_order_no), '') IS NOT NULL
              AND NULLIF(TRIM(jc.parent_code), '') IS NOT NULL
              AND NULLIF(TRIM(jc.assembly_name), '') IS NOT NULL
              AND jc.assembly_name NOT LIKE 'BOM No.:%'
              AND jc.assembly_name <> 'WItem Desc'
              AND (
                  CAST(ji.id AS CHAR) = %s
                  OR jc.so_no LIKE %s
                  OR jc.work_order_no LIKE %s
                  OR jc.customer_name LIKE %s
                  OR jc.parent_code LIKE %s
                  OR jc.assembly_name LIKE %s
              )
            GROUP BY
                jc.so_no,
                jc.work_order_no,
                jc.customer_name,
                jc.parent_code,
                jc.assembly_name
            ORDER BY MIN(ji.id) DESC
            LIMIT 30
        """, (
            term, like, like, like, like, like
        ))

        rows = cur.fetchall() or []

        for row in rows:
            value = row.get("delivery_date")
            row["delivery_date"] = (
                value.isoformat() if value else ""
            )

        return jsonify(
            success=True,
            data=rows,
            count=len(rows)
        )

    finally:
        cur.close()
        conn.close()
