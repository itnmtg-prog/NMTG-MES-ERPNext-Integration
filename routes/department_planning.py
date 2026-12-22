"""NMTG Department Planning V1 - read-only target-date planning."""

from datetime import date, timedelta

from flask import Blueprint, jsonify, request

from routes.dispatch_planning import (
    _dispatch_fg_batch,
    _signed_in,
    get_connection,
)

bp = Blueprint("department_planning", __name__)

# NMTG_DEPARTMENT_PLANNING_V1
# Values represent calendar days before the customer delivery date.
RULES = {
    "LA": {
        "QC": 5,
        "Assembly": 4,
        "Packaging": 2,
    },
    "TNS": {
        "QC": 4,
        "Assembly": 3,
        "Packaging": 1,
    },
    "Clutch": {
        "QC": 6,
        "Assembly": 5,
        "Testing": 4,
        "Packaging": 3,
    },
}

DEPARTMENTS = ("QC", "Assembly", "Testing", "Packaging")


def classify_product(assembly_name):
    name = " ".join(str(assembly_name or "").upper().split())

    if "LOCKING ASSEMBLY" in name or "LCOKING ASSEMBLY" in name:
        return "LA"

    if "TENSIONER" in name and "NUT" in name:
        return "TNS"

    if any(term in name for term in (
        "FREEWHEEL", "FREE WHEEL", "ONE WAY", "ONE-WAY"
    )):
        return "Clutch"

    return "Classification Required"


def period_bounds(anchor, period):
    if period == "weekly":
        begin = anchor - timedelta(days=anchor.weekday())
        return begin, begin + timedelta(days=7)

    begin = anchor.replace(day=1)

    if begin.month == 12:
        end = begin.replace(year=begin.year + 1, month=1)
    else:
        end = begin.replace(month=begin.month + 1)

    return begin, end


@bp.get("/api/department-planning/rows")
def department_plan_rows():
    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401

    period = request.args.get("period", "weekly")
    date_text = request.args.get("date", date.today().isoformat())
    department = request.args.get("department", "All")
    product = request.args.get("product", "All")
    search = (request.args.get("search") or "").strip()

    if period not in ("weekly", "monthly"):
        return jsonify(success=False, error="Invalid period"), 400

    if department != "All" and department not in DEPARTMENTS:
        return jsonify(success=False, error="Invalid department"), 400

    if product not in ("All", "LA", "TNS", "Clutch"):
        return jsonify(success=False, error="Invalid product"), 400

    try:
        anchor = date.fromisoformat(date_text)
    except ValueError:
        return jsonify(success=False, error="Invalid date"), 400

    begin, end = period_bounds(anchor, period)

    # Include delivery dates outside the selected period when
    # their department target dates fall inside that period.
    scan_begin = begin + timedelta(days=1)
    scan_end = end + timedelta(days=6)

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT
                MIN(ji.id) AS item_id,
                jc.so_no,
                jc.work_order_no,
                jc.customer_name,
                jc.parent_code,
                jc.assembly_name,
                MIN(ji.delivery_date) AS delivery_date,
                CASE
                    WHEN COUNT(DISTINCT ji.delivery_date) > 1
                    THEN 1 ELSE 0
                END AS date_conflict,
                COUNT(*) AS linked_item_count
            FROM job_cards jc
            JOIN job_card_items ji
              ON ji.job_card_no = jc.job_card_no
            WHERE COALESCE(ji.is_deleted, 0) = 0
              AND NULLIF(TRIM(jc.so_no), '') IS NOT NULL
              AND NULLIF(TRIM(jc.work_order_no), '') IS NOT NULL
              AND NULLIF(TRIM(jc.assembly_name), '') IS NOT NULL
              AND jc.assembly_name NOT LIKE 'BOM No.:%'
              AND TRIM(jc.assembly_name) <> 'WItem Desc'
            GROUP BY
                jc.so_no,
                jc.work_order_no,
                jc.customer_name,
                jc.parent_code,
                jc.assembly_name
            HAVING MIN(ji.delivery_date) >= %s
               AND MIN(ji.delivery_date) < %s
            ORDER BY MIN(ji.delivery_date), jc.so_no
            LIMIT 10001
            """,
            (scan_begin, scan_end),
        )

        source = cursor.fetchall() or []
        source_truncated = len(source) > 10000
        source = source[:10000]

        fg_results = _dispatch_fg_batch(cursor, source)

        output = []
        excluded = {
            "classification_required": 0,
            "date_conflict": 0,
            "invalid_date": 0,
        }

        for row in source:
            if row.get("date_conflict"):
                excluded["date_conflict"] += 1
                continue

            family = classify_product(row.get("assembly_name"))

            if family not in RULES:
                excluded["classification_required"] += 1
                continue

            if product != "All" and family != product:
                continue

            raw_dd = row.get("delivery_date")

            if hasattr(raw_dd, "date") and not isinstance(raw_dd, date):
                delivery = raw_dd.date()
            elif isinstance(raw_dd, date):
                delivery = raw_dd
            else:
                try:
                    delivery = date.fromisoformat(str(raw_dd))
                except (TypeError, ValueError):
                    excluded["invalid_date"] += 1
                    continue

            fg_key = (
                str(row.get("so_no") or "").strip(),
                str(row.get("work_order_no") or "").strip(),
                str(row.get("parent_code") or "").strip(),
            )

            fg = fg_results.get(fg_key) or {}

            for dept, offset in RULES[family].items():
                if department != "All" and department != dept:
                    continue

                target = delivery - timedelta(days=offset)

                if not begin <= target < end:
                    continue

                output.append({
                    "item_id": row["item_id"],
                    "so_no": row["so_no"],
                    "work_order_no": row["work_order_no"],
                    "customer_name": row["customer_name"],
                    "parent_code": row["parent_code"],
                    "assembly_name": row["assembly_name"],
                    "product_family": family,
                    "department": dept,
                    "lead_days": offset,
                    "delivery_date": delivery.isoformat(),
                    "target_date": target.isoformat(),
                    "calculated_fg_qty": fg.get("calculated_fg_qty"),
                    "fg_qty_status": fg.get(
                        "fg_qty_status", "VERIFICATION_REQUIRED"
                    ),
                    "fg_qty_warnings": fg.get("fg_qty_warnings", []),
                })

        output.sort(key=lambda r: (
            r["target_date"],
            r["department"],
            str(r["so_no"]),
            str(r["work_order_no"]),
            str(r["assembly_name"]),
        ))

        return jsonify(
            success=True,
            data=output,
            period=period,
            from_date=begin.isoformat(),
            to_date=(end - timedelta(days=1)).isoformat(),
            departments=list(DEPARTMENTS),
            rules=RULES,
            excluded=excluded,
            truncated=source_truncated,
            quantity_basis="PLANNED_FG_CAPACITY_NOT_DISPATCH_READY",
        )

    except Exception:
        # Do not disclose SQL/database internals to browser users.
        bp.logger.exception("Department Planning read-only query failed") if hasattr(bp, "logger") else None
        return jsonify(
            success=False,
            error="Department Planning data could not be loaded",
        ), 500

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


# NMTG_DEPARTMENT_PLANNING_SCREEN_PRINT_V1
from flask import render_template, redirect


@bp.get("/department-planning")
def department_planning_page():
    if not _signed_in():
        return redirect("/login")
    return render_template(
        "department_planning.html",
        active_page="department_planning",
    )


@bp.get("/department-planning/print")
def department_planning_print_page():
    if not _signed_in():
        return redirect("/login")
    return render_template("department_planning_print.html")
