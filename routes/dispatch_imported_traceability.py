"""Dedicated LOCAL stage operations for imported lines without a verified JMS FG."""
from collections import Counter
from hashlib import sha256
import json
from uuid import UUID

from flask import Blueprint, abort, current_app, jsonify, request, session

from db import DB_CONFIG, get_connection
from routes.dispatch_fg_product_flow import resolve_fg_product_flow
from routes.dispatch_fg_stage_flow import _combined_packing_upstream, _stage_permission
from routes.dispatch_fg_traceability import _actor
from routes.dispatch_traceability_imports import (
    exact_identifier, import_catalog, line_ref, normalized, quantity, search_match, search_record,
)

bp = Blueprint("imported_traceability", __name__, url_prefix="/api/dispatch-planning/traceability/imports")
WORKFLOWS = "dispatch_source_fg_workflows"
EVENTS = "dispatch_source_fg_stage_events"
TABLES = {"wo": "dispatch_wo_so_source_lines", "so": "dispatch_so_source_lines"}
LABELS = {
    "ppc": "Production SFG", "quality": "Quality Check 1", "assembly": "Assembly",
    "assembly_pack": "Assembly + Box Packing", "assembly_qc": "Quality Check 2",
    "packaging": "Box Packing", "wooden_packing": "Wooden Packing", "store": "Store",
    "dispatch": "Dispatch",
}
STOCK = {
    "assemble_and_pack": ("Assembly", "Packaging", "assembly_pack"),
    "assemble_for_inspection": ("Assembly", "Assembly QC2", "assembly"),
    "qc2_approve": ("Assembly QC2", "Awaiting Box Packing", "assembly_qc"),
    "qc2_hold": ("Assembly QC2", "QC2 Hold", "assembly_qc"),
    "qc2_reject": ("Assembly QC2", "QC2 Rejected", "assembly_qc"),
    "box_pack": ("Awaiting Box Packing", "Packaging", "packaging"),
    "transfer_store": ("Packaging", "Store Pending", "packaging"),
    "transfer_wooden": ("Packaging", "Wooden Packing", "packaging"),
    "receive_store": ("Store Pending", "Store Received", "store"),
    "complete_wooden": ("Wooden Packing", "Wooden Packed", "wooden_packing"),
}


@bp.before_request
def local_session():
    # NMTG_IMPORTED_TRACEABILITY_LAN_V1
    # Hostname restriction removed so LAN clients can reach this feature.
    # The local-database requirement below still keeps the workflow off
    # any remote database.
    if DB_CONFIG["host"] not in ("localhost", "127.0.0.1", "::1"):
        abort(404)
    if not session.get("user_id"):
        return jsonify(success=False, error="Login required"), 401


def _show_rates():
    return str(session.get("role") or "").strip().lower() == "admin"


@bp.get("")
def search():
    term = str(request.args.get("q") or "").strip()
    scope = request.args.get("scope", "all")
    if len(term) > 100 or scope not in ("all", "so", "wo"):
        return jsonify(success=False, error="Invalid import search"), 400
    if len(term) < 2:
        return jsonify(success=True, wo_records=[], so_records=[])

    with get_connection() as conn, conn.cursor(dictionary=True) as cur:
        conn.start_transaction(readonly=True)
        hits = [line for line in import_catalog(cur) if search_match(line, term, scope)]
        conn.rollback()
    identifier_fields = ("so_no", "work_order_no") if scope == "all" else (
        "so_no" if scope == "so" else "work_order_no",
    )
    exact = [line for line in hits if any(exact_identifier(row, term, identifier_fields) for row in line.rows)]
    records = [search_record(line, _show_rates()) for line in (exact or hits[:40])]
    return jsonify(success=True, wo_records=[row for row in records if row["kind"] == "wo"],
                   so_records=[row for row in records if row["kind"] == "so"],
                   so_truncated=not exact and len(hits) > 40, show_so_rates=_show_rates())


def _find(cur, kind, source_id):
    if kind not in TABLES:
        abort(404)
    cur.execute(f"SELECT so_no FROM {TABLES[kind]} WHERE id=%s", (source_id,))
    row = cur.fetchone()
    if not row:
        abort(404)
    ref = (kind, source_id)
    so_no = normalized(row["so_no"])
    # Malformed or blank identifiers still use the complete identity catalog.
    scope = so_no if so_no and so_no == str(row["so_no"]).strip().upper() and ' ' not in so_no else None
    for line in import_catalog(cur, scope):
        if ref == line.anchor or any(line_ref(row) == ref for row in line.rows):
            return line
    abort(404)


def _workflow(cur, line, lock=False):
    kind, source_id = line.anchor
    column = "source_line_id" if kind == "wo" else "so_source_line_id"
    if lock:
        # Serialize initialization and writes by the exact immutable import row.
        cur.execute(f"SELECT id FROM {TABLES[kind]} WHERE id=%s FOR UPDATE", (source_id,))
        if not cur.fetchone():
            abort(404)
    cur.execute(f"SELECT id, planned_qty FROM {WORKFLOWS} WHERE {column}=%s" + (" FOR UPDATE" if lock else ""),
                (source_id,))
    return cur.fetchone(), column


def _events(cur, workflow):
    if not workflow:
        return []
    cur.execute(f"SELECT * FROM {EVENTS} WHERE workflow_id=%s ORDER BY id", (workflow["id"],))
    return cur.fetchall()


def _stamp(value):
    return value.isoformat(sep=" ", timespec="seconds") if value else ""


class Ledger:
    def __init__(self, line, workflow, events):
        self.plan = int(workflow["planned_qty"]) if workflow and workflow["planned_qty"] else line.planned_qty
        self.flow = resolve_fg_product_flow(line.description)
        self.clutch = self.flow["product_family"] == "Clutch"
        self.balance = Counter({"Assembly": self.plan or 0})
        self.outgoing = Counter()
        self.events = events
        self.originals = {}
        self.returned = Counter()
        self.latest = {}
        self.legacy = {}

        legacy_assembly = next((event for event in reversed(events) if event["stage_key"] == "assembly"), {})
        for event in events:
            key = event["stage_key"]
            count = int(event["quantity"] or 0)
            if key in STOCK:
                source, destination, stage = STOCK[key]
                self.originals[event["id"]] = (source, destination, stage, count, key)
                self._move(source, destination, count)
                self.latest[stage] = event
            elif key == "assembly" and event is legacy_assembly and event["to_status"] == "Completed" and count:
                # The older workflow recorded Assembly separately from route selection.
                # Retain the actual assembled quantity and original event identity.
                destination = "Assembly QC2" if self.clutch else "Awaiting Box Packing"
                stage = "assembly" if self.clutch else "assembly_pack"
                self.originals[event["id"]] = ("Assembly", destination, stage, count, "legacy_assembly")
                self._move("Assembly", destination, count)
                self.latest["assembly"] = event
            elif key == "stock_return":
                original = event["reverses_event_id"]
                source, destination, stage, _, _ = self.originals[original]
                self.returned[original] += count
                self._move(source, destination, -count)
                self.latest[stage] = event
            elif key in LABELS or key == "movement":
                if key != "assembly":
                    self.legacy[key] = event
                self.latest[key] = event

    def _move(self, source, destination, count):
        self.balance[source] -= count
        self.balance[destination] += count
        self.outgoing[source] += count

    def upstream(self):
        return _combined_packing_upstream({
            "ppc_status": self.legacy.get("ppc", {}).get("to_status"),
            "quality_status": self.legacy.get("quality", {}).get("to_status"),
        })

    def stage_action(self, stage, count, payload):
        if stage == "assembly_pack" and not self.clutch:
            action = "box_pack" if self.balance["Awaiting Box Packing"] else "assemble_and_pack"
        elif stage == "assembly" and self.clutch:
            action = "assemble_for_inspection"
        elif stage == "assembly_qc" and self.clutch:
            action = {"Approved": "qc2_approve", "On Hold": "qc2_hold",
                      "Rejected": "qc2_reject"}.get(payload.get("decision"))
            if not action:
                raise ValueError("Record the actual Quality Check 2 decision")
            if action != "qc2_approve" and not str(payload.get("remark") or "").strip():
                raise ValueError("Record the reason for the inspection hold or rejection")
        else:
            action = {"packaging": "box_pack", "wooden_packing": "complete_wooden"}.get(stage)
        if not action:
            raise ValueError("This stage does not accept an imported-record entry")
        return self.check_stock(action, count)

    def check_stock(self, action, count):
        self.upstream()
        source, _, _ = STOCK[action]
        if source == "Assembly" and self.plan is None:
            return action
        if count > self.balance[source]:
            raise ValueError(f"Quantity exceeds available {source} stock ({max(0, self.balance[source])} Nos.)")
        return action

    def reversal(self, stage):
        transfers = []
        for event_id, (source, destination, department, count, action) in reversed(self.originals.items()):
            if stage != department:
                continue
            remaining = count - self.returned[event_id]
            if remaining <= 0:
                continue
            # After stock is pooled, reserve downstream consumption against
            # each original movement before offering an attributable return.
            consumed = self.outgoing[destination]
            allowed = max(0, min(self.balance[destination], remaining - consumed))
            transfers.append(dict(id=str(event_id), source=source, destination=destination, moved_qty=count,
                                  returned_qty=self.returned[event_id], available_qty=self.balance[destination],
                                  destination_moved_qty=consumed, reversible_qty=allowed,
                                  reason="" if allowed else "Revert dependent downstream activity first."))
        return dict(available_qty=sum(row["reversible_qty"] for row in transfers),
                    moved_qty=sum(row["moved_qty"] - row["returned_qty"] for row in transfers),
                    normal=dict(eligible=False, reason="Select a recorded quantity to revert.", reversible_qty=0),
                    transfers=transfers)

    def wooden_handoff_quantity(self):
        self.upstream()
        departments = self.departments()
        qty = self.balance["Wooden Packed"]
        if not qty or departments["wooden_packing"]["operation_status"] != "Completed":
            raise ValueError("Complete Wooden Box Pack for the verified available quantity")
        if (departments["assembly"]["operation_status"] != "Completed"
                or departments["packaging"]["operation_status"] != "Completed"
                or self.balance["Store Pending"] or self.balance["QC2 Hold"] or self.balance["QC2 Rejected"]
                or qty + self.balance["Store Received"] != self.plan
                or self.outgoing["Wooden Packing"] != qty):
            raise ValueError("All quantities must reconcile before advancing to Dispatch")
        return qty

    def wooden_handoff_recorded(self, qty):
        completion = self.latest.get("wooden_packing", {})
        return any(event["stage_key"] == "wooden_dispatch_handoff" and event["id"] > completion.get("id", 0)
                   and event["quantity"] == qty for event in self.events)

    def departments(self):
        assembled = self.outgoing["Assembly"]
        packed = self.balance["Packaging"] + self.outgoing["Packaging"]
        checked = self.outgoing["Assembly QC2"]
        wooden = self.balance["Wooden Packed"]
        received = self.balance["Store Received"]
        quality_qty = self.balance["Awaiting Box Packing"] + self.outgoing["Awaiting Box Packing"]
        progress = {
            "assembly": (assembled, "Completed" if assembled and not self.balance["Assembly"] else "In Progress"),
            "packaging": (packed, "Completed" if packed and packed == self.plan else "In Progress"),
            "assembly_qc": (checked, "Rejected" if self.balance["QC2 Rejected"] else
                            "On Hold" if self.balance["QC2 Hold"] else
                            "Approved" if quality_qty and quality_qty == self.plan else "In Progress"),
            "wooden_packing": (wooden, "Completed" if wooden and not self.balance["Wooden Packing"] else "In Progress"),
            "store": (received, "Received" if received and not self.balance["Store Pending"] else "In Progress"),
        }
        departments = {}
        for key in LABELS.keys() - {"assembly_pack"}:
            event = self.latest.get(key) or (self.latest.get("assembly_pack", {}) if key in ("assembly", "packaging") else {})
            count, status = progress.get(key, (0, "Pending"))
            old = self.legacy.get(key, {})
            status = (status if count else old.get("to_status", "Pending"))
            state = {"Approved": "completed", "Completed": "completed", "Received": "completed",
                     "On Hold": "blocked", "Rejected": "blocked", "In Progress": "progress"}.get(status, "pending")
            departments[key] = dict(state=state, label=status, operation_status=status,
                                    approval_status=old.get("to_status", "Pending"), operation_qty=count or old.get("quantity"),
                                    updated_at=_stamp(event.get("changed_at")), updated_by=event.get("changed_by"),
                                    note=event.get("remark"))
        departments["sales"] = {"state": "pending", "billing_status": "Not Done"}
        return departments

    def projection(self, line, record):
        destinations = []
        if self.balance["Store Pending"] or self.balance["Store Received"] or self.legacy.get("store"):
            destinations.append(("store", "Store"))
        if self.balance["Wooden Packing"] or self.balance["Wooden Packed"] or self.legacy.get("wooden_packing"):
            destinations.append(("wooden_packing", "Wooden Packing" if self.clutch else "Wooden Box Pack"))

        self.flow["ordered_stages"].extend({"key": key, "title": label} for key, label in destinations)
        self.flow["ordered_stages"].append({"key": "dispatch", "title": "Dispatch"})
        self.flow["branch_options"] = ["Store", "Wooden Packing"]
        history = []
        for event in reversed(self.events):
            key = event["stage_key"]
            label = LABELS.get(STOCK[key][2], key) if key in STOCK else LABELS.get(key, key.replace("_", " ").title())
            if key in STOCK:
                label = STOCK[key][0] + " → " + STOCK[key][1]
            history.append(dict(key=str(event["id"]), kind="Imported FG", title=label, qty=event["quantity"],
                                reference=str(record.get("work_order_no") or record["so_no"]),
                                detail=event["remark"], person=event["changed_by"], at=_stamp(event["changed_at"])))
        departments = self.departments()
        stages = [dict(department=stage, available=max(0, count), hold=0, rejected=0, moved_out=max(0, self.outgoing[stage]))
                  for stage, count in self.balance.items()]
        fg = dict(assembly_name=record.get("item_description") or record.get("item_code"),
                  source_ref=record["source_ref"], parent_code=record.get("item_code"),
                  so_no=record.get("so_no"), work_order_no=record.get("work_order_no"),
                  customer_name=record.get("customer_name"), delivery_date=record.get("delivery_date"),
                  calculated_fg_qty=self.plan, fg_qty_status="OK" if self.plan else "VERIFICATION_REQUIRED")
        options = dict(assembly=max(0, self.balance["Assembly"]), inspection=max(0, self.balance["Assembly QC2"]),
                       packaging=max(0, self.balance["Awaiting Box Packing"]), packed=max(0, self.balance["Packaging"]),
                       wooden=max(0, self.balance["Wooden Packing"]), store=max(0, self.balance["Store Pending"]))
        try:
            handoff_qty = self.wooden_handoff_quantity()
        except ValueError:
            handoff_qty = None
        handed_off = bool(handoff_qty and self.wooden_handoff_recorded(handoff_qty))
        if handed_off:
            departments["dispatch"]["label"] = "Awaiting Billing"
        current = {"key": "dispatch", "label": "Awaiting Billing", "phase": "waiting"} if handed_off else None
        return dict(fg=fg, imported=record, journey=dict(
            departments=departments, product_flow=self.flow, movement_history=history, movement_route="Undecided",
            wooden_dispatch_handoff=handed_off, wooden_dispatch_handoff_eligible=bool(handoff_qty), current_stage=current,
            imported_options=options, total_items=1, dispatched_items=0, packing_destination_approvals_ready=True,
            packing_destination_routes=[LABELS[key] for key, _ in destinations],
            partial_quantity=dict(active=bool(self.originals), stages=stages, movement_count=len(self.originals))))


def _access():
    return {field: _stage_permission(stage) for field, stage in (
        ("Assembly", "assembly"), ("Packaging", "packaging"), ("quality", "assembly_qc"), ("store", "store"))}


def _receipt(events, key):
    if not key:
        return None
    return next((row for row in events if row["request_id"] == key and
                 str(row["actor_user_id"]) == str(session["user_id"])), None)


@bp.get("/<kind>/<int:source_id>")
def journey(kind, source_id):
    with get_connection() as conn, conn.cursor(dictionary=True) as cur:
        conn.start_transaction(readonly=True)
        line = _find(cur, kind, source_id)
        record = search_record(line, _show_rates())
        if line.links:
            return jsonify(success=True, imported=record, linked_fgs=list(line.links.values()))
        workflow, _ = _workflow(cur, line)
        events = _events(cur, workflow)
        data = Ledger(line, workflow, events).projection(line, record)
        receipt = _receipt(events, request.args.get("request_id"))
        return jsonify(success=True, editable=_access(), request_receipt=bool(receipt), **data)


def _reversal_allowed(stage):
    return stage in ("assembly", "assembly_pack", "assembly_qc", "packaging", "wooden_packing", "store") and _stage_permission(stage)


@bp.get("/<kind>/<int:source_id>/revert-preview")
def preview(kind, source_id):
    stage = request.args.get("stage")
    if not _reversal_allowed(stage):
        return jsonify(success=False, error="Department reversal permission is required"), 403
    with get_connection() as conn, conn.cursor(dictionary=True) as cur:
        conn.start_transaction(readonly=True)
        line = _find(cur, kind, source_id)
        if line.links:
            return jsonify(success=False, error="Use the verified JMS FG to reverse activity"), 409
        workflow, _ = _workflow(cur, line)
        events = _events(cur, workflow)
        return jsonify(success=True, recorded=bool(_receipt(events, request.args.get("request_id"))),
                       **Ledger(line, workflow, events).reversal(stage))


def _insert(cur, workflow_id, key, count, remark, request_id=None, original=None, status="Recorded",
            request_hash=None):
    cur.execute(f"""
        INSERT INTO {EVENTS} (workflow_id,stage_key,to_status,quantity,remark,changed_by,
                              actor_user_id,request_id,reverses_event_id,request_hash)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (workflow_id, key, status, count, remark, _actor(), session["user_id"], request_id, original, request_hash))


def _operation(ledger, action, stage, count, payload):
    if action == "revert":
        original = str(payload.get("movement_id") or "")
        entries = ledger.reversal(stage)["transfers"]
        entry = next((row for row in entries if row["id"] == original), None)
        if not entry or count > entry["reversible_qty"]:
            raise ValueError("Quantity exceeds reversible stock for that movement")
        return "stock_return", int(original)
    if action == "next":
        return ledger.stage_action(stage, count, payload), None
    if action == "transfer":
        route = {"Store": "transfer_store", "Wooden Packing": "transfer_wooden"}.get(payload.get("route"))
        if not route:
            raise ValueError("Choose Store or Wooden Packing")
        return ledger.check_stock(route, count), None
    return ledger.check_stock("receive_store", count), None


@bp.post("/<kind>/<int:source_id>/<action>")
def save(kind, source_id, action):
    if action not in ("next", "transfer", "receive", "revert", "complete-advance"):
        abort(404)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(success=False, error="Supply a JSON stage action"), 400
    stage = {"transfer": "packaging", "receive": "store", "complete-advance": "assembly_pack"}.get(action, payload.get("stage"))
    if stage not in ("assembly", "assembly_pack", "assembly_qc", "packaging", "wooden_packing", "store") or \
            not (_reversal_allowed(stage) if action == "revert" else _stage_permission(stage)):
        return jsonify(success=False, error="Department stage permission is required"), 403
    if action == "complete-advance" and not _stage_permission("packaging"):
        return jsonify(success=False, error="Box Packing permission is required to advance FG"), 403
    try:
        request_id = str(UUID(str(payload.get("request_id"))))
        count = quantity(payload.get("qty"))
        remark = str(payload.get("remark") or "").strip()
        if count is None or len(remark) > 1000 or (action == "revert" and not remark):
            raise ValueError("Supply a valid whole quantity and a reason for Revert")
        request_hash = sha256(json.dumps([action, stage, count, remark, payload.get("movement_id"),
                                          payload.get("route"), payload.get("decision")]).encode()).hexdigest()
    except (ValueError, AttributeError) as exc:
        return jsonify(success=False, error=str(exc)), 400

    with get_connection() as conn, conn.cursor(dictionary=True) as cur:
        conn.start_transaction(isolation_level="READ COMMITTED")
        try:
            line = _find(cur, kind, source_id)
            if line.links:
                return jsonify(success=False, error="Use the verified JMS FG to record activity"), 409
            workflow, column = _workflow(cur, line, lock=True)
            events = _events(cur, workflow)
            receipt = _receipt(events, request_id)
            if receipt and receipt["request_hash"] == request_hash:
                return jsonify(success=True, recovered=True, status=receipt["to_status"])
            if any(row["request_id"] == request_id for row in events):
                return jsonify(success=False, error="Request ID has already been used"), 409
            ledger = Ledger(line, workflow, events)
            completion, completed_qty = None, count
            if action == "complete-advance":
                if ledger.clutch:
                    raise ValueError("Freewheel Clutch requires separate Assembly, Quality Check 2 and Box Packing")
                route = payload.get("route")
                key = {"Store": "transfer_store", "Wooden Packing": "transfer_wooden"}.get(route)
                if not key:
                    raise ValueError("Choose Store or Wooden Packing")
                routes = {name for name, departments in (("Store", ("Store Pending", "Store Received")),
                           ("Wooden Packing", ("Wooden Packing", "Wooden Packed")))
                          if any(ledger.balance[department] for department in departments)}
                if len(routes) == 1 and route not in routes:
                    raise ValueError("Advance to the selected destination or revert its previous transfer first")
                completed_qty = max(0, count - ledger.balance["Packaging"])
                if completed_qty:
                    completion = ledger.stage_action(stage, completed_qty, payload)
                else:
                    ledger.check_stock(key, count)
                original = None
            else:
                key, original = _operation(ledger, action, stage, count, payload)
            if key == "box_pack" and not _stage_permission("packaging"):
                return jsonify(success=False, error="Box Packing permission is required"), 403
            if (completion or key) == "assemble_and_pack" and ledger.plan and completed_qty < ledger.plan and not _stage_permission("assembly"):
                return jsonify(success=False, error="Assembly permission is required for partial completion"), 403
            if workflow is None:
                cur.execute(f"INSERT INTO {WORKFLOWS} ({column}, planned_qty, initialized_by) VALUES (%s,%s,%s)",
                            (line.anchor[1], ledger.plan or count, _actor()))
                workflow_id = cur.lastrowid
            else:
                workflow_id = workflow["id"]
                if not workflow["planned_qty"] and ledger.plan:
                    cur.execute(f"UPDATE {WORKFLOWS} SET planned_qty=%s WHERE id=%s", (ledger.plan, workflow_id))
            decision = {"qc2_approve": "Approved", "qc2_hold": "On Hold", "qc2_reject": "Rejected"}.get(key, "Recorded")
            if completion:
                _insert(cur, workflow_id, completion, completed_qty, remark, status="Completed")
            _insert(cur, workflow_id, key, count, remark, request_id, original, decision, request_hash)
            if action != "revert":
                sfg, qc1 = ledger.upstream()
                if "Pending" in (sfg, qc1):
                    _insert(cur, workflow_id, "upstream_exception", count,
                            f"Recorded {key.replace('_', ' ')} with Production SFG: {sfg}. QC1: {qc1}.")
            conn.commit()
            return jsonify(success=True, status=decision, stage_label=LABELS[stage], moved_qty=count)
        except ValueError as exc:
            conn.rollback()
            return jsonify(success=False, error=str(exc)), 409
        except Exception:
            conn.rollback()
            current_app.logger.exception("Imported Traceability stage save failed")
            return jsonify(success=False, error="Unable to save imported Traceability action"), 500

@bp.post("/<kind>/<int:source_id>/wooden-dispatch-handoff")
def source_wooden_dispatch_handoff(kind, source_id):
    if not _stage_permission("wooden_packing"):
        return jsonify(success=False, error="Permission denied"), 403
    with get_connection() as conn, conn.cursor(dictionary=True) as cur:
        conn.start_transaction(isolation_level="READ COMMITTED")
        try:
            line = _find(cur, kind, source_id)
            if line.links:
                raise ValueError("Use the verified JMS FG to advance to Dispatch")
            workflow, _ = _workflow(cur, line, lock=True)
            if not workflow:
                raise ValueError("Complete Wooden Box Pack before advancing to Dispatch")
            ledger = Ledger(line, workflow, _events(cur, workflow))
            qty = ledger.wooden_handoff_quantity()
            if not ledger.wooden_handoff_recorded(qty):
                _insert(cur, workflow["id"], "wooden_dispatch_handoff", qty,
                        "Advanced to Dispatch with Billing pending.", status="Awaiting Billing")
            conn.commit()
            return jsonify(success=True)
        except ValueError as exc:
            conn.rollback()
            return jsonify(success=False, error=str(exc)), 409
        except Exception:
            conn.rollback()
            current_app.logger.exception("Imported Wooden Box Pack dispatch handoff failed")
            return jsonify(success=False, error="Dispatch handoff could not be recorded"), 500


@bp.post("/verified/<action>")
def verified_action(action):
    from routes import dispatch_fg_stage_flow as fg
    handlers = {
        "next": fg.stage_next,
        "complete-advance": lambda **kwargs: fg.complete_and_advance(request.get_json()),
        "wooden-dispatch-handoff": lambda **kwargs: fg.wooden_dispatch_handoff(traceability=True),
        "partial-assembly-transfer": fg.fg_partial_assembly_transfer,
        "partial-qc2-transfer": fg.fg_partial_qc2_transfer,
        "partial-packaging-transfer": fg.fg_partial_packaging_transfer,
        "packing-destination-transfer": lambda **kwargs: fg.fg_partial_packaging_transfer(True, **kwargs),
        "partial-store-receipt": fg.fg_partial_store_receipt,
    }
    if action not in handlers:
        abort(404)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(success=False, error="Supply a JSON stage action"), 400
    if action == "next" and payload.get("stage") not in (
        "assembly", "assembly_pack", "assembly_qc", "packaging", "wooden_packing",
    ):
        return jsonify(success=False, error="Choose a Traceability production or packing stage"), 400
    if action.endswith("packaging-transfer") or action == "packing-destination-transfer":
        if payload.get("route") not in ("Store", "Wooden Packing"):
            return jsonify(success=False, error="Choose Store or Wooden Packing"), 400
    return handlers[action](allow_pending_upstream=True)
