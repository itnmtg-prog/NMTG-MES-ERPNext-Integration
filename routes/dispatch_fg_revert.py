"""FG stage reversal eligibility and compensating ledger writes."""

from collections import Counter
from uuid import UUID

from routes import dispatch_fg_stage_flow as flow
from routes.dispatch_fg_product_flow import resolve_fg_product_flow

REVERSAL = "FG_STAGE_REVERSAL"
REFERENCE = "Reverses FG movement #"
REQUEST_EVENT = "FG Revert Request"
STAGE_DEPARTMENTS = {
    "assembly": "Assembly",
    "assembly_pack": "Packaging",
    "assembly_qc": "Assembly QC2",
    "packaging": "Packaging",
    "wooden_packing": "Wooden Packing",
    "store": "Store Pending",
}
PACKING_ROUTES = {
    "Store Pending": "Store",
    "Wooden Packing": "Wooden Packing",
    "Direct Dispatch Pending": "Direct Dispatch",
}


def read_positive_integer(value, label):
    raw = str(value if value is not None else "").strip()
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 19 or int(raw) <= 0:
        raise ValueError(label + " must be a positive whole number")
    return int(raw)


def read_request_id(value, required):
    if not value and not required:
        return None
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError) as exc:
        raise ValueError("A valid reversal request ID is required") from exc


def _read_state(cur, item_id, lock):
    suffix = " FOR UPDATE" if lock else ""
    data = {}
    for key, table in (
        ("approval", "dispatch_planning_approvals"),
        ("operations", "dispatch_fg_operations"),
        ("balances", "dispatch_fg_stage_qty"),
        ("movements", "dispatch_fg_qty_movements"),
        ("legacy", "dispatch_fg_movement"),
    ):
        cur.execute(f"SELECT * FROM {table} WHERE job_card_item_id=%s" + suffix, (item_id,))
        data[key] = cur.fetchall() or []
    return (
        next(iter(data["approval"]), {}),
        {row["department"]: row for row in data["operations"]},
        {row["department"]: row for row in data["balances"]},
        data["movements"],
        next(iter(data["legacy"]), {}),
    )


def _history(movements):
    originals = {row["id"]: row for row in movements if row["source_type"] != REVERSAL}
    returned = Counter()
    for row in movements:
        if row["source_type"] != REVERSAL:
            continue
        prefix, sep, _ = (row["remarks"] or "").partition(": ")
        ref = prefix.removeprefix(REFERENCE)
        original = originals.get(int(ref)) if prefix.startswith(REFERENCE) and ref.isascii() and ref.isdecimal() and len(ref) <= 19 else None
        if (not sep or not original or row["from_department"] != original["to_department"]
                or row["to_department"] != original["from_department"] or row["qty_moved"] <= 0):
            raise ValueError("FG reversal history requires reconciliation")
        returned[original["id"]] += row["qty_moved"]
        if returned[original["id"]] > original["qty_moved"]:
            raise ValueError("FG reversal history exceeds the original movement")
    incoming = Counter()
    outgoing = Counter()
    for move_id, row in originals.items():
        net = row["qty_moved"] - returned[move_id]
        incoming[row["to_department"]] += net
        outgoing[row["from_department"]] += net
    return originals, returned, incoming, outgoing


def _approval_reason(approval, department):
    status, note, author, _ = flow.AUTO_STATUS_FIELDS[department]
    return flow._revert_approval_reason(department, approval.get(status), approval.get(author), approval.get(note))


def _stock_block(balance, department):
    if balance.get("qty_hold") or balance.get("qty_rejected"):
        return department + " has held or rejected stock requiring reconciliation"
    return ""


def _billing_block(cur, item_id, group, approval, lock):
    if approval.get("sales_status") == "Done":
        return "Sales Billing is marked Done and requires reconciliation"
    cur.execute("""
        SELECT id FROM dispatch_so_billing_entries
        WHERE fg_item_id=%s OR (so_no=%s AND work_order_no=%s AND fg_item_code=%s)
        LIMIT 1
    """ + (" FOR UPDATE" if lock else ""), (
        item_id, group.get("so_no") or "", group["work_order_no"], group["parent_code"],
    ))
    return "Recorded Billing requires reconciliation before reverting FG" if cur.fetchone() else ""


def _normal_reason(stage, has_qc2, ops, approval, balances, incoming, outgoing, legacy):
    def status(department):
        return ops.get(department, {}).get("operation_status") or "Not Started"

    department = STAGE_DEPARTMENTS[stage]
    if stage == "store":
        if incoming["Store Received"]:
            return "Select a Store receipt below to return its verified available quantity"
        if legacy.get("store_received_at") or balances.get("Store Received", {}).get("qty_available"):
            return "Store receipt has no verified receipt movement and requires reconciliation"
        return "No Store receipt is recorded"
    if stage == "assembly_qc" and not has_qc2:
        return "Quality Check 2 is only for Freewheel Clutch"
    if stage == "assembly_pack" and balances:
        return "Revert Box Packing and Assembly separately for tracked stock"
    if stage == "assembly_pack" and has_qc2:
        return "Revert Clutch Box Packing and Assembly separately"
    required = ("Approved",) if stage == "assembly_qc" and balances else (
        ("Approved", "On Hold", "Rejected") if stage == "assembly_qc" else ("Completed",)
    )
    if stage in ("assembly", "packaging", "wooden_packing"):
        required += ("In Progress",)
    if status(department) not in required:
        if stage == "assembly_qc" and status(department) in ("On Hold", "Rejected"):
            return "Quality Check 2 has held or rejected stock requiring reconciliation"
        label = "Quality Check 2" if stage == "assembly_qc" else department
        return label + (" has no decision to revert" if stage == "assembly_qc" else " has no operation to revert")
    if stage == "assembly_pack" and status("Assembly") != "Completed":
        return "Assembly is not completed"
    for name in (department, "Assembly") if stage == "assembly_pack" else (department,):
        reason = _stock_block(balances.get(name, {}), name)
        if reason:
            return reason
        if balances and balances.get(name, {}).get("qty_moved_out", 0) != outgoing[name]:
            return name + " balance does not match recorded movements"
        if outgoing[name]:
            return "Return eligible downstream stock before reverting " + name
    if stage in ("assembly", "assembly_pack") and status("Assembly QC2") != "Not Started":
        return "Revert Quality Check 2 before reverting Assembly"
    if stage in ("assembly", "assembly_qc") and status("Packaging") != "Not Started":
        return "Revert Packaging before reverting " + ("QC2" if stage == "assembly_qc" else "Assembly")
    if stage in ("packaging", "assembly_pack") and status("Wooden Packing") != "Not Started":
        return "Revert Wooden Packing before reverting Box Packing"
    if stage == "packaging" and balances and status(department) == "Completed":
        if balances.get(department, {}).get("qty_available") != ops[department].get("operation_qty"):
            return "Box Packing stock does not match its completed quantity"
    if stage in ("assembly", "assembly_pack", "assembly_qc", "packaging") and legacy.get("store_received_at"):
        return "Received Store stock requires reconciliation before reversal"
    if stage in ("assembly", "assembly_pack", "packaging") and not balances and flow._route_of(legacy) != "Undecided":
        return "Legacy movement has no verified stock balance and requires reconciliation"
    if stage == "wooden_packing" and balances:
        available = balances.get(department, {}).get("qty_available", 0)
        recorded_qty = ops[department].get("operation_qty")
        if (not available or available != incoming[department] or
                (status(department) == "Completed" and available != recorded_qty) or
                (status(department) == "In Progress" and (recorded_qty or 0) > available)):
            return "Wooden Packing stock does not match the recorded operation and movement history"
    release = ("Packaging", "Assembly") if stage == "assembly_pack" else (department,)
    for name in release:
        if name in ("Assembly", "Packaging"):
            reason = _approval_reason(approval, name)
            if reason:
                return reason
    return ""


def _linked_movement(stage, row, has_qc2):
    source, target, kind = row["from_department"], row["to_department"], row["source_type"]
    if stage == "assembly":
        return source == "Assembly" and kind == "FG_PARTIAL" and target == (
            "Assembly QC2" if has_qc2 else "Packaging"
        )
    if stage == "assembly_qc":
        return has_qc2 and source == "Assembly QC2" and target == "Packaging" and kind == "FG_QC2_PARTIAL"
    if stage == "store" and kind == "FG_STORE_RECEIPT":
        return source in ("Store Pending", "Packaging") and target == "Store Received"
    if source != "Packaging" or target not in PACKING_ROUTES or kind != "FG_PACKING_ROUTE":
        return False
    return stage == "packaging" or (stage == "wooden_packing" and target == "Wooden Packing") or (
        stage == "store" and target == "Store Pending"
    )


def _return_reason(row, routes, ops, approval, balances, incoming, outgoing, legacy):
    source, target = row["from_department"], row["to_department"]
    if target == "Store Received" and row["movement_route"] != "Store":
        return "The recorded Store receipt route requires reconciliation"
    if target in PACKING_ROUTES and (
        row["movement_route"] != PACKING_ROUTES[target] or row["movement_route"] not in routes
    ):
        return "The recorded movement route requires reconciliation for this product family"
    if row["qty_hold"] or row["qty_rejected"]:
        return "The original movement includes held or rejected stock"
    if source not in balances or target not in balances:
        return "Original movement has no verified source and destination balances"
    for name in (source, target):
        balance = balances[name]
        reason = _stock_block(balance, name)
        if reason:
            return reason
        if balance["qty_moved_out"] != outgoing[name]:
            return name + " balance does not match recorded movements"
    source_available = balances[source]["qty_available"]
    if incoming[source] and source_available != incoming[source] - outgoing[source]:
        return source + " stock does not match verified incoming movements"
    if source == "Packaging" and not incoming[source]:
        packing = ops.get(source, {})
        if packing.get("operation_status") == "Completed" and (
            source_available + outgoing[source] != packing.get("operation_qty")
        ):
            return "Box Packing stock does not match its completed quantity"
    if target == "Store Received":
        reason = _approval_reason(approval, "Store")
        if reason:
            return reason
        if outgoing[target]:
            return "Store Received has already moved stock downstream"
    elif source == "Packaging" and legacy.get("store_received_at"):
        return "Store receipt is finalized. Reverse the verified Store receipt before returning stock to Box Packing"
    if target == "Store Pending":
        if approval.get("store_status") not in (None, "", "Pending"):
            return "Store approval must be reconciled before returning pending stock"
    status = ops.get(target, {}).get("operation_status") or "Not Started"
    if status != "Not Started":
        return target + " has a dependent operation or QC decision (" + status + ")"
    if target == "Packaging" and approval.get("packaging_status") not in (None, "", "Pending"):
        return "Box Packing approval must be reconciled before returning this stock"
    if target != "Store Pending" and outgoing[target]:
        return target + " has already moved stock downstream"
    if balances[target]["qty_available"] != incoming[target] - outgoing[target] or not incoming[target]:
        return target + " stock does not match verified incoming movements"
    if source == "Assembly":
        return _approval_reason(approval, "Assembly")
    if source == "Packaging":
        if ops.get("Packaging", {}).get("operation_status") in ("On Hold", "Rejected"):
            return "Box Packing has a hold or rejection requiring reconciliation"
        if approval.get("packaging_status") in ("On Hold", "Rejected"):
            return "Box Packing approval requires reconciliation"
    return ""


def plan(cur, item_id, group, stage, *, lock=False, actor_id=None, request_id=None):
    approval, ops, balances, movements, legacy = _read_state(cur, item_id, lock)
    department = STAGE_DEPARTMENTS[stage]
    originals, returned, incoming, outgoing = _history(movements)
    product_flow = resolve_fg_product_flow(group["assembly_name"])
    has_qc2 = any(entry["key"] == "assembly_qc" for entry in product_flow["ordered_stages"])

    available = balances.get(department, {}).get("qty_available")
    operation_qty = ops.get(department, {}).get("operation_qty")
    if not balances and flow._route_of(legacy) == "Undecided":
        available = operation_qty
    elif stage == "assembly" and available is None:
        packing = balances.get("Packaging", {})
        if (operation_qty and packing.get("qty_available") == operation_qty and not outgoing["Packaging"]
                and not packing.get("qty_hold") and not packing.get("qty_rejected")):
            available = operation_qty
    common_reason = ""
    if approval.get("is_dispatched") or any(row["source_type"] == "FG_ACTUAL_DISPATCH" for row in movements):
        common_reason = "Physically dispatched FG cannot be reverted"
    elif movements and not balances:
        common_reason = "Movement history exists without a verified stock ledger"
    else:
        common_reason = _billing_block(cur, item_id, group, approval, lock)

    normal_reason = common_reason or _normal_reason(
        stage, has_qc2, ops, approval, balances, incoming, outgoing, legacy,
    )
    store_history_verified = all(
        row["to_department"] == "Store Received" and row["source_type"] == "FG_STORE_RECEIPT"
        for row in originals.values() if row["from_department"] == "Store Pending"
    )
    transfers = []
    for row in sorted(originals.values(), key=lambda row: row["id"], reverse=True):
        qty = row["qty_moved"] - returned[row["id"]]
        if qty <= 0 or not _linked_movement(stage, row, has_qc2):
            continue
        target = row["to_department"]
        reason = common_reason or _return_reason(
            row, product_flow["branch_options"], ops, approval, balances, incoming, outgoing, legacy,
        )
        if not reason and target == "Store Pending" and not store_history_verified:
            reason = "Store Pending has outbound movements requiring reconciliation"
        # Pending Store stock is pooled. Reserve all received units against each
        # original when determining the quantity guaranteed to remain unreceived.
        consumed = outgoing[target]
        reversible = max(0, qty - consumed)
        if not reason and not reversible:
            reason = "Remaining stock from this movement cannot be verified independently of received stock"
        transfers.append({
            "id": str(row["id"]),
            "source": row["from_department"],
            "destination": row["to_department"],
            "moved_qty": row["qty_moved"],
            "returned_qty": returned[row["id"]],
            "available_qty": balances.get(target, {}).get("qty_available"),
            "destination_moved_qty": consumed,
            "reversible_qty": 0 if reason else reversible,
            "reason": reason,
        })
    moved = outgoing[department]
    if stage == "store":
        available = (sum(balances.get(name, {}).get("qty_available", 0)
                         for name in ("Store Pending", "Store Received")) if balances else None)
        moved = incoming[department] + incoming["Store Received"] - outgoing[department]
    result = {
        "available_qty": available,
        "moved_qty": moved,
        "normal": {
            "eligible": not normal_reason,
            "reason": normal_reason,
            "reversible_qty": (available or 0) if not normal_reason else 0,
        },
        "transfers": transfers,
    }
    if request_id:
        result["recorded"] = _was_saved(cur, item_id, request_id, actor_id, lock)
    return result


def _was_saved(cur, item_id, request_id, actor_id=None, lock=False):
    actor_filter = " AND changed_by_user_id=%s" if actor_id is not None else ""
    params = (item_id, request_id, REVERSAL)
    if actor_id is not None:
        params += (actor_id,)
    cur.execute("""
        SELECT id FROM dispatch_fg_qty_movements
        WHERE job_card_item_id=%s AND request_id=%s AND source_type=%s
    """ + actor_filter + (" FOR UPDATE" if lock else ""), params)
    if cur.fetchone():
        return True
    key = str(actor_id) + ":" + request_id if actor_id is not None else request_id
    comparator = "new_value=%s" if actor_id is not None else "RIGHT(new_value, 36)=%s"
    cur.execute(
        "SELECT id FROM dispatch_fg_event_history WHERE job_card_item_id=%s AND event_type=%s AND "
        + comparator + " LIMIT 1" + (" FOR UPDATE" if lock else ""),
        (item_id, REQUEST_EVENT, key),
    )
    return cur.fetchone() is not None


def apply(cur, item_id, group, stage, actor, actor_id, remark, payload):
    original_id = payload.get("movement_id")
    request_id = read_request_id(payload.get("request_id"), original_id is not None)
    if request_id and _was_saved(cur, item_id, request_id, lock=True):
        raise ValueError("Duplicate reversal request")
    eligibility = plan(cur, item_id, group, stage, lock=True)
    if original_id is None:
        # Older normal-revert callers included the stage quantity without a request ID.
        if request_id and payload.get("qty") is not None:
            raise ValueError("Select an original movement for a quantity reversal")
        if not eligibility["normal"]["eligible"]:
            raise ValueError(eligibility["normal"]["reason"])
        status = flow.REVERT_HANDLERS[stage](cur, item_id, group, actor, remark)
        if request_id:
            flow._write_event(cur, item_id, group, REQUEST_EVENT, STAGE_DEPARTMENTS[stage],
                              "", str(actor_id) + ":" + request_id, actor, remark)
        return {"status": status}

    original = str(read_positive_integer(original_id, "Original movement"))
    qty = read_positive_integer(payload.get("qty"), "Revert quantity")
    transfer = next((entry for entry in eligibility["transfers"] if entry["id"] == original), None)
    if not transfer:
        raise ValueError("The selected original movement is no longer reversible")
    if transfer["reason"]:
        raise ValueError(transfer["reason"])
    if qty > transfer["reversible_qty"]:
        raise ValueError("Revert quantity exceeds the verified reversible quantity")
    cur.execute("SELECT id FROM dispatch_fg_qty_movements WHERE request_id=%s FOR UPDATE", (request_id,))
    if cur.fetchone():
        raise ValueError("Duplicate reversal request")
    return _return_stock(cur, item_id, group, actor, actor_id, remark, request_id, transfer, qty)


def _return_stock(cur, item_id, group, actor, actor_id, remark, request_id, transfer, qty):
    source, target = transfer["source"], transfer["destination"]
    cur.execute("""
        UPDATE dispatch_fg_stage_qty SET qty_available=qty_available-%s
        WHERE job_card_item_id=%s AND department=%s AND qty_available>=%s
          AND qty_hold=0 AND qty_rejected=0 AND qty_moved_out=%s
    """, (qty, item_id, target, qty, transfer["destination_moved_qty"]))
    if cur.rowcount != 1:
        raise ValueError("Destination stock changed. Refresh and retry")
    cur.execute("""
        UPDATE dispatch_fg_stage_qty SET qty_available=qty_available+%s, qty_moved_out=qty_moved_out-%s
        WHERE job_card_item_id=%s AND department=%s AND qty_moved_out>=%s
          AND qty_hold=0 AND qty_rejected=0
    """, (qty, qty, item_id, source, qty))
    if cur.rowcount != 1:
        raise ValueError("Source stock changed. Refresh and retry")
    cur.execute("""
        INSERT INTO dispatch_fg_qty_movements
            (job_card_item_id, from_department, to_department, qty_moved, movement_route, source_type,
             request_id, changed_by_user_id, changed_by, remarks)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (item_id, target, source, qty, "Store" if target == "Store Received" else PACKING_ROUTES.get(target),
          REVERSAL, request_id, actor_id, actor, REFERENCE + transfer["id"] + ": " + remark))
    if target == "Store Received":
        _reopen_store_receipt(cur, item_id, group, actor, remark)
    else:
        _update_source_operation(cur, item_id, group, source, actor, remark)
    return {"status": "Stock returned", "returned_qty": qty, "original_movement_id": transfer["id"]}


def _reopen_store_receipt(cur, item_id, group, actor, remark):
    flow._release_auto_status(cur, item_id, "Store")
    cur.execute("""
        UPDATE dispatch_fg_movement
        SET store_received_at=NULL, store_received_by=NULL
        WHERE job_card_item_id=%s AND store_received_at IS NOT NULL
    """, (item_id,))
    if cur.rowcount:
        flow._write_event(cur, item_id, group, "Stage Revert", "Store",
                          "Received", "Receipt Reopened", actor, remark)


def _update_source_operation(cur, item_id, group, source, actor, remark):
    status = flow._operation_status(cur, item_id, source, lock=True)
    if source == "Packaging" and status != "In Progress":
        # Physically packed stock remains packed when only its location changes.
        return
    if source == "Assembly":
        flow._release_auto_status(cur, item_id, source)
    cur.execute("""
        SELECT qty_moved_out FROM dispatch_fg_stage_qty WHERE job_card_item_id=%s AND department=%s
    """, (item_id, source))
    if cur.fetchone()["qty_moved_out"]:
        flow._sync_operation_from_ledger(
            cur, item_id, group, source, actor, remark,
            "Approved" if source == "Assembly QC2" else None, event_type="Stage Revert"
        )
    elif status and status != "Not Started":
        flow._reset_operation(cur, item_id, source)
        flow._write_event(cur, item_id, group, "Stage Revert", source, status, "Not Started", actor, remark)
