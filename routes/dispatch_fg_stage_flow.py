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


def _revert_approval_reason(department, status, author, note):
    status = str(status or "Pending").strip()
    author = str(author or "").strip()
    note = str(note or "").strip()
    if (status == "Pending" and not author and not note) or (
        status == "Approved" and author.startswith(AUTO_AUTHOR_PREFIX) and not note
    ):
        return ""
    return (department + " approval was recorded manually"
            + ((" by " + author) if author else "")
            + ". Change that approval first, then revert this stage.")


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

    reason = _revert_approval_reason(department, row.get("s"), row.get("a"), row.get("n"))
    if reason:
        raise ValueError(reason)
    if (row.get("s") or "Pending").strip() == "Pending":
        return False
    cur.execute(
        "UPDATE dispatch_planning_approvals "
        "SET " + status_f + "='Pending', "
        + author_f + "=NULL, "
        + time_f + "=NULL "
        "WHERE job_card_item_id=%s",
        (item_id,)
    )
    return True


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
                group["so_no"] or "", group["work_order_no"],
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



# NMTG_ASSEMBLY_AUTO_PLAN_LOCAL_V1
# Internal quantity-wise reconciliation planner.
# No database writes, QC approvals or OEE entries.

def _nmtg_assembly_auto_plan_v1(cur, group, assembly_qty):
    from decimal import Decimal

    qty = int(assembly_qty)
    if qty <= 0:
        raise ValueError("Assembly quantity must be positive")

    wo = str(group.get("work_order_no") or "").strip()
    fg = str(group.get("parent_code") or "").strip()

    if not wo or not fg:
        raise ValueError("WO and FG identification required")

    cur.execute("""
        SELECT child_code, quantity, uom
        FROM bom_links
        WHERE parent_code=%s
          AND make_buy='A'
          AND COALESCE(is_alternate,0)=0
        ORDER BY id
    """, (fg,))

    bom_rows = cur.fetchall() or []
    requirements = {}

    for row in bom_rows:
        code = str(row.get("child_code") or "").strip().upper()
        ratio = Decimal(str(row.get("quantity") or 0))
        uom = str(row.get("uom") or "").strip().lower()

        if not code or ratio <= 0:
            raise ValueError("Invalid assembled SFG BOM entry")

        if uom not in ("nos.", "nos", "no.", "no"):
            raise ValueError(
                "SFG quantity unit requires review: " + code
            )

        requirements[code] = (
            requirements.get(code, Decimal(0)) + ratio
        )

    if not requirements:
        raise ValueError("No assembled SFG BOM components found")

    cur.execute("""
        SELECT
            jc.job_card_no,
            jc.child_code,
            ji.id AS component_item_id,
            ji.job_card_qty,
            ji.wip_status
        FROM job_cards jc
        JOIN job_card_items ji
          ON ji.job_card_no COLLATE utf8mb4_unicode_ci
           = jc.job_card_no COLLATE utf8mb4_unicode_ci
        WHERE jc.work_order_no=%s
          AND jc.parent_code=%s
          AND COALESCE(ji.is_deleted,0)=0
        ORDER BY ji.id
    """, (wo, fg))

    candidates = {}
    for row in cur.fetchall() or []:
        code = str(row.get("child_code") or "").strip().upper()
        if code in requirements:
            candidates.setdefault(code, []).append(row)

    result = {
        "work_order_no": wo,
        "parent_code": fg,
        "assembly_qty": qty,
        "components": [],
        "total_required_sfg_qty": 0,
        "read_only": True,
    }

    for code, ratio in requirements.items():
        exact = ratio * qty

        if exact != exact.to_integral_value():
            raise ValueError(
                "Non-integer SFG requirement: " + code
            )

        required = int(exact)
        outstanding = required
        allocations = []

        if not candidates.get(code):
            raise ValueError(
                "No linked Job Card for assembled SFG " + code
            )

        for candidate in candidates[code]:
            jc = str(candidate["job_card_no"])
            item_id = int(candidate["component_item_id"])

            cur.execute("""
                SELECT process_name, is_completed
                FROM job_card_process_days
                WHERE job_card_no=%s
                ORDER BY id
            """, (jc,))

            route = cur.fetchall() or []
            names = [
                str(r["process_name"] or "").strip()
                for r in route
            ]

            qc_positions = [
                i for i, name in enumerate(names)
                if name.casefold() == "quality check"
            ]

            if len(qc_positions) != 1:
                raise ValueError(
                    "Missing/ambiguous QC route for JC " + jc
                )

            qc_index = qc_positions[0]

            cur.execute("""
                SELECT process_name,
                       qty_available, qty_hold, qty_rejected
                FROM job_card_stage_qty
                WHERE job_card_item_id=%s
            """, (item_id,))

            balances = cur.fetchall() or []
            indexed = {
                name.casefold(): i
                for i, name in enumerate(names)
            }

            available_sources = []

            for balance in balances:
                process = str(
                    balance["process_name"] or ""
                ).strip()

                available = int(
                    balance.get("qty_available") or 0
                )

                if available <= 0:
                    continue

                index = indexed.get(process.casefold())

                if index is None:
                    raise ValueError(
                        "Unrecognized stage stock for JC " + jc
                    )

                if index < qc_index and (
                    int(balance.get("qty_hold") or 0) > 0
                    or int(balance.get("qty_rejected") or 0) > 0
                ):
                    raise ValueError(
                        "Held/rejected stock requires review: " + jc
                    )

                available_sources.append(
                    (index, available)
                )

            # Use the most advanced available stock first.
            available_sources.sort(reverse=True)

            for index, available in available_sources:
                if outstanding <= 0:
                    break

                take = min(outstanding, available)

                # Include all stages required before FG use.
                path = names[index:]

                allocations.append({
                    "job_card_no": jc,
                    "component_item_id": item_id,
                    "source_stage": names[index],
                    "qty": take,
                    "proposed_route": path,
                })

                outstanding -= take

            if outstanding == 0:
                break

        if outstanding:
            raise ValueError(
                code + ": insufficient recorded stage stock. "
                + "Required=" + str(required)
                + ", short=" + str(outstanding)
            )

        result["components"].append({
            "child_code": code,
            "bom_ratio": str(ratio),
            "required_qty": required,
            "allocations": allocations,
        })

        result["total_required_sfg_qty"] += required

    return result



def _next_assembly(cur, item_id, group, actor, remark, payload, *, allow_pending_upstream=False):
    approval = _approval_row(cur, item_id, lock=True)
    if allow_pending_upstream:
        sfg, qc1 = _combined_packing_upstream(approval)
        if approval.get("assembly_status") in ("On Hold", "Rejected") or _operation_status(
            cur, item_id, "Assembly", lock=True
        ) in ("On Hold", "Rejected"):
            raise ValueError("Existing Assembly decision requires reconciliation")
        return _record_assembly_completion(cur, item_id, group, actor, remark, _require_qty(payload),
                                           auto_approve="Pending" not in (sfg, qc1))

    blockers = []
    ppc = str(approval.get("ppc_status") or "Pending").strip()
    quality = str(approval.get("quality_status") or "Pending").strip()
    if ppc != "Approved":
        blockers.append("PPC: " + ppc)
    if quality != "Approved":
        blockers.append("Quality: " + quality)
    qty = _require_qty(payload)

    if blockers:
        raise ValueError(
            "Assembly cannot proceed until PPC and Quality are "
            "Approved. Current status: " + "; ".join(blockers)
        )

    return _record_assembly_completion(cur, item_id, group, actor, remark, qty)


def _record_assembly_completion(cur, item_id, group, actor, remark, qty, *, auto_approve=True):
    warning = _planned_qty_warning(cur, group, qty)

    _complete_operation(
        cur, item_id, group, "Assembly", actor, remark, qty
    )
    auto = auto_approve and approve_fg_department(cur, item_id, "Assembly", actor)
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
                group["so_no"] or "", group["work_order_no"],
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


def _next_packaging(cur, item_id, group, actor, remark, payload, *, auto_approve=True):
    if _operation_status(
        cur, item_id, "Assembly", lock=True
    ) != "Completed":
        raise ValueError("Assembly must be completed first")

    movement = _movement_row(cur, item_id, lock=True)
    if movement.get("store_received_at"):
        raise ValueError(
            "Store receipt already recorded; Box Packing cannot be updated"
        )

    qty = _require_qty(payload)
    return _record_packaging_completion(cur, item_id, group, actor, remark, qty, auto_approve=auto_approve)


def _record_packaging_completion(cur, item_id, group, actor, remark, qty, *, auto_approve=True):
    warning = _planned_qty_warning(cur, group, qty)
    _complete_operation(cur, item_id, group, "Packaging", actor, remark, qty)
    auto = auto_approve and approve_fg_department(cur, item_id, "Packaging", actor)
    return ("Completed" + (" & Approved" if auto else ""), warning)


def _complete_tracked_packaging(cur, item_id, group, actor, remark, payload, stage, *, allow_pending_upstream=False):
    from routes.dispatch_fg_product_flow import resolve_fg_product_flow

    family = resolve_fg_product_flow(group.get("assembly_name"))["product_family"]
    if family == "Clutch" and stage == "assembly_pack":
        raise ValueError("Freewheel Clutch uses separate Assembly, Quality Check 2 and Box Packing stages")

    approvals = _approval_row(cur, item_id, lock=True)
    if stage == "packaging":
        if allow_pending_upstream:
            _combined_packing_upstream(approvals)
        elif any(approvals.get(field) != "Approved" for field in ("ppc_status", "quality_status")):
            raise ValueError("PPC and QC1 approval required")
    if approvals.get("packaging_status") in ("On Hold", "Rejected"):
        raise ValueError("Existing Packaging decision requires reconciliation")
    assembly_status = _operation_status(cur, item_id, "Assembly", lock=True)
    if _operation_status(cur, item_id, "Packaging", lock=True) in ("Approved", "On Hold", "Rejected"):
        raise ValueError("Existing Packaging operation requires reconciliation")
    if _movement_row(cur, item_id, lock=True).get("store_received_at"):
        raise ValueError("Existing Store receipt needs reconciliation")

    cur.execute("""
        SELECT department, qty_available, qty_hold, qty_rejected, qty_moved_out
        FROM dispatch_fg_stage_qty
        WHERE job_card_item_id=%s
          AND department IN ('Assembly', 'Assembly QC2', 'Packaging')
        ORDER BY id FOR UPDATE
    """, (item_id,))
    rows = cur.fetchall()
    packing = [row for row in rows if row["department"] == "Packaging"]
    if len(packing) != 1:
        raise ValueError("Packing balance missing or ambiguous")
    if any(row["qty_hold"] or row["qty_rejected"] for row in rows):
        raise ValueError("Upstream or Box Packing hold/rejected quantity requires review")
    if any(row["qty_available"] for row in rows if row["department"] != "Packaging"):
        raise ValueError("Finish transferring the upstream quantity to Box Packing first")

    packing = packing[0]
    qty = _require_qty(payload)
    moved = packing["qty_moved_out"]
    if qty != packing["qty_available"] + moved:
        raise ValueError("Quantity must match the total Box Packing balance, including previously transferred stock")

    source, source_type = (
        ("Assembly QC2", "FG_QC2_PARTIAL") if family == "Clutch" else ("Assembly", "FG_PARTIAL")
    )
    cur.execute("""
        SELECT COALESCE(SUM(CASE
                   WHEN to_department='Packaging' AND from_department=%s AND source_type=%s THEN qty_moved
                   WHEN from_department='Packaging' AND to_department=%s
                        AND source_type='FG_STAGE_REVERSAL' THEN -qty_moved END), 0) AS inbound,
               COALESCE(SUM(CASE
                   WHEN from_department='Packaging' AND source_type<>'FG_STAGE_REVERSAL' THEN qty_moved
                   WHEN to_department='Packaging' AND source_type='FG_STAGE_REVERSAL' THEN -qty_moved END), 0) AS outbound,
               SUM(source_type='FG_STAGE_REVERSAL') AS reversals,
               SUM(source_type NOT IN ('FG_PACKING_ROUTE', 'FG_STORE_RECEIPT', 'FG_STAGE_REVERSAL')) AS other_movements
        FROM dispatch_fg_qty_movements
        WHERE job_card_item_id=%s
    """, (source, source_type, source, item_id))
    history = cur.fetchone()
    inbound = history["inbound"]
    restored_batch = not inbound and history["reversals"] and not history["other_movements"] and len(rows) == 1
    if restored_batch and assembly_status == "Completed":
        cur.execute("""
            SELECT operation_qty FROM dispatch_fg_operations
            WHERE job_card_item_id=%s AND department='Assembly'
        """, (item_id,))
        inbound = (cur.fetchone() or {}).get("operation_qty")
    restore_assembly = (stage == "assembly_pack" and restored_batch and assembly_status == "Not Started"
                        and moved == 0 and approvals.get("assembly_status") not in ("On Hold", "Rejected"))
    if assembly_status != "Completed" and not restore_assembly:
        raise ValueError("Assembly must be completed first")
    if (not restore_assembly and inbound != qty) or history["outbound"] != moved:
        raise ValueError("Box Packing balance does not match recorded physical transfers")

    auto_approve = stage != "assembly_pack" or bool(approvals)
    if restore_assembly:
        _, assembly_warning = _record_assembly_completion(
            cur, item_id, group, actor, remark, qty, auto_approve=auto_approve
        )
    else:
        assembly_warning = ""
    status, packing_warning = _record_packaging_completion(
        cur, item_id, group, actor, remark, qty, auto_approve=auto_approve
    )
    return status, "; ".join(warning for warning in (assembly_warning, packing_warning) if warning)


# NMTG_DEV09F_WOODEN_PACKING_V1
# Separate Clutch Wooden Packing operation.
# Final Clutch dispatch remains protected by DEV-09B.

def _next_wooden_packing(
    cur, item_id, group, actor, remark, payload, *, allow_pending_upstream=False
):
    from routes.dispatch_fg_product_flow import (
        require_clutch_qc2_for_packaging,
        resolve_fg_product_flow,
    )

    assembly = group.get("assembly_name")
    require_clutch_qc2_for_packaging(cur, item_id, assembly)

    # NMTG_WOODEN_PARTIAL_COMPLETE_V1
    # A quantity-tracked record may complete Wooden Packing for the stock that
    # has physically arrived, even while Box Packing still holds quantity.
    # Untracked records keep the original all-or-nothing rule.
    cur.execute(
        "SELECT 1 FROM dispatch_fg_stage_qty "
        "WHERE job_card_item_id=%s LIMIT 1",
        (item_id,)
    )
    _wooden_tracked = cur.fetchone() is not None

    if not _wooden_tracked and _operation_status(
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

    cur.execute("""
        SELECT department, qty_available, qty_hold, qty_rejected, qty_moved_out
        FROM dispatch_fg_stage_qty WHERE job_card_item_id=%s
        ORDER BY id FOR UPDATE
    """, (item_id,))
    balances = cur.fetchall()
    if balances:
        _verify_tracked_wooden_packing(cur, item_id, balances, qty, box_qty,
                                       allow_pending_upstream=allow_pending_upstream)
    else:
        family = resolve_fg_product_flow(assembly)["product_family"]
        movement = _movement_row(cur, item_id, lock=True)
        legacy_route = _route_of(movement)
        legacy_wooden = legacy_route == "Wooden Packing" or (
            legacy_route == "Store" and bool(movement.get("store_received_at"))
        )
        if legacy_route == "Store" and not legacy_wooden:
            raise ValueError("Record the Store receipt before Wooden Box Pack")
        if not legacy_wooden and family != "Clutch" and _operation_status(cur, item_id, "Wooden Packing", lock=True) != "In Progress":
            raise ValueError("Wooden Packing is unavailable for this product family")
        cur.execute("""
            SELECT 1 FROM dispatch_fg_qty_movements WHERE job_card_item_id=%s LIMIT 1
        """, (item_id,))
        if cur.fetchone():
            raise ValueError("FG movement history requires verified Wooden Packing stock")

    if not balances and (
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


def wooden_dispatch_handoff_recorded(cur, item_id):
    cur.execute("""
        SELECT event_type FROM dispatch_fg_event_history
        WHERE job_card_item_id=%s AND department='Wooden Packing'
          AND event_type IN ('Stage Next', 'Stage Revert', 'Dispatch Handoff')
        ORDER BY id DESC LIMIT 1
    """, (item_id,))
    return (cur.fetchone() or {}).get("event_type") == "Dispatch Handoff"


def _verify_wooden_handoff_quantity(cur, item_id):
    _combined_packing_upstream(_approval_row(cur, item_id, lock=True))
    cur.execute("""
        SELECT department, operation_status, operation_qty FROM dispatch_fg_operations
        WHERE job_card_item_id=%s AND department IN ('Assembly','Packaging','Wooden Packing')
        FOR UPDATE
    """, (item_id,))
    operations = {row["department"]: row for row in cur.fetchall()}
    for department in ("Assembly", "Packaging", "Wooden Packing"):
        operation = operations.get(department, {})
        if operation.get("operation_status") != "Completed" or not (operation.get("operation_qty") or 0) > 0:
            raise ValueError(f"Verify the completed {department} operation and its actual quantity")

    assembled = operations["Assembly"]["operation_qty"]
    packed = operations["Packaging"]["operation_qty"]
    wooden = operations["Wooden Packing"]["operation_qty"]
    if assembled != packed or wooden > packed:
        raise ValueError("Assembly, Box Packing and Wooden Box Pack quantities require reconciliation")

    cur.execute("""
        SELECT department, qty_available, qty_hold, qty_rejected, qty_moved_out
        FROM dispatch_fg_stage_qty WHERE job_card_item_id=%s ORDER BY id FOR UPDATE
    """, (item_id,))
    balances = cur.fetchall()
    if balances:
        _verify_tracked_wooden_packing(cur, item_id, balances, wooden, packed, allow_pending_upstream=True)
    else:
        movement = _movement_row(cur, item_id, lock=True)
        route = _route_of(movement)
        if wooden != packed or not (route == "Wooden Packing" or
                                    (route == "Store" and movement.get("store_received_at"))):
            raise ValueError("Wooden Box Pack has no verified available quantity on the recorded route")


@bp.post("/api/dispatch-fg-stage/wooden-dispatch-handoff")
def wooden_dispatch_handoff(*, traceability=False):
    from routes.dispatch_fg_gate import fg_dispatch_blocking_reasons
    from routes.dispatch_so_billing import billing_complete, billing_for_fg

    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401
    if not _stage_permission("wooden_packing"):
        return jsonify(success=False, error="Permission denied"), 403

    data = request.get_json(silent=True)
    item_id = data.get("item_id") if isinstance(data, dict) else None
    if type(item_id) is not int or item_id < 1:
        return jsonify(success=False, error="Invalid FG item"), 400

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        group = _fg_identity(cur, item_id, lock=True)
        _qc2_ensure_not_dispatched(cur, item_id)
        if _operation_status(cur, item_id, "Wooden Packing", lock=True) != "Completed":
            raise ValueError("Complete Wooden Box Pack before advancing to Dispatch")
        if traceability:
            _verify_wooden_handoff_quantity(cur, item_id)
        reasons = fg_dispatch_blocking_reasons(cur, item_id, require_sales=False, wooden_handoff=traceability)
        if reasons:
            raise ValueError("; ".join(reasons))
        if not wooden_dispatch_handoff_recorded(cur, item_id):
            approval = _approval_row(cur, item_id, lock=True)
            billed = billing_complete(billing_for_fg(cur, group), approval.get("sales_status"))
            remark = "Advanced to Dispatch."
            if not billed:
                remark = "Advanced to Dispatch with Billing pending."
            next_status = "Awaiting Billing" if traceability and not billed else "Awaiting Actual Dispatch"
            _write_event(cur, item_id, group, "Dispatch Handoff", "Wooden Packing",
                         "Completed", next_status, _actor(), remark)
        conn.commit()
        return jsonify(success=True)
    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        conn.rollback()
        current_app.logger.exception("Wooden Box Pack dispatch handoff failed")
        return jsonify(success=False, error="Dispatch handoff could not be recorded"), 500
    finally:
        cur.close()
        conn.close()


def _verify_tracked_wooden_packing(cur, item_id, balances, qty, box_qty, *, allow_pending_upstream=False):
    approvals = _approval_row(cur, item_id, lock=True)
    if allow_pending_upstream:
        _combined_packing_upstream(approvals)
    elif any(approvals.get(field) != "Approved" for field in ("ppc_status", "quality_status")):
        raise ValueError("PPC and QC1 approval required")

    if _operation_status(cur, item_id, "Wooden Packing", lock=True) in ("On Hold", "Rejected"):
        raise ValueError("Existing Wooden Packing decision requires reconciliation")

    wooden = [row for row in balances if row["department"] == "Wooden Packing"]
    if len(wooden) != 1 or wooden[0]["qty_available"] != qty:
        raise ValueError("Quantity must match the available Wooden Packing balance")
    if any(wooden[0][field] for field in ("qty_hold", "qty_rejected", "qty_moved_out")):
        raise ValueError("Wooden Packing balance requires reconciliation")

    # NMTG_WOODEN_PARTIAL_COMPLETE_V1
    # Box Packing may still hold stock; only held or rejected quantity blocks.
    packaging = [row for row in balances if row["department"] == "Packaging"]
    if len(packaging) != 1 or any(
            packaging[0][field] for field in ("qty_hold", "qty_rejected")):
        raise ValueError("Box Packing balance requires reconciliation")

    cur.execute("""
        SELECT COALESCE(SUM(CASE WHEN source_type='FG_STAGE_REVERSAL'
                                 THEN -qty_moved ELSE qty_moved END), 0) AS received
        FROM dispatch_fg_qty_movements
        WHERE job_card_item_id=%s AND movement_route='Wooden Packing'
          AND ((from_department='Packaging' AND to_department='Wooden Packing' AND source_type='FG_PACKING_ROUTE')
               OR (from_department='Wooden Packing' AND to_department='Packaging' AND source_type='FG_STAGE_REVERSAL'))
    """, (item_id,))
    if cur.fetchone()["received"] != qty:
        raise ValueError("Wooden Packing balance does not match recorded physical transfers")


def _revert_wooden_packing(
    cur, item_id, group, actor, remark
):
    old = _operation_status(
        cur, item_id, "Wooden Packing", lock=True
    )

    if old not in ("In Progress", "Completed"):
        raise ValueError("Wooden Packing has no operation to revert")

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
    if movement.get("store_received_at"):
        raise ValueError("Store receipt already confirmed")
    if _route_of(movement) not in ("Store", "Undecided"):
        raise ValueError("FG is not assigned to Store")
    if _operation_status(cur, item_id, "Packaging", lock=True) != "Completed":
        raise ValueError("Packaging is not completed")

    from routes.dispatch_fg_traceability import record_store_receipt

    record_store_receipt(cur, item_id, group, actor)
    _write_event(
        cur, item_id, group, "Stage Next", "Store",
        "Not Received", "Received", actor, remark
    )
    auto = _route_of(movement) == "Store" and approve_fg_department(cur, item_id, "Store", actor)
    return "Received" + (" & Approved" if auto else "")


def _next_sales(cur, item_id, group, actor, remark, payload):
    from routes.dispatch_so_billing import require_legacy_billing

    require_legacy_billing(cur, item_id, group)
    # NMTG_ADV_SO_ALLOC_V1: No whole-WO billing on split SO planning.
    from routes.dispatch_planning import _advance_has_so_reservations
    if _advance_has_so_reservations(cur, item_id):
        raise ValueError(
            'Whole-WO billing blocked: SO allocation exists; use '
            'SO-wise billing after integration.'
        )
    from routes.dispatch_fg_product_flow import resolve_fg_product_flow
    from routes.dispatch_fg_gate import fg_clutch_billing_blocking_reasons

    family = resolve_fg_product_flow(group.get("assembly_name"))["product_family"]
    reasons = (
        fg_clutch_billing_blocking_reasons(cur, item_id, group)
        if family == "Clutch"
        else fg_dispatch_blocking_reasons(cur, item_id, require_sales=False)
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
def _combined_packing_upstream(approvals):
    sfg = str(approvals.get("ppc_status") or "Pending").strip()
    qc1 = str(approvals.get("quality_status") or "Pending").strip()
    if any(status not in ("Approved", "Pending") for status in (sfg, qc1)):
        raise ValueError(f"Existing production or QC1 decision requires review. SFG Production: {sfg}. QC1: {qc1}.")
    return sfg, qc1


def _write_pending_upstream(cur, item_id, group, actor, department, sfg, qc1):
    _write_event(cur, item_id, group, "Stage Next", department, None, "Recorded", actor,
                 f"Activity recorded while SFG Production/QC1 pending. SFG Production: {sfg}. QC1: {qc1}.")


def _next_assembly_pack(cur, item_id, group, actor, remark, payload, *, auto_approve):
    from routes.dispatch_fg_product_flow import resolve_fg_product_flow
    family = resolve_fg_product_flow(
        group.get("assembly_name")
    ).get("product_family")
    if family == "Clutch":
        raise ValueError(
            "Freewheel Clutch uses Assembly, Quality Check 2 and "
            "Box Packing as separate stages"
        )
    a_warn = ""
    if _operation_status(cur, item_id, "Assembly", lock=True) != "Completed":
        _, a_warn = _record_assembly_completion(
            cur, item_id, group, actor, remark, _require_qty(payload), auto_approve=auto_approve
        )
    _, p_warn = _next_packaging(cur, item_id, group, actor, remark, payload, auto_approve=auto_approve)
    warn = "; ".join([w for w in (a_warn, p_warn) if w])
    return ("Completed", warn)


def _release_auto_sales(cur, item_id, group, actor, remark):
    cur.execute('SELECT 1 FROM dispatch_so_billing_entries WHERE fg_item_id=%s LIMIT 1', (item_id,))
    if cur.fetchone():
        raise ValueError('Recorded billing requires reconciliation before reverting this stage.')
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
    _revert_packaging(cur, item_id, group, actor, remark)
    _revert_assembly(cur, item_id, group, actor, remark)
    return "Not Started"


NEXT_HANDLERS = {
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
    if old not in ("In Progress", "Completed"):
        raise ValueError("Assembly has no operation to revert")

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
    if old not in ("In Progress", "Completed"):
        raise ValueError("Packaging has no operation to revert")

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
    from routes.dispatch_so_billing import require_legacy_billing

    require_legacy_billing(cur, item_id, group, clearing=True)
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
def stage_next(*, allow_pending_upstream=True):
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

        if stage in ("assembly_pack", "packaging"):
            if str(payload.get("route") or "").strip():
                raise ValueError("Record the physical transfer separately from Box Packing completion")
        if allow_pending_upstream or stage in ("assembly_pack", "packaging"):
            _qc2_ensure_not_dispatched(cur, item_id)

        # NMTG_DEV09B_CLUTCH_QC2_GUARD_V1
        # NMTG_DEV09E_CLUTCH_QC2_BOX_RELEASE_V1
        if stage == "packaging":
            from routes.dispatch_fg_product_flow import (
                require_clutch_qc2_for_packaging
            )
            require_clutch_qc2_for_packaging(
                cur, item_id, group.get("assembly_name")
            )
        elif stage in ("store", "sales"):
            from routes.dispatch_fg_product_flow import (
                require_clutch_qc2_before_downstream
            )
            require_clutch_qc2_before_downstream(
                group.get("assembly_name"), cur, item_id
            )

        # NMTG_FGPQ05B_LEGACY_GUARD
        # Wooden Packing validates its ledger inside its completion handler.
        if stage in (
            "assembly", "assembly_qc", "packaging",
            "assembly_pack",
            "store", "dispatch"
        ):
            cur.execute(
                "SELECT id FROM dispatch_fg_stage_qty "
                "WHERE job_card_item_id=%s LIMIT 1",
                (item_id,)
            )
            tracked = cur.fetchone() is not None
            if tracked and stage not in ("assembly_pack", "packaging"):
                raise ValueError(
                    "Partial quantity tracking is active for this "
                    "FG item. Use the quantity-aware workflow."
                )

            if not tracked:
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
        else:
            tracked = False

        if stage == "assembly_pack":
            packing_only = tracked or _operation_status(cur, item_id, "Assembly", lock=True) == "Completed"
            if packing_only and not _stage_permission("packaging"):
                return jsonify(success=False, error="Permission denied"), 403
            approvals = _approval_row(cur, item_id, lock=True)
            sfg, qc1 = _combined_packing_upstream(approvals)
        elif allow_pending_upstream:
            sfg, qc1 = _combined_packing_upstream(_approval_row(cur, item_id, lock=True))

        if tracked:
            result = _complete_tracked_packaging(cur, item_id, group, actor, remark, payload, stage,
                                                 allow_pending_upstream=allow_pending_upstream)
        elif stage == "assembly_pack":
            result = _next_assembly_pack(cur, item_id, group, actor, remark, payload, auto_approve=bool(approvals))
        elif allow_pending_upstream and stage in ("assembly", "wooden_packing"):
            result = NEXT_HANDLERS[stage](cur, item_id, group, actor, remark, payload, allow_pending_upstream=True)
        elif allow_pending_upstream and stage == "packaging":
            result = _next_packaging(cur, item_id, group, actor, remark, payload,
                                     auto_approve="Pending" not in (sfg, qc1))
        else:
            result = NEXT_HANDLERS[stage](cur, item_id, group, actor, remark, payload)

        warning = ""
        if isinstance(result, tuple):
            result, warning = result

        if stage == "assembly_pack":
            message = ("Assembly + Box Packing completed while SFG Production/QC1 pending."
                       if "Pending" in (sfg, qc1) else "Assembly + Box Packing completed.")
            _write_event(
                cur, item_id, group, "Stage Next", "Assembly + Box Packing", None,
                "Completed", actor,
                f"{message} SFG Production: {sfg}. QC1: {qc1}. Actual completed quantity: {_require_qty(payload)}.",
            )
        elif allow_pending_upstream and "Pending" in (sfg, qc1):
            _write_pending_upstream(cur, item_id, group, actor, STAGE_LABEL[stage], sfg, qc1)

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


@bp.get("/api/dispatch-fg-stage/revert-preview/<int:item_id>")
def stage_revert_preview(item_id):
    from routes import dispatch_fg_revert as reversal

    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401
    stage = request.args.get("stage", "").strip().lower()
    if stage not in reversal.STAGE_DEPARTMENTS:
        return jsonify(success=False, error="This stage has no FG reversal action"), 409
    if not _stage_permission(stage) or (stage == "assembly_pack" and not (
        _stage_permission("assembly") and _stage_permission("packaging")
    )):
        return jsonify(success=False, error="Department reversal permission is required"), 403

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        group = _fg_identity(cur, item_id)
        request_id = reversal.read_request_id(request.args.get("request_id"), False)
        result = reversal.plan(cur, item_id, group, stage,
                               actor_id=session.get("user_id"), request_id=request_id)
        return jsonify(success=True, **result)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 409
    finally:
        cur.close()
        conn.close()


@bp.post("/api/dispatch-fg-stage/revert")
def stage_revert():
    from routes import dispatch_fg_revert as reversal

    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401

    try:
        item_id, stage, remark, payload = _read_request(True)
        if stage in reversal.STAGE_DEPARTMENTS:
            movement_id = payload.get("movement_id")
            reversal.read_request_id(payload.get("request_id"), movement_id is not None)
            if movement_id is not None:
                original_id = reversal.read_positive_integer(movement_id, "Original movement")
                if len(reversal.REFERENCE + str(original_id) + ": " + remark) > 1000:
                    raise ValueError("Revert reason is too long for the original movement reference")
                reversal.read_positive_integer(payload.get("qty"), "Revert quantity")
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    if stage in DERIVED_STAGES:
        return jsonify(success=False, error=DERIVED_MESSAGE), 409
    if not _stage_permission(stage) or (stage == "assembly_pack" and not (
        _stage_permission("assembly") and _stage_permission("packaging")
    )):
        return jsonify(success=False, error="Permission denied"), 403

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        group = _fg_identity(cur, item_id, lock=True)
        actor = _actor()
        if stage in reversal.STAGE_DEPARTMENTS:
            result = reversal.apply(cur, item_id, group, stage, actor, session.get("user_id"), remark, payload)
        else:
            result = {"status": REVERT_HANDLERS[stage](cur, item_id, group, actor, remark)}
        conn.commit()
        return jsonify(success=True, stage=stage, stage_label=STAGE_LABEL[stage], updated_by=actor, **result)
    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        conn.rollback()
        current_app.logger.exception("FG stage revert failed")
        return jsonify(success=False, error="Stage could not be reverted"), 500
    finally:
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

def _transfer_int(value, name):
    if isinstance(value, bool):
        raise ValueError(name + " must be a whole number")
    raw_value = str(value).strip()
    if not raw_value.isdecimal():
        raise ValueError(name + " must be a whole number")
    n = int(raw_value)
    if not 1 <= n <= 1000000:
        raise ValueError(name + " outside valid range")
    return n

@bp.post("/api/dispatch-fg-stage/partial-assembly-transfer")
def fg_partial_assembly_transfer(*, allow_pending_upstream=True):
    import uuid

    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401

    if not _stage_permission("assembly"):
        return jsonify(success=False, error="Permission denied"), 403

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify(success=False, error="JSON required"), 400

    try:
        item_id = _transfer_int(data.get("item_id"), "Item ID")
        qty = _transfer_int(data.get("qty"), "Transfer Qty")
        request_id = str(data.get("request_id") or "").strip()
        uuid.UUID(request_id)
        if len(request_id) > 64:
            raise ValueError("Invalid request ID")

        confirmed_raw = data.get("confirmed_initial_qty")
        confirmed_qty = (
            _transfer_int(confirmed_raw, "Confirmed initial Qty")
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
        result = _apply_assembly_transfer(cur, item_id, group, actor, qty, request_id, confirmed_qty, remark,
                                          combined_stage=data.get("stage") == "assembly_pack",
                                          allow_pending_upstream=allow_pending_upstream)
        conn.commit()
        return jsonify(**result)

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



def _apply_assembly_transfer(cur, item_id, group, actor, qty, request_id, confirmed_qty, remark, *,
                             combined_stage, allow_pending_upstream):
    approvals = _approval_row(cur, item_id, lock=True)

    from routes.dispatch_fg_product_flow import resolve_fg_product_flow

    family = resolve_fg_product_flow(group.get("assembly_name")).get("product_family")
    combined = combined_stage and family != "Clutch"
    pending_upstream = False
    if combined or allow_pending_upstream:
        sfg, qc1 = _combined_packing_upstream(approvals)
        pending_upstream = "Pending" in (sfg, qc1)
        if any(approvals.get(field) in ("On Hold", "Rejected")
               for field in ("assembly_status", "packaging_status")):
            raise ValueError("Existing Assembly or Box Packing decision requires reconciliation")
    elif any(approvals.get(field) != "Approved" for field in ("ppc_status", "quality_status")):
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

    destination = "Assembly QC2" if family == "Clutch" else "Packaging"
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

        plan = _transfer_int(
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
    if pending_upstream:
        _write_event(
            cur, item_id, group, "Assembly Transfer", "Assembly", "Assembly", destination, actor,
            f"Transferred {qty} Nos. while SFG Production/QC1 pending. SFG Production: {sfg}. QC1: {qc1}.",
        )
    return dict(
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



# NMTG_FGPQ09_PACKING_PARTIAL_ROUTE_V1
# Quantity routing only. No physical dispatch or Store receipt.

def _packing_transfer_approvals_ready(approval, *, allow_pending):
    for department in ("assembly", "packaging"):
        status = approval.get(department + "_status") or "Pending"
        if status == "Approved":
            continue
        if not (allow_pending and status == "Pending" and not any(
            approval.get(department + suffix) for suffix in ("_note", "_updated_by", "_updated_at")
        )):
            return False
    return True


@bp.post("/api/dispatch-fg-stage/partial-packaging-transfer")
@bp.post("/api/dispatch-fg-stage/packing-destination-transfer", defaults={"select_destination": True})
def fg_partial_packaging_transfer(select_destination=False, *, allow_pending_upstream=True):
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
        if route not in ("Store", "Wooden Packing") and (select_destination or route != "Direct Dispatch"):
            raise ValueError("Select the actual transfer destination")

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
        # Same canonical lock used by the existing FG APIs.
        group = _fg_identity(cur, item_id, lock=True)
        actor = _actor()

        result = _apply_packing_transfer(cur, item_id, group, actor, qty, route, request_id, remark,
                                         select_destination=select_destination,
                                         allow_pending_upstream=allow_pending_upstream,
                                         single_destination=data.get("single_destination") is True)
        conn.commit()
        return jsonify(**result)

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



def _apply_packing_transfer(cur, item_id, group, actor, qty, route, request_id, remark, *,
                            select_destination, allow_pending_upstream, single_destination=False,
                            combined_advance=False, newly_assembled=False, opening_assembly_balance=False):
    # NMTG_PACKING_WOODEN_DEST_V1
    if route == "Store":
        destination = "Store Pending"
    elif route == "Wooden Packing":
        destination = "Wooden Packing"
    else:
        destination = "Direct Dispatch Pending"

    from routes.dispatch_fg_product_flow import (
        resolve_fg_product_flow
    )

    family = resolve_fg_product_flow(
        group.get("assembly_name")
    ).get("product_family")

    from routes.dispatch_fg_product_flow import movement_destinations

    if select_destination and family == "Clutch":
        raise ValueError("Freewheel Clutch uses its separate Box Packing transfer")
    if route not in movement_destinations(family):
        raise ValueError(f"{route} is not allowed for {family}")

    # Tracked Clutch stock reaches Packaging through the approved QC2 transfer.
    cur.execute("""
        SELECT ppc_status, quality_status, sales_status,
               assembly_status, assembly_note, assembly_updated_by, assembly_updated_at,
               packaging_status, packaging_note, packaging_updated_by, packaging_updated_at,
               COALESCE(is_dispatched,0) AS dispatched
        FROM dispatch_planning_approvals
        WHERE job_card_item_id=%s
        FOR UPDATE
    """, (item_id,))
    approval = cur.fetchone() or {}

    pending_upstream = False
    if select_destination or allow_pending_upstream:
        sfg, qc1 = _combined_packing_upstream(approval)
        pending_upstream = "Pending" in (sfg, qc1)
    elif any(approval.get(field) != "Approved" for field in ("ppc_status", "quality_status")):
        raise ValueError("PPC and QC1 approval required")

    if int(approval.get("dispatched") or 0):
        raise ValueError("FG already physically dispatched")

    if approval.get("packaging_status") in ("On Hold", "Rejected"):
        raise ValueError(
            "Legacy Packaging decision requires reconciliation"
        )

    if approval.get("sales_status") == "Done":
        raise ValueError(
            "Existing Billing state requires reconciliation"
        )

    cur.execute("""
        SELECT department, operation_status, operation_qty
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

    movement = _movement_row(cur, item_id, lock=True)
    if movement.get("store_received_at"):
        raise ValueError("Existing Store receipt needs reconciliation")

    cur.execute("""
        SELECT id, department, qty_available,
               qty_hold, qty_rejected, qty_moved_out
        FROM dispatch_fg_stage_qty
        WHERE job_card_item_id=%s
        ORDER BY id
        FOR UPDATE
    """, (item_id,))
    rows = cur.fetchall() or []

    if select_destination and single_destination:
        prior_routes = set()
        for row in rows:
            if row["qty_available"] or row["qty_moved_out"]:
                if row["department"] == "Wooden Packing":
                    prior_routes.add("Wooden Packing")
                elif row["department"] in ("Store Pending", "Store Received"):
                    prior_routes.add("Store")
        if len(prior_routes) == 1 and route not in prior_routes:
            raise ValueError("Transfer the remaining quantity to the selected destination or revert the previous transfer first")

    packing_completed = packing.get("operation_status") == "Completed" and not newly_assembled
    completed_batch = not rows and packing_completed
    if select_destination:
        if not packing_completed and not combined_advance:
            raise ValueError("Complete Box Packing before selecting the next department")
        if completed_batch and _route_of(movement) != "Undecided":
            raise ValueError("An existing legacy route requires stock reconciliation")
    if completed_batch:
        from routes.dispatch_fg_product_flow import require_clutch_qc2_for_packaging

        require_clutch_qc2_for_packaging(cur, item_id, group.get("assembly_name"))
        if any(r["department"] == "Wooden Packing" and r["operation_status"] != "Not Started"
               for r in operations):
            raise ValueError("Existing Wooden Packing operation requires reconciliation")
        assembly = next((r for r in operations if r["department"] == "Assembly"), {})
        if (
            assembly.get("operation_status") != "Completed"
            or assembly.get("operation_qty") != packing.get("operation_qty")
            or not _packing_transfer_approvals_ready(approval, allow_pending=pending_upstream)
        ):
            raise ValueError("Completed Assembly and Box Packing quantities and approvals must agree")
        if not (select_destination or allow_pending_upstream) and qty != packing.get("operation_qty"):
            raise ValueError("Quantity must match the completed Box Packing quantity")
    elif not packing_completed and (
        approval.get("packaging_status") == "Approved"
        or packing.get("operation_status") in ("Approved", "On Hold", "Rejected")
    ):
        raise ValueError("Legacy Packaging decision or operation requires reconciliation")

    cur.execute("""
        SELECT 1 FROM dispatch_fg_qty_movements WHERE job_card_item_id=%s LIMIT 1
    """, (item_id,))
    has_history = cur.fetchone() is not None
    if completed_batch and has_history:
        raise ValueError("Existing FG movement history requires stock reconciliation")
    if opening_assembly_balance and has_history:
        raise ValueError("Existing FG movement history requires stock reconciliation")
    if not completed_batch and not has_history and not opening_assembly_balance:
        raise ValueError("Packing balance has no movement history")

    if completed_batch:
        # Open the ledger from verified, saved Box Packing output. Only the
        # actual transfer below is a movement, and both writes are atomic.
        cur.execute("""
            INSERT INTO dispatch_fg_stage_qty (job_card_item_id, department, qty_available)
            VALUES (%s, 'Packaging', %s)
        """, (item_id, packing["operation_qty"]))
        rows = [{"department": "Packaging", "qty_available": packing["operation_qty"],
                 "qty_hold": 0, "qty_rejected": 0}]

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

    if packing_completed and not completed_batch:
        from routes.dispatch_fg_product_flow import require_clutch_qc2_for_packaging

        require_clutch_qc2_for_packaging(cur, item_id, group.get("assembly_name"))
        if packing.get("operation_qty") != available + source_row["qty_moved_out"]:
            raise ValueError("Completed Box Packing quantity does not match the ledger")
    if qty > available:
        raise ValueError(
            "Quantity exceeds available Box Packing balance"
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

    if pending_upstream:
        _write_event(
            cur, item_id, group, "Packing Transfer", "Packaging", "Packaging", destination, actor,
            f"Transferred {qty} Nos. while SFG Production/QC1 pending. SFG Production: {sfg}. QC1: {qc1}.",
        )

    if not packing_completed:
        # Preserve the legacy transfer workflow for callers that have not
        # recorded Box Packing completion separately.
        _sync_operation_from_ledger(cur, item_id, group, "Packaging", actor, remark,
                                    "In Progress" if combined_advance and balances.get("Assembly") else None)
    return dict(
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



def complete_and_advance(payload):
    """Complete and route the entered non-Clutch quantity under one FG lock."""
    from uuid import UUID, uuid5
    from routes.dispatch_fg_product_flow import resolve_fg_product_flow

    if not _stage_permission("packaging"):
        return jsonify(success=False, error="Box Packing permission is required to advance FG"), 403
    try:
        item_id = int(str(payload.get("item_id") or ""))
        if item_id <= 0:
            raise ValueError("Invalid FG item ID")
        qty = _require_qty(payload)
        route = str(payload.get("route") or "")
        if route not in ("Store", "Wooden Packing"):
            raise ValueError("Choose Store or Wooden Packing")
        request_id = str(UUID(str(payload.get("request_id"))))
        assembly_request = str(uuid5(UUID(request_id), "traceability-assembly"))
        remark = str(payload.get("remark") or "").strip()[:1000]
        raw_plan = payload.get("confirmed_initial_qty")
        plan = _transfer_int(raw_plan, "Confirmed initial Qty") if raw_plan is not None else None
    except (ValueError, TypeError) as exc:
        return jsonify(success=False, error=str(exc)), 400

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        group = _fg_identity(cur, item_id, lock=True)
        if resolve_fg_product_flow(group.get("assembly_name"))["product_family"] == "Clutch":
            raise ValueError("Freewheel Clutch requires separate Assembly, Quality Check 2 and Box Packing")
        cur.execute("""SELECT job_card_item_id, source_type, qty_moved, movement_route, changed_by_user_id, remarks
                       FROM dispatch_fg_qty_movements WHERE request_id=%s FOR UPDATE""", (request_id,))
        receipt = cur.fetchone()
        if receipt:
            if (receipt["job_card_item_id"] == item_id and receipt["source_type"] == "FG_PACKING_ROUTE"
                    and receipt["qty_moved"] == qty and receipt["movement_route"] == route
                    and str(receipt["changed_by_user_id"]) == str(session.get("user_id"))
                    and (receipt["remarks"] or "") == remark):
                return jsonify(success=True, recovered=True, route=route, moved_qty=qty)
            raise ValueError("Transfer request ID was already used")

        actor = _actor()
        approval = _approval_row(cur, item_id, lock=True)
        sfg, qc1 = _combined_packing_upstream(approval)
        if any(approval.get(field) in ("On Hold", "Rejected") for field in ("assembly_status", "packaging_status")):
            raise ValueError("Existing Assembly or Box Packing decision requires reconciliation")
        cur.execute("""SELECT department, qty_available FROM dispatch_fg_stage_qty
                       WHERE job_card_item_id=%s ORDER BY id FOR UPDATE""", (item_id,))
        balances = {row["department"]: row["qty_available"] for row in cur.fetchall()}
        cur.execute("""SELECT department, operation_status, operation_qty FROM dispatch_fg_operations
                       WHERE job_card_item_id=%s AND department IN ('Assembly', 'Packaging') FOR UPDATE""", (item_id,))
        operations = {row["department"]: row for row in cur.fetchall()}
        assembly, packing = operations.get("Assembly", {}), operations.get("Packaging", {})
        needed = max(0, qty - balances.get("Packaging", 0))
        newly_assembled = False
        opening_assembly_balance = False
        if packing.get("operation_status") in ("On Hold", "Rejected", "Approved"):
            raise ValueError("Existing Box Packing operation requires reconciliation")
        if not balances and packing.get("operation_status") == "Completed":
            pass
        elif not balances and assembly.get("operation_status") == "Completed":
            assembled = assembly.get("operation_qty") or 0
            if qty > assembled:
                raise ValueError("Quantity exceeds the recorded Assembly quantity")
            if qty == assembled:
                _next_assembly_pack(cur, item_id, group, actor, remark, {"qty": qty},
                                    auto_approve=bool(approval))
            else:
                if (packing.get("operation_qty") or packing.get("operation_status", "Not Started") != "Not Started"
                        or _route_of(_movement_row(cur, item_id, lock=True)) != "Undecided"):
                    raise ValueError("Existing Packing activity requires stock reconciliation")
                # The Assembly operation establishes the opening balance. Only
                # the entered quantity is packed and advanced in this request.
                cur.execute("""INSERT INTO dispatch_fg_stage_qty (job_card_item_id, department, qty_available)
                               VALUES (%s, 'Packaging', %s)""", (item_id, assembled))
                opening_assembly_balance = True
        elif needed:
            if ("Assembly" in balances or needed != plan) and not _stage_permission("assembly"):
                return jsonify(success=False, error="Assembly permission is required for partial completion"), 403
            _apply_assembly_transfer(cur, item_id, group, actor, needed, assembly_request, plan, remark,
                                     combined_stage=True, allow_pending_upstream=True)
            newly_assembled = True

        result = _apply_packing_transfer(cur, item_id, group, actor, qty, route, request_id, remark,
                                         select_destination=True, allow_pending_upstream=True,
                                         single_destination=False, combined_advance=True, newly_assembled=newly_assembled,
                                         opening_assembly_balance=opening_assembly_balance)
        if approval and result["source_remaining"] == 0:
            if newly_assembled and needed == balances.get("Assembly", plan):
                approve_fg_department(cur, item_id, "Assembly", actor)
                approve_fg_department(cur, item_id, "Packaging", actor)
            elif "Assembly" not in balances and packing.get("operation_status") == "In Progress":
                approve_fg_department(cur, item_id, "Packaging", actor)
        _write_event(cur, item_id, group, "Stage Next", "Assembly + Box Packing", None, "Completed", actor,
                     f"Completed and advanced {qty} Nos. to {route}. SFG Production: {sfg}. QC1: {qc1}.")
        conn.commit()
        return jsonify(**result)
    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        conn.rollback()
        current_app.logger.exception("FG complete and advance failed")
        return jsonify(success=False, error="Completion and advancement were rolled back"), 500
    finally:
        cur.close()
        conn.close()


# NMTG_FGPQ12_STORE_PARTIAL_RECEIPT
# Receipt of Store Pending quantity only.
# Does not update legacy whole-WO Store approval or dispatch.

@bp.post("/api/dispatch-fg-stage/partial-store-receipt")
def fg_partial_store_receipt(*, allow_pending_upstream=True):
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

        if allow_pending_upstream:
            sfg, qc1 = _combined_packing_upstream(approvals)
        elif (approvals.get("ppc_status") != "Approved"
              or approvals.get("quality_status") != "Approved"):
            raise ValueError("PPC and QC1 approvals required")

        if int(approvals.get("is_dispatched") or 0):
            raise ValueError("FG already dispatched")

        if approvals.get("store_status") in ("On Hold", "Rejected"):
            raise ValueError(
                "Legacy Store decision requires reconciliation"
            )

        from routes.dispatch_fg_product_flow import require_clutch_qc2_before_downstream
        require_clutch_qc2_before_downstream(group.get("assembly_name"), cur, item_id)

        # Do not mix quantity receipt with a legacy Store receipt.
        cur.execute("""
            SELECT movement_route, store_received_at
            FROM dispatch_fg_movement
            WHERE job_card_item_id=%s
            FOR UPDATE
        """, (item_id,))
        legacy = cur.fetchone() or {}

        selected_route = _route_of(legacy)
        if selected_route not in ("Undecided", "Store"):
            raise ValueError("FG is not assigned to Store")
        if legacy.get("store_received_at") is not None:
            raise ValueError(
                "Legacy Store receipt already exists"
            )

        cur.execute("""
            SELECT department, qty_available, qty_hold, qty_rejected
            FROM dispatch_fg_stage_qty WHERE job_card_item_id=%s
            ORDER BY id FOR UPDATE
        """, (item_id,))
        rows = {row['department']: row for row in cur.fetchall()}
        source_department = "Store Pending"
        pending = rows.get(source_department)
        if pending is None:
            # Confirm only stock being physically received. A legacy completed
            # Packaging operation can initialize its remaining stock balance.
            source_department = "Packaging"
            pending = rows.get(source_department)
            if not rows:
                cur.execute("""
                    SELECT operation_status, operation_qty
                    FROM dispatch_fg_operations
                    WHERE job_card_item_id=%s AND department='Packaging'
                    FOR UPDATE
                """, (item_id,))
                packaging = cur.fetchone() or {}
                quantity = int(packaging.get('operation_qty') or 0)
                if packaging.get('operation_status') not in ('Completed', 'Approved') or quantity <= 0:
                    raise ValueError("Completed Packaging quantity is unavailable")
                cur.execute("""
                    SELECT 1 FROM dispatch_fg_qty_movements
                    WHERE job_card_item_id=%s LIMIT 1
                """, (item_id,))
                if cur.fetchone():
                    raise ValueError("Existing FG movement history requires stock reconciliation")
                if selected_route == "Store":
                    from uuid import uuid4

                    source_department = "Store Pending"
                    cur.execute("""
                        INSERT INTO dispatch_fg_qty_movements
                            (job_card_item_id, from_department, to_department, qty_moved,
                             movement_route, source_type, request_id, changed_by_user_id, changed_by, remarks)
                        VALUES (%s,'Packaging','Store Pending',%s,'Store','FG_STORE_SEED',%s,%s,%s,%s)
                    """, (item_id, quantity, str(uuid4()), session.get("user_id"), actor,
                          "Seeded from completed Packaging quantity"))
                cur.execute("""
                    INSERT INTO dispatch_fg_stage_qty
                        (job_card_item_id, department, qty_available)
                    VALUES (%s, %s, %s)
                """, (item_id, source_department, quantity))
                pending = {'qty_available': quantity, 'qty_hold': 0, 'qty_rejected': 0}
            elif pending and set(rows) == {'Packaging', 'Store Received'}:
                cur.execute("""
                    SELECT 1 FROM dispatch_fg_qty_movements
                    WHERE job_card_item_id=%s AND from_department='Packaging'
                      AND to_department='Store Received' AND source_type='FG_STORE_RECEIPT'
                    LIMIT 1
                """, (item_id,))
                if not cur.fetchone():
                    pending = None
            else:
                pending = None
        if pending is None:
            raise ValueError("No verified quantity available for Store receipt")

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

        if source_department == "Store Pending":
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
              AND department=%s
              AND qty_available >= %s
        """, (qty, qty, item_id, source_department, qty))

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
                %s, %s, 'Store Received',
                %s, 'Store', 'FG_STORE_RECEIPT',
                %s, %s, %s, %s
            )
        """, (
            item_id, source_department, qty, request_id,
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

        if balances.get(source_department) != available - qty:
            raise RuntimeError("Store quantity conservation failed")

        if balances.get("Store Received", 0) < qty:
            raise RuntimeError("Store receipt verification failed")

        unfinished_upstream = allow_pending_upstream and (
            balances.get("Assembly", 0) or balances.get("Assembly QC2", 0)
        )
        if balances[source_department] == 0 and not balances.get("Packaging", 0) and not unfinished_upstream:
            from routes.dispatch_fg_traceability import record_store_receipt

            record_store_receipt(cur, item_id, group, actor)
            # NMTG_STORE_APPROVE_ON_SPLIT_V1
            if selected_route in ("Store", "Undecided") and balances.get("Store Received", 0) > 0:
                approve_fg_department(cur, item_id, "Store", actor)
            _write_event(
                cur, item_id, group, "Stage Next", "Store",
                "Not Received", "Received", actor, remark
            )
        if allow_pending_upstream and "Pending" in (sfg, qc1):
            _write_pending_upstream(cur, item_id, group, actor, "Store", sfg, qc1)

        conn.commit()

        return jsonify(
            success=True,
            item_id=item_id,
            received_qty=qty,
            pending_qty=balances[source_department],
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
def fg_partial_qc2_transfer(*, allow_pending_upstream=True):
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
        if allow_pending_upstream:
            sfg, qc1 = _combined_packing_upstream(_approval_row(cur, item_id, lock=True))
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
        if allow_pending_upstream and "Pending" in (sfg, qc1):
            _write_pending_upstream(cur, item_id, group, actor, "Quality Check 2", sfg, qc1)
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
                                actor, remark, status_override=None, *, event_type="Stage Next"):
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
             group["so_no"] or "", group["work_order_no"],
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
            cur, item_id, group, event_type, department,
            str(old), status, actor, remark
        )
    return status
