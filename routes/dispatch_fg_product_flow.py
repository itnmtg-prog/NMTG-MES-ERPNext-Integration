# NMTG_FG_PRODUCT_FLOW_DEV09A_V1
# Read-only product routing rules.
# No approvals, dispatch actions or database writes.

PRODUCTS = {
    "LA": "Locking Assembly",
    "TNS": "Tensioner Nut",
    "Clutch": "Freewheel One-Way Clutch",
}

STAGES = {
    "ppc": ("Production SFG Status", "derived"),
    "quality": ("Quality Check 1", "derived"),
    "assembly": ("Assembly", "manual"),
    "assembly_qc": ("Quality Check 2", "pending_implementation"),
    "packaging": ("Box Packing", "manual"),
    "wooden_packing": ("Wooden Packing", "pending_implementation"),
    "store": ("Store", "manual"),
    "dispatch": ("Dispatch", "existing"),
}

PRODUCT_PATHS = {
    "LA": ["ppc", "quality", "assembly", "packaging"],
    "TNS": ["ppc", "quality", "assembly", "packaging"],
    "Clutch": [
        "ppc", "quality", "assembly",
        "assembly_qc", "packaging"
    ],
}



# NMTG_DEV09R3_STANDARD_FALLBACK_V1
# Reuse the existing LA route for all non-special products.

PRODUCTS["Other"] = "Other Product"
PRODUCT_PATHS["Other"] = list(PRODUCT_PATHS["LA"])


def build_product_flow(product, movement_route="Undecided"):
    route = str(movement_route or "Undecided").strip()

    if product not in PRODUCT_PATHS:
        product = "Other"

    path = list(PRODUCT_PATHS[product])
    options = []
    selected = None
    branch_status = "NOT_APPLICABLE"

    if product == "Clutch":
        options = ["Wooden Packing", "Store"]

        if route == "Wooden Packing":
            path.append("wooden_packing")
            selected = route
            branch_status = "SELECTED"

        elif route == "Store":
            path.append("store")
            selected = route
            branch_status = "SELECTED"

        elif route == "Direct Dispatch":
            branch_status = "LEGACY_ROUTE_REVIEW_REQUIRED"

        else:
            branch_status = "AWAITING_SELECTION"

    elif route == "Store":
        path.append("store")

    path.append("dispatch")

    return {
        "classification_status": ("DEFAULT_ROUTE" if product == "Other" else "CLASSIFIED"),
        "product_family": product,
        "product_label": PRODUCTS[product],
        "ordered_stages": [
            {
                "key": key,
                "title": STAGES[key][0],
                "mode": STAGES[key][1],
            }
            for key in path
        ],
        "branch_options": options,
        "selected_branch": selected,
        "branch_status": branch_status,
        "movement_route": route,
        "sales_in_traceability": False,
        "enforcement": "NOT_ENABLED_DEV09A",
    }


def resolve_fg_product_flow(
    assembly_name,
    movement_route="Undecided"
):
    from routes.department_planning import classify_product

    product = classify_product(assembly_name)
    return build_product_flow(product, movement_route)


# NMTG_CLUTCH_QC2_REAL_CHECK_V1
def require_clutch_qc2_before_downstream(assembly_name,
                                         cur=None, item_id=None):
    flow = resolve_fg_product_flow(assembly_name)
    if flow.get("product_family") != "Clutch":
        return
    if cur is None or item_id is None:
        return
    cur.execute(
        "SELECT operation_status FROM dispatch_fg_operations "
        "WHERE job_card_item_id=%s AND department=%s",
        (item_id, "Assembly QC2")
    )
    row = cur.fetchone() or {}
    status = str(row.get("operation_status") or "Not Started").strip()
    if status not in ("Approved", "Completed"):
        raise ValueError(
            "Freewheel Clutch requires Assembly Quality Check 2 "
            "approval before Store, Sales or dispatch. "
            "Current QC2 status: " + status
        )


# NMTG_DEV09E_CLUTCH_QC2_BOX_RELEASE_V1
# Release only Box Packing after approved full-quantity QC2.
# Clutch movement, Store and physical dispatch remain protected.

def require_clutch_qc2_for_packaging(
    cur, item_id, assembly_name, requested_route=None
):
    flow = resolve_fg_product_flow(assembly_name)

    if flow.get("product_family") != "Clutch":
        return

    if requested_route is not None and requested_route not in ("Store", "Wooden Packing"):
        raise ValueError(
            "Clutch Box Packing requires Wooden Packing or Store route. "
            "Direct Dispatch is not allowed for Clutch."
        )

    cur.execute(
        "SELECT COALESCE(is_dispatched, 0) AS dispatched "
        "FROM dispatch_planning_approvals "
        "WHERE job_card_item_id=%s FOR UPDATE",
        (item_id,)
    )

    dispatched = cur.fetchone() or {}

    if int(dispatched.get("dispatched") or 0):
        raise ValueError(
            "Cannot update Box Packing: FG is already dispatched"
        )

    cur.execute(
        "SELECT operation_status, operation_qty "
        "FROM dispatch_fg_operations "
        "WHERE job_card_item_id=%s "
        "AND department='Assembly' FOR UPDATE",
        (item_id,)
    )
    assembly = cur.fetchone() or {}

    if assembly.get("operation_status") != "Completed":
        raise ValueError(
            "Clutch Assembly must be completed before Box Packing"
        )

    cur.execute(
        "SELECT operation_status, operation_qty "
        "FROM dispatch_fg_operations "
        "WHERE job_card_item_id=%s "
        "AND department='Assembly QC2' FOR UPDATE",
        (item_id,)
    )
    qc2 = cur.fetchone() or {}

    status = str(
        qc2.get("operation_status") or "Not Started"
    ).strip()

    if status != "Approved":
        raise ValueError(
            "Clutch Box Packing blocked. Assembly Quality Check 2 "
            "must be Approved. Current QC2 status: " + status
        )

    assembly_qty = assembly.get("operation_qty")
    qc2_qty = qc2.get("operation_qty")

    if assembly_qty is None or qc2_qty is None:
        raise ValueError(
            "Assembly and QC2 quantities must both be recorded"
        )

    if int(assembly_qty) <= 0 or int(qc2_qty) <= 0:
        raise ValueError(
            "Assembly and QC2 quantities must be positive"
        )

    if int(qc2_qty) != int(assembly_qty):
        raise ValueError(
            "Clutch QC2 approved quantity must match completed "
            "Assembly quantity before full-batch Box Packing. "
            "Partial-lot release is not yet enabled."
        )
