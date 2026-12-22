# NMTG_FG_DISPATCH_GATE_V2
# Shared FG-level physical dispatch readiness validation.
# Caller supplies an existing transaction cursor.

FG_DISPATCH_STOCK_ROUTES = {
    "Store Received": "Store",
    "Direct Dispatch Pending": "Direct Dispatch",
    "Wooden Packing": "Wooden Packing",
}


# NMTG_DEV09M1_DYNAMIC_CLUTCH_DISPATCH_V1
def _clutch_full_dispatch_blockers(rows, require_wooden, planned_qty):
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

    if require_wooden:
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
    if movement.get('movement_route') not in ('Wooden Packing', 'Store'):
        reasons.append('Select Clutch Wooden Packing or Store route')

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
            operations, False, planned_qty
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
    from routes.dispatch_so_billing import require_legacy_billing
    try:
        require_legacy_billing(cur, item_id, group)
    except ValueError as exc:
        return False, str(exc)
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
        valid_routes = ("Store", "Direct Dispatch", "Wooden Packing")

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
    cursor, item_id, require_sales=True, *, wooden_handoff=False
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

        status = str(approval.get(field) or "Pending").strip()
        # The Traceability handoff records a stage change only. Keep the
        # physical dispatch gate strict even if a caller supplies this flag.
        if status != "Approved" and not (wooden_handoff and not require_sales and status == "Pending"):
            reasons.append(department + " approval not Approved")

    from routes.dispatch_fg_product_flow import resolve_fg_product_flow

    cursor.execute("""
        SELECT jc.so_no, jc.work_order_no, jc.parent_code, jc.assembly_name,
               fm.store_received_at, fm.movement_route
        FROM job_card_items ji
        JOIN job_cards jc ON jc.job_card_no=ji.job_card_no
        LEFT JOIN dispatch_fg_movement fm ON fm.job_card_item_id=ji.id
        WHERE ji.id=%s
    """, (item_id,))
    fg = cursor.fetchone() or {}
    assembly_name = str(fg.get("assembly_name") or "").strip()
    family = resolve_fg_product_flow(assembly_name).get("product_family") if assembly_name else None
    if not family:
        reasons.append("FG product classification could not be verified")

    store_received = bool(fg.get("store_received_at"))
    if store_received and approval.get("store_status") != "Approved":
        reasons.append("Store approval not Approved")

    # Whole-WO dispatch cannot bypass quantities at intermediate locations.
    cursor.execute("""
        SELECT department, qty_available, qty_hold, qty_rejected
        FROM dispatch_fg_stage_qty WHERE job_card_item_id=%s
    """, (item_id,))
    balances = cursor.fetchall()
    if not balances:
        cursor.execute("""
            SELECT 1 FROM dispatch_fg_qty_movements WHERE job_card_item_id=%s LIMIT 1
        """, (item_id,))
        if cursor.fetchone():
            reasons.append("FG movement history requires verified stock balances before dispatch")

    planned_qty = None
    if family == "Clutch" or balances:
        from routes.dispatch_planning import _dispatch_fg_batch

        key = tuple(str(fg.get(field) or "").strip() for field in
                    ("so_no", "work_order_no", "parent_code"))
        if all(key):
            summary = _dispatch_fg_batch(cursor, [fg]).get(key) or {}
            if summary.get("fg_qty_status") == "OK":
                planned_qty = summary.get("calculated_fg_qty")

    route = str(fg.get("movement_route") or "Undecided").strip()
    if not balances:
        if route not in ("Undecided", "Store", "Direct Dispatch", "Wooden Packing"):
            reasons.append("FG movement destination not selected")
        if route == "Store" and not store_received:
            reasons.append("Store receipt not confirmed")
        if route == "Direct Dispatch" and family == "Clutch":
            reasons.append("Direct Dispatch is not allowed for Clutch")
        if route == "Wooden Packing" and family != "Clutch":
            cursor.execute("""
                SELECT operation_status FROM dispatch_fg_operations
                WHERE job_card_item_id=%s AND department='Wooden Packing'
            """, (item_id,))
            if (cursor.fetchone() or {}).get("operation_status") != "Completed":
                reasons.append("Complete Wooden Packing before dispatch")

    if balances:
        stock = {row["department"]: row["qty_available"] for row in balances if row["qty_available"]}
        # NMTG_PARTIAL_DISPATCH_V1
        # Partial dispatch is allowed: stock still at upstream departments no
        # longer blocks. Held or rejected quantity still does, and something
        # must actually be sitting at a dispatch-ready location.
        ready = {d: q for d, q in stock.items() if d in FG_DISPATCH_STOCK_ROUTES}
        if any(row["qty_hold"] or row["qty_rejected"] for row in balances):
            reasons.append("Held or rejected FG quantity requires reconciliation before dispatch")
        elif not ready:
            reasons.append("No FG stock is at a dispatch-ready location")
        if stock.get("Store Received") and not store_received:
            if stock.get("Store Pending"):
                reasons.append("Store receipt is not complete")
            if approval.get("store_status") != "Approved":
                reasons.append("Store approval not Approved")
        if stock:
            cursor.execute("""
                SELECT to_department, SUM(qty_moved) AS received
                FROM dispatch_fg_qty_movements
                WHERE job_card_item_id=%s GROUP BY to_department
            """, (item_id,))
            received = {row["to_department"]: row["received"] for row in cursor.fetchall()}
            if any(quantity > received.get(department, 0) for department, quantity in stock.items()):
                reasons.append("Dispatch stock lacks verified movement history")
        if stock.get("Direct Dispatch Pending") and family == "Clutch":
            reasons.append("Direct Dispatch is not allowed for Clutch")
        if stock.get("Wooden Packing"):
            cursor.execute("""
                SELECT operation_status, operation_qty
                FROM dispatch_fg_operations
                WHERE job_card_item_id=%s AND department='Wooden Packing'
            """, (item_id,))
            wooden = cursor.fetchone() or {}
            if (wooden.get("operation_status") != "Completed"
                    or wooden.get("operation_qty") != stock["Wooden Packing"]):
                reasons.append("Complete Wooden Packing for the tracked quantity before dispatch")

    if family == "Clutch":
        cursor.execute("""
            SELECT department, operation_status, operation_qty
            FROM dispatch_fg_operations
            WHERE job_card_item_id=%s
              AND department IN ('Assembly', 'Assembly QC2', 'Packaging', 'Wooden Packing')
        """, (item_id,))
        reasons.extend(_clutch_full_dispatch_blockers(cursor.fetchall(), route == "Wooden Packing" or (route == "Undecided" and not store_received), planned_qty))

    # NMTG_FINAL_DISPATCH_GATE_FIX_V1
    # Billing must be completed before physical dispatch.
    if not require_sales:
        return reasons

    from routes.dispatch_so_billing import billing_complete, billing_for_fg

    cursor.execute("""
        SELECT sales_status FROM dispatch_planning_approvals WHERE job_card_item_id=%s
    """, (item_id,))
    legacy = (cursor.fetchone() or {}).get("sales_status")
    if not billing_complete(billing_for_fg(cursor, fg), legacy):
        reasons.append("Sales Billing not completed")

    return reasons
