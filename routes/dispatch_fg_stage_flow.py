# NMTG_FG_STAGE_FLOW_V1
# One-click Next Stage and one-stage Revert for FG Traceability.
# Reuses existing identity, permission, gate and audit helpers.
# No new ordering rules are defined here.

from flask import Blueprint, jsonify, request, session, current_app
from db import get_connection

from routes.dispatch_fg_traceability import (
    _fg_identity,
    _write_event,
    _fg_department_allowed,
    _actor,
)
from routes.dispatch_fg_auto_approval import (
    approve_fg_department,
    AUTO_AUTHOR_PREFIX,
)
from routes.dispatch_fg_gate import fg_dispatch_blocking_reasons

bp = Blueprint("dispatch_fg_stage_flow", __name__)

STAGES = (
    "ppc", "quality", "assembly", "assembly_qc", "assembly_pack",
    "packaging", "wooden_packing",
    "store", "sales", "dispatch",
)

DERIVED_STAGES = ("ppc", "quality")
DERIVED_MESSAGE = (
    "PPC and Quality are derived automatically from SFG job card "
    "process completion. They cannot be advanced or reverted here."
)

STAGE_LABEL = {
    "ppc": "PPC",
    "quality": "Quality",
    "assembly": "Assembly",
    "assembly_qc": "Assembly Quality Check 2",
    "assembly_pack": "Assembly + Box Pack",
    "packaging": "Packaging",
    "wooden_packing": "Wooden Packing",
    "store": "Store",
    "sales": "Sales",
    "dispatch": "Actual Dispatch",
}

# Columns written by routes/dispatch_fg_auto_approval.py.
AUTO_STATUS_FIELDS = {
    "Assembly": (
        "assembly_status", "assembly_note",
        "assembly_updated_by", "assembly_updated_at",
    ),
    "Packaging": (
        "packaging_status", "packaging_note",
        "packaging_updated_by", "packaging_updated_at",
    ),
    "Store": (
        "store_status", "store_note",
        "store_updated_by", "store_updated_at",
    ),
}


def _signed_in():
    return bool(session.get("user_id"))


def _dispatch_edit_allowed(field):
    from routes.dispatch_planning import _edit_allowed
    return _edit_allowed(field)


def _stage_permission(stage):
    if stage == "ppc":
        return _dispatch_edit_allowed("ppc_note")
    if stage == "quality":
        return _dispatch_edit_allowed("quality_note")
    if stage == "assembly":
        return _fg_department_allowed("Assembly")
    if stage == "assembly_qc":
        return _dispatch_edit_allowed("quality_note")
    if stage == "assembly_pack":
        return (_fg_department_allowed("Assembly")
                or _fg_department_allowed("Packaging"))
    if stage == "packaging":
        return _fg_department_allowed("Packaging")
    if stage == "wooden_packing":
        return _fg_department_allowed("Packaging")
    if stage == "store":
        return _fg_department_allowed("Store")
    if stage == "sales":
        return _dispatch_edit_allowed("sales_status")
    return False


def _approval_row(cur, item_id, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    cur.execute(
        """
        SELECT
            COALESCE(ppc_status, 'Pending') AS ppc_status,
            COALESCE(quality_status, 'Pending') AS quality_status,
            COALESCE(assembly_status, 'Pending') AS assembly_status,
            COALESCE(packaging_status, 'Pending') AS packaging_status,
            COALESCE(store_status, 'Pending') AS store_status,
            COALESCE(sales_status, 'Not Done') AS sales_status
        FROM dispatch_planning_approvals
        WHERE job_card_item_id=%s
        """ + suffix,
        (item_id,)
    )
    return cur.fetchone() or {}


def _operation_status(cur, item_id, department, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    cur.execute(
        """
        SELECT operation_status
        FROM dispatch_fg_operations
        WHERE job_card_item_id=%s AND department=%s
        """ + suffix,
        (item_id, department)
    )
    row = cur.fetchone()
    if row is None:
        return None
    return row.get("operation_status") or "Not Started"


def _movement_row(cur, item_id, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    cur.execute(
        """
        SELECT movement_route, store_received_at
        FROM dispatch_fg_movement
        WHERE job_card_item_id=%s
        """ + suffix,
        (item_id,)
    )
    return cur.fetchone() or {}


def _route_of(movement):
    return str(
        movement.get("movement_route") or "Undecided"
    ).strip()


def _release_auto_status(cur, item_id, department):
    """Reverse an automatic FG approval, never a manual decision."""
    status_f, note_f, author_f, time_f = AUTO_STATUS_FIELDS[department]

    cur.execute(
        "SELECT COALESCE(" + status_f + ", 'Pending') AS s, "
        "COALESCE(" + author_f + ", '') AS a, "
        "COALESCE(" + note_f + ", '') AS n "
        "FROM dispatch_planning_approvals "
        "WHERE job_card_item_id=%s FOR UPDATE",
        (item_id,)
    )
    row = cur.fetchone() or {}

    status = str(row.get("s") or "Pending").strip()
    author = str(row.get("a") or "").strip()
    note = str(row.get("n") or "").strip()

    if status == "Pending" and not author and not note:
        return False

    if (status == "Approved"
            and author.startswith(AUTO_AUTHOR_PREFIX)
            and not note):
        cur.execute(
            "UPDATE dispatch_planning_approvals "
            "SET " + status_f + "='Pending', "
            + author_f + "=NULL, "
            + time_f + "=NULL "
            "WHERE job_card_item_id=%s",
            (item_id,)
        )
        return True

    raise ValueError(
        department + " approval was recorded manually"
        + ((" by " + author) if author else "")
        + ". Change that approval first, then revert this stage."
    )


def _reset_operation(cur, item_id, department):
    cur.execute(
        """
        UPDATE dispatch_fg_operations
        SET operation_status='Not Started',
            operation_qty=NULL,
            started_by=NULL, started_at=NULL,
            completed_by=NULL, completed_at=NULL
        WHERE job_card_item_id=%s AND department=%s
        """,
        (item_id, department)
    )


def _set_approval_status(cur, item_id, department_key,
                         status, actor, note):
    status_f = department_key + "_status"
    note_f = department_key + "_note"
    author_f = department_key + "_updated_by"
    time_f = department_key + "_updated_at"

    cur.execute(
        "INSERT INTO dispatch_planning_approvals "
        "(job_card_item_id, " + status_f + ", " + note_f + ", "
        + author_f + ", " + time_f + ") "
        "VALUES (%s, %s, %s, %s, NOW()) "
        "ON DUPLICATE KEY UPDATE "
        + status_f + "=VALUES(" + status_f + "), "
        + note_f + "=VALUES(" + note_f + "), "
        + author_f + "=VALUES(" + author_f + "), "
        + time_f + "=NOW()",
        (item_id, status, note, actor)
    )


# ---------------------------------------------------------------
# NEXT STAGE
# ---------------------------------------------------------------

def _require_qty(payload):
    raw = payload.get("qty", payload.get("actual_qty"))
    if raw is None or str(raw).strip() == "":
        raise ValueError("Enter the quantity for this stage")
    try:
        qty = int(str(raw).strip())
    except (TypeError, ValueError):
        raise ValueError("Quantity must be a whole number")
    if qty <= 0:
        raise ValueError("Quantity must be greater than zero")
    if qty > 1000000:
        raise ValueError("Quantity is unrealistically large")
    return qty


def _planned_qty_warning(cur, group, qty):
    """Advisory only. Planned FG qty is capacity, not packed stock."""
    try:
        from routes.dispatch_planning import _dispatch_fg_batch
        key = (
            str(group.get("so_no") or "").strip(),
            str(group.get("work_order_no") or "").strip(),
            str(group.get("parent_code") or "").strip(),
        )
        data = _dispatch_fg_batch(cur, [dict(group)]).get(key) or {}
        planned = data.get("calculated_fg_qty")
        if planned is not None and int(qty) > int(planned):
            return (
                "Recorded " + str(qty)
                + " against a planned FG quantity of " + str(planned)
            )
    except Exception:
        return ""
    return ""


def _derived_refusal_next(cur, item_id, group, actor, remark, payload):
    raise ValueError(DERIVED_MESSAGE)


def _derived_refusal_revert(cur, item_id, group, actor, remark):
    raise ValueError(DERIVED_MESSAGE)

def _next_ppc(cur, item_id, group, actor, remark, payload):
    approval = _approval_row(cur, item_id, lock=True)
    old = str(approval.get("ppc_status") or "Pending").strip()

    if old == "Approved":
        raise ValueError("PPC is already Approved")
    if old in ("On Hold", "Rejected"):
        raise ValueError(
            "PPC is " + old + ". Clear that decision from the "
            "approval control before advancing."
        )

    _set_approval_status(cur, item_id, "ppc", "Approved", actor, "")
    _write_event(
        cur, item_id, group, "Stage Next", "PPC",
        old, "Approved", actor, remark
    )
    return "Approved"


def _next_quality(cur, item_id, group, actor, remark, payload):
    approval = _approval_row(cur, item_id, lock=True)
    old = str(approval.get("quality_status") or "Pending").strip()

    if str(approval.get("ppc_status") or "Pending").strip() != "Approved":
        raise ValueError("PPC must be Approved first")
    if old == "Approved":
        raise ValueError("Quality is already Approved")
    if old in ("On Hold", "Rejected"):
        raise ValueError(
            "Quality is " + old + ". Clear that decision from the "
            "approval control before advancing."
        )

    _set_approval_status(
        cur, item_id, "quality", "Approved", actor, ""
    )
    _write_event(
        cur, item_id, group, "Stage Next", "Quality",
        old, "Approved", actor, remark
    )
    return "Approved"


def _complete_operation(cur, item_id, group, department,
                        actor, remark, qty=None):
    old = _operation_status(cur, item_id, department, lock=True)

    if old == "Completed":
        raise ValueError(department + " is already completed")

    if old is None:
        cur.execute(
            """
            INSERT INTO dispatch_fg_operations
                (job_card_item_id, department, operation_status,
                 operation_qty,
                 so_no, work_order_no, parent_code, assembly_name,
                 started_by, started_at, completed_by, completed_at)
            VALUES (%s,%s,'Completed',%s,%s,%s,%s,%s,%s,NOW(),%s,NOW())
            """,
            (
                item_id, department, qty,
                group["so_no"], group["work_order_no"],
                group["parent_code"], group["assembly_name"],
                actor, actor
            )
        )
        old = "Not Started"
    else:
        cur.execute(
            """
            UPDATE dispatch_fg_operations
            SET operation_status='Completed',
                operation_qty=%s,
                started_at=COALESCE(started_at, NOW()),
                started_by=COALESCE(
                    NULLIF(TRIM(started_by), ''), %s
                ),
                completed_by=%s,
                completed_at=NOW()
            WHERE job_card_item_id=%s AND department=%s
              AND operation_status <> 'Completed'
            """,
            (qty, actor, actor, item_id, department)
        )
        if cur.rowcount != 1:
            raise ValueError(
                department + " state changed; reload and retry"
            )

    _write_event(
        cur, item_id, group, "Stage Next", department,
        old, "Completed", actor, remark
    )
    return old


def _next_assembly(cur, item_id, group, actor, remark, payload):
    approval = _approval_row(cur, item_id, lock=True)

    blockers = []
    ppc = str(approval.get("ppc_status") or "Pending").strip()
    quality = str(approval.get("quality_status") or "Pending").strip()
    if ppc != "Approved":
        blockers.append("PPC: " + ppc)
    if quality != "Approved":
        blockers.append("Quality: " + quality)
    if blockers:
        raise ValueError(
            "Assembly cannot proceed until PPC and Quality are "
            "Approved. Current status: " + "; ".join(blockers)
        )

    qty = _require_qty(payload)
    warning = _planned_qty_warning(cur, group, qty)

    _complete_operation(
        cur, item_id, group, "Assembly", actor, remark, qty
    )
    auto = approve_fg_department(cur, item_id, "Assembly", actor)
    return ("Completed" + (" & Approved" if auto else ""), warning)


# NMTG_DEV09C_CLUTCH_QC2_ACTION_V1

def _qc2_decision(payload, remark):
    decisions = {
        "approved": "Approved",
        "on hold": "On Hold",
        "rejected": "Rejected",
    }
    raw = str(payload.get("decision") or "").strip().lower()
    decision = decisions.get(raw)
    if not decision:
        raise ValueError(
            "QC2 decision must be Approved, On Hold, or Rejected"
        )
    # NMTG_DEV09I5_QC2_CONDITIONAL_REMARK_V1
    if decision in ("On Hold", "Rejected") and not remark:
        raise ValueError(
            "QC2 inspection reason required for On Hold or Rejected"
        )
    return decision, _require_qty(payload)


def _qc2_ensure_not_dispatched(cur, item_id):
    cur.execute(
        "SELECT COALESCE(is_dispatched,0) AS dispatched "
        "FROM dispatch_planning_approvals "
        "WHERE job_card_item_id=%s FOR UPDATE",
        (item_id,)
    )
    if int((cur.fetchone() or {}).get("dispatched") or 0):
        raise ValueError("FG is already physically dispatched")


def _next_assembly_qc(cur, item_id, group, actor, remark, payload):
    from routes.dispatch_fg_product_flow import resolve_fg_product_flow

    flow = resolve_fg_product_flow(group.get("assembly_name"))
    if flow.get("product_family") != "Clutch":
        raise ValueError(
            "Quality Check 2 is only for Freewheel Clutch"
        )

    _qc2_ensure_not_dispatched(cur, item_id)

    if _operation_status(
        cur, item_id, "Assembly", lock=True
    ) != "Completed":
        raise ValueError(
            "Assembly must be completed before Quality Check 2"
        )

    if _operation_status(
        cur, item_id, "Packaging", lock=True
    ) in ("In Progress", "Completed"):
        raise ValueError(
            "Box Packing already started; resolve its record first"
        )

    decision, qty = _qc2_decision(payload, remark)

    cur.execute(
        "SELECT operation_qty FROM dispatch_fg_operations "
        "WHERE job_card_item_id=%s "
        "AND department='Assembly' FOR UPDATE",
        (item_id,)
    )
    assembly_qty = (cur.fetchone() or {}).get("operation_qty")

    if assembly_qty is None or int(assembly_qty) <= 0:
        raise ValueError(
            "Assembly actual quantity is missing; resolve it first"
        )

    if qty > int(assembly_qty):
        raise ValueError(
            "QC2 quantity cannot exceed Assembly actual quantity"
        )

    old = _operation_status(
        cur, item_id, "Assembly QC2", lock=True
    )

    if old in ("Approved", "On Hold", "Rejected"):
        raise ValueError(
            "QC2 already decided; revert QC2 with a reason first"
        )

    if old is None:
        cur.execute(
            """
            INSERT INTO dispatch_fg_operations
                (job_card_item_id, department, operation_status,
                 operation_qty, so_no, work_order_no, parent_code,
                 assembly_name, started_by, started_at,
                 completed_by, completed_at)
            VALUES (
                %s,'Assembly QC2',%s,%s,%s,%s,%s,%s,
                %s,NOW(),%s,NOW()
            )
            """,
            (
                item_id, decision, qty,
                group["so_no"], group["work_order_no"],
                group["parent_code"], group["assembly_name"],
                actor, actor
            )
        )
        old = "Not Started"
    else:
        cur.execute(
            """
            UPDATE dispatch_fg_operations
            SET operation_status=%s,
                operation_qty=%s,
                started_by=COALESCE(started_by,%s),
                started_at=COALESCE(started_at,NOW()),
                completed_by=%s,
                completed_at=NOW()
            WHERE job_card_item_id=%s
              AND department='Assembly QC2'
              AND operation_status='Not Started'
            """,
            (decision, qty, actor, actor, item_id)
        )

        if cur.rowcount != 1:
            raise ValueError(
                "QC2 state changed; reload and retry"
            )

    _write_event(
        cur, item_id, group,
        "QC2 Decision", "Assembly QC2",
        old, decision, actor, remark
    )

    return decision


def _revert_assembly_qc(cur, item_id, group, actor, remark):
    from routes.dispatch_fg_product_flow import resolve_fg_product_flow

    flow = resolve_fg_product_flow(group.get("assembly_name"))
    if flow.get("product_family") != "Clutch":
        raise ValueError(
            "Quality Check 2 is only for Freewheel Clutch"
        )

    _qc2_ensure_not_dispatched(cur, item_id)

    old = _operation_status(
        cur, item_id, "Assembly QC2", lock=True
    )

    if old not in ("Approved", "On Hold", "Rejected"):
        raise ValueError("QC2 has no decision to revert")

    if _operation_status(
        cur, item_id, "Packaging", lock=True
    ) in ("In Progress", "Completed"):
        raise ValueError(
            "Revert Box Packing before reverting QC2"
        )

    _reset_operation(cur, item_id, "Assembly QC2")

    _write_event(
        cur, item_id, group,
        "QC2 Revert", "Assembly QC2",
        old, "Not Started", actor, remark
    )

    return "Not Started"


# NMTG_STORE_REVERT_LEDGER_V1
def _revert_store_ledger(cur, item_id, clear_receipt=True):
    cur.execute(
        "SELECT id FROM dispatch_fg_qty_movements "
        "WHERE job_card_item_id=%s AND source_type='FG_STORE_SEED' "
        "LIMIT 1",
        (item_id,)
    )
    if not cur.fetchone():
        return False
    cur.execute(
        "SELECT COUNT(*) AS n FROM dispatch_fg_stage_qty "
        "WHERE job_card_item_id=%s AND department "
        "NOT IN ('Store Pending', 'Store Received')",
        (item_id,)
    )
    row = cur.fetchone()
    n = 0
    if isinstance(row, dict):
        n = int(row.get("n") or 0)
    elif row:
        n = int(row[0] or 0)
    if n > 0:
        return False
    cur.execute(
        "DELETE FROM dispatch_fg_qty_movements "
        "WHERE job_card_item_id=%s AND source_type "
        "IN ('FG_STORE_SEED', 'FG_STORE_RECEIPT')",
        (item_id,)
    )
    cur.execute(
        "DELETE FROM dispatch_fg_stage_qty "
        "WHERE job_card_item_id=%s AND department "
        "IN ('Store Pending', 'Store Received')",
        (item_id,)
    )
    if clear_receipt:
        cur.execute(
            "UPDATE dispatch_fg_movement "
            "SET store_received_by=NULL, store_received_at=NULL "
            "WHERE job_card_item_id=%s",
            (item_id,)
        )
    return True


# NMTG_STORE_PENDING_SEED_V1
def _ensure_store_pending(cur, item_id, actor, user_id):
    import uuid as _uuid
    cur.execute(
        "SELECT COUNT(*) AS n FROM dispatch_fg_stage_qty "
        "WHERE job_card_item_id=%s",
        (item_id,)
    )
    row = cur.fetchone()
    n = 0
    if isinstance(row, dict):
        n = int(row.get("n") or 0)
    elif row:
        n = int(row[0] or 0)
    if n > 0:
        return
    cur.execute(
        "SELECT operation_qty FROM dispatch_fg_operations "
        "WHERE job_card_item_id=%s AND department='Packaging' "
        "AND operation_status IN ('Completed','Approved') "
        "LIMIT 1",
        (item_id,)
    )
    row = cur.fetchone()
    qty = 0
    if isinstance(row, dict):
        qty = int(row.get("operation_qty") or 0)
    elif row:
        qty = int(row[0] or 0)
    if qty <= 0:
        return
    cur.execute(
        "INSERT INTO dispatch_fg_stage_qty "
        "(job_card_item_id, department, qty_available) "
        "VALUES (%s, 'Store Pending', %s)",
        (item_id, qty)
    )
    cur.execute(
        "INSERT INTO dispatch_fg_qty_movements "
        "(job_card_item_id, from_department, to_department, "
        "qty_moved, movement_route, source_type, request_id, "
        "changed_by_user_id, changed_by, remarks) "
        "VALUES (%s, 'Packaging', 'Store Pending', %s, 'Store', "
        "'FG_STORE_SEED', %s, %s, %s, %s)",
        (item_id, qty, str(_uuid.uuid4()), user_id, actor,
         "Seeded from completed Packaging quantity")
    )


def _next_packaging(cur, item_id, group, actor, remark, payload):
    route = str(payload.get("route") or "").strip()
    from routes.dispatch_fg_product_flow import resolve_fg_product_flow

    family = resolve_fg_product_flow(
        group.get("assembly_name")
    ).get("product_family")

    if family == "Clutch":
        if route not in ("Wooden Packing", "Store"):
            raise ValueError(
                "Clutch requires Wooden Packing or Store route"
            )
    elif route not in ("Wooden Packing", "Store", "Direct Dispatch"):
        raise ValueError(
            "Select a movement destination: Wooden Box Pack or Store"
        )

    if _operation_status(
        cur, item_id, "Assembly", lock=True
    ) != "Completed":
        raise ValueError("Assembly must be completed first")

    movement = _movement_row(cur, item_id, lock=True)
    if movement.get("store_received_at"):
        raise ValueError(
            "Store receipt already recorded; route cannot be changed"
        )

    old_route = _route_of(movement)
    if old_route not in ("Undecided", route) and not remark:
        raise ValueError(
            "Remark required when changing movement route"
        )

    qty = _require_qty(payload)
    warning = _planned_qty_warning(cur, group, qty)

    _complete_operation(
        cur, item_id, group, "Packaging", actor, remark, qty
    )

    if old_route != route:
        cur.execute(
            """
            INSERT INTO dispatch_fg_movement
                (job_card_item_id, movement_route,
                 route_selected_by, route_selected_at,
                 so_no, work_order_no, parent_code, assembly_name)
            VALUES (%s,%s,%s,NOW(),%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE
                movement_route=VALUES(movement_route),
                route_selected_by=VALUES(route_selected_by),
                route_selected_at=NOW()
            """,
            (
                item_id, route, actor,
                group["so_no"], group["work_order_no"],
                group["parent_code"], group["assembly_name"]
            )
        )
        _write_event(
            cur, item_id, group, "Movement Route", "Movement",
            old_route, route, actor, remark
        )

    auto = approve_fg_department(cur, item_id, "Packaging", actor)

    # DEV-09N6: Auto Billing checkpoint for all products.
    from routes.dispatch_fg_gate import _nmtg_auto_internal_billing

    billing_done, billing_reason = _nmtg_auto_internal_billing(
        cur, item_id, group, actor
    )

    if not billing_done:
        billing_note = "Internal Billing pending: " + billing_reason
        warning = (
            (str(warning) + "; ") if warning else ""
        ) + billing_note
    return ("Completed" + (" & Approved" if auto else ""), warning)



# NMTG_DEV09F_WOODEN_PACKING_V1
# Separate Clutch Wooden Packing operation.
# Final Clutch dispatch remains protected by DEV-09B.

def _next_wooden_packing(
    cur, item_id, group, actor, remark, payload
):
    # NMTG_WOODEN_BEFORE_SALES_V1
    # Standard flow: Assembly + Box Pack -> Wooden Box Pack ->
    # Sales -> Actual Dispatch. The billing-before-wooden gate
    # was removed because Sales now follows Wooden Box Pack.

    from routes.dispatch_fg_product_flow import (
        require_clutch_qc2_for_packaging,
        resolve_fg_product_flow,
    )

    flow = resolve_fg_product_flow(
        group.get("assembly_name")
    )

    # NMTG_WOODEN_ALL_FAMILIES_V1
    # Wooden Box Pack is part of the standard flow for every
    # product family, not Clutch only.

    movement = _movement_row(cur, item_id, lock=True)

    # NMTG_WOODEN_FROM_STORE_V1
    route_now = _route_of(movement)
    if route_now not in ("Wooden Packing", "Store"):
        raise ValueError(
            "FG is not assigned to Wooden Box Pack or Store"
        )
    if route_now == "Store" and not movement.get("store_received_at"):
        raise ValueError(
            "Record the Store receipt before Wooden Box Pack"
        )

    if route_now == "Wooden Packing" and movement.get("store_received_at"):
        raise ValueError(
            "Store receipt already exists"
        )

    require_clutch_qc2_for_packaging(
        cur,
        item_id,
        group.get("assembly_name"),
        requested_route="Wooden Packing"
    )

    if _operation_status(
        cur, item_id, "Packaging", lock=True
    ) != "Completed":
        raise ValueError(
            "Box Packing must be completed first"
        )

    cur.execute(
        "SELECT operation_qty "
        "FROM dispatch_fg_operations "
        "WHERE job_card_item_id=%s "
        "AND department='Packaging' FOR UPDATE",
        (item_id,)
    )

    box = cur.fetchone() or {}
    box_qty = box.get("operation_qty")
    qty = _require_qty(payload)

    if (
        box_qty is None
        or (int(box_qty) > 0 and qty != int(box_qty))
    ):
        raise ValueError(
            "Wooden Packing quantity must match "
            "completed Box Packing quantity"
        )

    _complete_operation(
        cur,
        item_id,
        group,
        "Wooden Packing",
        actor,
        remark,
        qty
    )

    return "Completed"


def _revert_wooden_packing(
    cur, item_id, group, actor, remark
):
    old = _operation_status(
        cur, item_id, "Wooden Packing", lock=True
    )

    if old != "Completed":
        raise ValueError(
            "Wooden Packing is not completed"
        )

    cur.execute(
        "SELECT "
        "COALESCE(is_dispatched,0) AS is_dispatched, "
        "COALESCE(sales_status,'Not Done') AS sales_status "
        "FROM dispatch_planning_approvals "
        "WHERE job_card_item_id=%s FOR UPDATE",
        (item_id,)
    )

    approval = cur.fetchone() or {}

    if int(approval.get("is_dispatched") or 0):
        raise ValueError(
            "Physically dispatched FG cannot be reverted"
        )

    # DEV-09N6: Revert Wooden before reversing Billing.

    _reset_operation(
        cur, item_id, "Wooden Packing"
    )

    _write_event(
        cur,
        item_id,
        group,
        "Stage Revert",
        "Wooden Packing",
        old,
        "Not Started",
        actor,
        remark
    )

    return "Not Started"


def _next_store(cur, item_id, group, actor, remark, payload):
    movement = _movement_row(cur, item_id, lock=True)
    route = _route_of(movement)

    if route == "Direct Dispatch":
        raise ValueError(
            "Store is skipped on the Direct Dispatch route"
        )
    if route != "Store":
        raise ValueError("FG is not assigned to the Store route")
    if movement.get("store_received_at"):
        raise ValueError("Store receipt already confirmed")
    if _operation_status(
        cur, item_id, "Packaging", lock=True
    ) != "Completed":
        raise ValueError("Packaging is not completed")

    cur.execute(
        """
        UPDATE dispatch_fg_movement
        SET store_received_by=%s, store_received_at=NOW()
        WHERE job_card_item_id=%s
          AND movement_route='Store'
          AND store_received_at IS NULL
        """,
        (actor, item_id)
    )
    if cur.rowcount != 1:
        raise ValueError("Store state changed; reload and retry")

    _write_event(
        cur, item_id, group, "Stage Next", "Store",
        "Not Received", "Received", actor, remark
    )
    auto = approve_fg_department(cur, item_id, "Store", actor)
    return "Received" + (" & Approved" if auto else "")


def _next_sales(cur, item_id, group, actor, remark, payload):
    # NMTG_ADV_SO_ALLOC_V1: No whole-WO billing on split SO planning.
    from routes.dispatch_planning import _advance_has_so_reservations
    if _advance_has_so_reservations(cur, item_id):
        raise ValueError(
            'Whole-WO billing blocked: SO allocation exists; use '
            'SO-wise billing after integration.'
        )
    reasons = fg_dispatch_blocking_reasons(
        cur, item_id, require_sales=False
    )

    approval = _approval_row(cur, item_id, lock=True)
    for label, field in (
        ("PPC", "ppc_status"),
        ("Quality", "quality_status"),
    ):
        if str(approval.get(field) or "Pending").strip() != "Approved":
            reasons.append(label + " approval not Approved")

    if reasons:
        raise ValueError(
            "Sales Billing blocked: " + "; ".join(reasons[:5])
        )

    old = str(approval.get("sales_status") or "Not Done").strip()
    if old == "Done":
        raise ValueError("Sales Billing is already Done")

    cur.execute(
        """
        INSERT INTO dispatch_planning_approvals
            (job_card_item_id, sales_status,
             sales_updated_by, sales_updated_at)
        VALUES (%s, 'Done', %s, NOW())
        ON DUPLICATE KEY UPDATE
            sales_status=VALUES(sales_status),
            sales_updated_by=VALUES(sales_updated_by),
            sales_updated_at=NOW()
        """,
        (item_id, actor)
    )
    _write_event(
        cur, item_id, group, "Stage Next", "Sales",
        old, "Done", actor, remark
    )
    return "Done"


def _next_dispatch(cur, item_id, group, actor, remark, payload):
    raise ValueError(
        "Actual Dispatch is recorded through the existing "
        "Mark Dispatched action, which is final and cannot "
        "be reverted."
    )


# NMTG_ASSEMBLY_PACK_V1
# Standard flow merges Assembly and Box Packing into one action.
def _next_assembly_pack(cur, item_id, group, actor, remark, payload):
    from routes.dispatch_fg_product_flow import resolve_fg_product_flow
    family = resolve_fg_product_flow(
        group.get("assembly_name")
    ).get("product_family")
    if family == "Clutch":
        raise ValueError(
            "Freewheel Clutch uses Assembly, Quality Check 2 and "
            "Box Packing as separate stages"
        )
    a_status, a_warn = _next_assembly(
        cur, item_id, group, actor, remark, payload
    )
    p_status, p_warn = _next_packaging(
        cur, item_id, group, actor, remark, payload
    )
    warn = "; ".join([w for w in (a_warn, p_warn) if w])
    return ("Completed", warn)


def _release_auto_sales(cur, item_id, group, actor, remark):
    cur.execute(
        "SELECT COALESCE(sales_status,'Not Done') AS s, "
        "COALESCE(sales_updated_by,'') AS a "
        "FROM dispatch_planning_approvals "
        "WHERE job_card_item_id=%s FOR UPDATE",
        (item_id,)
    )
    row = cur.fetchone() or {}
    if str(row.get('s') or 'Not Done').strip() != 'Done':
        return False
    author = str(row.get('a') or '').strip()
    if not author.startswith('SYSTEM_AUTO'):
        raise ValueError(
            'Sales Billing was marked Done manually'
            + ((' by ' + author) if author else '')
            + '. Revert Sales Billing first.'
        )
    cur.execute(
        "UPDATE dispatch_planning_approvals "
        "SET sales_status='Not Done', sales_updated_by=%s, "
        "sales_updated_at=NOW() "
        "WHERE job_card_item_id=%s",
        (actor, item_id)
    )
    _write_event(
        cur, item_id, group, 'Stage Revert', 'Sales',
        'Done', 'Not Done', actor, remark
    )
    return True


def _revert_assembly_pack(cur, item_id, group, actor, remark):
    _release_auto_sales(cur, item_id, group, actor, remark)
    _revert_packaging(cur, item_id, group, actor, remark)
    _revert_assembly(cur, item_id, group, actor, remark)
    return "Not Started"


NEXT_HANDLERS = {
    "assembly_pack": _next_assembly_pack,
    # Derived stages. Unreachable behind the DERIVED_STAGES guard.
    "ppc": _derived_refusal_next,
    "quality": _derived_refusal_next,
    "assembly": _next_assembly,
    "assembly_qc": _next_assembly_qc,
    "packaging": _next_packaging,
    "wooden_packing": _next_wooden_packing,
    "store": _next_store,
    "sales": _next_sales,
    "dispatch": _next_dispatch,
}


# ---------------------------------------------------------------
# REVERT ONE STAGE
# ---------------------------------------------------------------

def _revert_ppc(cur, item_id, group, actor, remark):
    approval = _approval_row(cur, item_id, lock=True)
    old = str(approval.get("ppc_status") or "Pending").strip()

    if old != "Approved":
        raise ValueError("PPC is not Approved")
    if str(
        approval.get("quality_status") or "Pending"
    ).strip() == "Approved":
        raise ValueError("Revert Quality before reverting PPC")

    _set_approval_status(
        cur, item_id, "ppc", "Pending", actor, remark
    )
    _write_event(
        cur, item_id, group, "Stage Revert", "PPC",
        old, "Pending", actor, remark
    )
    return "Pending"


def _revert_quality(cur, item_id, group, actor, remark):
    approval = _approval_row(cur, item_id, lock=True)
    old = str(approval.get("quality_status") or "Pending").strip()

    if old != "Approved":
        raise ValueError("Quality is not Approved")

    assembly = _operation_status(cur, item_id, "Assembly", lock=True)
    if assembly in ("In Progress", "Completed"):
        raise ValueError("Revert Assembly before reverting Quality")

    _set_approval_status(
        cur, item_id, "quality", "Pending", actor, remark
    )
    _write_event(
        cur, item_id, group, "Stage Revert", "Quality",
        old, "Pending", actor, remark
    )
    return "Pending"


def _revert_assembly(cur, item_id, group, actor, remark):
    old = _operation_status(cur, item_id, "Assembly", lock=True)
    if old != "Completed":
        raise ValueError("Assembly is not completed")

    packaging = _operation_status(cur, item_id, "Packaging", lock=True)
    if packaging in ("In Progress", "Completed"):
        raise ValueError("Revert Packaging before reverting Assembly")

    qc2 = _operation_status(
        cur, item_id, "Assembly QC2", lock=True
    )
    if qc2 in ("Approved", "On Hold", "Rejected"):
        raise ValueError(
            "Revert Quality Check 2 before reverting Assembly"
        )

    _release_auto_status(cur, item_id, "Assembly")
    _reset_operation(cur, item_id, "Assembly")
    _write_event(
        cur, item_id, group, "Stage Revert", "Assembly",
        old, "Not Started", actor, remark
    )
    return "Not Started"


def _revert_packaging(cur, item_id, group, actor, remark):
    old = _operation_status(cur, item_id, "Packaging", lock=True)
    if old != "Completed":
        raise ValueError("Packaging is not completed")

    wooden = _operation_status(
        cur, item_id, "Wooden Packing", lock=True
    )

    if wooden in ("In Progress", "Completed"):
        raise ValueError(
            "Revert Wooden Packing before reverting Box Packing"
        )

    movement = _movement_row(cur, item_id, lock=True)
    if movement.get("store_received_at"):
        raise ValueError("Revert Store receipt before reverting Packaging")

    # NMTG_AUTO_SALES_RELEASE_ON_REVERT_V1
    _release_auto_sales(cur, item_id, group, actor, remark)

    _release_auto_status(cur, item_id, "Packaging")
    _reset_operation(cur, item_id, "Packaging")

    old_route = _route_of(movement)
    if old_route != "Undecided":
        cur.execute(
            """
            UPDATE dispatch_fg_movement
            SET movement_route='Undecided',
                route_selected_by=%s,
                route_selected_at=NOW()
            WHERE job_card_item_id=%s
              AND store_received_at IS NULL
            """,
            (actor, item_id)
        )
        _write_event(
            cur, item_id, group, "Movement Route", "Movement",
            old_route, "Undecided", actor, remark
        )

    _write_event(
        cur, item_id, group, "Stage Revert", "Packaging",
        old, "Not Started", actor, remark
    )
    return "Not Started"


def _revert_store(cur, item_id, group, actor, remark):
    movement = _movement_row(cur, item_id, lock=True)
    if not movement.get("store_received_at"):
        raise ValueError("Store receipt is not recorded")

    # NMTG_AUTO_SALES_RELEASE_ON_REVERT_V1
    _release_auto_sales(cur, item_id, group, actor, remark)

    _release_auto_status(cur, item_id, "Store")

    cur.execute(
        """
        UPDATE dispatch_fg_movement
        SET store_received_by=NULL, store_received_at=NULL
        WHERE job_card_item_id=%s
          AND store_received_at IS NOT NULL
        """,
        (item_id,)
    )
    if cur.rowcount != 1:
        raise ValueError("Store state changed; reload and retry")

    _write_event(
        cur, item_id, group, "Stage Revert", "Store",
        "Received", "Not Received", actor, remark
    )
    return "Not Received"


def _revert_sales(cur, item_id, group, actor, remark):
    approval = _approval_row(cur, item_id, lock=True)
    old = str(approval.get("sales_status") or "Not Done").strip()

    if old != "Done":
        raise ValueError("Sales Billing is not Done")

    cur.execute(
        """
        INSERT INTO dispatch_planning_approvals
            (job_card_item_id, sales_status,
             sales_updated_by, sales_updated_at)
        VALUES (%s, 'Not Done', %s, NOW())
        ON DUPLICATE KEY UPDATE
            sales_status=VALUES(sales_status),
            sales_updated_by=VALUES(sales_updated_by),
            sales_updated_at=NOW()
        """,
        (item_id, actor)
    )
    _write_event(
        cur, item_id, group, "Stage Revert", "Sales",
        old, "Not Done", actor, remark
    )
    return "Not Done"


def _revert_dispatch(cur, item_id, group, actor, remark):
    raise ValueError(
        "Actual Dispatch is physical and final. It cannot be reverted."
    )


REVERT_HANDLERS = {
    "assembly_pack": _revert_assembly_pack,
    # Derived stages. Unreachable behind the DERIVED_STAGES guard.
    "ppc": _derived_refusal_revert,
    "quality": _derived_refusal_revert,
    "assembly": _revert_assembly,
    "assembly_qc": _revert_assembly_qc,
    "packaging": _revert_packaging,
    "wooden_packing": _revert_wooden_packing,
    "store": _revert_store,
    "sales": _revert_sales,
    "dispatch": _revert_dispatch,
}


# ---------------------------------------------------------------
# ENDPOINTS
# ---------------------------------------------------------------

def _read_request(require_remark):
    payload = request.get_json(silent=True) or {}

    stage = str(payload.get("stage") or "").strip().lower()
    if stage not in STAGES:
        raise ValueError("Invalid stage")

    try:
        item_id = int(payload.get("item_id"))
    except (ValueError, TypeError):
        raise ValueError("Invalid FG ID")

    if item_id <= 0:
        raise ValueError("Invalid FG ID")

    remark = str(payload.get("remark") or "").strip()[:1000]
    if require_remark and not remark:
        raise ValueError("A remark is required to revert a stage")

    return item_id, stage, remark, payload


@bp.post("/api/dispatch-fg-stage/next")
def stage_next():
    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401

    try:
        item_id, stage, remark, payload = _read_request(False)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    if stage in DERIVED_STAGES:
        return jsonify(success=False, error=DERIVED_MESSAGE), 409

    if not _stage_permission(stage):
        return jsonify(success=False, error="Permission denied"), 403

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        group = _fg_identity(cur, item_id, lock=True)
        actor = _actor()

        # NMTG_DEV09B_CLUTCH_QC2_GUARD_V1
        # NMTG_DEV09E_CLUTCH_QC2_BOX_RELEASE_V1
        if stage == "packaging":
            from routes.dispatch_fg_product_flow import (
                require_clutch_qc2_for_packaging
            )
            require_clutch_qc2_for_packaging(
                cur, item_id, group.get("assembly_name"),
                requested_route=payload.get("route")
            )
        elif stage in ("store", "sales"):
            from routes.dispatch_fg_product_flow import (
                require_clutch_qc2_before_downstream
            )
            require_clutch_qc2_before_downstream(
                group.get("assembly_name"), cur, item_id
            )

        # NMTG_FGPQ05B_LEGACY_GUARD
        # Ledger-active FG items require quantity-aware actions.
        if stage in (
            "assembly", "assembly_qc", "packaging",
            "assembly_pack",
            "wooden_packing", "store", "dispatch"
        ):
            cur.execute(
                "SELECT id FROM dispatch_fg_stage_qty "
                "WHERE job_card_item_id=%s LIMIT 1",
                (item_id,)
            )
            if cur.fetchone():
                raise ValueError(
                    "Partial quantity tracking is active for this "
                    "FG item. Use the quantity-aware workflow."
                )

            cur.execute(
                "SELECT id FROM dispatch_fg_qty_movements "
                "WHERE job_card_item_id=%s LIMIT 1",
                (item_id,)
            )
            if cur.fetchone():
                raise ValueError(
                    "FG quantity movement history exists. "
                    "Use the quantity-aware workflow."
                )

        result = NEXT_HANDLERS[stage](
            cur, item_id, group, actor, remark, payload
        )

        warning = ""
        if isinstance(result, tuple):
            result, warning = result

        conn.commit()
        return jsonify(
            success=True,
            stage=stage,
            stage_label=STAGE_LABEL[stage],
            status=result,
            warning=warning,
            updated_by=actor
        )

    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        conn.rollback()
        current_app.logger.exception("FG stage advance failed")
        return jsonify(
            success=False, error="Stage could not be advanced"
        ), 500
    finally:
        cur.close()
        conn.close()


@bp.post("/api/dispatch-fg-stage/revert")
def stage_revert():
    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401

    try:
        item_id, stage, remark, payload = _read_request(True)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    if stage in DERIVED_STAGES:
        return jsonify(success=False, error=DERIVED_MESSAGE), 409

    if not _stage_permission(stage):
        return jsonify(success=False, error="Permission denied"), 403

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        group = _fg_identity(cur, item_id, lock=True)
        actor = _actor()

        # NMTG_STORE_SEED_WIPE_ON_REVERT_V1
        wiped = _revert_store_ledger(cur, item_id)

        # NMTG_FGPQ05B_LEGACY_GUARD
        # Ledger-active FG items require quantity-aware actions.
        if stage in (
            "assembly", "assembly_qc", "packaging",
            "assembly_pack",
            "wooden_packing", "dispatch"
        ):
            cur.execute(
                "SELECT id FROM dispatch_fg_stage_qty "
                "WHERE job_card_item_id=%s LIMIT 1",
                (item_id,)
            )
            if cur.fetchone():
                raise ValueError(
                    "Partial quantity tracking is active for this "
                    "FG item. Use the quantity-aware workflow."
                )

            cur.execute(
                "SELECT id FROM dispatch_fg_qty_movements "
                "WHERE job_card_item_id=%s LIMIT 1",
                (item_id,)
            )
            if cur.fetchone():
                raise ValueError(
                    "FG quantity movement history exists. "
                    "Use the quantity-aware workflow."
                )

        if stage == "store" and wiped:
            conn.commit()
            return jsonify(
                success=True,
                stage=stage,
                stage_label=STAGE_LABEL[stage],
                status="Reverted"
            )

        result = REVERT_HANDLERS[stage](
            cur, item_id, group, actor, remark
        )

        conn.commit()
        return jsonify(
            success=True,
            stage=stage,
            stage_label=STAGE_LABEL[stage],
            status=result,
            updated_by=actor
        )

    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        conn.rollback()
        current_app.logger.exception("FG stage revert failed")
        return jsonify(
            success=False, error="Stage could not be reverted"
        ), 500
    finally:
        cur.close()
        conn.close()



# NMTG_ASSEMBLY_AUTO_ENTRY_DRAFT_V1
# Read-only stage-quantity and QC reconciliation proposal. No writes.
# This is deliberately separate from the current Assembly POST gate;
# nothing may fabricate a Quality Check decision or OEE event.

@bp.get("/api/dispatch-fg-stage/auto-entry-preview/<int:item_id>")
def assembly_auto_entry_draft_preview(item_id):
    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401
    if not _stage_permission("assembly"):
        return jsonify(success=False, error="Permission denied"), 403

    raw_qty = str(request.args.get("qty") or "").strip()
    if not raw_qty.isdecimal():
        return jsonify(success=False, error="Positive whole Assembly Qty required"), 400
    assembly_qty = int(raw_qty)
    if not 1 <= assembly_qty <= 1000000:
        return jsonify(success=False, error="Assembly Qty outside valid range"), 400

    from routes.dispatch_planning import assembly_details, _dispatch_fg_batch
    from routes.dispatch_fg_derived_status import explain_fg_clearance

    # The existing drawer query provides the actual JC process flags and
    # quantity ledger. It is intentionally reused rather than reconstructing
    # 'Done' from the WIP pointer.
    details_response = assembly_details(item_id)
    if isinstance(details_response, tuple):
        return details_response
    details = details_response.get_json(silent=True) or {}
    if not details.get("success"):
        return jsonify(success=False, error="FG detail unavailable"), 409

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        group = _fg_identity(cur, item_id)
        approval = _approval_row(cur, item_id)
        cur.execute(
            "SELECT COALESCE(is_dispatched, 0) AS dispatched "
            "FROM dispatch_planning_approvals "
            "WHERE job_card_item_id=%s",
            (item_id,),
        )
        dispatched = bool(int((cur.fetchone() or {}).get("dispatched") or 0))

        key = tuple(str(group.get(k) or "").strip() for k in (
            "so_no", "work_order_no", "parent_code"
        ))
        batch = _dispatch_fg_batch(cur, [dict(group)]).get(key) or {}
        raw_plan = batch.get("calculated_fg_qty")
        planned_qty = int(raw_plan) if raw_plan is not None and str(raw_plan).isdigit() else None

        # Existing Level-1 BOM eligibility logic decides which JCs are
        # definitely direct SFGs. When it cannot identify them, show
        # candidates for review; never guess which to auto-complete.
        clearance = explain_fg_clearance(cur, item_id)
        linked = {
            str(v.get("job_card_no") or "").strip()
            for v in clearance.get("sfg", [])
        }
        verified_mapping = bool(linked)
        components = details.get("components") or []
        if verified_mapping:
            components = [
                c for c in components
                if str(c.get("job_card_no") or "").strip() in linked
            ]

        blockers = []
        if planned_qty is None or planned_qty <= 0:
            blockers.append("Verified FG quantity not available")
        elif assembly_qty > planned_qty:
            blockers.append("Assembly Qty exceeds calculated FG quantity")
        if dispatched:
            blockers.append("FG has already been dispatched")
        if not verified_mapping:
            blockers.append("Direct Level-1 SFG/BOM mapping needs verification")
        if not components:
            blockers.append("No linked SFG Job Card detail available")

        seen = set()
        rows = []
        for c in components:
            jc_no = str(c.get("job_card_no") or "").strip()
            item_key = c.get("component_item_id")
            unique = (jc_no, str(item_key))
            if unique in seen:
                continue
            seen.add(unique)
            timeline = c.get("process_timeline") or []
            qc_matches = [
                ix for ix, p in enumerate(timeline)
                if str(p.get("process_name") or "").strip().casefold()
                == "quality check"
            ]
            qc_idx = qc_matches[0] if len(qc_matches) == 1 else None
            warnings = []
            if qc_idx is None:
                warnings.append("QC process missing or ambiguous")

            pending = []
            upstream_available = 0
            for ix, p in enumerate(timeline):
                if qc_idx is not None and ix > qc_idx:
                    break
                if int(p.get("is_completed") or 0) == 1:
                    continue
                st = p.get("stage_quantity") or {}
                available = st.get("qty_available")
                hold = st.get("qty_hold")
                rejected = st.get("qty_rejected")
                available_num = int(available or 0) if available is not None else None
                if qc_idx is None or ix < qc_idx:
                    if available_num is not None:
                        upstream_available += max(0, available_num)
                pending.append({
                    "process": str(p.get("process_name") or ""),
                    "kind": "QC" if qc_idx is not None and ix == qc_idx else "Production",
                    "available": available_num,
                    "hold": int(hold or 0) if hold is not None else None,
                    "rejected": int(rejected or 0) if rejected is not None else None,
                    "recorded_complete": False,
                    "requires_authorization": qc_idx is not None and ix == qc_idx,
                })
                if int(hold or 0) > 0 or int(rejected or 0) > 0:
                    warnings.append("Hold or rejected material needs separate review")

            if not c.get("has_stage_qty_records"):
                warnings.append("No stage-quantity ledger recorded")
            if not jc_no:
                warnings.append("Unidentified Job Card")

            rows.append({
                "job_card_no": jc_no,
                "child_code": str(c.get("child_code") or ""),
                "item_name": str(c.get("item_name") or ""),
                "component_item_id": item_key,
                "planned_jc_qty": c.get("jc_planned_qty"),
                "wip_status": str(c.get("wip_status") or ""),
                "upstream_available": upstream_available,
                "pending": pending,
                "warnings": sorted(set(warnings)),
                # BOM ratio and per-JC allocation cannot be inferred from
                # WIP, actual_qty, or a standalone JC plan.
                "required_qty": None,
                "allocation_status": "BOM ratio / JC allocation required",
            })

        return jsonify(
            success=True,
            read_only=True,
            auto_write_enabled=False,
            item_id=item_id,
            work_order_no=group.get("work_order_no"),
            parent_code=group.get("parent_code"),
            assembly_qty=assembly_qty,
            planned_fg_qty=planned_qty,
            mapping_verified=verified_mapping,
            ppc_status=approval.get("ppc_status") or "Pending",
            quality_status=approval.get("quality_status") or "Pending",
            blockers=blockers,
            components=rows,
            excluded_component_count=len(clearance.get("excluded") or []),
            note=(
                "Draft report only. Outstanding stage balances are observed "
                "quantities, not an authorization to complete them. "
                "BOM ratios, per-JC allocations, and physical QC evidence "
                "must be verified before automatic writes are enabled."
            ),
        )
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        current_app.logger.exception("Assembly auto entry draft preview failed")
        return jsonify(success=False, error="Auto entry preview unavailable"), 500
    finally:
        conn.rollback()
        cur.close()
        conn.close()


# NMTG_DEV_FGPQ05A_ASSEMBLY_PREVIEW
# LOCAL read-only eligibility preview.
# Does not initialize a ledger or complete an operation.

@bp.get("/api/dispatch-fg-stage/partial-assembly-preview/<int:item_id>")
def fg_partial_assembly_preview(item_id):
    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401

    if not _stage_permission("assembly"):
        return jsonify(success=False, error="Permission denied"), 403

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        group = _fg_identity(cur, item_id)
        approval = _approval_row(cur, item_id)

        cur.execute("""
            SELECT operation_status, operation_qty
            FROM dispatch_fg_operations
            WHERE job_card_item_id=%s
              AND department='Assembly'
        """, (item_id,))
        operation = cur.fetchone() or {}

        cur.execute("""
            SELECT department, qty_available, qty_hold,
                   qty_rejected, qty_moved_out
            FROM dispatch_fg_stage_qty
            WHERE job_card_item_id=%s
            ORDER BY id
        """, (item_id,))
        balances = cur.fetchall() or []

        cur.execute("""
            SELECT COUNT(*) AS movement_count
            FROM dispatch_fg_qty_movements
            WHERE job_card_item_id=%s
        """, (item_id,))
        movements = int(
            (cur.fetchone() or {}).get("movement_count") or 0
        )

        from routes.dispatch_fg_product_flow import (
            resolve_fg_product_flow
        )
        from routes.dispatch_planning import _dispatch_fg_batch

        flow = resolve_fg_product_flow(
            group.get("assembly_name")
        )

        key = (
            str(group.get("so_no") or "").strip(),
            str(group.get("work_order_no") or "").strip(),
            str(group.get("parent_code") or "").strip(),
        )

        quantity_error = ""
        calculated_qty = None

        try:
            data = _dispatch_fg_batch(
                cur, [dict(group)]
            ).get(key) or {}

            raw_qty = data.get("calculated_fg_qty")

            if raw_qty is not None:
                candidate = int(raw_qty)
                if candidate > 0:
                    calculated_qty = candidate
        except Exception:
            quantity_error = (
                "Calculated FG quantity unavailable; "
                "verify before ledger initialization"
            )

        ppc = str(
            approval.get("ppc_status") or "Pending"
        ).strip()

        qc1 = str(
            approval.get("quality_status") or "Pending"
        ).strip()

        operation_status = str(
            operation.get("operation_status")
            or "Not Started"
        ).strip()

        blockers = []

        if ppc != "Approved":
            blockers.append("PPC not approved")

        if qc1 != "Approved":
            blockers.append("QC1 not approved")

        if operation_status in (
            "Completed", "Approved", "On Hold", "Rejected"
        ):
            blockers.append(
                "Existing Assembly status: " + operation_status
            )

        if calculated_qty is None:
            blockers.append(
                "Confirmed FG quantity not available"
            )

        if balances or movements:
            blockers.append(
                "Quantity ledger already has data; "
                "first-split initialization not applicable"
            )

        cur.execute("""
            SELECT COALESCE(is_dispatched, 0) AS dispatched
            FROM dispatch_planning_approvals
            WHERE job_card_item_id=%s
        """, (item_id,))

        if int(
            (cur.fetchone() or {}).get("dispatched") or 0
        ):
            blockers.append("FG already dispatched")

        family = flow.get("product_family") or "Other"

        destination = (
            "Assembly QC2"
            if family == "Clutch"
            else "Packaging"
        )

        return jsonify(
            success=True,
            read_only=True,
            eligible_for_first_split=(not blockers),
            blockers=blockers,
            item_id=item_id,
            work_order_no=group.get("work_order_no"),
            product_family=family,
            source_department="Assembly",
            next_department=destination,
            calculated_fg_qty=calculated_qty,
            quantity_source="calculated_fg_qty - advisory",
            quantity_error=quantity_error,
            operation_status=operation_status,
            existing_operation_qty=operation.get("operation_qty"),
            ppc_status=ppc,
            qc1_status=qc1,
            ledger_stage_count=len(balances),
            ledger_movement_count=movements
        )

    except ValueError as exc:
        return jsonify(
            success=False, error=str(exc)
        ), 409
    except Exception:
        current_app.logger.exception(
            "FG partial Assembly preview failed"
        )
        return jsonify(
            success=False,
            error="FG partial preview unavailable"
        ), 500
    finally:
        conn.rollback()
        cur.close()
        conn.close()



# NMTG_FGPQ05C_R2_ASSEMBLY_TRANSFER
# Separate API. Disabled by default until safety validation.
# Never invokes legacy whole-stage completion.

@bp.post("/api/dispatch-fg-stage/partial-assembly-transfer")
def fg_partial_assembly_transfer():
    import uuid

    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401

    if not _stage_permission("assembly"):
        return jsonify(success=False, error="Permission denied"), 403

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify(success=False, error="JSON required"), 400

    def require_int(value, name):
        if isinstance(value, bool):
            raise ValueError(name + " must be a whole number")
        raw_value = str(value).strip()
        if not raw_value.isdecimal():
            raise ValueError(name + " must be a whole number")
        n = int(raw_value)
        if not 1 <= n <= 1000000:
            raise ValueError(name + " outside valid range")
        return n

    try:
        item_id = require_int(data.get("item_id"), "Item ID")
        qty = require_int(data.get("qty"), "Transfer Qty")
        request_id = str(data.get("request_id") or "").strip()
        uuid.UUID(request_id)
        if len(request_id) > 64:
            raise ValueError("Invalid request ID")

        confirmed_raw = data.get("confirmed_initial_qty")
        confirmed_qty = (
            require_int(confirmed_raw, "Confirmed initial Qty")
            if confirmed_raw is not None else None
        )
        remark = str(data.get("remark") or "").strip()[:1000]
    except (ValueError, AttributeError, TypeError) as exc:
        return jsonify(
            success=False,
            error="Invalid transfer request: " + str(exc)
        ), 400

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        # Lock canonical FG item before reading balances.
        group = _fg_identity(cur, item_id, lock=True)
        actor = _actor()
        approvals = _approval_row(cur, item_id, lock=True)

        if (
            approvals.get("ppc_status") != "Approved"
            or approvals.get("quality_status") != "Approved"
        ):
            raise ValueError("PPC and QC1 approval required")

        cur.execute("""
            SELECT is_dispatched
            FROM dispatch_planning_approvals
            WHERE job_card_item_id=%s
            FOR UPDATE
        """, (item_id,))
        dispatched = cur.fetchone() or {}

        if int(dispatched.get("is_dispatched") or 0):
            raise ValueError("FG item is already dispatched")

        cur.execute("""
            SELECT department, operation_status, operation_qty
            FROM dispatch_fg_operations
            WHERE job_card_item_id=%s
            FOR UPDATE
        """, (item_id,))
        operations = cur.fetchall() or []
        assembly = next(
            (r for r in operations
             if r["department"] == "Assembly"),
            {}
        )

        assembly_status = str(
            assembly.get("operation_status") or "Not Started"
        )

        if assembly_status not in ("Not Started", "In Progress"):
            raise ValueError(
                "Assembly status prevents partial transfer: "
                + assembly_status
            )

        from routes.dispatch_fg_product_flow import (
            resolve_fg_product_flow
        )

        flow = resolve_fg_product_flow(
            group.get("assembly_name")
        )

        family = flow.get("product_family")
        destination = (
            "Assembly QC2" if family == "Clutch"
            else "Packaging"
        )

        cur.execute("""
            SELECT department, qty_available, qty_hold,
                   qty_rejected, qty_moved_out
            FROM dispatch_fg_stage_qty
            WHERE job_card_item_id=%s
            ORDER BY id FOR UPDATE
        """, (item_id,))
        rows = cur.fetchall() or []

        cur.execute("""
            SELECT id, request_id
            FROM dispatch_fg_qty_movements
            WHERE job_card_item_id=%s
            ORDER BY id FOR UPDATE
        """, (item_id,))
        history = cur.fetchall() or []

        if any(r.get("request_id") == request_id for r in history):
            raise ValueError("Transfer request already recorded")

        sources = [
            r for r in rows
            if r["department"] == "Assembly"
        ]

        first_transfer = not rows and not history

        if first_transfer:
            # Do not bootstrap after downstream work has started.
            downstream = [
                r for r in operations
                if r["department"] != "Assembly"
                and r["operation_status"] != "Not Started"
            ]
            if downstream:
                raise ValueError(
                    "Existing downstream operation needs reconciliation"
                )

            if int(assembly.get("operation_qty") or 0) != 0:
                raise ValueError(
                    "Existing Assembly Qty needs reconciliation"
                )

            from routes.dispatch_planning import _dispatch_fg_batch

            key = (
                str(group.get("so_no") or "").strip(),
                str(group.get("work_order_no") or "").strip(),
                str(group.get("parent_code") or "").strip()
            )
            batch = _dispatch_fg_batch(
                cur, [dict(group)]
            ).get(key) or {}

            plan = require_int(
                batch.get("calculated_fg_qty"),
                "Calculated FG Qty"
            )

            if confirmed_qty != plan:
                raise ValueError(
                    "Confirmed initial Qty must match current FG Qty"
                )

            cur.execute("""
                INSERT INTO dispatch_fg_stage_qty
                    (job_card_item_id, department, qty_available)
                VALUES (%s, 'Assembly', %s)
            """, (item_id, plan))
            available = plan

        else:
            if not history or len(sources) != 1:
                raise ValueError(
                    "Quantity ledger requires reconciliation"
                )

            source = sources[0]

            if (
                int(source["qty_hold"] or 0) > 0
                or int(source["qty_rejected"] or 0) > 0
            ):
                raise ValueError(
                    "Assembly hold/rejected quantity needs review"
                )

            available = int(source["qty_available"] or 0)

        if qty > available:
            raise ValueError(
                "Requested Qty exceeds Assembly available Qty"
            )

        cur.execute("""
            UPDATE dispatch_fg_stage_qty
            SET qty_available=qty_available-%s,
                qty_moved_out=qty_moved_out+%s
            WHERE job_card_item_id=%s
              AND department='Assembly'
              AND qty_available >= %s
        """, (qty, qty, item_id, qty))

        if cur.rowcount != 1:
            raise ValueError(
                "Assembly balance changed. Refresh and retry"
            )

        cur.execute("""
            INSERT INTO dispatch_fg_stage_qty
                (job_card_item_id, department, qty_available)
            VALUES (%s, %s, %s)
            ON DUPLICATE KEY UPDATE
                qty_available=qty_available+
                VALUES(qty_available)
        """, (item_id, destination, qty))

        cur.execute("""
            INSERT INTO dispatch_fg_qty_movements (
                job_card_item_id, from_department,
                to_department, qty_moved, source_type,
                request_id, changed_by_user_id,
                changed_by, remarks
            ) VALUES (
                %s, 'Assembly', %s, %s, 'FG_PARTIAL',
                %s, %s, %s, %s
            )
        """, (
            item_id, destination, qty,
            request_id, session.get("user_id"),
            actor, remark
        ))

        cur.execute("""
            SELECT department, qty_available
            FROM dispatch_fg_stage_qty
            WHERE job_card_item_id=%s
            FOR UPDATE
        """, (item_id,))
        balances = {
            r["department"]: int(r["qty_available"])
            for r in cur.fetchall()
        }

        if balances.get("Assembly") != available - qty:
            raise RuntimeError(
                "Source quantity conservation failed"
            )

        _sync_operation_from_ledger(
            cur, item_id, group, "Assembly",
            actor, remark, None
        )
        conn.commit()

        return jsonify(
            success=True,
            item_id=item_id,
            moved_qty=qty,
            source_department="Assembly",
            next_department=destination,
            source_remaining=available - qty,
            destination_available=balances.get(destination, 0),
            initialized=first_transfer,
            request_id=request_id
        )

    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        conn.rollback()
        current_app.logger.exception(
            "FG Assembly quantity transfer failed"
        )
        return jsonify(
            success=False,
            error="Transfer failed; transaction rolled back"
        ), 500
    finally:
        cur.close()
        conn.close()



# NMTG_FGPQ09_PACKING_PARTIAL_ROUTE_V1
# Quantity routing only. No physical dispatch or Store receipt.

@bp.post("/api/dispatch-fg-stage/partial-packaging-transfer")
def fg_partial_packaging_transfer():
    import uuid

    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401

    if not _stage_permission("packaging"):
        return jsonify(success=False, error="Permission denied"), 403

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(success=False, error="JSON required"), 400

    try:
        raw_id = str(data.get("item_id") or "").strip()
        raw_qty = str(data.get("qty") or "").strip()

        if not raw_id.isdecimal() or not raw_qty.isdecimal():
            raise ValueError("Item ID and quantity must be integers")

        item_id = int(raw_id)
        qty = int(raw_qty)

        if item_id <= 0 or not 1 <= qty <= 1000000:
            raise ValueError("Invalid item ID or quantity")

        route = str(data.get("route") or "").strip()
        if route not in ("Store", "Direct Dispatch", "Wooden Packing"):
            raise ValueError(
                "Select Wooden Box Pack or Store"
            )

        request_id = str(data.get("request_id") or "").strip()
        uuid.UUID(request_id)
        if len(request_id) > 64:
            raise ValueError("Invalid request ID")

        remark = str(data.get("remark") or "").strip()[:1000]
    except (ValueError, TypeError, AttributeError) as exc:
        return jsonify(success=False, error=str(exc)), 400

    # NMTG_PACKING_WOODEN_DEST_V1
    if route == "Store":
        destination = "Store Pending"
    elif route == "Wooden Packing":
        destination = "Wooden Packing"
    else:
        destination = "Direct Dispatch Pending"

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        # Same canonical lock used by the existing FG APIs.
        group = _fg_identity(cur, item_id, lock=True)
        actor = _actor()

        from routes.dispatch_fg_product_flow import (
            resolve_fg_product_flow
        )

        family = resolve_fg_product_flow(
            group.get("assembly_name")
        ).get("product_family")

        # Clutch requires quantity-wise QC2 and different routing.
        # Do not bypass that process through this endpoint.
        # NMTG_CLUTCH_PACKING_PARTIAL_OK_V1
        # Clutch quantity reaches Packaging only through the
        # QC2 partial transfer, so it has already passed QC2.

        cur.execute("""
            SELECT ppc_status, quality_status,
                   packaging_status, sales_status,
                   COALESCE(is_dispatched,0) AS dispatched
            FROM dispatch_planning_approvals
            WHERE job_card_item_id=%s
            FOR UPDATE
        """, (item_id,))
        approval = cur.fetchone() or {}

        if (
            approval.get("ppc_status") != "Approved"
            or approval.get("quality_status") != "Approved"
        ):
            raise ValueError("PPC and QC1 approval required")

        if int(approval.get("dispatched") or 0):
            raise ValueError("FG already physically dispatched")

        if approval.get("packaging_status") in (
            "Approved", "On Hold", "Rejected"
        ):
            raise ValueError(
                "Legacy Packaging decision requires reconciliation"
            )

        if approval.get("sales_status") == "Done":
            raise ValueError(
                "Existing Billing state requires reconciliation"
            )

        cur.execute("""
            SELECT department, operation_status
            FROM dispatch_fg_operations
            WHERE job_card_item_id=%s
            FOR UPDATE
        """, (item_id,))
        operations = cur.fetchall() or []

        packing = next(
            (r for r in operations
             if r["department"] == "Packaging"),
            {}
        )

        if packing.get("operation_status") in (
            "Completed", "Approved", "On Hold", "Rejected"
        ):
            raise ValueError(
                "Legacy Packaging operation already finalized"
            )

        # Do not mix a whole-WO legacy route with split routes.
        cur.execute("""
            SELECT movement_route, store_received_at
            FROM dispatch_fg_movement
            WHERE job_card_item_id=%s
            FOR UPDATE
        """, (item_id,))
        legacy_route = cur.fetchone() or {}

        if (
            legacy_route.get("movement_route")
                not in (None, "", "Undecided")
            or legacy_route.get("store_received_at") is not None
        ):
            raise ValueError(
                "Existing FG movement route needs reconciliation"
            )

        cur.execute("""
            SELECT id, department, qty_available,
                   qty_hold, qty_rejected, qty_moved_out
            FROM dispatch_fg_stage_qty
            WHERE job_card_item_id=%s
            ORDER BY id
            FOR UPDATE
        """, (item_id,))
        rows = cur.fetchall() or []

        source_rows = [
            r for r in rows
            if r["department"] == "Packaging"
        ]

        if len(source_rows) != 1:
            raise ValueError(
                "Packing balance missing or ambiguous"
            )

        source_row = source_rows[0]

        if (
            int(source_row["qty_hold"] or 0) != 0
            or int(source_row["qty_rejected"] or 0) != 0
        ):
            raise ValueError(
                "Packing hold/rejected quantity requires review"
            )

        available = int(source_row["qty_available"] or 0)

        if qty > available:
            raise ValueError(
                "Quantity exceeds available Box Packing balance"
            )

        cur.execute("""
            SELECT id
            FROM dispatch_fg_qty_movements
            WHERE job_card_item_id=%s
            LIMIT 1
        """, (item_id,))
        if not cur.fetchone():
            raise ValueError(
                "Packing balance has no movement history"
            )

        cur.execute("""
            SELECT id
            FROM dispatch_fg_qty_movements
            WHERE request_id=%s
            LIMIT 1
        """, (request_id,))
        if cur.fetchone():
            raise ValueError("Duplicate transfer request")

        cur.execute("""
            UPDATE dispatch_fg_stage_qty
            SET qty_available=qty_available-%s,
                qty_moved_out=qty_moved_out+%s
            WHERE job_card_item_id=%s
              AND department='Packaging'
              AND qty_available >= %s
        """, (qty, qty, item_id, qty))

        if cur.rowcount != 1:
            raise ValueError(
                "Packing balance changed; refresh and retry"
            )

        cur.execute("""
            INSERT INTO dispatch_fg_stage_qty
                (job_card_item_id, department, qty_available)
            VALUES (%s, %s, %s)
            ON DUPLICATE KEY UPDATE
                qty_available=qty_available+
                VALUES(qty_available)
        """, (item_id, destination, qty))

        cur.execute("""
            INSERT INTO dispatch_fg_qty_movements (
                job_card_item_id, from_department,
                to_department, qty_moved, movement_route,
                source_type, request_id,
                changed_by_user_id, changed_by, remarks
            ) VALUES (
                %s, 'Packaging', %s, %s, %s,
                'FG_PACKING_ROUTE', %s, %s, %s, %s
            )
        """, (
            item_id, destination, qty, route,
            request_id, session.get("user_id"),
            actor, remark
        ))

        cur.execute("""
            SELECT department, qty_available
            FROM dispatch_fg_stage_qty
            WHERE job_card_item_id=%s
            FOR UPDATE
        """, (item_id,))
        balances = {
            r["department"]: int(r["qty_available"])
            for r in cur.fetchall()
        }

        remaining = available - qty

        if balances.get("Packaging") != remaining:
            raise RuntimeError(
                "Packing quantity conservation failed"
            )

        if balances.get(destination, 0) < qty:
            raise RuntimeError(
                "Destination quantity conservation failed"
            )

        _sync_operation_from_ledger(
            cur, item_id, group, "Packaging",
            actor, remark, None
        )
        conn.commit()

        return jsonify(
            success=True,
            item_id=item_id,
            route=route,
            moved_qty=qty,
            source_department="Packaging",
            destination_department=destination,
            source_remaining=remaining,
            destination_available=balances[destination],
            physically_dispatched=False,
            store_received=False,
            request_id=request_id
        )

    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        conn.rollback()
        current_app.logger.exception(
            "FG partial Packing route failed"
        )
        return jsonify(
            success=False,
            error="Packing transfer failed; transaction rolled back"
        ), 500
    finally:
        cur.close()
        conn.close()



# NMTG_FGPQ12_STORE_PARTIAL_RECEIPT
# Receipt of Store Pending quantity only.
# Does not update legacy whole-WO Store approval or dispatch.

@bp.post("/api/dispatch-fg-stage/partial-store-receipt")
def fg_partial_store_receipt():
    import uuid

    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401

    if not _stage_permission("store"):
        return jsonify(success=False, error="Permission denied"), 403

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(success=False, error="JSON required"), 400

    try:
        raw_id = str(data.get("item_id") or "").strip()
        raw_qty = str(data.get("qty") or "").strip()

        if not raw_id.isdecimal() or not raw_qty.isdecimal():
            raise ValueError("Item ID and Qty must be integers")

        item_id = int(raw_id)
        qty = int(raw_qty)

        if item_id <= 0 or not 1 <= qty <= 1000000:
            raise ValueError("Invalid Item ID or Qty")

        request_id = str(data.get("request_id") or "").strip()
        uuid.UUID(request_id)

        if len(request_id) > 64:
            raise ValueError("Invalid request ID")

        remark = str(data.get("remark") or "").strip()[:1000]

    except (ValueError, TypeError, AttributeError) as exc:
        return jsonify(success=False, error=str(exc)), 400

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        group = _fg_identity(cur, item_id, lock=True)
        actor = _actor()

        cur.execute("""
            SELECT ppc_status, quality_status,
                   store_status, is_dispatched
            FROM dispatch_planning_approvals
            WHERE job_card_item_id=%s
            FOR UPDATE
        """, (item_id,))

        approvals = cur.fetchone() or {}

        if (
            approvals.get("ppc_status") != "Approved"
            or approvals.get("quality_status") != "Approved"
        ):
            raise ValueError("PPC and QC1 approvals required")

        if int(approvals.get("is_dispatched") or 0):
            raise ValueError("FG already dispatched")

        if approvals.get("store_status") in (
            "Approved", "On Hold", "Rejected"
        ):
            raise ValueError(
                "Legacy Store decision requires reconciliation"
            )

        # Do not mix quantity receipt with a legacy Store receipt.
        cur.execute("""
            SELECT movement_route, store_received_at
            FROM dispatch_fg_movement
            WHERE job_card_item_id=%s
            FOR UPDATE
        """, (item_id,))
        legacy = cur.fetchone() or {}

        if legacy.get("store_received_at") is not None:
            raise ValueError(
                "Legacy Store receipt already exists"
            )

        _ensure_store_pending(
            cur, item_id, actor, session.get("user_id")
        )

        cur.execute("""
            SELECT id, department, qty_available,
                   qty_hold, qty_rejected, qty_moved_out
            FROM dispatch_fg_stage_qty
            WHERE job_card_item_id=%s
            ORDER BY id FOR UPDATE
        """, (item_id,))
        rows = cur.fetchall() or []

        pending = next(
            (r for r in rows
             if r["department"] == "Store Pending"),
            None
        )

        if pending is None:
            raise ValueError("No Store Pending quantity")

        if (
            int(pending["qty_hold"] or 0) != 0
            or int(pending["qty_rejected"] or 0) != 0
        ):
            raise ValueError(
                "Store hold/rejected quantity requires review"
            )

        available = int(pending["qty_available"] or 0)

        if qty > available:
            raise ValueError(
                "Received Qty exceeds pending Store Qty"
            )

        cur.execute("""
            SELECT id
            FROM dispatch_fg_qty_movements
            WHERE request_id=%s
            LIMIT 1
        """, (request_id,))
        if cur.fetchone():
            raise ValueError("Duplicate receipt request")

        # Require an actual prior Packing-to-Store movement.
        cur.execute("""
            SELECT COALESCE(SUM(qty_moved),0) AS sent
            FROM dispatch_fg_qty_movements
            WHERE job_card_item_id=%s
              AND from_department='Packaging'
              AND to_department='Store Pending'
              AND movement_route='Store'
        """, (item_id,))
        sent = int((cur.fetchone() or {}).get("sent") or 0)

        if sent < available or sent <= 0:
            raise ValueError(
                "Store Pending ledger requires reconciliation"
            )

        cur.execute("""
            UPDATE dispatch_fg_stage_qty
            SET qty_available=qty_available-%s,
                qty_moved_out=qty_moved_out+%s
            WHERE job_card_item_id=%s
              AND department='Store Pending'
              AND qty_available >= %s
        """, (qty, qty, item_id, qty))

        if cur.rowcount != 1:
            raise ValueError(
                "Store balance changed; refresh and retry"
            )

        cur.execute("""
            INSERT INTO dispatch_fg_stage_qty
                (job_card_item_id, department, qty_available)
            VALUES (%s, 'Store Received', %s)
            ON DUPLICATE KEY UPDATE
                qty_available=qty_available+
                VALUES(qty_available)
        """, (item_id, qty))

        cur.execute("""
            INSERT INTO dispatch_fg_qty_movements (
                job_card_item_id, from_department,
                to_department, qty_moved, movement_route,
                source_type, request_id, changed_by_user_id,
                changed_by, remarks
            ) VALUES (
                %s, 'Store Pending', 'Store Received',
                %s, 'Store', 'FG_STORE_RECEIPT',
                %s, %s, %s, %s
            )
        """, (
            item_id, qty, request_id,
            session.get("user_id"), actor, remark
        ))

        cur.execute("""
            SELECT department, qty_available
            FROM dispatch_fg_stage_qty
            WHERE job_card_item_id=%s FOR UPDATE
        """, (item_id,))
        balances = {
            r["department"]: int(r["qty_available"])
            for r in cur.fetchall()
        }

        if balances.get("Store Pending") != available - qty:
            raise RuntimeError("Store quantity conservation failed")

        if balances.get("Store Received", 0) < qty:
            raise RuntimeError("Store receipt verification failed")

        # NMTG_STORE_LEGACY_FLAG_ON_FULL_V1
        if int(balances.get("Store Pending", 0) or 0) == 0:
            cur.execute(
                "UPDATE dispatch_fg_movement "
                "SET store_received_by=%s, store_received_at=NOW() "
                "WHERE job_card_item_id=%s "
                "AND store_received_at IS NULL",
                (actor, item_id)
            )
            _write_event(
                cur, item_id, group, "Stage Next", "Store",
                "Not Received", "Received", actor, remark
            )
            approve_fg_department(cur, item_id, "Store", actor)
            # NMTG_STORE_LEDGER_RETIRE_ON_FULL_V1
            _revert_store_ledger(cur, item_id, False)

        conn.commit()

        return jsonify(
            success=True,
            item_id=item_id,
            received_qty=qty,
            pending_qty=balances["Store Pending"],
            total_store_received=balances["Store Received"],
            direct_dispatch_unchanged=True,
            request_id=request_id
        )

    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        conn.rollback()
        current_app.logger.exception(
            "FG Store partial receipt failed"
        )
        return jsonify(
            success=False,
            error="Store receipt failed; transaction rolled back"
        ), 500
    finally:
        cur.close()
        conn.close()



# NMTG_FGPQ13_QC2_PARTIAL
# Clutch quantity move from Assembly QC2 to Box Packing.
@bp.post("/api/dispatch-fg-stage/partial-qc2-transfer")
def fg_partial_qc2_transfer():
    import uuid
    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401
    if not _stage_permission("assembly_qc"):
        return jsonify(success=False, error="Permission denied"), 403
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(success=False, error="JSON required"), 400
    try:
        raw_id = str(data.get("item_id") or "").strip()
        raw_qty = str(data.get("qty") or "").strip()
        if not raw_id.isdecimal() or not raw_qty.isdecimal():
            raise ValueError("Item ID and quantity must be integers")
        item_id = int(raw_id)
        qty = int(raw_qty)
        if item_id <= 0 or not 1 <= qty <= 1000000:
            raise ValueError("Invalid item ID or quantity")
        request_id = str(data.get("request_id") or "").strip()
        uuid.UUID(request_id)
        if len(request_id) > 64:
            raise ValueError("Invalid request ID")
        remark = str(data.get("remark") or "").strip()[:1000]
    except (ValueError, TypeError, AttributeError) as exc:
        return jsonify(success=False, error=str(exc)), 400
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        group = _fg_identity(cur, item_id, lock=True)
        actor = _actor()
        cur.execute(
            "SELECT COALESCE(is_dispatched,0) AS dispatched "
            "FROM dispatch_planning_approvals "
            "WHERE job_card_item_id=%s FOR UPDATE",
            (item_id,)
        )
        if int((cur.fetchone() or {}).get("dispatched") or 0):
            raise ValueError("FG already physically dispatched")
        cur.execute(
            "SELECT id FROM dispatch_fg_qty_movements "
            "WHERE request_id=%s LIMIT 1",
            (request_id,)
        )
        if cur.fetchone():
            raise ValueError("Duplicate transfer request")
        cur.execute(
            "SELECT department, qty_available, qty_hold, qty_rejected "
            "FROM dispatch_fg_stage_qty "
            "WHERE job_card_item_id=%s ORDER BY id FOR UPDATE",
            (item_id,)
        )
        rows = cur.fetchall() or []
        sources = [r for r in rows if r["department"] == "Assembly QC2"]
        if len(sources) != 1:
            raise ValueError("QC2 balance missing or ambiguous")
        source = sources[0]
        if (int(source["qty_hold"] or 0) > 0
                or int(source["qty_rejected"] or 0) > 0):
            raise ValueError("QC2 hold or rejected quantity needs review")
        available = int(source["qty_available"] or 0)
        if qty > available:
            raise ValueError("Quantity exceeds available QC2 balance")
        cur.execute(
            "UPDATE dispatch_fg_stage_qty "
            "SET qty_available=qty_available-%s, "
            "qty_moved_out=qty_moved_out+%s "
            "WHERE job_card_item_id=%s "
            "AND department=%s AND qty_available >= %s",
            (qty, qty, item_id, "Assembly QC2", qty)
        )
        if cur.rowcount != 1:
            raise ValueError("QC2 balance changed; refresh and retry")
        cur.execute(
            "INSERT INTO dispatch_fg_stage_qty "
            "(job_card_item_id, department, qty_available) "
            "VALUES (%s, %s, %s) "
            "ON DUPLICATE KEY UPDATE "
            "qty_available=qty_available+VALUES(qty_available)",
            (item_id, "Packaging", qty)
        )
        cur.execute(
            "INSERT INTO dispatch_fg_qty_movements "
            "(job_card_item_id, from_department, to_department, "
            "qty_moved, source_type, request_id, "
            "changed_by_user_id, changed_by, remarks) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (item_id, "Assembly QC2", "Packaging", qty,
             "FG_QC2_PARTIAL", request_id,
             session.get("user_id"), actor, remark)
        )
        _write_event(
            cur, item_id, group, "Partial Transfer", "Assembly QC2",
            str(available), str(available - qty), actor, remark
        )
        _sync_operation_from_ledger(
            cur, item_id, group, "Assembly QC2",
            actor, remark, "Approved"
        )
        conn.commit()
        return jsonify(
            success=True, item_id=item_id, moved_qty=qty,
            source_department="Assembly QC2",
            next_department="Packaging",
            source_remaining=available - qty,
            request_id=request_id
        )
    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        conn.rollback()
        current_app.logger.exception("FG QC2 partial transfer failed")
        return jsonify(
            success=False,
            error="QC2 transfer failed; transaction rolled back"
        ), 500
    finally:
        cur.close()
        conn.close()


# NMTG_LEDGER_OPERATION_SYNC_V1
# One rule: whenever quantity moves, the department operation is
# rewritten from the ledger, so both sources always agree.
def _sync_operation_from_ledger(cur, item_id, group, department,
                                actor, remark, status_override=None):
    cur.execute(
        "SELECT COALESCE(qty_available,0) AS avail, "
        "COALESCE(qty_hold,0) AS hold, "
        "COALESCE(qty_rejected,0) AS rej, "
        "COALESCE(qty_moved_out,0) AS moved_qty "
        "FROM dispatch_fg_stage_qty "
        "WHERE job_card_item_id=%s AND department=%s",
        (item_id, department)
    )
    row = cur.fetchone()
    if not row:
        return None
    moved = int(row["moved_qty"] or 0)
    left = int(row["avail"] or 0)
    if moved <= 0:
        return None
    status = status_override or ("Completed" if left == 0 else "In Progress")
    old = _operation_status(cur, item_id, department, lock=True)
    if old is None:
        cur.execute(
            "INSERT INTO dispatch_fg_operations "
            "(job_card_item_id, department, operation_status, "
            "operation_qty, so_no, work_order_no, parent_code, "
            "assembly_name, started_by, started_at, "
            "completed_by, completed_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,NOW(),%s,NOW())",
            (item_id, department, status, moved,
             group["so_no"], group["work_order_no"],
             group["parent_code"], group["assembly_name"],
             actor, actor)
        )
        old = "Not Started"
    else:
        cur.execute(
            "UPDATE dispatch_fg_operations "
            "SET operation_status=%s, operation_qty=%s, "
            "started_by=COALESCE(NULLIF(TRIM(started_by),\x27\x27),%s), "
            "started_at=COALESCE(started_at, NOW()), "
            "completed_by=%s, completed_at=NOW() "
            "WHERE job_card_item_id=%s AND department=%s",
            (status, moved, actor, actor, item_id, department)
        )
    if old != status:
        _write_event(
            cur, item_id, group, "Stage Next", department,
            str(old), status, actor, remark
        )
    return status
