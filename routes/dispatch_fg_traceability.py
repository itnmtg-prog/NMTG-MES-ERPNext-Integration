# NMTG_FG_TRACEABILITY_BACKEND_V1
# LOCAL development. FG-level Assembly / Packaging traceability.

from flask import Blueprint, jsonify, request, session, current_app
from db import get_connection
from routes.dispatch_fg_auto_approval import approve_fg_department
# NMTG_FG_APPROVAL_INTEGRATION_V1

bp = Blueprint("dispatch_fg_traceability", __name__)

DEPARTMENTS = {
    "Assembly": "assembly",
    "Packaging": "packaging",
}


def _signed_in():
    return bool(session.get("user_id"))



def _dispatch_edit_allowed(field):
    from routes.dispatch_planning import _edit_allowed
    return _edit_allowed(field)


# NMTG_FG_SUPERVISOR_DEPARTMENT_ACCESS_V1
def _fg_department_allowed(department):
    role = str(session.get("role") or "").strip().lower()

    if role == "admin":
        return True

    if role != "supervisor":
        return False

    user_id = session.get("user_id")
    if not user_id:
        return False

    allowed = {
        "Assembly",
        "Packaging",
        "Store",
        "Sales",
        "Dispatch",
    }

    if department not in allowed:
        return False

    conn = get_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            SELECT 1
            FROM supervisor_process_access
            WHERE user_id = %s
              AND LOWER(TRIM(process_name)) = %s
            LIMIT 1
        """, (user_id, department.lower()))

        return cur.fetchone() is not None

    finally:
        cur.close()
        conn.close()


def _can_edit(department):
    if department not in DEPARTMENTS:
        return False
    return _fg_department_allowed(department)


def _actor():
    return str(
        session.get("full_name")
        or session.get("username")
        or session.get("user_id")
        or "Unknown"
    )[:255]


def _fg_identity(cur, item_id, lock=False):
    """Resolve one active canonical Dispatch Planning FG group."""
    if item_id <= 0:
        raise ValueError("Invalid FG item ID")

    cur.execute("""
        SELECT jc.so_no, jc.work_order_no, jc.customer_name,
               jc.parent_code, jc.assembly_name
        FROM job_card_items ji
        JOIN job_cards jc ON jc.job_card_no = ji.job_card_no
        WHERE ji.id = %s
          AND COALESCE(ji.is_deleted, 0) = 0
        LIMIT 1
    """, (item_id,))
    group = cur.fetchone()
    if not group:
        raise ValueError("Active FG record not found")

    # NMTG_FG_TRACE_MISSING_ASSEMBLY_V1
    # Allow read-only traceability for missing assembly names.
    for key in ("work_order_no", "parent_code"):
        if not str(group.get(key) or "").strip():
            raise ValueError("Incomplete FG identity: " + key)

    assembly_name = str(group.get("assembly_name") or "").strip()

    if not assembly_name and lock:
        raise ValueError("Assembly name missing; traceability is read-only")

    from routes.dispatch_fg_search import is_assembly_placeholder

    if is_assembly_placeholder(assembly_name):
        raise ValueError("Not an eligible FG assembly")

    cur.execute("""
        SELECT MIN(ji.id) AS canonical_id,
               COUNT(*) AS item_count
        FROM job_card_items ji
        JOIN job_cards jc ON jc.job_card_no = ji.job_card_no
        WHERE jc.so_no <=> %s
          AND jc.work_order_no <=> %s
          AND jc.customer_name <=> %s
          AND jc.parent_code <=> %s
          AND jc.assembly_name <=> %s
          AND COALESCE(ji.is_deleted, 0) = 0
    """, (
        group["so_no"],
        group["work_order_no"],
        group["customer_name"],
        group["parent_code"],
        group["assembly_name"],
    ))

    result = cur.fetchone() or {}
    if int(result.get("canonical_id") or 0) != item_id:
        raise ValueError("Use primary FG assembly record")

    if lock:
        # Lock the canonical item to serialize FG operations.
        cur.execute("""
            SELECT id
            FROM job_card_items
            WHERE id = %s
              AND COALESCE(is_deleted, 0) = 0
            FOR UPDATE
        """, (item_id,))
        if not cur.fetchone():
            raise ValueError("FG item no longer active")

        # Revalidate canonical identity after obtaining the lock.
        cur.execute("""
            SELECT MIN(ji.id) AS canonical_id
            FROM job_card_items ji
            JOIN job_cards jc ON jc.job_card_no = ji.job_card_no
            WHERE jc.so_no <=> %s
              AND jc.work_order_no <=> %s
              AND jc.customer_name <=> %s
              AND jc.parent_code <=> %s
              AND jc.assembly_name <=> %s
              AND COALESCE(ji.is_deleted, 0) = 0
        """, (
            group["so_no"],
            group["work_order_no"],
            group["customer_name"],
            group["parent_code"],
            group["assembly_name"],
        ))
        result = cur.fetchone() or {}
        if int(result.get("canonical_id") or 0) != item_id:
            raise ValueError("Primary FG record changed; reload")

        # Block operations when any active item in the FG
        # group has already been dispatched.
        cur.execute("""
            SELECT COUNT(*) AS total_dispatched
            FROM job_card_items ji
            JOIN job_cards jc ON jc.job_card_no = ji.job_card_no
            JOIN dispatch_planning_approvals dp
              ON dp.job_card_item_id = ji.id
            WHERE jc.so_no <=> %s
              AND jc.work_order_no <=> %s
              AND jc.customer_name <=> %s
              AND jc.parent_code <=> %s
              AND jc.assembly_name <=> %s
              AND COALESCE(ji.is_deleted, 0) = 0
              AND COALESCE(dp.is_dispatched, 0) = 1
        """, (
            group["so_no"],
            group["work_order_no"],
            group["customer_name"],
            group["parent_code"],
            group["assembly_name"],
        ))
        dispatched = cur.fetchone() or {}
        if int(dispatched.get("total_dispatched") or 0) > 0:
            raise ValueError(
                "FG group already dispatched or partially dispatched"
            )

    return group


def _write_event(cur, item_id, group, event_type, department,
                 old_value, new_value, actor, remark=""):
    cur.execute("""
        INSERT INTO dispatch_fg_event_history
        (job_card_item_id, event_type, department, old_value,
         new_value, actor, remark, so_no, work_order_no,
         parent_code, assembly_name)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (
        item_id, event_type, department, old_value,
        new_value, actor, remark,
        group["so_no"] or "", group["work_order_no"],
        group["parent_code"] or "", group["assembly_name"] or ""
    ))


@bp.get("/api/dispatch-fg-traceability/<int:item_id>")
def fg_state(item_id):
    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        group = _fg_identity(cur, item_id)
        cur.execute("""
            SELECT department, operation_status, started_by,
                   started_at, completed_by, completed_at
            FROM dispatch_fg_operations
            WHERE job_card_item_id = %s
        """, (item_id,))
        operations = cur.fetchall() or []

        cur.execute("""
            SELECT movement_route, route_selected_by, route_selected_at,
                   store_received_by, store_received_at
            FROM dispatch_fg_movement
            WHERE job_card_item_id = %s
        """, (item_id,))
        movement = cur.fetchone() or {"movement_route": "Undecided"}

        for row in operations:
            for col in ("started_at", "completed_at"):
                v = row.get(col)
                row[col] = v.isoformat(sep=" ") if v else ""

        for col in (
            "route_selected_at",
            "store_received_at",
        ):
            v = movement.get(col)
            movement[col] = v.isoformat(sep=" ") if v else ""

        cur.execute("""
            SELECT event_type, department, old_value, new_value,
                   actor, event_at, remark
            FROM dispatch_fg_event_history
            WHERE job_card_item_id = %s
            ORDER BY event_at DESC, id DESC
            LIMIT 100
        """, (item_id,))
        history = cur.fetchall() or []
        for row in history:
            value = row.get("event_at")
            row["event_at"] = value.isoformat(sep=" ") if value else ""

        receipt = None
        client_request_id = (request.args.get("request_id") or "").strip()
        if client_request_id and len(client_request_id) <= 64:
            cur.execute("""
                SELECT qty_moved, to_department, movement_route, source_type
                FROM dispatch_fg_qty_movements
                WHERE job_card_item_id=%s AND request_id=%s
                  AND changed_by_user_id=%s
            """, (item_id, client_request_id, session.get("user_id")))
            receipt = cur.fetchone()

        from routes.dispatch_so_billing import require_legacy_billing

        legacy_sales = False
        if _dispatch_edit_allowed("sales_status"):
            try:
                cur.execute(
                    "SELECT sales_status FROM dispatch_planning_approvals WHERE job_card_item_id=%s",
                    (item_id,),
                )
                clearing = (cur.fetchone() or {}).get("sales_status") == "Done"
                require_legacy_billing(cur, item_id, group, clearing=clearing)
                legacy_sales = True
            except ValueError:
                pass

        return jsonify(
            success=True,
            identity=group,
            operations=operations,
            movement=movement,
            history=history,
            request_receipt=receipt,
            editable={
                "Assembly": _can_edit("Assembly"),
                "Packaging": _can_edit("Packaging"),
                "movement": _movement_permission(),
                "legacy_sales": legacy_sales,
                "store": _store_permission(),
                # NMTG_FG_SALES_DISPATCH_PERMISSIONS_V1
                # Reuse Dispatch Planning authorization rules.
                # NMTG_FG_STAGE_FLOW_ACCESS_V1
                "ppc": _dispatch_edit_allowed("ppc_note"),
                "quality": _dispatch_edit_allowed("quality_note"),
                "sales": _dispatch_edit_allowed("sales_status"),
                "dispatch": _dispatch_edit_allowed("dispatch_note"),
            },
        )
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 409
    finally:
        cur.close()
        conn.close()


@bp.post("/api/dispatch-fg-traceability/operation")
def fg_operation():
    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401

    data = request.get_json(silent=True) or {}
    department = data.get("department")
    action = data.get("action")

    if department not in DEPARTMENTS:
        return jsonify(success=False, error="Invalid department"), 400
    if not _can_edit(department):
        return jsonify(success=False, error="Permission denied"), 403
    if action not in ("Start", "Complete"):
        return jsonify(success=False, error="Invalid action"), 400

    try:
        item_id = int(data.get("item_id"))
    except (ValueError, TypeError):
        return jsonify(success=False, error="Invalid FG ID"), 400

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        group = _fg_identity(cur, item_id, lock=True)
        # NMTG_FGPQ05D_LEGACY_WRITE_GUARD
        # Prevent legacy writes after partial tracking starts.
        cur.execute(
            "SELECT id FROM dispatch_fg_stage_qty "
            "WHERE job_card_item_id=%s LIMIT 1",
            (item_id,)
        )
        fg_pq_has_stage = cur.fetchone() is not None

        cur.execute(
            "SELECT id FROM dispatch_fg_qty_movements "
            "WHERE job_card_item_id=%s LIMIT 1",
            (item_id,)
        )
        fg_pq_has_history = cur.fetchone() is not None

        if fg_pq_has_stage or fg_pq_has_history:
            conn.rollback()
            return jsonify(
                success=False,
                error=(
                    "Partial quantity tracking is active. "
                    "Use the FG quantity-aware workflow."
                )
            ), 409
        actor = _actor()

        # NMTG_FG_ASSEMBLY_PPC_QC_GATE_V1
        # Job Card Traceability remains the source of PPC/QC approvals.
        # Neither operation action can override pending/held/rejected FG.
        if department == "Assembly":
            cur.execute("""
                SELECT
                    COALESCE(ppc_status, 'Pending') AS ppc_status,
                    COALESCE(quality_status, 'Pending') AS quality_status
                FROM dispatch_planning_approvals
                WHERE job_card_item_id=%s
                FOR UPDATE
            """, (item_id,))
            clearance = cur.fetchone() or {}

            ppc_status = str(
                clearance.get("ppc_status") or "Pending"
            ).strip()
            quality_status = str(
                clearance.get("quality_status") or "Pending"
            ).strip()

            blockers = []
            if ppc_status != "Approved":
                blockers.append("PPC: " + ppc_status)
            if quality_status != "Approved":
                blockers.append("Quality: " + quality_status)

            if blockers:
                raise ValueError(
                    "Assembly cannot proceed until PPC and Quality "
                    "are Approved. Current status: "
                    + "; ".join(blockers)
                )

        cur.execute("""
            SELECT operation_status
            FROM dispatch_fg_operations
            WHERE job_card_item_id=%s AND department=%s
            FOR UPDATE
        """, (item_id, department))
        current = cur.fetchone() or {}
        old_status = current.get("operation_status") or "Not Started"
        new_status = "In Progress" if action == "Start" else "Completed"

        if action == "Start" and old_status != "Not Started":
            raise ValueError("Operation already started or completed")
        if action == "Complete" and old_status != "In Progress":
            raise ValueError("Start operation before completing it")

        if department == "Packaging":
            # NMTG_DEV09B_CLUTCH_QC2_GUARD_V1
            # NMTG_DEV09E_CLUTCH_QC2_BOX_RELEASE_V1
            from routes.dispatch_fg_product_flow import (
                require_clutch_qc2_for_packaging
            )
            require_clutch_qc2_for_packaging(
                cur, item_id, group.get("assembly_name")
            )

            cur.execute("""
                SELECT operation_status
                FROM dispatch_fg_operations
                WHERE job_card_item_id=%s AND department='Assembly'
                FOR UPDATE
            """, (item_id,))
            assembly = cur.fetchone() or {}
            if assembly.get("operation_status") != "Completed":
                raise ValueError("Assembly must be completed first")

        if action == "Start":
            cur.execute("""
                INSERT INTO dispatch_fg_operations
                    (job_card_item_id, department, operation_status,
                     so_no, work_order_no, parent_code, assembly_name,
                     started_by, started_at)
                VALUES (%s,%s,'In Progress',%s,%s,%s,%s,%s,NOW())
            """, (
                item_id, department,
                group["so_no"] or "", group["work_order_no"],
                group["parent_code"], group["assembly_name"], actor
            ))
        else:
            cur.execute("""
                UPDATE dispatch_fg_operations
                SET operation_status='Completed',
                    completed_by=%s, completed_at=NOW()
                WHERE job_card_item_id=%s
                  AND department=%s AND operation_status='In Progress'
            """, (actor, item_id, department))
            if cur.rowcount != 1:
                raise ValueError("Operation state changed; reload and retry")

        _write_event(
            cur, item_id, group, "Operation " + action,
            department, old_status, new_status, actor
        )

        auto_approved = False
        if action == "Complete":
            auto_approved = approve_fg_department(
                cur, item_id, department, actor
            )

        conn.commit()
        return jsonify(
            success=True,
            status=new_status,
            updated_by=actor,
            auto_approved=auto_approved
        )

    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        conn.rollback()
        current_app.logger.exception("FG operation update failed")
        return jsonify(success=False, error="FG operation could not be saved"), 500
    finally:
        cur.close()
        conn.close()


# NMTG_FG_MOVEMENT_API_V1

def _movement_permission():
    return (
        _fg_department_allowed("Packaging")
        or _fg_department_allowed("Dispatch")
    )


def _store_permission():
    return _fg_department_allowed("Store")


def _packaging_completed(cur, item_id):
    cur.execute("""
        SELECT operation_status
        FROM dispatch_fg_operations
        WHERE job_card_item_id=%s
          AND department='Packaging'
    """, (item_id,))
    row = cur.fetchone() or {}
    return row.get("operation_status") == "Completed"


@bp.post("/api/dispatch-fg-traceability/movement")
def fg_select_movement():
    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401

    if not _movement_permission():
        return jsonify(success=False, error="Permission denied"), 403

    payload = request.get_json(silent=True) or {}

    try:
        item_id = int(payload.get("item_id"))
    except (ValueError, TypeError):
        return jsonify(success=False, error="Invalid FG ID"), 400

    route = str(payload.get("route") or "").strip()

    if route not in ("Store", "Direct Dispatch", "Wooden Packing"):
        return jsonify(success=False, error="Invalid movement route"), 400

    remark = str(payload.get("remark") or "").strip()[:1000]
    actor = _actor()

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        group = _fg_identity(cur, item_id, lock=True)
        # NMTG_FGPQ05D_LEGACY_WRITE_GUARD
        # Prevent legacy writes after partial tracking starts.
        cur.execute(
            "SELECT id FROM dispatch_fg_stage_qty "
            "WHERE job_card_item_id=%s LIMIT 1",
            (item_id,)
        )
        fg_pq_has_stage = cur.fetchone() is not None

        cur.execute(
            "SELECT id FROM dispatch_fg_qty_movements "
            "WHERE job_card_item_id=%s LIMIT 1",
            (item_id,)
        )
        fg_pq_has_history = cur.fetchone() is not None

        if fg_pq_has_stage or fg_pq_has_history:
            conn.rollback()
            return jsonify(
                success=False,
                error=(
                    "Partial quantity tracking is active. "
                    "Use the FG quantity-aware workflow."
                )
            ), 409

        # NMTG_DEV09B_CLUTCH_QC2_GUARD_V1
        from routes.dispatch_fg_product_flow import (
            require_clutch_qc2_before_downstream
        )
        try:
            require_clutch_qc2_before_downstream(
                group.get("assembly_name"), cur, item_id
            )
        except ValueError as exc:
            raise ValueError(
                f"{exc}. Record the actual movement in the receiving department after QC2 approval."
            ) from exc

        from routes.dispatch_fg_product_flow import movement_destinations, resolve_fg_product_flow
        family = resolve_fg_product_flow(group.get("assembly_name"))["product_family"]
        if route not in movement_destinations(family) and not (family == "LA" and route == "Direct Dispatch"):
            raise ValueError("Movement route is unavailable for this product family")
        if not _packaging_completed(cur, item_id):
            raise ValueError(
                "Complete Packaging before selecting movement route"
            )

        cur.execute("""
            SELECT movement_route, store_received_at
            FROM dispatch_fg_movement
            WHERE job_card_item_id=%s
            FOR UPDATE
        """, (item_id,))

        current = cur.fetchone() or {}
        old_route = current.get("movement_route") or "Undecided"

        if current.get("store_received_at"):
            raise ValueError(
                "Store receipt already recorded; route cannot be changed"
            )

        if old_route == route:
            raise ValueError("Movement route is already " + route)

        if old_route != "Undecided" and not remark:
            raise ValueError("Remark required when changing movement route")

        cur.execute("""
            INSERT INTO dispatch_fg_movement
                (
                    job_card_item_id,
                    movement_route,
                    route_selected_by,
                    route_selected_at,
                    so_no,
                    work_order_no,
                    parent_code,
                    assembly_name
                )
            VALUES (%s,%s,%s,NOW(),%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE
                movement_route=VALUES(movement_route),
                route_selected_by=VALUES(route_selected_by),
                route_selected_at=NOW()
        """, (
            item_id,
            route,
            actor,
            group["so_no"] or "",
            group["work_order_no"],
            group["parent_code"],
            group["assembly_name"]
        ))

        _write_event(
            cur, item_id, group,
            "Movement Route",
            "Movement",
            old_route,
            route,
            actor,
            remark
        )

        from routes.dispatch_fg_gate import _nmtg_auto_internal_billing

        _nmtg_auto_internal_billing(cur, item_id, group, actor)
        conn.commit()

        return jsonify(
            success=True,
            route=route,
            updated_by=actor
        )

    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409

    except Exception:
        conn.rollback()
        current_app.logger.exception("FG movement route update failed")
        return jsonify(
            success=False,
            error="Movement route could not be saved"
        ), 500

    finally:
        cur.close()
        conn.close()


def record_store_receipt(cur, item_id, group, actor):
    """Record physical receipt while retaining any historical route selection."""
    cur.execute("""
        INSERT INTO dispatch_fg_movement
            (job_card_item_id, movement_route, store_received_by, store_received_at,
             so_no, work_order_no, parent_code, assembly_name)
        VALUES (%s, 'Store', %s, NOW(), %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            store_received_by=VALUES(store_received_by),
            store_received_at=VALUES(store_received_at)
    """, (item_id, actor, group['so_no'] or '', group['work_order_no'] or '',
          group['parent_code'] or '', group['assembly_name'] or ''))


@bp.post("/api/dispatch-fg-traceability/store-receipt")
def fg_store_receipt():
    if not _signed_in():
        return jsonify(success=False, error="Login required"), 401

    if not _store_permission():
        return jsonify(success=False, error="Store permission required"), 403

    payload = request.get_json(silent=True) or {}

    try:
        item_id = int(payload.get("item_id"))
    except (ValueError, TypeError):
        return jsonify(success=False, error="Invalid FG ID"), 400

    remark = str(payload.get("remark") or "").strip()[:1000]
    actor = _actor()

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        group = _fg_identity(cur, item_id, lock=True)
        # NMTG_FGPQ05D_LEGACY_WRITE_GUARD
        # Prevent legacy writes after partial tracking starts.
        cur.execute(
            "SELECT id FROM dispatch_fg_stage_qty "
            "WHERE job_card_item_id=%s LIMIT 1",
            (item_id,)
        )
        fg_pq_has_stage = cur.fetchone() is not None

        cur.execute(
            "SELECT id FROM dispatch_fg_qty_movements "
            "WHERE job_card_item_id=%s LIMIT 1",
            (item_id,)
        )
        fg_pq_has_history = cur.fetchone() is not None

        if fg_pq_has_stage or fg_pq_has_history:
            conn.rollback()
            return jsonify(
                success=False,
                error=(
                    "Partial quantity tracking is active. "
                    "Use the FG quantity-aware workflow."
                )
            ), 409

        # NMTG_DEV09B_CLUTCH_QC2_GUARD_V1
        from routes.dispatch_fg_product_flow import (
            require_clutch_qc2_before_downstream
        )
        require_clutch_qc2_before_downstream(
            group.get("assembly_name"), cur, item_id
        )

        if not _packaging_completed(cur, item_id):
            raise ValueError("Packaging is not completed")

        cur.execute("""
            SELECT movement_route, store_received_at
            FROM dispatch_fg_movement
            WHERE job_card_item_id=%s
            FOR UPDATE
        """, (item_id,))

        movement = cur.fetchone() or {}

        if str(movement.get("movement_route") or "Undecided") not in ("Store", "Undecided"):
            raise ValueError("FG is not assigned to Store")

        if movement.get("store_received_at"):
            raise ValueError("Store receipt already confirmed")

        record_store_receipt(cur, item_id, group, actor)

        _write_event(
            cur, item_id, group,
            "Store Receipt",
            "Store",
            "Not Received",
            "Received",
            actor,
            remark
        )

        auto_approved = movement.get("movement_route") == "Store" and approve_fg_department(
            cur, item_id, "Store", actor
        )
        conn.commit()

        return jsonify(
            success=True,
            movement_route="Store",
            store_received=True,
            updated_by=actor,
            auto_approved=auto_approved
        )

    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409

    except Exception:
        conn.rollback()
        current_app.logger.exception("FG Store receipt update failed")
        return jsonify(
            success=False,
            error="Store receipt could not be saved"
        ), 500

    finally:
        cur.close()
        conn.close()
