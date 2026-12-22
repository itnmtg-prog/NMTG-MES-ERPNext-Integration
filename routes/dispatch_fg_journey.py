# NMTG_FG_JOURNEY_API_V2
# Read-only FG department journey.
# Reuses existing FG identity and approval data.

from flask import Blueprint, current_app, jsonify, session
from db import get_connection
from routes.dispatch_fg_traceability import _fg_identity
from routes.dispatch_fg_product_flow import STAGES, resolve_fg_product_flow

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
    is_route = status != "Not Started" or str(route) == "Wooden Packing"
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
        state, label = "pending", "Not Started"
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



# NMTG_FG_LAST_SFG_MOVEMENT_V1
# Read-only. SFG: only the last genuine transition per JC.
# FG: actual quantity transfers and recorded stage actions.
def _nmtg_fg_movement_history(cur, fg, item_id):
    cur.execute("""
        SELECT DISTINCT jc.job_card_no, jc.child_code
        FROM job_cards jc
        JOIN job_card_items ji
          ON ji.job_card_no COLLATE utf8mb4_unicode_ci = jc.job_card_no COLLATE utf8mb4_unicode_ci
        WHERE COALESCE(ji.is_deleted,0)=0
          AND (
              (
                  jc.so_no <=> %s
                  AND jc.work_order_no <=> %s
                  AND jc.customer_name <=> %s
                  AND jc.parent_code <=> %s
                  AND jc.assembly_name <=> %s
              )
              OR EXISTS (
                  SELECT 1 FROM dispatch_fg_jc_links l
                  WHERE l.fg_item_id=%s
                    AND l.job_card_no COLLATE utf8mb4_unicode_ci = jc.job_card_no COLLATE utf8mb4_unicode_ci
              )
          )
        ORDER BY jc.job_card_no
    """, (
        fg.get("so_no"),
        fg.get("work_order_no"),
        fg.get("customer_name"),
        fg.get("parent_code"),
        fg.get("assembly_name"),
        item_id
    ))

    linked = cur.fetchall() or []
    jc_codes = {}
    for row in linked:
        jc = str(row.get("job_card_no") or "").strip()
        if jc:
            jc_codes[jc] = str(row.get("child_code") or "").strip()

    history = []
    seq = 0

    if jc_codes:
        jcs = sorted(jc_codes)
        for offset in range(0, len(jcs), 150):
            batch = jcs[offset:offset + 150]
            marks = ",".join(["%s"] * len(batch))
            cur.execute("""
                SELECT id, job_card_no, from_process,
                       to_process, qty_moved, changed_by,
                       created_at, source_type
                FROM job_card_qty_movements
                WHERE job_card_no IN (""" + marks + """)
                  AND qty_moved > 0
                ORDER BY created_at DESC, id DESC
            """, tuple(batch))

            latest_pair = {}

            for move in cur.fetchall() or []:
                jc = str(move.get("job_card_no") or "").strip()
                kind = str(move.get("source_type") or "").upper()

                # Never display the reversed LOCAL test pilot as
                # genuine process movement.
                if (
                    kind.startswith("FG_ASSEMBLY_PRE_QC")
                    or "PILOT_REVERSAL" in kind
                ):
                    continue

                frm = str(move.get("from_process") or "").strip()
                to = str(move.get("to_process") or "").strip()
                if not frm or not to:
                    continue

                pair = (frm, to)

                if jc not in latest_pair:
                    latest_pair[jc] = pair

                # If the last stage has several partial entries,
                # show those entries separately with actual actors.
                if latest_pair[jc] != pair:
                    continue

                seq += 1
                history.append({
                    "key": "sfg-" + str(move["id"]),
                    "kind": "SFG",
                    "title": "SFG Production: " + frm + " ? " + to,
                    "reference": "JC: " + jc,
                    "item_code": jc_codes.get(jc) or "",
                    "qty": int(move.get("qty_moved") or 0),
                    "person": move.get("changed_by") or "",
                    "at": _stamp(move.get("created_at")),
                    "detail": "",
                    "_seq": seq
                })

    cur.execute("""
        SELECT id, from_department, to_department,
               qty_moved, changed_by, created_at, source_type, remarks
        FROM dispatch_fg_qty_movements
        WHERE job_card_item_id=%s AND qty_moved > 0
        ORDER BY created_at, id
    """, (item_id,))

    wo = str(fg.get("work_order_no") or "").strip() or "-"

    for move in cur.fetchall() or []:
        kind = str(move.get("source_type") or "").upper()
        if kind == "FG_STORE_SEED":
            continue

        seq += 1
        history.append({
            "key": "fg-" + str(move["id"]),
            "kind": "FG Reversal" if kind == "FG_STAGE_REVERSAL" else "FG",
            "title": (
                str(move.get("from_department") or "-")
                + " ? "
                + str(move.get("to_department") or "-")
            ),
            "reference": "WO: " + wo,
            "item_code": "",
            "qty": int(move.get("qty_moved") or 0),
            "person": move.get("changed_by") or "",
            "at": _stamp(move.get("created_at")),
            "detail": (move.get("remarks") or "") if kind == "FG_STAGE_REVERSAL" else "",
            "_seq": seq
        })

    # Stage actions are shown as actions, not as invented
    # physical quantity transfers.
    cur.execute("""
        SELECT id, event_type, department, old_value,
               new_value, actor, event_at
        FROM dispatch_fg_event_history
        WHERE job_card_item_id=%s
          AND event_type IN (
              'Stage Next', 'Stage Revert',
              'QC2 Decision', 'QC2 Revert',
              'Movement Route', 'Store Receipt', 'Actual Dispatch'
          )
        ORDER BY event_at, id
    """, (item_id,))

    for event in cur.fetchall() or []:
        seq += 1
        history.append({
            "key": "event-" + str(event["id"]),
            "kind": "FG Action",
            "title": (
                str(event.get("department") or "FG")
                + " ? " + str(event.get("event_type") or "Action")
            ),
            "reference": "WO: " + wo,
            "item_code": "",
            "qty": None,
            "person": event.get("actor") or "",
            "at": _stamp(event.get("event_at")),
            "detail": (
                str(event.get("old_value") or "-")
                + " ? " + str(event.get("new_value") or "-")
            ),
            "_seq": seq
        })

    history.sort(key=lambda x: (x["at"], x["_seq"]))

    for entry in history:
        entry.pop("_seq", None)

    return history


@bp.get("/api/dispatch-planning/traceability/fg-journey/<int:item_id>")
def traceability_journey(item_id):
    return fg_journey(item_id, read_only=True)


@bp.get("/api/dispatch-planning/fg-journey/<int:item_id>")
def fg_journey(item_id, *, read_only=False):
    if not session.get("user_id"):
        return jsonify(
            success=False, error="Login required"
        ), 401

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        if read_only:
            conn.start_transaction(readonly=True)
        fg = dict(_fg_identity(cur, item_id, lock=False))
        fg["item_id"] = item_id

        if not read_only:
            # NMTG_FG_JOURNEY_UNIVERSAL_SYNC_V1
            # Reconcile the selected FG group on every Journey read.
            # Works for SO-linked and blank-SO Advance Plan records.
            # Never overrides authored manual decisions.
            try:
                from routes.dispatch_auto_approval import (
                    GROUP_FIELDS,
                    synchronize_automatic_approvals,
                )

                group_key = tuple(
                    fg.get(field) for field in GROUP_FIELDS
                )

                if (
                    str(fg.get("work_order_no") or "").strip()
                    and str(fg.get("parent_code") or "").strip()
                ):
                    sync_updates = synchronize_automatic_approvals(
                        conn,
                        assembly_keys=[group_key]
                    )

                    if sync_updates:
                        from flask import current_app
                        current_app.logger.info(
                            "FG Journey auto-sync: FG=%s, updates=%s",
                            item_id,
                            sync_updates
                        )

            except Exception:
                from flask import current_app
                current_app.logger.exception(
                    "FG Journey auto-sync failed: FG=%s",
                    item_id
                )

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
        cur.execute("""
            SELECT CASE WHEN source_type='FG_STAGE_REVERSAL'
                        THEN from_department ELSE to_department END AS to_department
            FROM dispatch_fg_qty_movements
            WHERE job_card_item_id=%s AND qty_moved>0
            GROUP BY 1
            HAVING SUM(CASE WHEN source_type='FG_STAGE_REVERSAL'
                            THEN -qty_moved ELSE qty_moved END)>0
        """, (item_id,))
        destinations = {row["to_department"] for row in cur.fetchall()}
        store_route = bool(movement.get("store_received_at") or
                           destinations.intersection({"Store Pending", "Store Received"}))
        wooden_status = (operations.get("Wooden Packing") or {}).get("operation_status")
        wooden_route = "Wooden Packing" in destinations or wooden_status in ("In Progress", "Completed")
        direct_route = "Direct Dispatch Pending" in destinations
        if not destinations:
            legacy_route = movement.get("movement_route")
            store_route = store_route or (
                legacy_route == "Store" and (movement.get("route_selected_at") or not pq_history["movement_count"])
            )
            wooden_route = wooden_route or legacy_route == "Wooden Packing"
            direct_route = direct_route or legacy_route == "Direct Dispatch"
        route = ("Store" if store_route else "Wooden Packing" if wooden_route else
                 "Direct Dispatch" if direct_route else "Dispatch" if dispatched else "Undecided")
        # NMTG_FG_TRACE_MISSING_ASSEMBLY_V1
        if str(fg.get("assembly_name") or "").strip():
            product_flow = resolve_fg_product_flow(fg["assembly_name"], route)
        else:
            from routes.dispatch_fg_product_flow import build_product_flow
            product_flow = build_product_flow("Other", route)

        is_clutch = product_flow.get("product_family") == "Clutch"
        qc2_row = operations.get("Assembly QC2") or {}
        assembly_done = (operations.get("Assembly") or {}).get("operation_status") == "Completed"
        packing_status = (operations.get("Packaging") or {}).get("operation_status")
        packing_started = packing_status in ("In Progress", "Completed", "Approved")
        ledger_departments = {row["department"] for row in pq_rows}
        show_qc2 = is_clutch and (assembly_done or bool(qc2_row) or "Assembly QC2" in ledger_departments)
        show_packaging = (not is_clutch or packing_started or "Packaging" in ledger_departments
                          or qc2_row.get("operation_status") in ("Approved", "Completed"))
        store_ready = movement.get("store_received_at")
        show_dispatch = bool(store_ready or direct_route or dispatched or wooden_status == "Completed")
        stage_keys = ["ppc", "quality", "assembly"]
        if show_qc2:
            stage_keys.append("assembly_qc")
        if show_packaging:
            stage_keys.append("packaging")
        if wooden_route:
            stage_keys.append("wooden_packing")
        if store_route:
            stage_keys.append("store")
            if not destinations and store_ready and movement.get("route_selected_at") and not wooden_route:
                stage_keys.append("wooden_packing")
        from routes.dispatch_planning import _dispatch_override

        if show_dispatch or (route == "Store" and not destinations and store_ready) or _dispatch_override():
            stage_keys.append("dispatch")
        product_flow["ordered_stages"] = [
            {"key": key,
             "title": "Wooden Box Pack" if not is_clutch and key == "wooden_packing" else STAGES[key][0],
             "mode": STAGES[key][1]} for key in stage_keys
        ]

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
        store = _approval(approval, "store")
        if movement.get("store_received_at") or "Store Received" in destinations:
            if movement.get("store_received_at") and store["approval_status"] == "Approved":
                store.update(state="completed", label="Received & Approved")
            elif store["state"] != "blocked":
                store.update(state="progress", label="Received - Approval Pending")
            store["updated_at"] = _stamp(movement.get("store_received_at"))
            store["updated_by"] = movement.get("store_received_by") or ""
        elif store["state"] != "blocked":
            store.update(state="pending", label="Awaiting Receipt")

        departments["store"] = store
        departments["wooden_packing"] = _wooden_packing_projection(operations, route, fg_partial_quantity)

        from routes.dispatch_so_billing import billing_complete, billing_for_fg

        billing = billing_for_fg(cur, fg)
        sales = billing['billing_status']
        complete = billing_complete(billing, approval.get('sales_status'))
        departments["sales"] = {
            "state": "completed" if complete else "pending",
            "label": sales,
            "billing_status": "Done" if complete else sales,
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

        movement_history = _nmtg_fg_movement_history(cur, fg, item_id)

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
        elif route == "Undecided":
            active_stage = current_stage(
                "packaging" if is_clutch else "assembly", "Awaiting Actual Movement", "waiting"
            )
        elif route == "Wooden Packing" and wooden_status != "Completed":
            active_stage = current_stage("wooden_packing", "Awaiting Wooden Packing", "waiting")
        elif store_route and store["state"] != "completed" and not direct_route:
            active_stage = current_stage("store", "Awaiting Store Receipt or Approval", "waiting")
        elif sales_stage["billing_status"] != "Done":
            active_stage = current_stage(
                "sales", "Awaiting Sales Billing", "waiting"
            )
        elif movement.get("store_received_at") and store["state"] != "completed":
            active_stage = current_stage("store", "Awaiting Store Approval", "waiting")
        else:
            active_stage = current_stage(
                "dispatch", "Awaiting Actual Dispatch", "waiting"
            )

        # Show Dispatch as current after the Clutch wooden route
        # is completed. Existing dispatch gates are unchanged.
        if complete and _nmtg_wooden_dispatch_is_current(
            departments, route, total, dispatched
        ):
            active_stage = current_stage(
                "dispatch",
                "Awaiting Actual Dispatch",
                "waiting"
            )

        from routes.dispatch_fg_stage_flow import (
            _packing_transfer_approvals_ready,
            wooden_dispatch_handoff_recorded,
        )

        wooden_handoff = (
            read_only and wooden_status == "Completed"
            and wooden_dispatch_handoff_recorded(cur, item_id)
        )
        if wooden_handoff and not dispatched:
            dispatch_label = "Awaiting Actual Dispatch" if sales_stage["billing_status"] == "Done" else "Awaiting Billing"
            dispatch["label"] = dispatch_label
            active_stage = current_stage("dispatch", dispatch_label, "waiting")

        return jsonify(
            success=True,
            fg=fg,
            journey={
                "packing_destination_approvals_ready": _packing_transfer_approvals_ready(
                    approval, allow_pending="Pending" in (ppc["approval_status"], quality["approval_status"]),
                ),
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
                "wooden_dispatch_handoff": wooden_handoff,
                "packing_destination_routes": [
                    name for name, selected in (("Wooden Packing", wooden_route), ("Store", store_route))
                    if selected
                ],
                "movement_route": route,
                "legacy_route_selected": bool(movement.get("route_selected_at") and not destinations),
                "product_flow": product_flow,
                "departments": departments,
                "events": events,
                "movement_history": movement_history,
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

# NMTG_SOURCE_FG_JOURNEY_PILOT_V1
# Source-backed FG Journey. Read-only initial API.
# Never use uploaded source IDs as JMS job_card_item IDs.

@bp.get("/api/dispatch-planning/source-fg-journey/<int:source_id>")
def source_fg_journey_pilot(source_id):
    from decimal import Decimal

    if not session.get("user_id"):
        return jsonify(success=False, error="Login required"), 401

    # Pilot only. Expand after workflow validation.
    if not current_app.config.get("DISPATCH_SOURCE_PILOT_ENABLED", False) or source_id != 4452:
        return jsonify(success=False, error="Pilot ID not supported"), 404

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        cur.execute("""
            SELECT s.id, s.batch_id, s.work_order_no,
                   s.so_no, s.so_date, s.wo_date,
                   s.item_code, s.item_description,
                   s.wo_qty, s.pending_wo_qty
            FROM dispatch_wo_so_source_lines s
            WHERE s.id=%s
              AND s.batch_id=(
                  SELECT MAX(id)
                  FROM dispatch_wo_so_source_batches
              )
        """, (source_id,))

        source = cur.fetchone()

        if not source:
            return jsonify(
                success=False,
                error="Uploaded source record not found"
            ), 404

        if (
            source["work_order_no"] != "W000064208"
            or source["so_no"] != "S42219"
            or source["item_code"] != "NSFCR0001454"
        ):
            return jsonify(
                success=False,
                error="Pilot identity changed"
            ), 409

        quantity = Decimal(str(source["wo_qty"] or 0))

        if quantity <= 0 or quantity != quantity.to_integral_value():
            return jsonify(
                success=False,
                error="Invalid uploaded WO quantity"
            ), 409

        cur.execute("""
            SELECT id, initialized_by, initialized_at
            FROM dispatch_source_fg_workflows
            WHERE source_line_id=%s
        """, (source_id,))

        workflow = cur.fetchone()

        cur.execute("""
            SELECT DISTINCT b.child_code,
                   COALESCE(
                       NULLIF(TRIM(i.item_description), ''),
                       b.child_code
                   ) AS item_name,
                   b.quantity AS bom_quantity
            FROM bom_links b
            LEFT JOIN items i ON i.item_code=b.child_code
            WHERE b.parent_code=%s
              AND b.make_buy='A'
              AND LOWER(TRIM(b.uom)) IN ('nos','nos.')
              AND COALESCE(b.is_alternate,0)=0
            ORDER BY b.child_code
        """, (source["item_code"],))

        components = cur.fetchall() or []

        for component in components:
            component["bom_quantity"] = str(
                component["bom_quantity"] or 0
            )

        # Customer and DD only from an exact SO + Item match.
        # Do not use the erroneous customer header in WO CSV.
        cur.execute("""
            SELECT customer_name, delivery_date
            FROM dispatch_so_source_lines
            WHERE batch_id=(
                SELECT MAX(id) FROM dispatch_so_source_batches WHERE LEFT(original_name, 13) <> '[Historical] '
            )
              AND UPPER(TRIM(so_no))=%s
              AND UPPER(TRIM(item_code))=%s
            LIMIT 2
        """, (
            source["so_no"].strip().upper(),
            source["item_code"].strip().upper()
        ))

        matches = cur.fetchall() or []
        sales = matches[0] if len(matches) == 1 else {}

        cur.execute("""
            SELECT size
            FROM items
            WHERE item_code=%s
            LIMIT 1
        """, (source["item_code"],))

        item = cur.fetchone() or {}


        # NMTG_SOURCE_FG_STAGE_SAVE_V1
        # Saved actions determine statuses; never infer completion
        # from an uploaded WO quantity.
        saved_events = []

        if workflow:
            cur.execute("""
                SELECT stage_key, from_status, to_status,
                       quantity, remark, changed_by, changed_at
                FROM dispatch_source_fg_stage_events
                WHERE workflow_id=%s
                ORDER BY id
            """, (workflow["id"],))

            saved_events = cur.fetchall() or []

        stage_latest = {}
        source_history = []

        for event in saved_events:
            stage_latest[event["stage_key"]] = event

            source_history.insert(0, {
                "title": (
                    event["stage_key"].upper()
                    + " - " + event["to_status"]
                ),
                "department": event["stage_key"],
                "old_value": event["from_status"] or "Pending",
                "new_value": event["to_status"],
                "note": (
                    str(event["quantity"]) + " Nos. | "
                    + (event["remark"] or "")
                ),
                "user": event["changed_by"],
                "at": _stamp(event["changed_at"])
            })

        # Reuse the native Journey status projection helpers.
        departments = {
            "ppc": _approval({}, "ppc"),
            "quality": _approval({}, "quality"),
            "assembly": _operation({}, {}, "assembly"),
            "packaging": _operation({}, {}, "packaging"),
            "store": _approval({}, "store"),
            "sales": {
                "state": "pending",
                "label": "Not Done",
                "billing_status": "Not Done"
            },
            "dispatch": _approval({}, "dispatch")
        }

        departments["store"]["label"] = "Awaiting Receipt"
        departments["dispatch"]["label"] = "Awaiting Actual Dispatch"

        for stage_key in ("ppc", "quality"):
            event = stage_latest.get(stage_key)

            if event and event["to_status"] == "Approved":
                departments[stage_key].update({
                    "state": "completed",
                    "label": "Approved",
                    "approval_status": "Approved",
                    "updated_by": event["changed_by"],
                    "updated_at": _stamp(event["changed_at"])
                })



        # NMTG_SOURCE_FG_REVERT_ASSEMBLY_V2
        assembly_event = stage_latest.get("assembly")

        if (
            assembly_event
            and assembly_event["to_status"] == "Completed"
        ):
            departments["assembly"].update({
                "state": "completed",
                "label": "Completed & Approved",
                "approval_status": "Approved",
                "operation_status": "Completed",
                "operation_qty": int(
                    assembly_event["quantity"] or 0
                ),
                "updated_by": assembly_event["changed_by"],
                "updated_at": _stamp(
                    assembly_event["changed_at"]
                ),
                "note": assembly_event["remark"] or ""
            })

        store_event = stage_latest.get("store") or {}
        wooden_event = stage_latest.get("wooden_packing") or {}
        movement_route = (
            "Store" if store_event.get("to_status") in ("Received", "Approved") else
            "Wooden Packing" if wooden_event.get("to_status") in ("In Progress", "Completed") else "Undecided"
        )
        departments["wooden_packing"] = {
            "state": "pending", "label": "Not Started", "operation_status": "Not Started"
        }

        if movement_route == "Store":
            departments["store"]["label"] = "Awaiting Receipt"

        if departments["ppc"]["state"] != "completed":
            current_key = "ppc"
            current_label = "Waiting for PPC Approval"

        elif departments["quality"]["state"] != "completed":
            current_key = "quality"
            current_label = "Waiting for Quality Approval"

        elif departments["assembly"]["state"] != "completed":
            current_key = "assembly"
            current_label = "Waiting at Assembly"

        elif movement_route == "Store":
            current_key = "store"
            current_label = "Awaiting Store Receipt"

        else:
            current_key = "wooden_packing"
            current_label = "Awaiting Wooden Packing or Store Receipt"

        source_current_stage = {
            "key": current_key,
            "label": current_label,
            "phase": "waiting"
        }

        assembly_name = source["item_description"] or ""

        product_flow = resolve_fg_product_flow(
            assembly_name or "Other", movement_route
        )


        # NMTG_SOURCE_FG_TAIL_ACTIONS_V2
        # Display only the latest saved department status.
        if movement_route == "Wooden Packing":
            event = stage_latest.get("wooden_packing")
            state = event["to_status"] if event else "Pending"

            if state in ("In Progress", "Completed"):
                departments["wooden_packing"] = {
                    "state": (
                        "completed" if state == "Completed"
                        else "progress"
                    ),
                    "label": state,
                    "operation_status": state,
                    "operation_qty": (
                        int(event["quantity"])
                        if event["quantity"] is not None
                        else None
                    ),
                    "updated_by": event["changed_by"],
                    "updated_at": _stamp(event["changed_at"]),
                    "note": event["remark"] or ""
                }

            if state == "In Progress":
                source_current_stage = {
                    "key": "wooden_packing",
                    "label": "Wooden Box Pack In Progress",
                    "phase": "progress"
                }
            elif state == "Completed":
                source_current_stage = {
                    "key": "dispatch",
                    "label": "Awaiting Downstream Dispatch",
                    "phase": "waiting"
                }

        elif movement_route == "Store":
            event = stage_latest.get("store")
            state = event["to_status"] if event else "Pending"

            if state in ("Received", "Approved"):
                departments["store"].update({
                    "state": (
                        "completed" if state == "Approved"
                        else "progress"
                    ),
                    "label": (
                        "Received & Approved"
                        if state == "Approved"
                        else "Received - Approval Pending"
                    ),
                    "approval_status": state,
                    "updated_by": event["changed_by"],
                    "updated_at": _stamp(event["changed_at"]),
                    "note": event["remark"] or ""
                })

            if state == "Received":
                source_current_stage = {
                    "key": "store",
                    "label": "Awaiting Store Approval",
                    "phase": "waiting"
                }
            elif state == "Approved":
                source_current_stage = {
                    "key": "dispatch",
                    "label": "Awaiting Downstream Dispatch",
                    "phase": "waiting"
                }

        fg = {
            "item_id": None,
            "source_id": source_id,
            "source_only": True,
            "so_no": source["so_no"],
            "work_order_no": source["work_order_no"],
            "parent_code": source["item_code"],
            "assembly_name": assembly_name,
            "customer_name": sales.get("customer_name") or "",
            "delivery_date": _stamp(sales.get("delivery_date")),
            "so_date": _stamp(source["so_date"]),
            "work_order_date": _stamp(source["wo_date"]),
            "size": item.get("size") or "",
            "calculated_fg_qty": int(quantity),
            "fg_qty_status": "UPLOADED_SOURCE",
            "fg_qty_warnings": [],
            "quantity_origin": "WO SO.csv"
        }

        return jsonify(
            success=True,
            source_only=True,
            initialized=bool(workflow),
            workflow_id=workflow["id"] if workflow else None,
            fg=fg,
            sfg_components=components,
            journey={
                "current_stage": source_current_stage,
                "movement_route": movement_route,
                "product_flow": product_flow,
                "departments": departments,
                "events": source_history,
                "clearance": {
                    "available": False,
                    "sfg": []
                },
                "partial_quantity": {
                    "active": False,
                    "initialized": False,
                    "stages": [],
                    "movement_count": 0,
                    "total_moved": 0
                },
                "total_items": 0,
                "dispatched_items": 0
            }
        )

    finally:
        cur.close()
        conn.close()


# NMTG_SOURCE_FG_STAGE_SAVE_V1
# Pilot production and QC actions. Append-only, auditable and
# completely separate from canonical JMS job_card_item IDs.

@bp.post("/api/dispatch-planning/source-fg-stage/<int:source_id>")
def source_fg_stage_save(source_id):
    from decimal import Decimal, InvalidOperation
    from flask import request, current_app
    from routes.dispatch_planning import _edit_allowed

    if not session.get("user_id"):
        return jsonify(success=False, error="Login required"), 401

    if not current_app.config.get("DISPATCH_SOURCE_PILOT_ENABLED", False) or source_id != 4452:
        return jsonify(
            success=False, error="Pilot source ID not supported"
        ), 404

    payload = request.get_json(silent=True) or {}
    stage = str(payload.get("stage") or "").strip().lower()

    if stage not in ("ppc", "quality"):
        return jsonify(
            success=False, error="Unsupported department"
        ), 400

    if payload.get("confirmed") is not True:
        return jsonify(
            success=False,
            error="Confirm actual completion before saving"
        ), 400

    try:
        quantity = Decimal(str(payload.get("qty", "")))
        if (
            not quantity.is_finite()
            or quantity <= 0
            or quantity != quantity.to_integral_value()
        ):
            raise ValueError
    except (InvalidOperation, ValueError, TypeError):
        return jsonify(
            success=False, error="Enter a positive whole quantity"
        ), 400

    field = "ppc_note" if stage == "ppc" else "quality_note"

    if not _edit_allowed(field):
        return jsonify(
            success=False, error="Department permission required"
        ), 403

    remark = str(payload.get("remark") or "").strip()

    if len(remark) > 1000:
        return jsonify(
            success=False, error="Remark is too long"
        ), 400

    actor = str(
        session.get("full_name")
        or session.get("username")
        or "user:" + str(session["user_id"])
    )[:255]

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        # Source-row lock serializes concurrent stage actions.
        cur.execute("""
            SELECT id, work_order_no, so_no,
                   item_code, wo_qty
            FROM dispatch_wo_so_source_lines
            WHERE id=%s
              AND batch_id=(
                  SELECT MAX(id)
                  FROM dispatch_wo_so_source_batches
              )
            FOR UPDATE
        """, (source_id,))

        source = cur.fetchone()

        if not source or (
            source["work_order_no"] != "W000064208"
            or source["so_no"] != "S42219"
            or source["item_code"] != "NSFCR0001454"
        ):
            raise ValueError("Pilot WO identity changed")

        capacity = Decimal(str(source["wo_qty"] or 0))

        if capacity != 1 or quantity != capacity:
            raise ValueError(
                "Pilot requires the verified full WO quantity of 1 No."
            )

        # Prevent separate source actions if this WO is now
        # represented by an actual JMS Job Card.
        cur.execute("""
            SELECT COUNT(*) AS n
            FROM job_cards jc
            JOIN job_card_items ji
              ON ji.job_card_no=jc.job_card_no
            WHERE jc.work_order_no=%s
              AND jc.parent_code=%s
              AND COALESCE(ji.is_deleted,0)=0
        """, (
            source["work_order_no"],
            source["item_code"]
        ))

        if int(cur.fetchone()["n"]) > 0:
            raise ValueError(
                "JMS Job Card now exists; use normal Traceability"
            )

        cur.execute("""
            SELECT id
            FROM dispatch_source_fg_workflows
            WHERE source_line_id=%s
            FOR UPDATE
        """, (source_id,))

        workflow = cur.fetchone()

        saved = {}

        if workflow:
            cur.execute("""
                SELECT stage_key, to_status, quantity
                FROM dispatch_source_fg_stage_events
                WHERE workflow_id=%s
                ORDER BY id
                FOR UPDATE
            """, (workflow["id"],))

            for event in cur.fetchall() or []:
                saved[event["stage_key"]] = event

        if (
            stage in saved
            and saved[stage]["to_status"] != "Pending"
        ):
            raise ValueError(
                "This department has already been recorded"
            )

        if stage == "quality":
            production = saved.get("ppc")

            if (
                not production
                or production["to_status"] != "Approved"
                or Decimal(str(production["quantity"])) < quantity
            ):
                raise ValueError(
                    "Complete SFG Production before approving QC1"
                )

        if not workflow:
            if stage != "ppc":
                raise ValueError("Start with SFG Production")

            cur.execute("""
                INSERT INTO dispatch_source_fg_workflows
                    (source_line_id, initialized_by)
                VALUES (%s,%s)
            """, (source_id, actor))

            workflow_id = cur.lastrowid
        else:
            workflow_id = workflow["id"]

        cur.execute("""
            INSERT INTO dispatch_source_fg_stage_events
              (workflow_id, stage_key, from_status,
               to_status, quantity, remark, changed_by)
            VALUES (%s,%s,'Pending','Approved',%s,%s,%s)
        """, (
            workflow_id, stage, str(quantity), remark, actor
        ))

        event_id = cur.lastrowid
        conn.commit()

        return jsonify(
            success=True,
            source_id=source_id,
            workflow_id=workflow_id,
            event_id=event_id,
            stage=stage,
            status="Approved",
            quantity=int(quantity),
            changed_by=actor
        )

    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409

    except Exception:
        conn.rollback()
        current_app.logger.exception(
            "Source FG stage save failed"
        )
        return jsonify(
            success=False,
            error="Could not save department action"
        ), 500

    finally:
        cur.close()
        conn.close()


# NMTG_SOURCE_FG_REVERT_ASSEMBLY_V2
@bp.post("/api/dispatch-planning/source-fg-action/<int:source_id>")
def source_fg_action_v2(source_id):
    from decimal import Decimal, InvalidOperation
    from flask import request, current_app
    from routes.dispatch_planning import _edit_allowed

    if not session.get("user_id"):
        return jsonify(
            success=False, error="Login required"
        ), 401

    if not current_app.config.get("DISPATCH_SOURCE_PILOT_ENABLED", False) or source_id != 4452:
        return jsonify(
            success=False, error="Pilot source not supported"
        ), 404

    data = request.get_json(silent=True) or {}

    action = str(
        data.get("action") or ""
    ).strip().lower()

    stage = str(
        data.get("stage") or ""
    ).strip().lower()

    remark = str(
        data.get("remark") or ""
    ).strip()

    allowed = {
        ("complete", "assembly"),
        ("revert", "ppc"),
        ("revert", "quality"),
        ("revert", "assembly")
    }

    if (action, stage) not in allowed:
        return jsonify(
            success=False,
            error="Unsupported stage action"
        ), 400

    if len(remark) > 1000:
        return jsonify(
            success=False, error="Remark too long"
        ), 400

    if action == "revert" and not remark:
        return jsonify(
            success=False,
            error="Revert reason required"
        ), 400

    qty = None

    if action == "complete":
        if data.get("confirmed") is not True:
            return jsonify(
                success=False,
                error="Confirm actual Assembly completion"
            ), 400

        try:
            qty = Decimal(str(data.get("qty", "")))

            if not qty.is_finite() or qty != 1:
                raise ValueError

        except (InvalidOperation, TypeError, ValueError):
            return jsonify(
                success=False,
                error="Pilot requires actual quantity 1"
            ), 400

    permission_field = {
        "ppc": "ppc_note",
        "quality": "quality_note",
        "assembly": "assembly_note"
    }[stage]

    if not _edit_allowed(permission_field):
        return jsonify(
            success=False,
            error="Department permission required"
        ), 403

    actor = str(
        session.get("full_name")
        or session.get("username")
        or "user:" + str(session["user_id"])
    )[:255]

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        # Same source-row locking order as Production/QC.
        cur.execute("""
            SELECT id, work_order_no, so_no,
                   item_code, wo_qty
            FROM dispatch_wo_so_source_lines
            WHERE id=%s
              AND batch_id=(
                  SELECT MAX(id)
                  FROM dispatch_wo_so_source_batches
              )
            FOR UPDATE
        """, (source_id,))

        row = cur.fetchone()

        if not row or (
            row["work_order_no"] != "W000064208"
            or row["so_no"] != "S42219"
            or row["item_code"] != "NSFCR0001454"
            or Decimal(str(row["wo_qty"] or 0)) != 1
        ):
            raise ValueError(
                "Pilot source identity or quantity changed"
            )

        # Never compete with a newly imported JMS Job Card.
        cur.execute("""
            SELECT COUNT(*) AS n
            FROM job_cards jc
            JOIN job_card_items ji
              ON ji.job_card_no=jc.job_card_no
            WHERE jc.work_order_no=%s
              AND jc.parent_code=%s
              AND COALESCE(ji.is_deleted,0)=0
        """, (
            row["work_order_no"],
            row["item_code"]
        ))

        if int(cur.fetchone()["n"]) > 0:
            raise ValueError(
                "JMS Job Card now exists; "
                "use normal Traceability"
            )

        cur.execute("""
            SELECT id
            FROM dispatch_source_fg_workflows
            WHERE source_line_id=%s
            FOR UPDATE
        """, (source_id,))

        workflow = cur.fetchone()

        if not workflow:
            raise ValueError(
                "Complete SFG Production and QC1 first"
            )

        workflow_id = workflow["id"]

        cur.execute("""
            SELECT stage_key, to_status, quantity
            FROM dispatch_source_fg_stage_events
            WHERE workflow_id=%s
            ORDER BY id
            FOR UPDATE
        """, (workflow_id,))

        latest = {
            record["stage_key"]: record
            for record in (cur.fetchall() or [])
        }

        def status(key):
            return (
                latest.get(key) or {}
            ).get("to_status") or "Pending"

        def record_event(key, before, after, number, note):
            cur.execute("""
                INSERT INTO dispatch_source_fg_stage_events
                  (workflow_id, stage_key, from_status,
                   to_status, quantity, remark, changed_by)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
            """, (
                workflow_id, key, before, after,
                number, note, actor
            ))

        # Future source-backed stages must not be bypassed.
        for key, saved in latest.items():
            if (
                key not in (
                    "ppc", "quality", "assembly", "movement"
                )
                and saved["to_status"] not in (
                    "Pending", "Not Started", "Undecided"
                )
            ):
                raise ValueError(
                    "Later department progress exists; "
                    "review before changing this stage"
                )

        if action == "complete":
            if status("assembly") == "Completed":
                raise ValueError(
                    "Assembly is already completed"
                )

            if (
                status("ppc") != "Approved"
                or status("quality") != "Approved"
            ):
                raise ValueError(
                    "Complete Production and QC1 first"
                )

            for key in ("ppc", "quality"):
                cleared = Decimal(str(
                    (latest.get(key) or {}).get("quantity") or 0
                ))

                if cleared < qty:
                    raise ValueError(
                        "Quantity exceeds "
                        + key.upper() + " clearance"
                    )

            record_event(
                "assembly",
                status("assembly"),
                "Completed",
                str(qty),
                remark
            )

            outcome = "Completed"

        else:
            expected = (
                "Completed"
                if stage == "assembly"
                else "Approved"
            )

            if status(stage) != expected:
                raise ValueError(
                    "Stage is not currently completed"
                )

            if stage == "ppc" and any(
                status(key) not in ("Pending", "Undecided")
                for key in ("quality", "assembly")
            ):
                raise ValueError(
                    "Revert QC1 and Assembly first"
                )

            if stage == "quality" and any(
                status(key) not in ("Pending", "Undecided")
                for key in ("assembly",)
            ):
                raise ValueError(
                    "Revert Assembly first"
                )

            record_event(
                stage,
                expected,
                "Pending",
                (latest.get(stage) or {}).get("quantity"),
                remark
            )

            outcome = "Pending"

        conn.commit()

        return jsonify(
            success=True,
            source_id=source_id,
            action=action,
            stage=stage,
            status=outcome,
            changed_by=actor
        )

    except ValueError as exc:
        conn.rollback()
        return jsonify(
            success=False, error=str(exc)
        ), 409

    except Exception:
        conn.rollback()
        current_app.logger.exception(
            "Source FG action failed"
        )

        return jsonify(
            success=False,
            error="Source FG action could not be saved"
        ), 500

    finally:
        cur.close()
        conn.close()



# NMTG_SOURCE_FG_TAIL_ACTIONS_V2
@bp.post("/api/dispatch-planning/source-fg-tail/<int:source_id>")
def source_fg_tail_action_v2(source_id):
    from decimal import Decimal
    from flask import request, current_app
    from routes.dispatch_planning import _edit_allowed

    if not session.get("user_id"):
        return jsonify(success=False, error="Login required"), 401

    if not current_app.config.get("DISPATCH_SOURCE_PILOT_ENABLED", False) or source_id != 4452:
        return jsonify(success=False, error="Pilot only"), 404

    data = request.get_json(silent=True) or {}

    stage = str(data.get("stage") or "").strip().lower()
    action = str(data.get("action") or "").strip().lower()
    remark = str(data.get("remark") or "").strip()

    allowed = {
        ("wooden_packing", "start"),
        ("wooden_packing", "complete"),
        ("wooden_packing", "revert"),
        ("store", "receive"),
        ("store", "approve"),
        ("store", "revert")
    }

    if (stage, action) not in allowed:
        return jsonify(success=False, error="Invalid action"), 400

    if len(remark) > 1000:
        return jsonify(success=False, error="Remark too long"), 400

    if action == "revert" and not remark:
        return jsonify(
            success=False, error="Revert reason required"
        ), 400

    permission = (
        "packaging_note"
        if stage == "wooden_packing"
        else "store_note"
    )

    if not _edit_allowed(permission):
        return jsonify(
            success=False, error="Department permission required"
        ), 403

    if action in ("complete", "receive"):
        if data.get("confirmed") is not True:
            return jsonify(
                success=False,
                error="Confirm actual department activity"
            ), 400

        if str(data.get("qty", "")).strip() not in (
            "1", "1.0", "1.000"
        ):
            return jsonify(
                success=False,
                error="Pilot requires actual quantity 1 No."
            ), 400

    if action == "approve" and data.get("confirmed") is not True:
        return jsonify(
            success=False,
            error="Confirm Store approval"
        ), 400

    actor = str(
        session.get("full_name")
        or session.get("username")
        or "user:" + str(session["user_id"])
    )[:255]

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        # Serialize actions by locking the source record.
        cur.execute("""
            SELECT id, work_order_no, so_no,
                   item_code, wo_qty
            FROM dispatch_wo_so_source_lines
            WHERE id=%s
              AND batch_id=(
                SELECT MAX(id)
                FROM dispatch_wo_so_source_batches
              )
            FOR UPDATE
        """, (source_id,))

        source = cur.fetchone()

        if not source or (
            source["work_order_no"] != "W000064208"
            or source["so_no"] != "S42219"
            or source["item_code"] != "NSFCR0001454"
            or Decimal(str(source["wo_qty"] or 0)) != 1
        ):
            raise ValueError("Pilot source identity changed")

        # Stop if canonical JMS Job Cards now exist.
        cur.execute("""
            SELECT COUNT(*) AS n
            FROM job_cards jc
            JOIN job_card_items ji
              ON ji.job_card_no=jc.job_card_no
            WHERE jc.work_order_no=%s
              AND jc.parent_code=%s
              AND COALESCE(ji.is_deleted,0)=0
        """, (
            source["work_order_no"],
            source["item_code"]
        ))

        if int(cur.fetchone()["n"]):
            raise ValueError(
                "JMS Job Cards now exist; use normal Traceability"
            )

        cur.execute("""
            SELECT id
            FROM dispatch_source_fg_workflows
            WHERE source_line_id=%s
            FOR UPDATE
        """, (source_id,))

        workflow = cur.fetchone()

        if not workflow:
            raise ValueError("Source workflow not initialized")

        workflow_id = workflow["id"]

        cur.execute("""
            SELECT stage_key, to_status, quantity
            FROM dispatch_source_fg_stage_events
            WHERE workflow_id=%s
            ORDER BY id
            FOR UPDATE
        """, (workflow_id,))

        latest = {}

        for event in cur.fetchall() or []:
            latest[event["stage_key"]] = event

        def status(key):
            return (
                (latest.get(key) or {}).get("to_status")
                or "Pending"
            )

        # Historical route selections alone do not prove physical activity.
        other_stage = "store" if stage == "wooden_packing" else "wooden_packing"
        if action != "revert" and status(other_stage) not in ("Pending", "Not Started"):
            raise ValueError("Resolve existing physical activity in the other department first")

        if (
            status("ppc") != "Approved"
            or status("quality") != "Approved"
            or status("assembly") != "Completed"
        ):
            raise ValueError(
                "Complete Production, QC1 and Assembly first"
            )

        assembly_qty = Decimal(str(
            (latest.get("assembly") or {}).get("quantity") or 0
        ))

        if assembly_qty != 1:
            raise ValueError("Assembly quantity requires review")

        before = status(stage)
        after = None
        event_qty = None

        if stage == "wooden_packing":
            if action == "start" and before == "Pending":
                after = "In Progress"

            elif action == "complete" and before == "In Progress":
                after = "Completed"
                event_qty = "1"

            elif action == "revert" and before in (
                "In Progress", "Completed"
            ):
                after = "Pending"

        elif stage == "store":
            if action == "receive" and before == "Pending":
                after = "Received"
                event_qty = "1"

            elif action == "approve" and before == "Received":
                if Decimal(str(
                    (latest.get("store") or {}).get("quantity") or 0
                )) != 1:
                    raise ValueError(
                        "Store received quantity requires review"
                    )

                after = "Approved"
                event_qty = "1"

            elif action == "revert" and before in (
                "Received", "Approved"
            ):
                after = "Pending"

        if after is None:
            raise ValueError(
                "Invalid transition: " + before + " / " + action
            )

        # Never undo a tail stage after later progress.
        if action == "revert":
            for key, event in latest.items():
                if (
                    key not in (
                        "ppc", "quality", "assembly",
                        "movement", "wooden_packing", "store"
                    )
                    and event["to_status"] not in (
                        "Pending", "Not Started", "Undecided"
                    )
                ):
                    raise ValueError(
                        "Later department progress exists; "
                        "revert downstream activity first"
                    )

        cur.execute("""
            INSERT INTO dispatch_source_fg_stage_events
              (workflow_id, stage_key, from_status,
               to_status, quantity, remark, changed_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
        """, (
            workflow_id, stage, before,
            after, event_qty, remark, actor
        ))

        if after in ("Received", "Completed"):
            destination = "Store" if stage == "store" else "Wooden Packing"
            cur.execute("""
                INSERT INTO dispatch_source_fg_stage_events
                    (workflow_id, stage_key, from_status, to_status, quantity, remark, changed_by)
                VALUES (%s, 'movement', %s, %s, %s, %s, %s)
            """, (workflow_id, status("movement"), destination, event_qty,
                  "Physical department activity recorded", actor))

        conn.commit()

        return jsonify(
            success=True,
            source_id=source_id,
            stage=stage,
            action=action,
            status=after,
            changed_by=actor
        )

    except ValueError as exc:
        conn.rollback()
        return jsonify(
            success=False, error=str(exc)
        ), 409

    except Exception:
        conn.rollback()
        current_app.logger.exception(
            "Source FG tail action failed"
        )
        return jsonify(
            success=False,
            error="Could not save department action"
        ), 500

    finally:
        cur.close()
        conn.close()
