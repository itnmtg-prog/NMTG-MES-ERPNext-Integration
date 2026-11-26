# NMTG_FG_DISPATCH_GATE_V2
# Shared FG-level physical dispatch readiness validation.
# Caller supplies an existing transaction cursor.

# NMTG_DEV09M1_DYNAMIC_CLUTCH_DISPATCH_V1
def _clutch_full_dispatch_blockers(rows, route, planned_qty):
    from decimal import Decimal, InvalidOperation

    reasons = []
    operations = {
        row.get("department"): row for row in rows
    }

    required = {
        "Assembly": "Completed",
        "Assembly QC2": "Approved",
        "Packaging": "Completed",
    }

    if route == "Wooden Packing":
        required["Wooden Packing"] = "Completed"

    try:
        expected = Decimal(str(planned_qty))
        if (
            not expected.is_finite()
            or expected <= 0
            or expected != expected.to_integral_value()
        ):
            raise InvalidOperation
    except (InvalidOperation, ValueError, TypeError):
        expected = None
        reasons.append(
            "Full planned FG quantity could not be verified"
        )

    for department, status in required.items():
        row = operations.get(department) or {}
        actual_status = str(
            row.get("operation_status") or "Not Started"
        )

        if actual_status != status:
            reasons.append(
                department + " must be " + status
            )
            continue

        raw_qty = row.get("operation_qty")
        try:
            qty = Decimal(str(raw_qty))
            if (
                not qty.is_finite()
                or qty <= 0
                or qty != qty.to_integral_value()
            ):
                raise InvalidOperation
        except (InvalidOperation, ValueError, TypeError):
            reasons.append(
                department + " actual quantity is invalid"
            )
            continue

        if expected is not None and qty != expected:
            reasons.append(
                department + " quantity does not match "
                "full planned FG quantity"
            )

    return reasons


# NMTG_DEV09N_BILLING_BEFORE_WOODEN_V1
# Billing is allowed after QC2 and Box Packing, before Wooden.
# The existing whole-FG quantity requirement is preserved.
def fg_clutch_billing_blocking_reasons(cursor, item_id, group):
    reasons = []

    cursor.execute("""
        SELECT
            COALESCE(assembly_status,'Pending') AS assembly_status,
            COALESCE(packaging_status,'Pending') AS packaging_status,
            COALESCE(is_dispatched,0) AS is_dispatched
        FROM dispatch_planning_approvals
        WHERE job_card_item_id=%s
    """, (item_id,))
    approval = cursor.fetchone() or {}

    for label, field in (
        ('Assembly', 'assembly_status'),
        ('Box Packing', 'packaging_status'),
    ):
        if str(approval.get(field) or 'Pending') != 'Approved':
            reasons.append(label + ' approval not Approved')

    if int(approval.get('is_dispatched') or 0):
        reasons.append('FG is already physically dispatched')

    cursor.execute("""
        SELECT movement_route
        FROM dispatch_fg_movement
        WHERE job_card_item_id=%s
    """, (item_id,))
    movement = cursor.fetchone() or {}
    route = str(
        movement.get('movement_route') or 'Undecided'
    ).strip()

    if route not in ('Wooden Packing', 'Store'):
        reasons.append(
            'Select Clutch Wooden Packing or Store route'
        )

    cursor.execute("""
        SELECT department, operation_status, operation_qty
        FROM dispatch_fg_operations
        WHERE job_card_item_id=%s AND department IN (
            'Assembly', 'Assembly QC2', 'Packaging'
        )
    """, (item_id,))
    operations = cursor.fetchall() or []

    planned_qty = None
    try:
        from routes.dispatch_planning import _dispatch_fg_batch

        key = tuple(
            str(group.get(k) or '').strip()
            for k in ('so_no', 'work_order_no', 'parent_code')
        )
        if all(key):
            summary = _dispatch_fg_batch(
                cursor, [dict(group)]
            ).get(key) or {}

            if summary.get('fg_qty_status') == 'OK':
                planned_qty = summary.get('calculated_fg_qty')
    except Exception:
        planned_qty = None

    # Reuse DEV-09M1's tested full quantity checker.
    # The Store branch checks Assembly/QC2/Box Packing only.
    reasons.extend(
        _clutch_full_dispatch_blockers(
            operations, 'Store', planned_qty
        )
    )
    return reasons


# NMTG_DEV09N6_AUTO_BILLING_CHECKPOINT_V1
# Internal JMS status only; does not create a tax invoice.

def _nmtg_billing_qty_reasons(rows, family, planned):
    from decimal import Decimal, InvalidOperation

    expected_states = {
        "Assembly": "Completed",
        "Packaging": "Completed",
    }

    if family == "Clutch":
        expected_states["Assembly QC2"] = "Approved"

    operations = {
        str(row.get("department")): row
        for row in rows
    }

    reasons = []

    try:
        target = Decimal(str(planned))
        if (
            not target.is_finite()
            or target <= 0
            or target != target.to_integral_value()
        ):
            raise InvalidOperation
    except (InvalidOperation, ValueError, TypeError):
        target = None
        reasons.append("Full planned FG quantity unavailable")

    for department, expected_status in expected_states.items():
        row = operations.get(department) or {}

        status = str(
            row.get("operation_status") or "Not Started"
        ).strip()

        if status != expected_status:
            reasons.append(
                department + " must be " + expected_status
            )
            continue

        try:
            actual = Decimal(str(row.get("operation_qty")))
            if (
                not actual.is_finite()
                or actual <= 0
                or actual != actual.to_integral_value()
            ):
                raise InvalidOperation
        except (InvalidOperation, ValueError, TypeError):
            reasons.append(
                department + " actual quantity unavailable"
            )
            continue

        if target is not None and actual != target:
            reasons.append(
                department + " quantity differs from full FG"
            )

    return reasons


def _nmtg_auto_internal_billing(cur, item_id, group, actor):
    # NMTG_ADV_SO_ALLOC_V1: Internal auto billing is whole-WO.
    from routes.dispatch_planning import _advance_has_so_reservations
    if _advance_has_so_reservations(cur, item_id):
        return False, 'SO allocation exists; WO-wide auto billing skipped'
    from routes.dispatch_fg_product_flow import (
        resolve_fg_product_flow
    )
    from routes.dispatch_planning import _dispatch_fg_batch

    name = str(group.get("assembly_name") or "").strip()

    if not name:
        return False, "FG product identity missing"

    family = resolve_fg_product_flow(
        name
    ).get("product_family")

    if not family:
        return False, "FG product family unavailable"

    cur.execute("""
        SELECT
            COALESCE(ppc_status,'Pending') AS ppc_status,
            COALESCE(quality_status,'Pending') AS quality_status,
            COALESCE(assembly_status,'Pending') AS assembly_status,
            COALESCE(packaging_status,'Pending') AS packaging_status,
            COALESCE(sales_status,'Not Done') AS sales_status,
            COALESCE(sales_updated_by,'') AS sales_updated_by,
            sales_updated_at,
            COALESCE(is_dispatched,0) AS is_dispatched
        FROM dispatch_planning_approvals
        WHERE job_card_item_id=%s
        FOR UPDATE
    """, (item_id,))

    row = cur.fetchone() or {}

    if not row:
        return False, "FG approval record missing"

    if int(row.get("is_dispatched") or 0):
        return False, "FG already physically dispatched"

    if str(row.get("sales_status") or "").strip() == "Done":
        return True, "Billing checkpoint already Done"

    if str(row.get("sales_status") or "").strip() != "Not Done":
        return False, "Unexpected Billing status"

    if (
        str(row.get("sales_updated_by") or "").strip()
        or row.get("sales_updated_at") is not None
    ):
        return False, "Existing manual Billing decision retained"

    reasons = []

    for label, field in (
        ("PPC", "ppc_status"),
        ("Quality", "quality_status"),
        ("Assembly", "assembly_status"),
        ("Box Packing", "packaging_status"),
    ):
        if str(row.get(field) or "Pending").strip() != "Approved":
            reasons.append(label + " approval not Approved")

    cur.execute("""
        SELECT movement_route
        FROM dispatch_fg_movement
        WHERE job_card_item_id=%s
    """, (item_id,))

    movement = cur.fetchone() or {}
    route = str(
        movement.get("movement_route") or "Undecided"
    ).strip()

    if family == "Clutch":
        valid_routes = ("Store", "Wooden Packing")
    else:
        valid_routes = ("Store", "Direct Dispatch")

    if route not in valid_routes:
        reasons.append("Product movement route not valid")

    cur.execute("""
        SELECT department, operation_status, operation_qty
        FROM dispatch_fg_operations
        WHERE job_card_item_id=%s
          AND department IN (
              'Assembly', 'Assembly QC2', 'Packaging'
          )
    """, (item_id,))

    operations = cur.fetchall() or []

    key = tuple(
        str(group.get(k) or "").strip()
        for k in ("so_no", "work_order_no", "parent_code")
    )

    planned = None

    if all(key):
        try:
            summary = _dispatch_fg_batch(
                cur, [dict(group)]
            ).get(key) or {}

            if summary.get("fg_qty_status") == "OK":
                planned = summary.get("calculated_fg_qty")
        except Exception:
            planned = None

    reasons.extend(
        _nmtg_billing_qty_reasons(
            operations, family, planned
        )
    )

    if reasons:
        return False, "; ".join(reasons[:4])

    author = (
        "SYSTEM_AUTO_BOX_PACKING:" +
        str(actor or "Unknown")
    )[:255]

    cur.execute("""
        UPDATE dispatch_planning_approvals
        SET sales_status='Done',
            sales_updated_by=%s,
            sales_updated_at=NOW()
        WHERE job_card_item_id=%s
          AND COALESCE(sales_status,'Not Done')='Not Done'
          AND TRIM(COALESCE(sales_updated_by,''))=''
          AND sales_updated_at IS NULL
          AND COALESCE(is_dispatched,0)=0
    """, (author, item_id))

    if cur.rowcount != 1:
        return False, "Billing checkpoint changed; reload"

    from routes.dispatch_fg_traceability import _write_event

    _write_event(
        cur, item_id, group,
        "Auto Internal Billing", "Sales",
        "Not Done", "Done", author,
        "Internal JMS checkpoint only; no invoice generated"
    )

    return True, "Internal Billing checkpoint Done"


def fg_dispatch_blocking_reasons(
    cursor, item_id, require_sales=True
):
    item_id = int(item_id or 0)

    if item_id <= 0:
        return ["Invalid primary FG record"]

    cursor.execute("""
        SELECT
            COALESCE(assembly_status, 'Pending') AS assembly_status,
            COALESCE(packaging_status, 'Pending') AS packaging_status,
            COALESCE(store_status, 'Pending') AS store_status
        FROM dispatch_planning_approvals
        WHERE job_card_item_id=%s
    """, (item_id,))

    approval = cursor.fetchone() or {}

    cursor.execute("""
        SELECT department, operation_status
        FROM dispatch_fg_operations
        WHERE job_card_item_id=%s
          AND department IN ('Assembly', 'Packaging')
    """, (item_id,))

    operations = {
        row["department"]: row["operation_status"]
        for row in (cursor.fetchall() or [])
    }

    reasons = []

    for department, field in (
        ("Assembly", "assembly_status"),
        ("Packaging", "packaging_status"),
    ):
        if operations.get(department) != "Completed":
            reasons.append(
                department + " FG operation not completed"
            )

        if str(
            approval.get(field) or "Pending"
        ).strip() != "Approved":
            reasons.append(
                department + " approval not Approved"
            )

    cursor.execute("""
        SELECT movement_route, store_received_at, so_no, work_order_no, parent_code, assembly_name
        FROM dispatch_fg_movement
        WHERE job_card_item_id=%s
    """, (item_id,))

    movement = cursor.fetchone() or {}
    route = str(
        movement.get("movement_route") or "Undecided"
    ).strip()

    if route == "Store":
        if not movement.get("store_received_at"):
            reasons.append("Store receipt not confirmed")

        if str(
            approval.get("store_status") or "Pending"
        ).strip() != "Approved":
            reasons.append("Store approval not Approved")

    elif route == "Direct Dispatch":
        # Store receipt is not applicable on this route.
        pass

    else:
        if route != "Wooden Packing":
            reasons.append("FG movement destination not selected")

    # DEV-09M1: Actual route and recorded QC2/packing evidence.
    # Do not authorize partial FG dispatch through this endpoint.
    from routes.dispatch_fg_product_flow import (
        resolve_fg_product_flow
    )

    assembly_name = str(
        movement.get("assembly_name") or ""
    ).strip()

    try:
        family = resolve_fg_product_flow(
            assembly_name
        ).get("product_family")
    except Exception:
        family = None

    if not assembly_name or not family:
        reasons.append(
            "FG product classification could not be verified"
        )

    if family == "Clutch":
        if route == "Direct Dispatch":
            reasons.append(
                "Direct Dispatch is not allowed for Clutch"
            )

        if route not in ("Store", "Wooden Packing"):
            reasons.append(
                "Clutch requires Store or Wooden Packing route"
            )

        cursor.execute("""
            SELECT department, operation_status, operation_qty
            FROM dispatch_fg_operations
            WHERE job_card_item_id=%s
              AND department IN (
                  'Assembly',
                  'Assembly QC2',
                  'Packaging',
                  'Wooden Packing'
              )
        """, (item_id,))

        clutch_rows = cursor.fetchall() or []

        # Use the established planned FG quantity calculation.
        # A missing or invalid plan blocks whole-FG dispatch.
        planned_qty = None

        try:
            from routes.dispatch_planning import _dispatch_fg_batch

            key = tuple(
                str(movement.get(field) or "").strip()
                for field in (
                    "so_no",
                    "work_order_no",
                    "parent_code",
                )
            )

            summary = _dispatch_fg_batch(
                cursor, [movement]
            ).get(key) or {}

            if summary.get("fg_qty_status") == "OK":
                planned_qty = summary.get("calculated_fg_qty")
        except Exception:
            planned_qty = None

        reasons.extend(
            _clutch_full_dispatch_blockers(
                clutch_rows, route, planned_qty
            )
        )

    elif route == "Wooden Packing":
        reasons.append(
            "Wooden Packing route is only allowed for Clutch"
        )

    # NMTG_FINAL_DISPATCH_GATE_FIX_V1
    # Billing must be completed before physical dispatch.
    if require_sales:
        cursor.execute("""
            SELECT COALESCE(sales_status, 'Not Done') AS sales_status
            FROM dispatch_planning_approvals
            WHERE job_card_item_id=%s
        """, (item_id,))

        sales_row = cursor.fetchone() or {}

        if str(
            sales_row.get("sales_status") or "Not Done"
        ).strip() != "Done":
            reasons.append("Sales Billing not completed")

    return reasons
