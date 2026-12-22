# NMTG_FG_JOURNEY_API_V2
# Read-only FG department journey.
# Reuses existing FG identity and approval data.

from flask import Blueprint, jsonify, session
from db import get_connection
from routes.dispatch_fg_traceability import _fg_identity
from routes.dispatch_fg_product_flow import resolve_fg_product_flow

bp = Blueprint("dispatch_fg_journey", __name__)

DEPARTMENTS = (
    "ppc", "quality", "assembly", "packaging",
    "store", "sales", "dispatch"
)


def _stamp(value):
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat(sep=" ")
        except TypeError:
            return value.isoformat()
    return str(value)


def _approval(approval, key):
    value = str(
        approval.get(key + "_status") or "Pending"
    ).strip()

    state = (
        "completed" if value == "Approved"
        else "blocked" if value in ("On Hold", "Rejected")
        else "pending"
    )

    return {
        "state": state,
        "label": value,
        "approval_status": value,
        "note": approval.get(key + "_note") or "",
        "updated_by": approval.get(key + "_updated_by") or "",
        "updated_at": _stamp(
            approval.get(key + "_updated_at")
        )
    }


def _operation(approval, operations, key):
    base = _approval(approval, key)
    data = operations.get(key.title()) or {}
    status = data.get("operation_status") or "Not Started"

    if base["state"] == "blocked":
        state = "blocked"
        label = base["label"]
    elif status == "Completed" and base["state"] == "completed":
        state = "completed"
        label = "Completed & Approved"
    elif status in ("In Progress", "Completed"):
        state = "progress"
        label = (
            "Completed - Approval Pending"
            if status == "Completed" else "In Progress"
        )
    else:
        state = "pending"
        label = "Not Started"

    return {
        **base,
        "state": state,
        "label": label,
        "operation_status": status,
        # NMTG_FG_RECORDED_QTY_API_V1
        "operation_qty": data.get("operation_qty"),
        "started_at": _stamp(data.get("started_at")),
        "completed_at": _stamp(data.get("completed_at")),
        "started_by": data.get("started_by") or "",
        "completed_by": data.get("completed_by") or "",
        "updated_at": (
            _stamp(data.get("completed_at"))
            or _stamp(data.get("started_at"))
            or base["updated_at"]
        ),
        "updated_by": (
            data.get("completed_by")
            or data.get("started_by")
            or base["updated_by"]
        )
    }


# NMTG_DEV09K2_WOODEN_JOURNEY_STATUS_V1
# Read only: reflect the saved Wooden Packing operation.
def _wooden_packing_projection(operations, route, partial=None):
    data = operations.get("Wooden Packing") or {}
    status = str(data.get("operation_status") or "Not Started")
    # NMTG_WOODEN_FROM_LEDGER_V1
    is_route = str(route) in ("Wooden Packing", "Store")
    if not is_route and partial:
        for _row in (partial.get("stages") or []):
            if str(_row.get("department") or "").strip() != "Wooden Packing":
                continue
            _held = (int(_row.get("available") or 0)
                     + int(_row.get("hold") or 0)
                     + int(_row.get("moved_out") or 0))
            if _held > 0:
                is_route = True
            break

    if not is_route:
        state, label = "skipped", "Not Applicable"
    elif status == "Completed":
        state, label = "completed", "Completed"
    elif status == "In Progress":
        state, label = "progress", "In Progress"
    else:
        state, label = "pending", "Not Started"

    return {
        "state": state,
        "label": label,
        "operation_status": status,
        "operation_qty": data.get("operation_qty"),
        "started_at": _stamp(data.get("started_at")),
        "completed_at": _stamp(data.get("completed_at")),
        "started_by": data.get("started_by") or "",
        "completed_by": data.get("completed_by") or "",
        "updated_at": _stamp(
            data.get("completed_at") or data.get("started_at")
        ),
        "updated_by": (
            data.get("completed_by") or data.get("started_by") or ""
        )
    }


# NMTG_DEV09L4_CLUTCH_DISPATCH_CURRENT_V1
# Presentation-only stage projection. No database writes.
def _nmtg_wooden_dispatch_is_current(departments, route, total, dispatched):
    if str(route) != "Wooden Packing":
        return False

    if int(total or 0) <= 0:
        return False

    if int(dispatched or 0) >= int(total):
        return False

    required = (
        ("ppc", "approval_status", "Approved"),
        ("quality", "approval_status", "Approved"),
        ("assembly", "operation_status", "Completed"),
        ("assembly_qc", "operation_status", "Approved"),
        ("packaging", "operation_status", "Completed"),
        ("wooden_packing", "operation_status", "Completed"),
    )

    return all(
        str((departments.get(key) or {}).get(field) or "") == expected
        for key, field, expected in required
    )


@bp.get("/api/dispatch-planning/fg-journey/<int:item_id>")
def fg_journey(item_id):
    if not session.get("user_id"):
        return jsonify(
            success=False, error="Login required"
        ), 401

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        fg = dict(_fg_identity(cur, item_id, lock=False))
        fg["item_id"] = item_id

        # NMTG_FG_JOURNEY_PLANNED_QTY_V1
        # Reuse the same planned FG calculation as Records.
        # This represents planned capacity, not ready stock.
        from routes.dispatch_planning import _dispatch_fg_batch

        qty_key = (
            str(fg.get("so_no") or "").strip(),
            str(fg.get("work_order_no") or "").strip(),
            str(fg.get("parent_code") or "").strip()
        )

        qty_data = _dispatch_fg_batch(cur, [fg]).get(
            qty_key,
            {
                "calculated_fg_qty": None,
                "fg_qty_status": "VERIFICATION_REQUIRED",
                "fg_qty_warnings": ["Planned FG quantity unavailable"]
            }
        )

        fg["calculated_fg_qty"] = qty_data.get(
            "calculated_fg_qty"
        )
        fg["fg_qty_status"] = qty_data.get(
            "fg_qty_status", "VERIFICATION_REQUIRED"
        )
        fg["fg_qty_warnings"] = qty_data.get(
            "fg_qty_warnings", []
        )


        # NMTG_FGPQ04B_READ_ONLY
        # No ledger rows means legacy FG mode.
        cur.execute(
            "SELECT department, qty_available, qty_hold, "
            "qty_rejected, qty_moved_out "
            "FROM dispatch_fg_stage_qty "
            "WHERE job_card_item_id=%s ORDER BY id",
            (item_id,)
        )
        pq_rows = cur.fetchall() or []

        cur.execute(
            "SELECT COUNT(*) AS movement_count, "
            "COALESCE(SUM(qty_moved), 0) AS total_moved "
            "FROM dispatch_fg_qty_movements "
            "WHERE job_card_item_id=%s",
            (item_id,)
        )
        pq_history = cur.fetchone() or {}

        fg_partial_quantity = {
            "active": bool(pq_rows),
            "initialized": bool(pq_rows),
            "stages": [
                {
                    "department": row["department"],
                    "available": int(row["qty_available"]),
                    "hold": int(row["qty_hold"]),
                    "rejected": int(row["qty_rejected"]),
                    "moved_out": int(row["qty_moved_out"])
                }
                for row in pq_rows
            ],
            "movement_count": int(
                pq_history.get("movement_count") or 0
            ),
            "total_moved": int(
                pq_history.get("total_moved") or 0
            )
        }

        # Canonical FG delivery and actual dispatch information.
        cur.execute("""
            SELECT
                MIN(ji.delivery_date) AS delivery_date,
                COUNT(*) AS total_items,
                SUM(COALESCE(dp.is_dispatched, 0))
                    AS dispatched_items,
                MAX(dp.actual_dispatch_date)
                    AS actual_dispatch_date
            FROM job_cards jc
            JOIN job_card_items ji
              ON ji.job_card_no = jc.job_card_no
            LEFT JOIN dispatch_planning_approvals dp
              ON dp.job_card_item_id = ji.id
            WHERE jc.so_no <=> %s
              AND jc.work_order_no <=> %s
              AND jc.customer_name <=> %s
              AND jc.parent_code <=> %s
              AND jc.assembly_name <=> %s
              AND COALESCE(ji.is_deleted, 0) = 0
        """, (
            fg["so_no"], fg["work_order_no"],
            fg["customer_name"], fg["parent_code"],
            fg["assembly_name"]
        ))

        group = cur.fetchone() or {}
        fg["delivery_date"] = _stamp(
            group.get("delivery_date")
        )

        total = int(group.get("total_items") or 0)
        dispatched = int(
            group.get("dispatched_items") or 0
        )

        # Canonical approval snapshot.
        cur.execute("""
            SELECT *
            FROM dispatch_planning_approvals
            WHERE job_card_item_id = %s
        """, (item_id,))

        approval = cur.fetchone() or {}

        cur.execute("""
            SELECT department, operation_status, operation_qty,
                   started_by, started_at,
                   completed_by, completed_at
            FROM dispatch_fg_operations
            WHERE job_card_item_id = %s
        """, (item_id,))

        operations = {
            row["department"]: row
            for row in (cur.fetchall() or [])
        }

        cur.execute("""
            SELECT movement_route, route_selected_by,
                   route_selected_at, store_received_by,
                   store_received_at
            FROM dispatch_fg_movement
            WHERE job_card_item_id = %s
        """, (item_id,))

        movement = cur.fetchone() or {}
        route = movement.get("movement_route") or "Undecided"
        # NMTG_FG_TRACE_MISSING_ASSEMBLY_V1
        if str(fg.get("assembly_name") or "").strip():
            product_flow = resolve_fg_product_flow(fg["assembly_name"], route)
        else:
            from routes.dispatch_fg_product_flow import build_product_flow
            product_flow = build_product_flow("Other", route)

        # NMTG_DEV09D_CLUTCH_QC2_JOURNEY_V2
        is_clutch = product_flow.get("product_family") == "Clutch"
        qc2_row = {}

        if is_clutch:
            cur.execute("""
                SELECT operation_status, operation_qty,
                       started_by, started_at,
                       completed_by, completed_at
                FROM dispatch_fg_operations
                WHERE job_card_item_id = %s
                  AND department = %s
            """, (item_id, "Assembly QC2"))

            qc2_row = cur.fetchone() or {}

        qc2_status = str(
            qc2_row.get("operation_status") or "Not Started"
        ).strip()

        departments = {
            "ppc": _approval(approval, "ppc"),
            "quality": _approval(approval, "quality"),
            "assembly": _operation(
                approval, operations, "assembly"
            ),
            "packaging": _operation(
                approval, operations, "packaging"
            )
        }

        if is_clutch:
            qc2_state = (
                "completed" if qc2_status == "Approved"
                else "blocked" if qc2_status in ("On Hold", "Rejected")
                else "pending"
            )

            departments["assembly_qc"] = {
                "state": qc2_state,
                "label": qc2_status,
                "approval_status": qc2_status,
                "operation_status": qc2_status,
                "operation_qty": qc2_row.get("operation_qty"),
                "started_at": _stamp(qc2_row.get("started_at")),
                "started_by": qc2_row.get("started_by") or "",
                "completed_at": _stamp(qc2_row.get("completed_at")),
                "completed_by": qc2_row.get("completed_by") or "",
                "updated_at": _stamp(
                    qc2_row.get("completed_at")
                    or qc2_row.get("started_at")
                ),
                "updated_by": (
                    qc2_row.get("completed_by")
                    or qc2_row.get("started_by")
                    or ""
                ),
                "note": "",
            }
        if route == "Direct Dispatch":
            store = {
                "state": "skipped",
                "label": "Not Applicable",
                "approval_status": "Not Applicable",
                "updated_at": _stamp(
                    movement.get("route_selected_at")
                ),
                "updated_by": movement.get(
                    "route_selected_by"
                ) or "",
                "note": ""
            }
        else:
            store = _approval(approval, "store")
            received = bool(movement.get("store_received_at"))

            if route == "Store" and received:
                if store["approval_status"] == "Approved":
                    store["state"] = "completed"
                    store["label"] = "Received & Approved"
                elif store["state"] != "blocked":
                    store["state"] = "progress"
                    store["label"] = "Received - Approval Pending"
            elif store["state"] != "blocked":
                store["state"] = "pending"
                store["label"] = (
                    "Awaiting Route"
                    if route == "Undecided"
                    else "Awaiting Receipt"
                )

            if received:
                store["updated_at"] = _stamp(
                    movement.get("store_received_at")
                )
                store["updated_by"] = (
                    movement.get("store_received_by") or ""
                )

        departments["store"] = store
        departments["wooden_packing"] = _wooden_packing_projection(operations, route, fg_partial_quantity)

        sales = str(
            approval.get("sales_status") or "Not Done"
        ).strip()

        departments["sales"] = {
            "state": "completed" if sales == "Done" else "pending",
            "label": sales,
            "billing_status": sales,
            "note": "",
            "updated_at": _stamp(
                approval.get("sales_updated_at")
            ),
            "updated_by": approval.get(
                "sales_updated_by"
            ) or ""
        }

        dispatch = _approval(approval, "dispatch")

        if total and dispatched == total:
            dispatch["state"] = "completed"
            dispatch["label"] = "Actually Dispatched"
        elif dispatched:
            dispatch["state"] = "blocked"
            dispatch["label"] = "Partially Dispatched"
        elif dispatch["state"] != "blocked":
            dispatch["state"] = "pending"
            dispatch["label"] = "Awaiting Actual Dispatch"

        dispatch["total_items"] = total
        dispatch["dispatched_items"] = dispatched
        dispatch["actual_dispatch_date"] = _stamp(
            group.get("actual_dispatch_date")
        )
        departments["dispatch"] = dispatch

        # NMTG_DEV09P3_SAVED_APPROVAL_DISPLAY_V1
        # PPC and QC1 display the saved approval decision.
        # Live Job Card clearance is diagnostic only here.
        # This projection does not update database records.
        clearance = None
        try:
            from routes.dispatch_fg_derived_status import (
                explain_fg_clearance
            )
            clearance = explain_fg_clearance(cur, item_id)
        except Exception:
            clearance = None

        # DEV-09P3: Do not override saved PPC/QC approvals.
        # Clearance remains available for diagnostics only.


        # Recorded FG activity history only.
        cur.execute("""
            SELECT event_type, department, old_value,
                   new_value, actor, event_at, remark
            FROM dispatch_fg_event_history
            WHERE job_card_item_id = %s
            ORDER BY event_at DESC, id DESC
            LIMIT 100
        """, (item_id,))

        events = []

        for event in cur.fetchall() or []:
            events.append({
                "title": (
                    str(event.get("department") or "FG")
                    + " - "
                    + str(event.get("event_type") or "Activity")
                ),
                "department": event.get("department") or "",
                "old_value": event.get("old_value") or "",
                "new_value": event.get("new_value") or "",
                "note": event.get("remark") or "",
                "user": event.get("actor") or "",
                "at": _stamp(event.get("event_at"))
            })

        if is_clutch:
            for event in events:
                if event["department"] == "Assembly QC2":
                    departments["assembly_qc"]["note"] = event["note"]
                    break
        # NMTG_FG_CURRENT_STAGE_V1
        # Derived state only. This never writes or advances a DB stage.
        def current_stage(key, label, phase):
            return {
                "key": key,
                "label": label,
                "phase": phase
            }

        ppc = departments["ppc"]
        quality = departments["quality"]
        assembly = departments["assembly"]
        packaging = departments["packaging"]
        store = departments["store"]
        sales_stage = departments["sales"]

        if total > 0 and dispatched == total:
            active_stage = current_stage(
                "dispatch", "Actually Dispatched", "completed"
            )
        elif ppc["approval_status"] != "Approved":
            active_stage = current_stage(
                "ppc", "Waiting for PPC Approval", "waiting"
            )
        elif quality["approval_status"] != "Approved":
            active_stage = current_stage(
                "quality", "Waiting for Quality Approval", "waiting"
            )
        elif assembly["operation_status"] != "Completed":
            active_stage = current_stage(
                "assembly",
                (
                    "Assembly In Progress"
                    if assembly["operation_status"] == "In Progress"
                    else "Waiting at Assembly"
                ),
                (
                    "progress"
                    if assembly["operation_status"] == "In Progress"
                    else "waiting"
                )
            )
        elif is_clutch and qc2_status != "Approved":
            active_stage = current_stage(
                "assembly_qc",
                "Quality Check 2 - " + qc2_status,
                (
                    "blocked"
                    if qc2_status in ("On Hold", "Rejected")
                    else "waiting"
                )
            )
        elif packaging["operation_status"] != "Completed":
            active_stage = current_stage(
                "packaging",
                (
                    "Packaging In Progress"
                    if packaging["operation_status"] == "In Progress"
                    else "Waiting at Packaging"
                ),
                (
                    "progress"
                    if packaging["operation_status"] == "In Progress"
                    else "waiting"
                )
            )
        elif is_clutch and product_flow.get("branch_status") != "SELECTED":
            active_stage = current_stage(
                "packaging",
                "Select Wooden Packing or Store",
                (
                    "blocked"
                    if product_flow.get("branch_status")
                    == "LEGACY_ROUTE_REVIEW_REQUIRED"
                    else "action"
                )
            )
        elif is_clutch and route == "Wooden Packing":
            active_stage = current_stage(
                "wooden_packing",
                "Wooden Packing Pending",
                "waiting"
            )
        elif route == "Undecided":
            active_stage = current_stage(
                "packaging", "Select Movement Destination", "action"
            )
        elif route == "Wooden Packing" and departments["wooden_packing"]["state"] != "completed":
            active_stage = current_stage(
                "wooden_packing",
                "Awaiting Wooden Packing",
                "waiting"
            )
        elif route == "Store" and store["state"] != "completed":
            active_stage = current_stage(
                "store", "Awaiting Store Receipt / Approval", "waiting"
            )
        elif sales_stage["billing_status"] != "Done":
            active_stage = current_stage(
                "sales", "Awaiting Sales Billing", "waiting"
            )
        else:
            active_stage = current_stage(
                "dispatch", "Awaiting Actual Dispatch", "waiting"
            )

        # Show Dispatch as current after the Clutch wooden route
        # is completed. Existing dispatch gates are unchanged.
        if _nmtg_wooden_dispatch_is_current(
            departments, route, total, dispatched
        ):
            active_stage = current_stage(
                "dispatch",
                "Awaiting Actual Dispatch",
                "waiting"
            )

        return jsonify(
            success=True,
            fg=fg,
            journey={
                "clearance": {
                    "available": clearance is not None,
                    "l1_count": (
                        clearance.get("l1_count") if clearance else 0
                    ),
                    "ppc_ready": (
                        bool(clearance.get("ppc_ready"))
                        if clearance else False
                    ),
                    "quality_ready": (
                        bool(clearance.get("quality_ready"))
                        if clearance else False
                    ),
                    "sfg": (
                        clearance.get("sfg") if clearance else []
                    ),
                    "excluded": (
                        clearance.get("excluded") if clearance else []
                    ),
                },
                "current_stage": active_stage,
                "movement_route": route,
                "product_flow": product_flow,
                "departments": departments,
                "events": events,
                "partial_quantity": fg_partial_quantity,
                "total_items": total,
                "dispatched_items": dispatched
            }
        )

    except ValueError as exc:
        return jsonify(
            success=False, error=str(exc)
        ), 409

    finally:
        cur.close()
        conn.close()
