import json

from flask import Blueprint, Response, request, session, render_template

from db import get_connection


oee_bp = Blueprint("oee", __name__)


# FASTAPI_CTX_BRIDGE_V1
# Input side of the framework boundary. Under Flask these read
# flask.session, request.args and the request JSON. Under FastAPI the
# router sets jms_oee_ctx first and every view below works unchanged.
import contextvars

jms_oee_ctx = contextvars.ContextVar("jms_oee_ctx", default=None)


def _sess():
    ctx = jms_oee_ctx.get()
    if ctx is not None:
        return ctx[0]
    return session


def _args():
    ctx = jms_oee_ctx.get()
    if ctx is not None:
        return ctx[1]
    return request.args


def _body():
    ctx = jms_oee_ctx.get()
    if ctx is not None:
        return ctx[2] or {}
    return request.get_json(silent=True) or {}


def _utf8_jsonify(data):
    return Response(
        json.dumps(data, ensure_ascii=False, default=str),
        content_type="application/json; charset=utf-8",
    )


@oee_bp.route("/api/oee/master-data", methods=["GET"])
def oee_master_data():
    """Read-only OEE master data endpoint."""

    conn = None
    cursor = None

    try:
        role = (_sess().get("role") or "").strip().lower()
        user_id = _sess().get("user_id")

        if role not in ("operator", "supervisor", "admin", "plant_head"):
            return _utf8_jsonify({
                "success": False,
                "error": "OEE access denied."
            }), 403

        if not user_id:
            return _utf8_jsonify({
                "success": False,
                "error": "Logged-in user session is missing the user ID."
            }), 403

        conn = get_connection()
        conn.set_charset_collation(
            charset="utf8mb4",
            collation="utf8mb4_unicode_ci",
        )
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            "SELECT id, machine_no, machine_name, machine_category, "
            "zone, zone_supervisor_name "
            "FROM oee_machines "
            "WHERE is_active = 1 "
            "ORDER BY FIELD(zone, 'A', 'B', 'C', 'D', 'E'), "
            "machine_category, machine_no"
        )
        machines = cursor.fetchall()

        cursor.execute(
            "SELECT id, loss_code, loss_name, loss_category, display_order "
            "FROM oee_loss_types "
            "WHERE is_active = 1 "
            "ORDER BY display_order"
        )
        loss_types = cursor.fetchall()

        username = (_sess().get("username") or "").strip()
        full_name = (_sess().get("full_name") or "").strip()
        display_name = full_name or username or f"User {user_id}"

        return _utf8_jsonify({
            "success": True,
            "operator": {
                "user_id": user_id,
                "username": username,
                "full_name": full_name,
                "display_name": display_name,
                "role": role,
            },
            "machines": machines,
            "loss_types": loss_types,
            "counts": {
                "machines": len(machines),
                "loss_types": len(loss_types),
            },
        })

    except Exception as error:
        return _utf8_jsonify({
            "success": False,
            "error": str(error),
        }), 500

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()



@oee_bp.route("/api/oee/context/<path:job_card_no>", methods=["GET"])
def oee_job_context(job_card_no):
    conn = None
    cursor = None

    try:
        role = (_sess().get("role") or "").strip().lower()
        user_id = _sess().get("user_id")

        if role not in ("operator", "supervisor", "admin", "plant_head"):
            return _utf8_jsonify({
                "success": False,
                "error": "OEE access denied.",
            }), 403

        if not user_id:
            return _utf8_jsonify({
                "success": False,
                "error": "Logged-in user session is missing the user ID.",
            }), 403

        job_card_no = (job_card_no or "").strip()

        if not job_card_no:
            return _utf8_jsonify({
                "success": False,
                "error": "Job Card No. is required.",
            }), 400

        conn = get_connection()
        conn.set_charset_collation(
            charset="utf8mb4",
            collation="utf8mb4_unicode_ci",
         )
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT
                ji.id AS job_card_item_id,
                ji.job_card_no,
                ji.item_name,
                ji.wip_status AS current_process,
                COALESCE(ji.job_card_qty, 0) AS job_card_qty,
                COALESCE(ji.actual_qty, 0) AS ok_qty,
                COALESCE(ji.rejected_qty, 0) AS rejected_qty,
                COALESCE(ji.hold_qty, 0) AS hold_qty,
                COALESCE(ji.pending_qty, 0) AS pending_qty,
                jc.so_no,
                jc.child_code
            FROM job_card_items ji
            JOIN job_cards jc
              ON jc.job_card_no = ji.job_card_no
            WHERE ji.job_card_no = %s
              AND COALESCE(ji.is_deleted, 0) = 0
            ORDER BY ji.id
        """, (job_card_no,))

        items = cursor.fetchall()

        if not items:
            return _utf8_jsonify({
                "success": False,
                "error": f"Job Card not found: {job_card_no}",
            }), 404

        assigned_processes = []

        if role == "operator":
            cursor.execute("""
                SELECT process_name
                FROM supervisor_process_access
                WHERE user_id = %s
                ORDER BY process_name
            """, (user_id,))

            assigned_processes = [
                r["process_name"]
                for r in cursor.fetchall()
            ]

        username = (_sess().get("username") or "").strip()
        full_name = (_sess().get("full_name") or "").strip()

        return _utf8_jsonify({
            "success": True,
            "operator": {
                "user_id": user_id,
                "username": username,
                "full_name": full_name,
                "role": role,
                "assigned_processes": assigned_processes,
            },
            "job_card_no": job_card_no,
            "items": items,
            "count": len(items),
        })

    except Exception as error:
        return _utf8_jsonify({
            "success": False,
            "error": str(error),
        }), 500

    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

# OEE_READ_ONLY_RESULTS_API_V1
def _oee_results_json_safe(value):
    from decimal import Decimal

    if isinstance(value, Decimal):
        return float(value)

    if isinstance(value, dict):
        return {
            key: _oee_results_json_safe(val)
            for key, val in value.items()
        }

    if isinstance(value, (list, tuple)):
        return [
            _oee_results_json_safe(val)
            for val in value
        ]

    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            pass

    return value


@oee_bp.route("/api/oee/results", methods=["GET"])
def oee_results():
    from datetime import datetime

    conn = None
    cursor = None

    try:
        role = (
            _sess().get("role") or ""
        ).strip().lower()

        user_id = _sess().get("user_id")

        if role not in (
            "admin",
            "supervisor",
            "operator",
        "plant_head",
        ):
            return _utf8_jsonify({
                "success": False,
                "error": "OEE access denied.",
            }), 403

        if not user_id:
            return _utf8_jsonify({
                "success": False,
                "error": (
                    "Logged-in user session is "
                    "missing the user ID."
                ),
            }), 403

        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        base_where = [
            "oe.record_status = 'active'"
        ]
        base_params = []

        # Operator:
        # only their own OEE history.
        if role == "operator":
            base_where.append(
                "oe.operator_user_id = %s"
            )
            base_params.append(user_id)

        # Supervisor:
        # only supervisors assigned to CNC/VMC
        # processes can access OEE.
        # They see only their assigned CNC/VMC
        # process records.
        elif role == "supervisor":
            cursor.execute(
                "SELECT process_name "
                "FROM supervisor_process_access "
                "WHERE user_id = %s "
                "ORDER BY process_name",
                (user_id,),
            )

            assigned_rows = cursor.fetchall()

            assigned_oee_processes = []

            for row in assigned_rows:
                process_name = str(
                    row.get("process_name") or ""
                ).strip()

                process_key = (
                    " ".join(
                        process_name.lower().split()
                    )
                )

                if (
                    (process_key == "finish operation" or process_key.startswith(
                        "cnc machining"
                    ))
                    or process_key.startswith(
                        "vmc machining"
                    )
                ):
                    assigned_oee_processes.append(
                        process_key
                    )

            assigned_oee_processes = sorted(
                set(assigned_oee_processes)
            )

            if not assigned_oee_processes:
                return _utf8_jsonify({
                    "success": False,
                    "error": (
                        "OEE access is available only "
                        "to CNC/VMC supervisors."
                    ),
                }), 403

            placeholders = ", ".join(
                ["%s"] * len(
                    assigned_oee_processes
                )
            )

            base_where.append(
                "LOWER(TRIM(oe.process_name)) "
                f"IN ({placeholders})"
            )

            base_params.extend(
                assigned_oee_processes
            )

        base_where_sql = " AND ".join(
            base_where
        )

        # ----------------------------------
        # Filter options
        # ----------------------------------
        cursor.execute(
            "SELECT DISTINCT "
            "oe.machine_id, "
            "oe.machine_no, "
            "oe.machine_name, "
            "oe.machine_category, "
            "oe.zone, "
            "COALESCE(m.zone_supervisor_name, '') "
            "AS zone_supervisor_name "
            "FROM oee_entries oe "
            "LEFT JOIN oee_machines m "
            "ON m.id = oe.machine_id "
            f"WHERE {base_where_sql} "
            "ORDER BY "
            "oe.machine_category, "
            "oe.machine_no",
            tuple(base_params),
        )

        machine_options = cursor.fetchall()

        cursor.execute(
            "SELECT DISTINCT "
            "oe.process_name "
            "FROM oee_entries oe "
            f"WHERE {base_where_sql} "
            "ORDER BY oe.process_name",
            tuple(base_params),
        )

        process_options = [
            row["process_name"]
            for row in cursor.fetchall()
            if row.get("process_name")
        ]

        cursor.execute(
            "SELECT DISTINCT "
            "oe.operator_user_id, "
            "oe.operator_name "
            "FROM oee_entries oe "
            f"WHERE {base_where_sql} "
            "ORDER BY oe.operator_name",
            tuple(base_params),
        )

        operator_options = cursor.fetchall()

        # ----------------------------------
        # User filters
        # ----------------------------------
        where = list(base_where)
        params = list(base_params)

        from_date = (
            _args().get(
                "from_date", ""
            ).strip()
        )

        to_date = (
            _args().get(
                "to_date", ""
            ).strip()
        )

        machine_id = (
            _args().get(
                "machine_id", ""
            ).strip()
        )

        process_name = (
            _args().get(
                "process_name", ""
            ).strip()
        )

        operator_filter = (
            _args().get(
                "operator_user_id", ""
            ).strip()
        )

        search = (
            _args().get(
                "search", ""
            ).strip()
        )

        for label, value in (
            ("From Date", from_date),
            ("To Date", to_date),
        ):
            if value:
                try:
                    datetime.strptime(
                        value,
                        "%Y-%m-%d",
                    )
                except ValueError:
                    return _utf8_jsonify({
                        "success": False,
                        "error": (
                            f"{label} must be "
                            "YYYY-MM-DD."
                        ),
                    }), 400

        if from_date:
            where.append(
                "oe.entry_date >= %s"
            )
            params.append(from_date)

        if to_date:
            where.append(
                "oe.entry_date <= %s"
            )
            params.append(to_date)

        if machine_id:
            try:
                machine_id_int = int(
                    machine_id
                )
            except ValueError:
                return _utf8_jsonify({
                    "success": False,
                    "error": (
                        "Invalid OEE machine filter."
                    ),
                }), 400

            where.append(
                "oe.machine_id = %s"
            )
            params.append(machine_id_int)

        if process_name:
            where.append(
                "LOWER(TRIM(oe.process_name)) "
                "= LOWER(TRIM(%s))"
            )
            params.append(process_name)

        if (
            operator_filter
            and role != "operator"
        ):
            try:
                operator_filter_int = int(
                    operator_filter
                )
            except ValueError:
                return _utf8_jsonify({
                    "success": False,
                    "error": (
                        "Invalid OEE operator filter."
                    ),
                }), 400

            where.append(
                "oe.operator_user_id = %s"
            )
            params.append(
                operator_filter_int
            )

        if search:
            like = f"%{search}%"

            where.append(
                "("
                "oe.job_card_no LIKE %s "
                "OR oe.item_name LIKE %s "
                "OR oe.operator_name LIKE %s "
                "OR oe.machine_no LIKE %s "
                "OR oe.machine_name LIKE %s "
                "OR oe.process_name LIKE %s"
                ")"
            )

            params.extend([
                like,
                like,
                like,
                like,
                like,
                like,
            ])

        where_sql = " AND ".join(where)

        # ----------------------------------
        # Pagination
        # ----------------------------------
        try:
            page = max(
                int(
                    _args().get(
                        "page", 1
                    )
                ),
                1,
            )
        except ValueError:
            page = 1

        try:
            per_page = int(
                _args().get(
                    "per_page", 50
                )
            )
        except ValueError:
            per_page = 50

        per_page = min(
            max(per_page, 1),
            200,
        )

        offset = (
            page - 1
        ) * per_page

        # ----------------------------------
        # Stored OEE summary and row count in one query.
        # No recalculation of persisted OEE ratios.
        # ----------------------------------
        cursor.execute(
            "SELECT "
            "COUNT(*) AS entry_count, "
            "AVG(oe.detailed_ar_ratio) "
            "AS avg_ar_ratio, "
            "AVG(oe.detailed_pr_ratio) "
            "AS avg_pr_ratio, "
            "AVG(oe.detailed_qr_ratio) "
            "AS avg_qr_ratio, "
            "AVG(oe.detailed_oee_ratio) "
            "AS avg_oee_ratio, "
            "AVG(oe.plan_vs_actual) "
            "AS avg_plan_vs_actual "
            "FROM oee_entries oe "
            f"WHERE {where_sql}",
            tuple(params),
        )

        summary = (
            cursor.fetchone()
            or {}
        )
        total = int(summary.get("entry_count") or 0)

        # ----------------------------------
        # OEE rows
        # ----------------------------------
        row_sql = (
            "SELECT "
            "oe.id AS oee_entry_id, "
            "oe.operator_completion_id, "
            "oe.entry_date, "
            "oe.shift_name, "
            "oe.job_card_no, "
            "oe.item_name, "
            "oe.process_name, "
            "oe.operator_user_id, "
            "oe.operator_name, "
            "oe.machine_id, "
            "oe.machine_no, "
            "oe.machine_name, "
            "oe.machine_category, "
            "oe.zone, "
            "COALESCE(m.zone_supervisor_name, '') "
            "AS zone_supervisor_name, "
            "oe.start_time, "
            "oe.end_time, "
            "oe.cycle_minutes, "
            "oe.cycle_seconds, "
            "oe.load_unload_minutes, "
            "oe.load_unload_seconds, "
            "oe.ok_qty, "
            "oe.rejected_qty, "
            "oe.hold_qty, "
            "oe.planned_minutes, "
            "oe.run_minutes, "
            "oe.total_loss_minutes, "
            "oe.ideal_cycle_minutes, "
            "oe.target_qty, "
            "oe.total_qty, "
            "oe.plan_vs_actual, "
            "oe.available_time_minutes, "
            "oe.ar_loss_minutes, "
            "oe.utilization_minutes, "
            "oe.pr_loss_minutes, "
            "oe.after_pr_minutes, "
            "oe.detailed_ar_ratio, "
            "oe.detailed_pr_ratio, "
            "oe.detailed_qr_ratio, "
            "oe.detailed_oee_ratio, "
            "oe.remarks, "
            "oe.created_at "
            "FROM oee_entries oe "
            "LEFT JOIN oee_machines m "
            "ON m.id = oe.machine_id "
            f"WHERE {where_sql} "
            "ORDER BY "
            "oe.entry_date DESC, "
            "oe.id DESC "
            "LIMIT %s OFFSET %s"
        )

        row_params = list(params)
        row_params.extend([
            per_page,
            offset,
        ])

        cursor.execute(
            row_sql,
            tuple(row_params),
        )

        rows = cursor.fetchall()

        return _utf8_jsonify(
            _oee_results_json_safe({
                "success": True,
                "access": {
                    "role": role,
                    "user_id": user_id,
                    "read_only": True,
                },
                "summary": summary,
                "data": rows,
                "total": total,
                "page": page,
                "per_page": per_page,
                "filters": {
                    "machines": machine_options,
                    "processes": process_options,
                    "operators": operator_options,
                },
            })
        )

    except Exception as exc:
        return _utf8_jsonify({
            "success": False,
            "error": str(exc),
        }), 500

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()



# OEE_REPORT_MACHINE_SUPERVISOR_V97
#
# OEE reporting now resolves Zone Supervisor from:
#
# oee_entries.machine_id
# -> oee_machines.zone_supervisor_name
#
# No new OEE table or oee_entries column required.
# OEE_REPORT_MACHINE_SUPERVISOR_V97_END


# ============================================================
# OEE_AUTO_JC_ITEM_LOOKUP_V1
# Fallback lookup when operator enters an item_code because the
# JC was not found in MES. Returns item description + process
# chain from process_master so the terminal can auto-fill.
# ============================================================
@oee_bp.route("/api/oee/item-lookup", methods=["GET"])
def oee_item_lookup():
    item_code = (_args().get("item_code") or "").strip()
    if not item_code:
        return _utf8_jsonify({"found": False, "error": "item_code required"}), 400

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT item_code, item_description, material, size, part_name "
            "FROM items WHERE item_code = %s LIMIT 1",
            (item_code,),
        )
        item = cursor.fetchone()
        if not item:
            return _utf8_jsonify({
                "found": False,
                "stage": "item",
                "message": f"Item code {item_code} not found",
            })

        cursor.execute(
            "SELECT model_name, part_name, size, material, "
            "p1, p2, p3, p4, p5, p6, p7, p8, p9, p10, "
            "p11, p12, p13, p14, p15, p16, p17, p18, p19, p20, "
            "p21, p22, p23, p24, p25 "
            "FROM process_master WHERE model_name = %s LIMIT 1",
            (item["item_description"],),
        )
        pm = cursor.fetchone()
        if not pm:
            return _utf8_jsonify({
                "found": False,
                "stage": "process_master",
                "message": (
                    f"Item {item_code} exists but has no process routing. "
                    f"Operator can enter processes manually."
                ),
                "item_code": item["item_code"],
                "item_description": item["item_description"],
                "material": item.get("material") or "",
                "size": item.get("size") or "",
                "part_name": item.get("part_name") or "",
            })

        processes = []
        for i in range(1, 26):
            val = (pm.get(f"p{i}") or "").strip()
            if val:
                processes.append(val)

        return _utf8_jsonify({
            "found": True,
            "item_code": item["item_code"],
            "item_description": item["item_description"],
            "material": (pm.get("material") or item.get("material") or ""),
            "size": (pm.get("size") or item.get("size") or ""),
            "part_name": (pm.get("part_name") or item.get("part_name") or ""),
            "processes": processes,
        })
    finally:
        cursor.close()
        conn.close()


# ============================================================
# OEE_AUTO_JC_CREATE_V1
# Creates a temporary Job Card when the operator's JC is not in
# MES. Fills placeholders (MANUAL_OEE), auto-builds the process
# chain, chain-completes preceding stages, sets is_auto_oee=1.
# ============================================================
@oee_bp.route("/api/oee/auto-jc/create", methods=["POST"])
def oee_auto_jc_create():
    # OEE_LEGACY_AUTO_JC_DISABLED_V1
    # Historical records are preserved.
    return _utf8_jsonify({
        "success": False,
        "error": "Automatic Job Card creation is discontinued. Use the approved External OEE upload workflow.",
        "code": "AUTO_JC_DISABLED"
    }), 410



# ============================================================
# AUTO_OEE_ENTRY_CRUD_V1_START
# Update / Delete for OEE Entries. See migration:
# - oee_entries: created_at, updated_at, updated_by, deleted_at, deleted_by
# - oee_entry_audit_log table
# ============================================================

from datetime import datetime, timedelta


def _oee_entry_hours_since(created_at):
    if not created_at:
        return 99999.0
    try:
        if isinstance(created_at, str):
            created_at = datetime.strptime(created_at[:19], "%Y-%m-%d %H:%M:%S")
        delta = datetime.now() - created_at
        return delta.total_seconds() / 3600.0
    except Exception:
        return 99999.0


def _oee_entry_can_edit_for(role_str, operator_user_id, created_at):
    # OEE_ENTRY_ROLE_GATES_V2
    # Edit: plant head any entry, or the owning operator within 24h.
    # Supervisor and admin no longer edit.
    role = str(role_str or "").strip().lower()
    if role in ("plant_head", "admin"):
        return True
    if role == "operator":
        # OEE_ENTRY_OPERATOR_IDENTITY_V1
        # Zone logins are shared, so session_user_id is the
        # workstation account, not the human. Ownership is proved
        # by the name/code selected at save time, checked in
        # oee_entry_update. Here only the 24h window applies.
        return _oee_entry_hours_since(created_at) < 24.0
    return False


def _oee_entry_can_delete_for(role_str):
    # OEE_ENTRY_ROLE_GATES_V2 - delete is plant head only.
    role = str(role_str or "").strip().lower()
    return role in ("plant_head", "admin")


def _oee_entry_can_view_audit_for(role_str):
    # OEE_ENTRY_ROLE_GATES_V2 - change log is admin only.
    # Deliberately independent of the delete gate.
    role = str(role_str or "").strip().lower()
    return role == "admin"


def _oee_fmt_time_val(v):
    if v is None:
        return None
    if isinstance(v, timedelta):
        total = int(v.total_seconds())
        return "%02d:%02d:%02d" % (total // 3600, (total % 3600) // 60, total % 60)
    return str(v)


def _oee_fmt_dt_val(v):
    if v is None:
        return None
    return str(v)


@oee_bp.route("/api/oee/entry/<int:entry_id>", methods=["GET"])
def oee_entry_get(entry_id):
    """Fetch an OEE entry with its losses. Includes can_edit / can_delete."""
    role = str(_sess().get("role") or "").strip().lower()

    if role not in ("operator", "supervisor", "admin", "plant_head"):
        return _utf8_jsonify({"success": False, "error": "OEE access denied."}), 403

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM oee_entries WHERE id = %s LIMIT 1", (entry_id,))
        entry = cursor.fetchone()
        if not entry:
            return _utf8_jsonify({"success": False, "error": "OEE entry not found."}), 404
        if str(entry.get("record_status") or "").lower() != "active":
            return _utf8_jsonify({"success": False, "error": "OEE entry is not active."}), 410

        cursor.execute(
            """
            SELECT id, loss_type_id,
                   loss_code_snapshot AS loss_code,
                   loss_name_snapshot AS loss_name,
                   loss_category_snapshot AS loss_category,
                   loss_minutes
            FROM oee_entry_losses
            WHERE oee_entry_id = %s
            ORDER BY CAST(SUBSTRING(loss_code_snapshot, 2) AS UNSIGNED)
            """,
            (entry_id,)
        )
        losses = cursor.fetchall() or []

        for k in ("start_time", "end_time"):
            entry[k] = _oee_fmt_time_val(entry.get(k))
        for k in ("entry_date", "created_at", "updated_at", "deleted_at"):
            entry[k] = _oee_fmt_dt_val(entry.get(k))
        for lo in losses:
            try:
                lo["loss_minutes"] = float(lo.get("loss_minutes") or 0.0)
            except (TypeError, ValueError):
                lo["loss_minutes"] = 0.0

        can_edit = _oee_entry_can_edit_for(role, entry.get("operator_user_id"), entry.get("created_at"))
        can_delete = _oee_entry_can_delete_for(role)

        return _utf8_jsonify({
            "success": True,
            "entry": entry,
            "losses": losses,
            "can_edit": can_edit,
            "can_delete": can_delete
        })
    finally:
        try: cursor.close()
        except Exception: pass
        try: conn.close()
        except Exception: pass


@oee_bp.route("/api/oee/entry/<int:entry_id>/combinable", methods=["GET"])
def oee_entry_combinable_v1(entry_id):
    """Combinable processes for an entry's edit drawer: the route stages
    from the entry's own process forward (no subcontract / QC / Store),
    plus the set currently combined on this entry."""
    role = str(_sess().get("role") or "").strip().lower()
    if role not in ("operator", "supervisor", "admin", "plant_head"):
        return _utf8_jsonify({"success": False, "error": "OEE access denied."}), 403
    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT id, job_card_no, job_card_item_id, process_name "
            "FROM oee_entries WHERE id=%s LIMIT 1",
            (entry_id,),
        )
        e = cursor.fetchone()
        if not e:
            return _utf8_jsonify({"success": False, "error": "OEE entry not found."}), 404
        anchor = str(e.get("process_name") or "").strip()
        jc = str(e.get("job_card_no") or "").strip()
        cursor.execute(
            "SELECT process_name, COALESCE(is_subcontract,0) AS sub "
            "FROM job_card_process_days WHERE job_card_no=%s "
            "AND process_name IS NOT NULL AND TRIM(process_name)<>'' ORDER BY id",
            (jc,),
        )
        route = cursor.fetchall() or []
        options = []
        for r in route:
            kk = _oee_cre_key(r["process_name"])
            nm = str(r["process_name"]).strip()
            if int(r["sub"] or 0) == 1:
                continue
            if kk == _oee_cre_key("Quality Check") or kk.startswith("store"):
                continue
            options.append(nm)
        cursor.execute(
            "SELECT process_name FROM oee_run_processes WHERE oee_entry_id=%s "
            "ORDER BY route_sequence",
            (entry_id,),
        )
        current = [str(r["process_name"]).strip() for r in (cursor.fetchall() or [])]
        if not current:
            current = [anchor] if anchor else []
        return _utf8_jsonify({
            "success": True,
            "anchor": anchor,
            "options": options,
            "current": current,
        })
    finally:
        try:
            cursor.close()
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass


@oee_bp.route("/api/oee-machine/auto-advance-previous", methods=["POST"])
def oee_auto_advance_previous_v1():
    """DRAFT: auto-create OEE entries for the stages between where the
    quantity currently sits and a target process, excluding CNC 1st Side,
    so the operator can run the target stage. Subcontract stages are moved
    through without an entry."""
    role = str(_sess().get("role") or "").strip().lower()
    if role not in ("operator", "supervisor", "admin", "plant_head"):
        return _utf8_jsonify({"success": False, "error": "OEE access denied."}), 403
    data = _body()
    jc = str(data.get("job_card_no") or "").strip()
    item_name = str(data.get("item_name") or "").strip()
    target = str(data.get("target_process") or "").strip()
    try:
        machine_id = int(data.get("machine_id") or 0)
    except (TypeError, ValueError):
        machine_id = 0
    op_master = data.get("operator_master_id")
    op_user = data.get("operator_user_id") or _sess().get("user_id")
    op_emp = data.get("operator_employee_no")
    op_name = str(data.get("operator_name") or "").strip()
    shift = str(data.get("shift_name") or "Shift 1").strip()
    edate = str(data.get("entry_date") or "").strip()
    if not jc or not target:
        return _utf8_jsonify({"success": False, "error": "job_card_no and target_process are required."}), 400

    def kk(v):
        return " ".join(str(v or "").strip().lower().split())

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        if not edate:
            cursor.execute("SELECT CURDATE() AS d")
            edate = str(cursor.fetchone()["d"])
        if item_name:
            cursor.execute("SELECT id FROM job_card_items WHERE job_card_no=%s AND item_name=%s LIMIT 1", (jc, item_name))
        else:
            cursor.execute("SELECT id, item_name FROM job_card_items WHERE job_card_no=%s LIMIT 1", (jc,))
        it = cursor.fetchone()
        if not it:
            return _utf8_jsonify({"success": False, "error": "Job card item not found."}), 404
        item_id = int(it["id"])
        if not item_name:
            item_name = str(it.get("item_name") or "")

        mach = {}
        if machine_id:
            cursor.execute("SELECT machine_no, machine_name, machine_category, zone FROM oee_machines WHERE id=%s LIMIT 1", (machine_id,))
            mach = cursor.fetchone() or {}

        cursor.execute(
            "SELECT id, process_name, COALESCE(is_subcontract,0) AS sub "
            "FROM job_card_process_days WHERE job_card_no=%s "
            "AND process_name IS NOT NULL AND TRIM(process_name)<>'' ORDER BY id",
            (jc,),
        )
        route = cursor.fetchall() or []
        keys = [kk(r["process_name"]) for r in route]
        try:
            target_idx = keys.index(kk(target))
        except ValueError:
            return _utf8_jsonify({"success": False, "error": "Target process not in route."}), 400

        cursor.execute(
            "SELECT process_name, COALESCE(qty_available,0) AS a "
            "FROM job_card_stage_qty WHERE job_card_item_id=%s", (item_id,),
        )
        avail = {}
        for r in cursor.fetchall() or []:
            avail[kk(r["process_name"])] = int(r["a"] or 0)
        # OEE_AUTOADV_PARTIAL_V1: advance only quantity already produced past
        # CNC 1st Side; do not pull un-produced pieces still waiting at 1st Side.
        first_side_idx = -1
        for i in range(len(keys)):
            if keys[i] == kk("CNC Machining 1st Side"):
                first_side_idx = i
                break
        src_idx = None
        for i in range(len(keys)):
            if i <= first_side_idx:
                continue
            if avail.get(keys[i], 0) > 0:
                src_idx = i
                break
        if src_idx is None:
            return _utf8_jsonify({"success": False, "error": "No produced quantity available past CNC 1st Side. Complete a CNC 1st Side entry first."}), 409
        if src_idx >= target_idx:
            return _utf8_jsonify({"success": False, "error": "Quantity is already at or past the target stage."}), 409
        Q = avail[keys[src_idx]]

        def stage(proc):
            cursor.execute(
                "SELECT id, COALESCE(qty_available,0) AS a, COALESCE(qty_moved_out,0) AS m "
                "FROM job_card_stage_qty WHERE job_card_item_id=%s "
                "AND LOWER(TRIM(process_name))=LOWER(TRIM(%s)) LIMIT 1 FOR UPDATE",
                (item_id, proc),
            )
            return cursor.fetchone()

        filled = []
        for ri in range(src_idx, target_idx):
            P = str(route[ri]["process_name"]).strip()
            Pnext = str(route[ri + 1]["process_name"]).strip()
            is_first = (kk(P) == kk("CNC Machining 1st Side"))
            is_sub = int(route[ri]["sub"] or 0) == 1
            srow = stage(P)
            if not srow or int(srow["a"]) < Q:
                return _utf8_jsonify({"success": False, "error": "Not enough quantity at '" + P + "' to advance."}), 409
            cursor.execute(
                "UPDATE job_card_stage_qty SET qty_available=qty_available-%s, "
                "qty_moved_out=qty_moved_out+%s, updated_at=NOW() WHERE id=%s",
                (Q, Q, srow["id"]),
            )
            drow = stage(Pnext)
            if drow:
                cursor.execute("UPDATE job_card_stage_qty SET qty_available=qty_available+%s, updated_at=NOW() WHERE id=%s", (Q, drow["id"]))
            else:
                cursor.execute(
                    "INSERT INTO job_card_stage_qty (job_card_item_id, job_card_no, process_name, qty_available) VALUES (%s,%s,%s,%s)",
                    (item_id, jc, Pnext, Q),
                )
            cursor.execute(
                "INSERT INTO job_card_qty_movements (job_card_item_id, job_card_no, from_process, to_process, qty_moved, qty_pending_after, source_type, source_id, created_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,'AUTO',0,NOW())",
                (item_id, jc, P, Pnext, Q, int(srow["a"]) - Q),
            )
            cursor.execute(
                "UPDATE job_card_process_days SET in_time=COALESCE(in_time,NOW()), out_time=NOW(), is_completed=1, end_date=CURDATE() "
                "WHERE id=%s", (route[ri]["id"],),
            )
            if (not is_first) and (not is_sub):
                cursor.execute(
                    "INSERT INTO oee_entries "
                    "(job_card_item_id, job_card_no, item_name, process_name, machine_id, machine_no, machine_name, machine_category, zone, "
                    "operator_user_id, operator_master_id, operator_employee_no, operator_name, entry_date, shift_name, "
                    "start_time, end_time, cycle_minutes, cycle_seconds, load_unload_minutes, load_unload_seconds, "
                    "ok_qty, rejected_qty, hold_qty, total_qty, planned_minutes, entry_state, record_status, remarks, created_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'00:00:00','00:00:00',0,0,0,0,%s,0,0,%s,0,'COMPLETED','active','AUTO_PREV_STAGE',NOW())",
                    (item_id, jc, item_name, P, machine_id, (mach.get("machine_no") or ""), (mach.get("machine_name") or ""),
                     (mach.get("machine_category") or ""), (mach.get("zone") or ""), op_user, op_master, (op_emp or ""), (op_name or ""),
                     edate, shift, Q, Q),
                )
                filled.append(P)

        cursor.execute("UPDATE job_card_items SET wip_status=%s WHERE id=%s", (target, item_id))
        conn.commit()
        from routes.dispatch_auto_approval import synchronize_after_process_completion
        synchronize_after_process_completion(conn, jc)
        return _utf8_jsonify({"success": True, "filled": filled, "target": target, "qty": Q})
    except Exception as ex:
        try:
            conn.rollback()
        except Exception:
            pass
        return _utf8_jsonify({"success": False, "error": "Auto-advance failed: " + str(ex)}), 500
    finally:
        try:
            cursor.close()
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass




# OEE_PROCESS_CHANGE_REFLOW_V1
# Change an OEE entry's single process to any other stage in the job
# card route (earlier or later) and re-flow the quantity ledger:
# reverse this entry's current movement, relocate the quantity to the
# chosen stage, re-apply the forward movement to that stage's next
# step, reset wip_status, and collapse any combined span to the single
# new process. Reversible later by the same reverse helper.
def _oee_process_change_reflow_v1(cursor, existing, merged, new_proc):
    entry_id = int(existing["id"])
    item_id = int(existing.get("job_card_item_id") or 0)
    jc = str(existing.get("job_card_no") or "").strip()
    old_proc = str(existing.get("process_name") or "").strip()
    new_proc = str(new_proc or "").strip()
    ok = int(merged.get("ok_qty") or 0)
    rej = int(merged.get("rejected_qty") or 0)
    hold = int(merged.get("hold_qty") or 0)
    total = ok + rej + hold

    if item_id <= 0:
        return False, "This entry has no job card item link."
    if not new_proc:
        return False, "A process is required."
    if _oee_cre_key(new_proc) == _oee_cre_key(old_proc):
        return True, None

    cursor.execute(
        "SELECT id, process_name, COALESCE(is_subcontract,0) AS sub "
        "FROM job_card_process_days WHERE job_card_no=%s "
        "AND process_name IS NOT NULL AND TRIM(process_name)<>'' ORDER BY id",
        (jc,),
    )
    route = cursor.fetchall() or []
    keys = [_oee_cre_key(r["process_name"]) for r in route]
    try:
        new_idx = keys.index(_oee_cre_key(new_proc))
    except ValueError:
        return False, "Process '%s' is not in this job card's route." % new_proc
    new_name = str(route[new_idx]["process_name"]).strip()
    new_next = ""
    if (new_idx + 1) < len(route):
        new_next = str(route[new_idx + 1]["process_name"]).strip()

    rok, rerr = _oee_reverse_movements_on_delete_v1(cursor, entry_id)
    if not rok:
        return False, rerr

    def _stage(proc):
        cursor.execute(
            "SELECT id, COALESCE(qty_available,0) AS a FROM job_card_stage_qty "
            "WHERE job_card_item_id=%s AND LOWER(TRIM(process_name))=LOWER(TRIM(%s)) "
            "LIMIT 1 FOR UPDATE",
            (item_id, proc),
        )
        return cursor.fetchone()

    def _ensure(proc):
        r = _stage(proc)
        if r:
            return r
        cursor.execute(
            "INSERT INTO job_card_stage_qty (job_card_item_id, job_card_no, "
            "process_name, qty_available) VALUES (%s,%s,%s,0)",
            (item_id, jc, proc),
        )
        return _stage(proc)

    resting = old_proc

    if total > 0:
        rs = _ensure(resting)
        if int(rs["a"]) < total:
            return False, ("Quantity for this entry is no longer available at '%s'; "
                           "reverse later movements in Traceability first." % resting)
        # relocate the whole lot from the old resting stage to the new process
        cursor.execute(
            "UPDATE job_card_stage_qty SET qty_available=GREATEST(qty_available-%s,0), "
            "updated_at=NOW() WHERE id=%s",
            (total, rs["id"]),
        )
        ns = _ensure(new_name)
        cursor.execute(
            "UPDATE job_card_stage_qty SET qty_available=qty_available+%s, "
            "updated_at=NOW() WHERE id=%s",
            (total, ns["id"]),
        )
        src = _ensure(new_name)
        if new_next:
            cursor.execute(
                "UPDATE job_card_stage_qty SET qty_available=GREATEST(qty_available-%s,0), "
                "qty_moved_out=qty_moved_out+%s, qty_hold=qty_hold+%s, "
                "qty_rejected=qty_rejected+%s, updated_at=NOW() WHERE id=%s",
                (total, ok, hold, rej, src["id"]),
            )
            dest = _ensure(new_next)
            cursor.execute(
                "UPDATE job_card_stage_qty SET qty_available=qty_available+%s, "
                "updated_at=NOW() WHERE id=%s",
                (ok, dest["id"]),
            )
            cursor.execute(
                "INSERT INTO job_card_qty_movements (job_card_item_id, job_card_no, "
                "from_process, to_process, qty_moved, qty_rejected, qty_hold, "
                "qty_pending_after, source_type, source_id, created_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'OEE',%s,NOW())",
                (item_id, jc, new_name, new_next, ok, rej, hold, 0, entry_id),
            )
            cursor.execute(
                "UPDATE job_card_items SET wip_status=%s WHERE id=%s",
                (new_next, item_id),
            )
        else:
            # new process is the final route stage: qty rests here
            cursor.execute(
                "UPDATE job_card_stage_qty SET qty_available=GREATEST(qty_available-%s,0), "
                "qty_hold=qty_hold+%s, qty_rejected=qty_rejected+%s, "
                "updated_at=NOW() WHERE id=%s",
                (rej + hold, hold, rej, src["id"]),
            )
            cursor.execute(
                "UPDATE job_card_items SET wip_status=%s WHERE id=%s",
                (new_name, item_id),
            )

    cursor.execute("DELETE FROM oee_run_processes WHERE oee_entry_id=%s", (entry_id,))
    cursor.execute(
        "INSERT INTO oee_run_processes (oee_entry_id, job_card_no, job_card_item_id, "
        "process_day_id, process_name, route_sequence, is_start_process, is_end_process) "
        "VALUES (%s,%s,%s,%s,%s,%s,1,1)",
        (entry_id, jc, item_id, route[new_idx]["id"], new_name, new_idx + 1),
    )
    return True, None



# OEE_SPAN_REFLOW_V1
# Unified edit reflow for an OEE entry's process selection. Accepts a
# list of 1..N route processes (any direction). One name = plain
# process change (replace); two or more = a combined run spanning the
# earliest to the latest selected stage. Reverses the entry's current
# movement, relocates the quantity to the span start, completes the
# in-span route stages, pushes OK qty past the span end, resets
# wip_status, rebuilds oee_run_processes, and sets the entry's primary
# process to the span start. Reversible by the same reverse helper.
def _oee_span_reflow_v1(cursor, existing, merged, names):
    entry_id = int(existing["id"])
    item_id = int(existing.get("job_card_item_id") or 0)
    jc = str(existing.get("job_card_no") or "").strip()
    old_proc = str(existing.get("process_name") or "").strip()
    ok = int(merged.get("ok_qty") or 0)
    rej = int(merged.get("rejected_qty") or 0)
    hold = int(merged.get("hold_qty") or 0)
    total = ok + rej + hold

    names = [str(x or "").strip() for x in (names or []) if str(x or "").strip()]
    if not names:
        return False, "Select at least one process."
    if item_id <= 0:
        return False, "This entry has no job card item link."

    cursor.execute(
        "SELECT id, process_name, COALESCE(is_subcontract,0) AS sub "
        "FROM job_card_process_days WHERE job_card_no=%s "
        "AND process_name IS NOT NULL AND TRIM(process_name)<>'' ORDER BY id",
        (jc,),
    )
    route = cursor.fetchall() or []
    keys = [_oee_cre_key(r["process_name"]) for r in route]

    sel_idx = []
    for n in names:
        try:
            sel_idx.append(keys.index(_oee_cre_key(n)))
        except ValueError:
            return False, "Process '%s' is not in this job card's route." % n
    sel_idx = sorted(set(sel_idx))
    start_idx, end_idx = sel_idx[0], sel_idx[-1]

    for i in range(start_idx, end_idx + 1):
        r = route[i]
        kk = _oee_cre_key(r["process_name"])
        if int(r["sub"] or 0) == 1:
            return False, "Subcontract process '%s' cannot be part of this run." % str(r["process_name"]).strip()
        if kk == _oee_cre_key("Quality Check") or kk.startswith("store"):
            return False, "'%s' cannot be part of this run." % str(r["process_name"]).strip()

    start_name = str(route[start_idx]["process_name"]).strip()
    after_name = ""
    if (end_idx + 1) < len(route):
        after_name = str(route[end_idx + 1]["process_name"]).strip()

    # no-op guard: identical selection to what the entry already carries
    cursor.execute(
        "SELECT process_name FROM oee_run_processes WHERE oee_entry_id=%s ORDER BY route_sequence",
        (entry_id,),
    )
    cur = [_oee_cre_key(r["process_name"]) for r in (cursor.fetchall() or [])]
    if not cur and old_proc:
        cur = [_oee_cre_key(old_proc)]
    if sorted(set(_oee_cre_key(route[i]["process_name"]) for i in sel_idx)) == sorted(set(cur)):
        return True, None

    rok, rerr = _oee_reverse_movements_on_delete_v1(cursor, entry_id)
    if not rok:
        # OEE_SPAN_LABEL_ONLY_V1 fallback: the quantity can't be cleanly
        # reversed (a later entry consumed it, or stale balances). Correct the
        # entry's process/combine record and the OEE Summary label only; leave
        # the physical quantity ledger (stage_qty / movements) untouched.
        cursor.execute("DELETE FROM oee_run_processes WHERE oee_entry_id=%s", (entry_id,))
        for _i in sel_idx:
            cursor.execute(
                "INSERT INTO oee_run_processes (oee_entry_id, job_card_no, job_card_item_id, "
                "process_day_id, process_name, route_sequence, is_start_process, is_end_process) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (entry_id, jc, item_id, route[_i]["id"], str(route[_i]["process_name"]).strip(),
                 _i + 1, 1 if _i == start_idx else 0, 1 if _i == end_idx else 0),
            )
        cursor.execute("UPDATE oee_entries SET process_name=%s WHERE id=%s", (start_name, entry_id))
        return True, None

    def _stage(proc):
        cursor.execute(
            "SELECT id, COALESCE(qty_available,0) AS a FROM job_card_stage_qty "
            "WHERE job_card_item_id=%s AND LOWER(TRIM(process_name))=LOWER(TRIM(%s)) "
            "LIMIT 1 FOR UPDATE",
            (item_id, proc),
        )
        return cursor.fetchone()

    def _ensure(proc):
        r = _stage(proc)
        if r:
            return r
        cursor.execute(
            "INSERT INTO job_card_stage_qty (job_card_item_id, job_card_no, "
            "process_name, qty_available) VALUES (%s,%s,%s,0)",
            (item_id, jc, proc),
        )
        return _stage(proc)

    resting = old_proc
    if total > 0:
        rs = _ensure(resting)
        if int(rs["a"]) < total:
            return False, ("Quantity for this entry is no longer available at '%s'; "
                           "reverse later movements in Traceability first." % resting)
        if _oee_cre_key(resting) != _oee_cre_key(start_name):
            cursor.execute(
                "UPDATE job_card_stage_qty SET qty_available=GREATEST(qty_available-%s,0), "
                "updated_at=NOW() WHERE id=%s",
                (total, rs["id"]),
            )
            ns = _ensure(start_name)
            cursor.execute(
                "UPDATE job_card_stage_qty SET qty_available=qty_available+%s, "
                "updated_at=NOW() WHERE id=%s",
                (total, ns["id"]),
            )
        for i in range(start_idx + 1, end_idx + 1):
            cursor.execute(
                "UPDATE job_card_process_days SET in_time=COALESCE(in_time,NOW()), "
                "out_time=NOW(), is_completed=1, end_date=CURDATE() WHERE id=%s",
                (route[i]["id"],),
            )
        src = _ensure(start_name)
        if after_name:
            cursor.execute(
                "UPDATE job_card_stage_qty SET qty_available=GREATEST(qty_available-%s,0), "
                "qty_moved_out=qty_moved_out+%s, qty_hold=qty_hold+%s, "
                "qty_rejected=qty_rejected+%s, updated_at=NOW() WHERE id=%s",
                (total, ok, hold, rej, src["id"]),
            )
            dest = _ensure(after_name)
            cursor.execute(
                "UPDATE job_card_stage_qty SET qty_available=qty_available+%s, "
                "updated_at=NOW() WHERE id=%s",
                (ok, dest["id"]),
            )
            cursor.execute(
                "INSERT INTO job_card_qty_movements (job_card_item_id, job_card_no, "
                "from_process, to_process, qty_moved, qty_rejected, qty_hold, "
                "qty_pending_after, source_type, source_id, created_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'OEE',%s,NOW())",
                (item_id, jc, start_name, after_name, ok, rej, hold, 0, entry_id),
            )
            cursor.execute(
                "UPDATE job_card_items SET wip_status=%s WHERE id=%s",
                (after_name, item_id),
            )
        else:
            cursor.execute(
                "UPDATE job_card_stage_qty SET qty_available=GREATEST(qty_available-%s,0), "
                "qty_hold=qty_hold+%s, qty_rejected=qty_rejected+%s, "
                "updated_at=NOW() WHERE id=%s",
                (rej + hold, hold, rej, src["id"]),
            )
            cursor.execute(
                "UPDATE job_card_items SET wip_status=%s WHERE id=%s",
                (start_name, item_id),
            )

    cursor.execute("DELETE FROM oee_run_processes WHERE oee_entry_id=%s", (entry_id,))
    for i in sel_idx:
        cursor.execute(
            "INSERT INTO oee_run_processes (oee_entry_id, job_card_no, job_card_item_id, "
            "process_day_id, process_name, route_sequence, is_start_process, is_end_process) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (entry_id, jc, item_id, route[i]["id"], str(route[i]["process_name"]).strip(),
             i + 1, 1 if i == start_idx else 0, 1 if i == end_idx else 0),
        )
    cursor.execute("UPDATE oee_entries SET process_name=%s WHERE id=%s", (start_name, entry_id))
    return True, None

# OEE_CORRECTION_PREVIEW_V1
# Read-only correction assessment. Existing save routes are untouched.
@oee_bp.route("/api/oee/entry/correction-preview", methods=["GET"])
def oee_entry_correction_preview_v1():
    from decimal import Decimal, InvalidOperation

    role = str(_sess().get("role") or "").strip().lower()
    if role not in ("admin", "supervisor", "plant_head"):
        return _utf8_jsonify({
            "success": False, "error": "Access denied."
        }), 403

    p = _args()

    def _whole(value):
        if isinstance(value, bool):
            raise ValueError("Quantity must be a non-negative whole number.")
        try:
            v = Decimal(str(value).strip())
        except (InvalidOperation, ValueError):
            raise ValueError("Quantity must be a non-negative whole number.")
        if not v.is_finite() or v < 0 or v != v.to_integral_value():
            raise ValueError("Quantity must be a non-negative whole number.")
        return int(v)

    try:
        entry_id = _whole(p.get("entry_id", ""))
        if entry_id < 1:
            raise ValueError("Positive entry_id is required.")
    except ValueError as exc:
        return _utf8_jsonify({
            "success": False, "error": str(exc)
        }), 400

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            "SELECT id, job_card_item_id, job_card_no, process_name, "
            "ok_qty, rejected_qty, hold_qty, record_status, entry_state "
            "FROM oee_entries WHERE id=%s LIMIT 1",
            (entry_id,)
        )
        e = cursor.fetchone()

        if not e:
            return _utf8_jsonify({
                "success": False, "error": "Entry not found."
            }), 404

        fields = ("ok_qty", "rejected_qty", "hold_qty")
        old = {k: int(e.get(k) or 0) for k in fields}

        try:
            new = {k: _whole(p.get(k, old[k])) for k in fields}
        except ValueError as exc:
            return _utf8_jsonify({
                "success": False, "error": str(exc)
            }), 400

        delta = {k: new[k] - old[k] for k in fields}

        old_jc = str(e.get("job_card_no") or "").strip()
        old_proc = str(e.get("process_name") or "").strip()
        new_jc = str(p.get("job_card_no", old_jc)).strip()
        new_proc = str(p.get("process_name", old_proc)).strip()

        def key(s):
            return " ".join(str(s or "").strip().casefold().split())

        identity_change = (
            new_jc != old_jc or key(new_proc) != key(old_proc)
        )

        cursor.execute(
            "SELECT id, job_card_item_id, job_card_no, "
            "from_process, to_process, "
            "COALESCE(qty_moved,0) AS qty_moved, "
            "COALESCE(qty_rejected,0) AS qty_rejected, "
            "COALESCE(qty_hold,0) AS qty_hold, "
            "COALESCE(qty_pending_after,0) AS qty_pending_after "
            "FROM job_card_qty_movements "
            "WHERE UPPER(TRIM(source_type))=%s AND source_id=%s "
            "ORDER BY id LIMIT 3",
            ("OEE", entry_id)
        )

        moves = cursor.fetchall() or []
        mv = moves[0] if len(moves) == 1 else None
        stages = []

        if mv and e.get("job_card_item_id"):
            cursor.execute(
                "SELECT process_name, "
                "COALESCE(qty_available,0) AS qty_available, "
                "COALESCE(qty_moved_out,0) AS qty_moved_out, "
                "COALESCE(qty_hold,0) AS qty_hold, "
                "COALESCE(qty_rejected,0) AS qty_rejected "
                "FROM job_card_stage_qty WHERE job_card_item_id=%s "
                "AND (LOWER(TRIM(process_name))=LOWER(TRIM(%s)) "
                "OR LOWER(TRIM(process_name))=LOWER(TRIM(%s)))",
                (
                    e["job_card_item_id"],
                    mv["from_process"],
                    mv["to_process"]
                )
            )
            stages = cursor.fetchall() or []

        result = "REVIEW_REQUIRED"
        reason = "Correction requires full ledger validation."
        dependencies = {"checked": False}

        if str(e.get("record_status") or "").lower() != "active":
            result = "INACTIVE_ENTRY"
            reason = "Entry is not active."

        elif new == old and not identity_change:
            result = "NO_CHANGE"
            reason = "Requested values match the entry."

        elif identity_change:
            result = "IDENTITY_CHANGE"
            reason = "JC/process reassignment requires lineage validation."

        elif not e.get("job_card_item_id"):
            result = "MISSING_ITEM_LINK"
            reason = "Job Card item relationship requires verification."

        elif len(moves) != 1:
            result = "MOVEMENT_LINK_REVIEW"
            reason = "Exactly one linked OEE movement was expected."

        elif (
            int(mv.get("job_card_item_id") or 0)
            != int(e["job_card_item_id"])
            or str(mv.get("job_card_no") or "").strip() != old_jc
            or key(mv.get("from_process")) != key(old_proc)
        ):
            result = "MOVEMENT_IDENTITY_MISMATCH"
            reason = "Movement identity differs from the OEE entry."

        elif any(
            int(mv.get(m) or 0) != old[k]
            for m, k in (
                ("qty_moved", "ok_qty"),
                ("qty_rejected", "rejected_qty"),
                ("qty_hold", "hold_qty")
            )
        ):
            result = "EXISTING_LEDGER_MISMATCH"
            reason = "OEE quantity already differs from movement history."

        elif delta["rejected_qty"] or delta["hold_qty"]:
            result = "QUALITY_DELTA_REVIEW"
            reason = "Hold/rejection correction requires separate accounting."

        elif not str(mv.get("to_process") or "").strip():
            result = "TERMINAL_MOVEMENT_REVIEW"
            reason = "Terminal-stage correction requires reconciliation."

        else:
            frm = [
                s for s in stages
                if key(s.get("process_name")) == key(mv["from_process"])
            ]
            dst = [
                s for s in stages
                if key(s.get("process_name")) == key(mv["to_process"])
            ]

            if (
                len(frm) != 1 or len(dst) != 1
                or key(mv["from_process"]) == key(mv["to_process"])
            ):
                result = "STAGE_LINK_REVIEW"
                reason = "Unique source and destination stages required."

            else:
                d = delta["ok_qty"]
                src_post = int(frm[0]["qty_available"]) - d
                dst_post = int(dst[0]["qty_available"]) + d
                moved_post = int(frm[0]["qty_moved_out"]) + d

                if min(src_post, dst_post, moved_post) < 0:
                    result = "NEGATIVE_BALANCE_RISK"
                    reason = "Proposed correction creates a negative balance."
                else:
                    # OEE_CORRECTION_DOWNSTREAM_PREVIEW_V2
                    # Diagnostic only. No physical ledger mutations.
                    cursor.execute(
                        "SELECT COUNT(*) AS cnt, "
                        "COALESCE(SUM(COALESCE(qty_moved,0)),0) AS moved, "
                        "COALESCE(SUM(COALESCE(qty_rejected,0)),0) AS rejected, "
                        "COALESCE(SUM(COALESCE(qty_hold,0)),0) AS held "
                        "FROM job_card_qty_movements "
                        "WHERE job_card_no=%s AND job_card_item_id=%s "
                        "AND id>%s AND "
                        "LOWER(TRIM(from_process))=LOWER(TRIM(%s))",
                        (
                            old_jc,
                            int(e["job_card_item_id"]),
                            int(mv["id"]),
                            mv["to_process"]
                        )
                    )
                    later = cursor.fetchone() or {}

                    cursor.execute(
                        "SELECT COUNT(*) AS n, "
                        "COALESCE(SUM(CASE WHEN COALESCE(is_completed,0)<>0 "
                        "OR out_time IS NOT NULL THEN 1 ELSE 0 END),0) AS done "
                        "FROM job_card_process_days "
                        "WHERE job_card_no=%s AND "
                        "LOWER(TRIM(process_name))=LOWER(TRIM(%s))",
                        (old_jc, mv["to_process"])
                    )
                    route = cursor.fetchone() or {}

                    cursor.execute(
                        "SELECT COALESCE(SUM(COALESCE(qty_moved,0)),0) AS moved "
                        "FROM job_card_qty_movements "
                        "WHERE job_card_no=%s AND job_card_item_id=%s "
                        "AND LOWER(TRIM(from_process))=LOWER(TRIM(%s))",
                        (
                            old_jc,
                            int(e["job_card_item_id"]),
                            mv["from_process"]
                        )
                    )
                    recorded_source = cursor.fetchone() or {}

                    dependencies = {
                        "checked": True,
                        "later_destination_movements": int(later.get("cnt") or 0),
                        "later_destination_qty_moved": int(later.get("moved") or 0),
                        "later_destination_qty_rejected": int(later.get("rejected") or 0),
                        "later_destination_qty_held": int(later.get("held") or 0),
                        "destination_route_occurrences": int(route.get("n") or 0),
                        "destination_route_closed": int(route.get("done") or 0),
                        "source_ledger_moved_total": int(recorded_source.get("moved") or 0),
                        "source_stage_moved_out": int(frm[0]["qty_moved_out"])
                    }

                    if dependencies["later_destination_movements"] or any(
                        int(dst[0][k]) > 0
                        for k in ("qty_moved_out", "qty_rejected", "qty_hold")
                    ):
                        # OEE_DOWNSTREAM_BALANCE_ASSESSMENT_V3
                        # Evaluate aggregate flow without assuming lot lineage.
                        cursor.execute(
                            "SELECT COALESCE(SUM(COALESCE(qty_moved,0)),0) "
                            "AS incoming FROM job_card_qty_movements "
                            "WHERE job_card_item_id=%s "
                            "AND LOWER(TRIM(to_process))=LOWER(TRIM(%s))",
                            (int(e["job_card_item_id"]), mv["to_process"])
                        )
                        incoming = int(
                            (cursor.fetchone() or {}).get("incoming") or 0
                        )

                        destination_accounted = sum(
                            int(dst[0][k] or 0)
                            for k in (
                                "qty_available",
                                "qty_moved_out",
                                "qty_rejected",
                                "qty_hold"
                            )
                        )

                        reduction = max(-delta["ok_qty"], 0)
                        source_consistent = (
                            dependencies["source_ledger_moved_total"]
                            == dependencies["source_stage_moved_out"]
                        )
                        destination_consistent = (
                            incoming == destination_accounted
                        )
                        enough_remaining = (
                            int(dst[0]["qty_available"]) >= reduction
                        )

                        dependencies["destination_incoming"] = incoming
                        dependencies["destination_accounted"] = destination_accounted
                        dependencies["source_history_consistent"] = source_consistent
                        dependencies["destination_history_consistent"] = destination_consistent
                        dependencies["enough_unprocessed_destination_qty"] = enough_remaining
                        dependencies["proposed_reduction"] = reduction

                        if (
                            reduction > 0
                            and source_consistent
                            and destination_consistent
                            and enough_remaining
                        ):
                            result = "DOWNSTREAM_BALANCE_CANDIDATE"
                            reason = (
                                "Current aggregate balances could absorb the "
                                "reduction despite downstream activity. "
                                "Lot ownership, completion state and other "
                                "dependencies still require verification."
                            )
                        else:
                            result = "DOWNSTREAM_RECONCILIATION_REQUIRED"
                            reason = (
                                "The requested correction cannot be established "
                                "from the current aggregate balances alone."
                            )

                    elif dependencies["destination_route_occurrences"] != 1:
                        result = "ROUTE_OCCURRENCE_REVIEW"
                        reason = "Destination route occurrence is missing or ambiguous."

                    elif dependencies["destination_route_closed"]:
                        result = "COMPLETED_ROUTE_REVIEW"
                        reason = "Destination process completion needs reconciliation."

                    elif (
                        dependencies["source_ledger_moved_total"]
                        != dependencies["source_stage_moved_out"]
                    ):
                        result = "INCOMPLETE_MOVEMENT_HISTORY"
                        reason = (
                            "Source stage and recorded movement totals differ. "
                            "Automatic correction is not yet safe."
                        )

                    else:
                        result = "ISOLATED_DELTA_REVIEW"
                        reason = (
                            "No downstream dependency detected by these checks. "
                            "Full transactional validation is still required."
                        )

        return _utf8_jsonify({
            "success": True,
            "mode": "READ_ONLY",
            "entry_id": entry_id,
            "classification": result,
            "reason": reason,
            "current": {
                "job_card_no": old_jc,
                "process_name": old_proc,
                **old
            },
            "requested": {
                "job_card_no": new_jc,
                "process_name": new_proc,
                **new
            },
            "quantity_delta": delta,
            "linked_movement_count": len(moves),
            "linked_movement": mv,
            "stage_snapshots": stages,
            "dependency_checks": dependencies,
            "writes_performed": False
        })

    except Exception:
        return _utf8_jsonify({
            "success": False,
            "error": "Correction preview could not be completed."
        }), 500

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


# OEE_ISOLATED_PHYSICAL_CORRECTION_V1
# Separate correction route. Existing entry and edit routes unchanged.
@oee_bp.route("/api/oee/entry/isolated-ok-correction", methods=["POST"])
def oee_isolated_ok_correction_v1():
    from decimal import Decimal, InvalidOperation
    from routes.oee_calculations import calculate_confirmed_excel_fields
    from routes.oee_persistence import get_oee_formula_profile

    actor = _sess()
    role = str(actor.get("role") or "").strip().lower()
    if role != "admin" or not actor.get("user_id"):
        return _utf8_jsonify({
            "success": False, "error": "Admin access required."
        }), 403

    payload = _body()
    allowed = {
        "entry_id", "expected_ok_qty", "new_ok_qty",
        "reason", "confirm", "mode", "dry_run", "rollback_test"
    }
    if not isinstance(payload, dict) or set(payload) - allowed:
        return _utf8_jsonify({
            "success": False, "error": "Unsupported correction fields."
        }), 400

    # OEE_CORRECTION_TRANSACTION_ROLLBACK_TEST_V1
    dry_run = payload.get("dry_run") is True
    rollback_test = payload.get("rollback_test") is True

    if dry_run and rollback_test:
        return _utf8_jsonify({
            "success": False,
            "error": "Only one test mode may be selected."
        }), 400

    if (
        payload.get("mode") != "physical_stage_delta"
        or (not dry_run and not rollback_test
            and payload.get("confirm") is not True)
    ):
        return _utf8_jsonify({
            "success": False,
            "error": "Explicit physical correction mode and confirmation required."
        }), 400

    # Disable real commits while DEV transaction testing is incomplete.
    if not dry_run and not rollback_test:
        return _utf8_jsonify({
            "success": False,
            "error": "Real corrections are disabled pending DEV validation."
        }), 409

    def whole(value):
        if isinstance(value, bool):
            raise ValueError("Quantities must be whole numbers.")
        try:
            number = Decimal(str(value).strip())
        except (InvalidOperation, ValueError):
            raise ValueError("Quantities must be whole numbers.")
        if (
            not number.is_finite()
            or number < 0
            or number != number.to_integral_value()
        ):
            raise ValueError("Quantities must be non-negative whole numbers.")
        return int(number)

    try:
        entry_id = whole(payload.get("entry_id"))
        expected_ok = whole(payload.get("expected_ok_qty"))
        new_ok = whole(payload.get("new_ok_qty"))
        if entry_id < 1:
            raise ValueError("Positive entry ID required.")
        reason = str(payload.get("reason") or "").strip()
        if not 8 <= len(reason) <= 500:
            raise ValueError("Reason must be 8 to 500 characters.")
    except ValueError as exc:
        return _utf8_jsonify({
            "success": False, "error": str(exc)
        }), 400

    conn = None
    cursor = None
    user_id = int(actor["user_id"])
    user_name = str(
        actor.get("full_name") or actor.get("username") or ""
    )

    def norm(value):
        return " ".join(str(value or "").strip().casefold().split())

    try:
        conn = get_connection()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            "SELECT * FROM oee_entries WHERE id=%s LIMIT 1 FOR UPDATE",
            (entry_id,)
        )
        entry = cursor.fetchone()
        if (
            not entry
            or str(entry.get("record_status") or "").lower() != "active"
            or str(entry.get("entry_state") or "").upper() != "COMPLETED"
            or entry.get("activity_type")
        ):
            raise ValueError("ACTIVE_COMPLETED_PRODUCTION_ENTRY_REQUIRED")

        item_id = int(entry.get("job_card_item_id") or 0)
        old_ok = int(entry.get("ok_qty") or 0)
        if not item_id or old_ok != expected_ok:
            raise ValueError("ITEM_LINK_OR_STALE_OEE_VALUE")
        if new_ok == old_ok:
            raise ValueError("NO_QUANTITY_CHANGE")

        jc = str(entry.get("job_card_no") or "").strip()
        process = str(entry.get("process_name") or "").strip()
        if not jc or not process:
            raise ValueError("ENTRY_IDENTITY_MISSING")

        cursor.execute(
            "SELECT id, job_card_item_id, job_card_no, "
            "from_process, to_process, "
            "COALESCE(qty_moved,0) AS ok, "
            "COALESCE(qty_rejected,0) AS rej, "
            "COALESCE(qty_hold,0) AS held, "
            "COALESCE(qty_pending_after,0) AS pending "
            "FROM job_card_qty_movements "
            "WHERE UPPER(TRIM(source_type))=%s AND source_id=%s "
            "ORDER BY id LIMIT 2 FOR UPDATE",
            ("OEE", entry_id)
        )
        moves = cursor.fetchall() or []
        if len(moves) != 1:
            raise ValueError("MISSING_OR_MULTIPLE_LINKED_MOVEMENTS")

        mv = moves[0]
        frm = str(mv.get("from_process") or "").strip()
        to = str(mv.get("to_process") or "").strip()

        if (
            int(mv.get("job_card_item_id") or 0) != item_id
            or str(mv.get("job_card_no") or "").strip() != jc
            or norm(frm) != norm(process)
            or not to or norm(frm) == norm(to)
            or int(mv["ok"]) != old_ok
            or int(mv["rej"]) != int(entry.get("rejected_qty") or 0)
            or int(mv["held"]) != int(entry.get("hold_qty") or 0)
        ):
            raise ValueError("MOVEMENT_IDENTITY_OR_BASELINE_MISMATCH")

        cursor.execute(
            "SELECT process_name FROM oee_run_processes "
            "WHERE oee_entry_id=%s ORDER BY route_sequence",
            (entry_id,)
        )
        names = [
            norm(row.get("process_name"))
            for row in (cursor.fetchall() or [])
        ]
        if len(names) > 1 or (names and names != [norm(frm)]):
            raise ValueError("COMBINED_PROCESS_REQUIRES_RECONCILIATION")

        cursor.execute(
            "SELECT id, actual_qty, pending_qty, wip_status, job_card_qty "
            "FROM job_card_items WHERE id=%s AND job_card_no=%s "
            "LIMIT 1 FOR UPDATE",
            (item_id, jc)
        )
        item = cursor.fetchone()
        if not item:
            raise ValueError("ITEM_NOT_FOUND")

        cursor.execute(
            "SELECT id, process_name, qty_available, qty_moved_out, "
            "qty_hold, qty_rejected FROM job_card_stage_qty "
            "WHERE job_card_item_id=%s AND "
            "(LOWER(TRIM(process_name))=LOWER(TRIM(%s)) OR "
            "LOWER(TRIM(process_name))=LOWER(TRIM(%s))) "
            "ORDER BY id FOR UPDATE",
            (item_id, frm, to)
        )
        stages = cursor.fetchall() or []
        sources = [
            r for r in stages if norm(r["process_name"]) == norm(frm)
        ]
        destinations = [
            r for r in stages if norm(r["process_name"]) == norm(to)
        ]
        if len(sources) != 1 or len(destinations) != 1:
            raise ValueError("UNIQUE_STAGE_ROWS_REQUIRED")
        src, dst = sources[0], destinations[0]

        if (
            int(mv["pending"]) != int(src["qty_available"])
            or int(item.get("actual_qty") or 0) != old_ok
            or int(item.get("pending_qty") or 0)
               != int(src["qty_available"])
            or norm(item.get("wip_status")) != norm(frm)
        ):
            raise ValueError("HISTORICAL_OR_ITEM_SNAPSHOT_REVIEW")

        cursor.execute(
            "SELECT id, process_name, COALESCE(is_completed,0) AS done, "
            "out_time FROM job_card_process_days "
            "WHERE job_card_no=%s AND "
            "(LOWER(TRIM(process_name))=LOWER(TRIM(%s)) OR "
            "LOWER(TRIM(process_name))=LOWER(TRIM(%s))) "
            "ORDER BY id FOR UPDATE",
            (jc, frm, to)
        )
        route_rows = cursor.fetchall() or []
        for name in (frm, to):
            matches = [
                r for r in route_rows
                if norm(r["process_name"]) == norm(name)
            ]
            if (
                len(matches) != 1
                or int(matches[0]["done"])
                or matches[0]["out_time"] is not None
            ):
                raise ValueError("PROCESS_COMPLETION_DEPENDENCY")

        cursor.execute(
            "SELECT id FROM job_card_qty_movements "
            "WHERE job_card_item_id=%s AND id>%s AND "
            "(LOWER(TRIM(from_process))=LOWER(TRIM(%s)) OR "
            "LOWER(TRIM(from_process))=LOWER(TRIM(%s))) AND "
            "(COALESCE(qty_moved,0)+COALESCE(qty_hold,0)+"
            "COALESCE(qty_rejected,0))>0 LIMIT 1 FOR UPDATE",
            (item_id, mv["id"], frm, to)
        )
        # OEE_DOWNSTREAM_ROLLBACK_CANDIDATE_V1
        # Later production is not automatically a reason to reject.
        # This path is restricted to transaction rollback testing.
        later_related = bool(cursor.fetchone())
        downstream_activity = later_related or any(
            int(dst[k] or 0) > 0
            for k in ("qty_moved_out", "qty_hold", "qty_rejected")
        )

        test_delta = new_ok - old_ok

        if downstream_activity:
            if not rollback_test:
                raise ValueError(
                    "DOWNSTREAM_REQUIRES_ROLLBACK_ONLY_TEST"
                )

            if test_delta >= 0:
                raise ValueError(
                    "DOWNSTREAM_INCREASE_REQUIRES_RECONCILIATION"
                )

            if int(dst["qty_available"]) < -test_delta:
                raise ValueError(
                    "DOWNSTREAM_UNPROCESSED_QUANTITY_SHORTFALL"
                )

        cursor.execute(
            "SELECT id FROM oee_entries "
            "WHERE job_card_item_id=%s AND id>%s "
            "AND record_status=%s "
            "AND (activity_type IS NULL OR TRIM(activity_type)=%s) "
            "AND (LOWER(TRIM(process_name))=LOWER(TRIM(%s)) OR "
            "LOWER(TRIM(process_name))=LOWER(TRIM(%s))) "
            "LIMIT 1 FOR UPDATE",
            (item_id, entry_id, "active", "", frm, to)
        )
        if cursor.fetchone():
            raise ValueError("LATER_RELATED_OEE_ENTRY_EXISTS")

        if any(
            int(dst[k] or 0)
            for k in ("qty_moved_out", "qty_hold", "qty_rejected")
        ):
            if not (rollback_test and downstream_activity):
                raise ValueError("DESTINATION_ALREADY_PROCESSED")

        cursor.execute(
            "SELECT COALESCE(SUM(COALESCE(qty_moved,0)),0) AS total "
            "FROM job_card_qty_movements WHERE job_card_item_id=%s "
            "AND LOWER(TRIM(from_process))=LOWER(TRIM(%s))",
            (item_id, frm)
        )
        if int(cursor.fetchone()["total"]) != int(src["qty_moved_out"]):
            raise ValueError("INCOMPLETE_SOURCE_MOVEMENT_HISTORY")

        cursor.execute(
            "SELECT COALESCE(SUM(COALESCE(qty_moved,0)),0) AS total "
            "FROM job_card_qty_movements WHERE job_card_item_id=%s "
            "AND LOWER(TRIM(to_process))=LOWER(TRIM(%s))",
            (item_id, to)
        )
        # Destination conservation includes quantities already processed.
        destination_incoming = int(cursor.fetchone()["total"])
        destination_accounted = sum(
            int(dst[k] or 0)
            for k in (
                "qty_available",
                "qty_moved_out",
                "qty_rejected",
                "qty_hold"
            )
        )

        if destination_incoming != destination_accounted:
            raise ValueError("INCOMPLETE_DESTINATION_HISTORY")

        delta = new_ok - old_ok
        new_src_a = int(src["qty_available"]) - delta
        new_src_m = int(src["qty_moved_out"]) + delta
        new_dst_a = int(dst["qty_available"]) + delta

        if min(new_src_a, new_src_m, new_dst_a) < 0 or new_src_a <= 0:
            raise ValueError("NEGATIVE_BALANCE_OR_COMPLETION_CHANGE")

        completion_id = int(entry.get("operator_completion_id") or 0)
        if completion_id:
            cursor.execute(
                "SELECT id, status, submitted_ok_qty, "
                "submitted_rejected_qty, submitted_hold_qty "
                "FROM operator_completion_log "
                "WHERE id=%s LIMIT 1 FOR UPDATE",
                (completion_id,)
            )
            log = cursor.fetchone()
            if (
                not log
                or str(log["status"]).lower() != "active"
                or int(log["submitted_ok_qty"] or 0) != old_ok
                or int(log["submitted_rejected_qty"] or 0)
                   != int(entry.get("rejected_qty") or 0)
                or int(log["submitted_hold_qty"] or 0)
                   != int(entry.get("hold_qty") or 0)
            ):
                raise ValueError("COMPLETION_LOG_BASELINE_MISMATCH")

        cursor.execute(
            "SELECT loss_code_snapshot AS code, loss_minutes AS minutes "
            "FROM oee_entry_losses WHERE oee_entry_id=%s",
            (entry_id,)
        )
        losses = cursor.fetchall() or []
        try:
            profile = get_oee_formula_profile(
                str(entry.get("machine_no") or "").strip()
            )
        except Exception:
            profile = {
                "pr_loss_codes": set(),
                "ar_loss_codes": set(),
                "target_deduct_code": "A1"
            }

        loss_map = {
            str(r["code"] or "").strip().upper():
            max(float(r["minutes"] or 0), 0.0)
            for r in losses
        }

        result = calculate_confirmed_excel_fields(
            start_time=_oee_fmt_time_val(entry.get("start_time")) or "",
            end_time=_oee_fmt_time_val(entry.get("end_time")) or "",
            cycle_minutes=int(entry.get("cycle_minutes") or 0),
            cycle_seconds=int(entry.get("cycle_seconds") or 0),
            load_unload_minutes=int(entry.get("load_unload_minutes") or 0),
            load_unload_seconds=int(entry.get("load_unload_seconds") or 0),
            production_qty=new_ok,
            rejection_qty=int(entry.get("rejected_qty") or 0),
            rework_qty=int(entry.get("hold_qty") or 0),
            ar_loss_minutes=sum(
                loss_map.get(c, 0.0)
                for c in profile.get("ar_loss_codes", [])
            ),
            pr_loss_minutes=sum(
                loss_map.get(c, 0.0)
                for c in profile.get("pr_loss_codes", [])
            ),
            target_deduction_minutes=loss_map.get(
                profile.get("target_deduct_code") or "A1", 0.0
            )
        )

        derived = {
            "planned_minutes": "planned_minutes",
            "run_minutes": "run_minutes",
            "total_loss_minutes": "total_loss_minutes",
            "ideal_cycle_minutes": "ideal_cycle_minutes",
            "target_qty": "target_qty",
            "total_qty": "total_qty",
            "plan_vs_actual": "plan_vs_actual",
            "available_time_minutes": "available_time_minutes",
            "ar_loss_minutes": "ar_loss_minutes",
            "utilization_minutes": "utilization_minutes",
            "pr_loss_minutes": "pr_loss_minutes",
            "after_pr_minutes": "after_pr_loss_minutes",
            "detailed_ar_ratio": "ar_ratio",
            "detailed_pr_ratio": "pr_ratio",
            "detailed_qr_ratio": "qr_ratio",
            "detailed_oee_ratio": "detailed_oee_ratio"
        }

        fields = ["ok_qty"] + list(derived)
        values = [new_ok] + [
            result.get(derived[k]) for k in derived
        ]

        if dry_run:
            conn.rollback()
            return _utf8_jsonify({
                "success": True,
                "mode": "VALIDATED_DRY_RUN",
                "writes_performed": False,
                "entry_id": entry_id,
                "old_ok_qty": old_ok,
                "new_ok_qty": new_ok,
                "delta": delta,
                "movement_id": mv["id"],
                "source_available_before": int(src["qty_available"]),
                "source_available_after": new_src_a,
                "destination_available_before": int(dst["qty_available"]),
                "destination_available_after": new_dst_a
            }), 200

        cursor.execute(
            "UPDATE job_card_stage_qty "
            "SET qty_available=%s, qty_moved_out=%s, updated_at=NOW() "
            "WHERE id=%s",
            (new_src_a, new_src_m, src["id"])
        )
        if cursor.rowcount != 1:
            raise ValueError("SOURCE_STAGE_CHANGED")

        cursor.execute(
            "UPDATE job_card_stage_qty "
            "SET qty_available=%s, updated_at=NOW() WHERE id=%s",
            (new_dst_a, dst["id"])
        )
        if cursor.rowcount != 1:
            raise ValueError("DESTINATION_STAGE_CHANGED")

        cursor.execute(
            "UPDATE job_card_qty_movements "
            "SET qty_moved=%s, qty_pending_after=%s WHERE id=%s",
            (new_ok, new_src_a, mv["id"])
        )
        if cursor.rowcount != 1:
            raise ValueError("MOVEMENT_CHANGED")

        cursor.execute(
            "UPDATE job_card_items "
            "SET actual_qty=%s, pending_qty=%s WHERE id=%s",
            (new_ok, new_src_a, item_id)
        )
        if cursor.rowcount != 1:
            raise ValueError("ITEM_SNAPSHOT_CHANGED")

        if completion_id:
            cursor.execute(
                "UPDATE operator_completion_log "
                "SET submitted_ok_qty=%s WHERE id=%s",
                (new_ok, completion_id)
            )
            if cursor.rowcount != 1:
                raise ValueError("COMPLETION_LOG_CHANGED")

        sets = ", ".join(k + "=%s" for k in fields)
        cursor.execute(
            "UPDATE oee_entries SET " + sets +
            ", updated_at=NOW(), updated_by=%s WHERE id=%s",
            tuple(values) + (user_id, entry_id)
        )
        if cursor.rowcount != 1:
            raise ValueError("OEE_ENTRY_CHANGED")

        for field in ("ok_qty", "ledger.qty_moved"):
            cursor.execute(
                "INSERT INTO oee_entry_audit_log "
                "(oee_entry_id, action, field_name, old_value, "
                "new_value, reason, changed_by, changed_by_name, "
                "changed_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,NOW())",
                (
                    entry_id, "update", field,
                    str(old_ok), str(new_ok),
                    reason, user_id, user_name
                )
            )

        if rollback_test:
            conn.rollback()
            return _utf8_jsonify({
                "success": True,
                "mode": "TRANSACTION_ROLLBACK_TEST",
                "writes_rolled_back": True,
                "entry_id": entry_id,
                "old_ok_qty": old_ok,
                "new_ok_qty": new_ok,
                "delta": delta
            }), 200

        conn.commit()
        return _utf8_jsonify({
            "success": True,
            "entry_id": entry_id,
            "old_ok_qty": old_ok,
            "new_ok_qty": new_ok,
            "delta": delta,
            "mode": "ISOLATED_PHYSICAL_CORRECTION"
        }), 200

    except ValueError as exc:
        if conn is not None:
            conn.rollback()
        return _utf8_jsonify({
            "success": False,
            "error": str(exc),
            "classification": "REQUIRES_SEPARATE_RECONCILIATION"
        }), 409

    except Exception:
        if conn is not None:
            conn.rollback()
        return _utf8_jsonify({
            "success": False,
            "error": "Correction transaction failed; no changes committed."
        }), 500

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


def _oee_ledger_safe_delta_v1(cursor, existing, new_ok):
    """Replay affected WIP in posting order, then apply the verified OK delta."""
    def check(condition, reason):
        if not condition:
            raise ValueError(reason)

    old_ok = int(existing["ok_qty"] or 0)
    delta = new_ok - old_ok
    check(delta != 0, "OK Qty is unchanged.")
    item_id = existing["job_card_item_id"]
    job_card = existing["job_card_no"]
    cursor.execute(
        "SELECT job_card_no,job_card_qty,actual_qty,pending_qty,wip_status,is_deleted "
        "FROM job_card_items WHERE id=%s FOR UPDATE",
        (item_id,),
    )
    item = cursor.fetchone()
    check(
        item and not item["is_deleted"] and item["job_card_no"] == job_card,
        "The OEE entry has no matching active Job Card item.",
    )

    cursor.execute(
        "SELECT id,from_process,to_process,reject_process,qty_moved,qty_rejected,"
        "qty_hold,qty_pending_after,source_type,source_id "
        "FROM job_card_qty_movements WHERE job_card_item_id=%s ORDER BY id FOR UPDATE",
        (item_id,),
    )
    movements = cursor.fetchall()
    linked = [row for row in movements
              if row["source_type"] == "OEE" and row["source_id"] == existing["id"]]
    check(len(linked) == 1, f"Expected one linked OEE movement. Found {len(linked)}.")
    move = linked[0]
    source, dest = move["from_process"], move["to_process"]
    check(
        source == existing["process_name"] and dest and source != dest,
        "The linked movement is terminal or has an unsupported process mapping.",
    )
    check(
        move["qty_moved"] == old_ok
        and move["qty_rejected"] == (existing["rejected_qty"] or 0)
        and move["qty_hold"] == (existing["hold_qty"] or 0),
        "The OEE entry and its linked movement have different quantities.",
    )
    check(
        not existing.get("operator_completion_id"),
        "This OEE entry is tied to an operator completion that requires reconciliation.",
    )

    cursor.execute(
        "SELECT final_status FROM job_cards WHERE job_card_no=%s FOR UPDATE",
        (job_card,),
    )
    card = cursor.fetchone()
    check(card and str(card["final_status"] or "").lower() != "completed",
          "The Job Card is missing or marked complete.")
    cursor.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema=DATABASE() "
        "AND table_name='dispatch_source_fg_sfg_links'"
    )
    if cursor.fetchone():
        cursor.execute(
            "SELECT id FROM dispatch_source_fg_sfg_links WHERE job_card_no=%s FOR UPDATE",
            (job_card,),
        )
        check(not cursor.fetchone(), "The Job Card already supplies a linked FG workflow.")

    cursor.execute(
        "SELECT process_name,is_completed FROM job_card_process_days "
        "WHERE job_card_no=%s ORDER BY id FOR UPDATE",
        (job_card,),
    )
    route = cursor.fetchall()
    route_names = [row["process_name"] for row in route]
    check(
        route_names.count(source) == 1 and route_names.count(dest) == 1
        and route_names.index(dest) == route_names.index(source) + 1,
        "The movement spans a combined, repeated, or unverified route.",
    )
    cursor.execute(
        "SELECT oee_entry_id FROM oee_run_processes "
        "WHERE oee_entry_id=%s LIMIT 1 FOR UPDATE",
        (existing["id"],),
    )
    check(not cursor.fetchone(), "The edited OEE entry has a combined process run.")

    cursor.execute(
        "SELECT id,process_name,qty_available,qty_moved_out,qty_rejected,qty_hold "
        "FROM job_card_stage_qty WHERE job_card_item_id=%s "
        "AND process_name IN (%s,%s) ORDER BY id FOR UPDATE",
        (item_id, source, dest),
    )
    stages = {row["process_name"]: row for row in cursor.fetchall()}
    check(source in stages and dest in stages, "Source or destination WIP balance is missing.")
    affected = (source, dest)
    stock = {name: stages[name]["qty_available"] for name in affected}
    check(all(not stages[name]["qty_hold"] for name in affected),
          "A source or destination stage has held stock that requires reconciliation.")

    cursor.execute(
        "SELECT id,process_name,ok_qty,rejected_qty,hold_qty FROM oee_entries "
        "WHERE job_card_item_id=%s AND process_name IN (%s,%s) "
        "AND record_status='active' AND deleted_at IS NULL "
        "AND (entry_state='COMPLETED' OR entry_state IS NULL) FOR UPDATE",
        (item_id, source, dest),
    )
    entries = {row["id"]: row for row in cursor.fetchall()}

    # Stock predating this ledger can only be verified at the source, where
    # the initial allocation must equal the Job Card quantity.
    incoming = {name: 0 for name in affected}
    moved = incoming.copy()
    rejected = incoming.copy()
    last = {}
    linked_entries = set()
    for row in movements:
        origin, target = row["from_process"], row["to_process"]
        scrap, hold, qty = row["qty_rejected"], row["qty_hold"], row["qty_moved"]
        if not any(name in affected for name in (origin, target, row["reject_process"])):
            continue
        check(
            min(scrap, hold, qty) >= 0 and not hold
            and (not scrap or row["reject_process"] in (None, "", origin)),
            f"Movement #{row['id']} has held stock or a separate rejection process.",
        )
        if target in incoming:
            incoming[target] += qty
        if origin not in moved:
            continue
        entry = entries.get(row["source_id"])
        check(
            row["source_type"] == "OEE" and entry
            and row["source_id"] not in linked_entries
            and entry["process_name"] == origin
            and (entry["ok_qty"] or 0, entry["rejected_qty"] or 0, entry["hold_qty"] or 0)
            == (qty, scrap, hold),
            f"Movement #{row['id']} cannot be matched to one active OEE entry at {origin}.",
        )
        next_pos = route_names.index(origin) + 1
        check(
            next_pos < len(route_names) and target == route_names[next_pos],
            f"Movement #{row['id']} at {origin} uses a terminal or unverified route.",
        )
        linked_entries.add(entry["id"])
        moved[origin] += qty
        rejected[origin] += scrap
        last[origin] = row

    for entry in entries.values():
        if entry["id"] not in linked_entries and any(
            entry[key] for key in ("ok_qty", "rejected_qty", "hold_qty")
        ):
            raise ValueError(f"OEE entry #{entry['id']} at {entry['process_name']} has no verified movement.")

    opening = {name: stock[name] + moved[name] + rejected[name] - incoming[name]
               for name in affected}
    check(
        opening[dest] == 0
        and opening[source] == (0 if incoming[source] else item["job_card_qty"])
        and all(
            moved[name] == stages[name]["qty_moved_out"]
            and rejected[name] == stages[name]["qty_rejected"]
            for name in affected
        ),
        "Existing stage totals do not reconcile with the Job Card and movement history.",
    )

    original = opening.copy()
    corrected = opening.copy()
    snapshots = []
    for row in movements:
        origin, target = row["from_process"], row["to_process"]
        old_qty = row["qty_moved"]
        new_qty = new_ok if row["id"] == move["id"] else old_qty
        if origin in original:
            scrap = row["qty_rejected"]
            original[origin] -= old_qty + scrap
            check(
                original[origin] >= 0 and original[origin] == row["qty_pending_after"],
                f"Existing pending balance for movement #{row['id']} at {origin} is inconsistent.",
            )
            available = corrected[origin]
            required = new_qty + scrap
            check(
                available >= required,
                f"Cannot change {source} OK quantity from {old_ok} to {new_ok}. "
                f"Movement #{row['id']} at {origin} requires {required} pieces, "
                f"but {available} would be available when it was posted.",
            )
            corrected[origin] -= required
            if original[origin] != corrected[origin] or new_qty != old_qty:
                snapshots.append((new_qty, corrected[origin], row))
        if target in original:
            original[target] += old_qty
            corrected[target] += new_qty

    for name in affected:
        check(
            not route[route_names.index(name)]["is_completed"],
            f"The correction conflicts with process completion at {name}. "
            "The route status requires reconciliation.",
        )
    check(
        stock[source] > 0 and corrected[source] > 0,
        f"The correction would require reconciling the exhausted balance at {source}.",
    )
    current_pos = route_names.index(source)
    current = item["wip_status"]
    check(
        route_names.count(current) == 1 and route_names.index(current) <= current_pos,
        "The Job Card status has advanced beyond the source stage or is unverified.",
    )
    if current == source:
        check(
            item["actual_qty"] == last[source]["qty_moved"] and item["pending_qty"] == stock[source],
            "The Job Card quantity snapshot does not match its latest source movement.",
        )

    for name in affected:
        cursor.execute(
            "UPDATE job_card_stage_qty SET qty_available=%s,qty_moved_out=%s,updated_at=NOW() "
            "WHERE id=%s",
            (corrected[name], moved[name] + (delta if name == source else 0), stages[name]["id"]),
        )
    for qty, pending, row in snapshots:
        if row["id"] == move["id"]:
            cursor.execute(
                "UPDATE job_card_qty_movements SET qty_moved=%s,qty_pending_after=%s WHERE id=%s",
                (qty, pending, row["id"]),
            )
        else:
            cursor.execute(
                "UPDATE job_card_qty_movements SET qty_pending_after=%s WHERE id=%s",
                (pending, row["id"]),
            )
    if current == source:
        # actual_qty records the latest submission at the current process.
        # An older correction only changes that process's remaining stock.
        actual = new_ok if last[source]["id"] == move["id"] else item["actual_qty"]
        cursor.execute(
            "UPDATE job_card_items SET actual_qty=%s,pending_qty=%s WHERE id=%s",
            (actual, corrected[source], item_id),
        )

    return {
        "item_id": item_id,
        "movement_id": move["id"],
        "from_process": source,
        "to_process": dest,
        "before": {"oee_ok": old_ok, "movement_qty": old_ok,
                   "movement_pending": move["qty_pending_after"], "stage_balances": stock},
        "after": {"oee_ok": new_ok, "movement_qty": new_ok, "stage_balances": corrected},
        "movement_snapshots": [
            {"movement_id": row["id"], "before": row["qty_pending_after"], "after": pending}
            for _, pending, row in snapshots
        ],
    }


@oee_bp.route(
    "/api/oee/entry/qty-reconcile-rollback-test",
    methods=["POST"]
)
def oee_qty_reconcile_rollback_test_v1():
    from decimal import Decimal, InvalidOperation

    who = _sess()

    if str(who.get("role") or "").strip().lower() not in (
        "admin", "plant_head"
    ):
        return _utf8_jsonify({
            "success": False,
            "error": "Admin access required."
        }), 403

    data = _body()

    try:
        if not isinstance(data, dict) or set(data) != {
            "entry_id", "new_ok_qty"
        }:
            raise ValueError("Expected entry_id and new_ok_qty.")

        def whole(x):
            if isinstance(x, bool):
                raise ValueError("Expected whole numbers.")
            try:
                d = Decimal(str(x))
            except (ValueError, InvalidOperation):
                raise ValueError("Expected whole numbers.")
            if not d.is_finite() or d < 0 or d != d.to_integral_value():
                raise ValueError("Expected nonnegative whole numbers.")
            return int(d)

        entry_id = whole(data["entry_id"])
        new_ok = whole(data["new_ok_qty"])

        if entry_id < 1:
            raise ValueError("Positive entry_id required.")

    except ValueError as exc:
        return _utf8_jsonify({
            "success": False, "error": str(exc)
        }), 400

    conn = None
    cur = None

    try:
        conn = get_connection()
        conn.start_transaction()
        cur = conn.cursor(dictionary=True)

        cur.execute("SELECT DATABASE() AS db_name")
        db_name = str(cur.fetchone()["db_name"])

        if db_name.lower() != "jms_demo2":
            raise ValueError("Test restricted to DEV schema jms_demo2.")

        cur.execute(
            "SELECT TABLE_NAME,ENGINE "
            "FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA=DATABASE() "
            "AND TABLE_NAME IN "
            "('oee_entries','job_card_items',"
            "'job_card_stage_qty','job_card_qty_movements')"
        )

        engines = {
            r["TABLE_NAME"]: str(r["ENGINE"] or "").upper()
            for r in (cur.fetchall() or [])
        }

        if len(engines) != 4 or any(
            v != "INNODB" for v in engines.values()
        ):
            raise ValueError(
                "Rollback requires InnoDB on all four tables."
            )

        cur.execute(
            "SELECT * FROM oee_entries WHERE id=%s FOR UPDATE",
            (entry_id,)
        )
        existing = cur.fetchone()

        if existing is None or str(
            existing.get("record_status") or ""
        ).lower() != "active":
            raise ValueError("Active OEE entry not found.")

        result = _oee_ledger_safe_delta_v1(
            cur, existing, new_ok
        )

        # Simulate the OEE update within the same transaction.
        # This endpoint has NO COMMIT operation.
        cur.execute(
            "UPDATE oee_entries SET ok_qty=%s WHERE id=%s",
            (new_ok, entry_id)
        )

        if cur.rowcount != 1:
            raise ValueError("OEE test update failed.")

        cur.execute(
            "SELECT ok_qty FROM oee_entries WHERE id=%s",
            (entry_id,)
        )

        if int(cur.fetchone()["ok_qty"]) != new_ok:
            raise ValueError("Uncommitted OEE verification failed.")

        conn.rollback()

        cur.execute(
            "SELECT ok_qty FROM oee_entries WHERE id=%s",
            (entry_id,)
        )

        if int(cur.fetchone()["ok_qty"]) != result["before"]["oee_ok"]:
            raise RuntimeError("OEE rollback verification failed.")

        # Confirm all recalculated pending snapshots were also rolled back.
        for change in result["movement_snapshots"]:
            cur.execute(
                "SELECT qty_pending_after "
                "FROM job_card_qty_movements WHERE id=%s",
                (change["movement_id"],)
            )
            restored = cur.fetchone()

            if (
                not restored
                or int(restored["qty_pending_after"])
                != change["before"]
            ):
                raise RuntimeError(
                    "Downstream snapshot rollback failed."
                )

        result.update(
            success=True,
            rolled_back=True,
            committed=False,
            entry_id=entry_id,
            full_chain_verified=True
        )

        return _utf8_jsonify(result), 200

    except ValueError as exc:
        if conn is not None:
            conn.rollback()

        return _utf8_jsonify({
            "success": False,
            "error": str(exc),
            "rolled_back": True
        }), 409

    except Exception as exc:
        if conn is not None:
            conn.rollback()

        return _utf8_jsonify({
            "success": False,
            "error": str(exc),
            "rolled_back": True
        }), 500

    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()

# JMS_OEE_STAGE_PENDING_RESTATE_V1
# Recalculate historical pending snapshots for a stage with
# exactly one verified incoming movement.
def _oee_restate_stage_pending_v1(cursor, item_id, process):
    item_id = int(item_id)
    process = str(process or "").strip()

    if item_id <= 0 or not process:
        raise ValueError("Valid JC item and process required.")

    cursor.execute(
        "SELECT id,qty_available,qty_moved_out,"
        "qty_hold,qty_rejected "
        "FROM job_card_stage_qty "
        "WHERE job_card_item_id=%s AND process_name=%s "
        "FOR UPDATE",
        (item_id, process)
    )
    stages = cursor.fetchall() or []

    if len(stages) != 1:
        raise ValueError("Stage must have exactly one balance row.")

    stage = stages[0]

    if int(stage["qty_hold"] or 0) != 0 or int(
        stage["qty_rejected"] or 0
    ) != 0:
        raise ValueError("Stage has hold/rejected quantities.")

    cursor.execute(
        "SELECT id,qty_moved FROM job_card_qty_movements "
        "WHERE job_card_item_id=%s AND to_process=%s "
        "ORDER BY id FOR UPDATE",
        (item_id, process)
    )
    incoming = cursor.fetchall() or []

    if len(incoming) != 1:
        raise ValueError(
            "Only single-incoming stages are supported."
        )

    running = int(incoming[0]["qty_moved"] or 0)

    cursor.execute(
        "SELECT id,qty_moved,qty_rejected,qty_hold,"
        "qty_pending_after "
        "FROM job_card_qty_movements "
        "WHERE job_card_item_id=%s AND from_process=%s "
        "ORDER BY id FOR UPDATE",
        (item_id, process)
    )
    outgoing = cursor.fetchall() or []

    changes = []
    moved_total = 0

    for movement in outgoing:
        if (
            int(movement["qty_rejected"] or 0) != 0
            or int(movement["qty_hold"] or 0) != 0
        ):
            raise ValueError(
                "Movement contains rejected/hold quantity."
            )

        qty = int(movement["qty_moved"] or 0)

        if qty < 0 or qty > running:
            raise ValueError("Movement quantity exceeds available stock.")

        running -= qty
        moved_total += qty

        old_pending = int(movement["qty_pending_after"] or 0)

        if old_pending != running:
            changes.append({
                "movement_id": int(movement["id"]),
                "before": old_pending,
                "after": running
            })

    if (
        running != int(stage["qty_available"] or 0)
        or moved_total != int(stage["qty_moved_out"] or 0)
    ):
        raise ValueError(
            "Movement totals do not match stage balances."
        )

    for change in changes:
        cursor.execute(
            "UPDATE job_card_qty_movements "
            "SET qty_pending_after=%s "
            "WHERE id=%s AND qty_pending_after=%s",
            (
                change["after"],
                change["movement_id"],
                change["before"]
            )
        )

        if cursor.rowcount != 1:
            raise ValueError(
                "Movement snapshot changed concurrently."
            )

    return {
        "item_id": item_id,
        "process": process,
        "stage_available": running,
        "stage_moved_out": moved_total,
        "changes": changes
    }


@oee_bp.route(
    "/api/oee/entry/pending-snapshot-rollback-test",
    methods=["POST"]
)
def oee_pending_snapshot_rollback_test_v1():
    actor = _sess()

    if str(actor.get("role") or "").lower().strip() not in (
        "admin", "plant_head"
    ):
        return _utf8_jsonify({
            "success": False,
            "error": "Admin access required."
        }), 403

    data = _body()

    try:
        if (
            not isinstance(data, dict)
            or set(data) != {"entry_id"}
        ):
            raise ValueError("Only entry_id is supported.")

        entry_id = int(data["entry_id"])

        if entry_id <= 0:
            raise ValueError("Positive entry ID required.")

    except (TypeError, ValueError) as exc:
        return _utf8_jsonify({
            "success": False,
            "error": str(exc)
        }), 400

    conn = None
    cursor = None

    try:
        conn = get_connection()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT DATABASE() AS db")
        db_name = str(cursor.fetchone()["db"] or "")

        if db_name.lower() != "jms_demo2":
            raise ValueError("DEV schema only.")

        cursor.execute(
            "SELECT TABLE_NAME,ENGINE "
            "FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA=DATABASE() "
            "AND TABLE_NAME IN "
            "('oee_entries','job_card_stage_qty',"
            "'job_card_qty_movements')"
        )
        engines = {
            row["TABLE_NAME"]: str(row["ENGINE"] or "").upper()
            for row in (cursor.fetchall() or [])
        }

        if len(engines) != 3 or any(
            value != "INNODB" for value in engines.values()
        ):
            raise ValueError("InnoDB required for rollback.")

        cursor.execute(
            "SELECT id,job_card_item_id,record_status "
            "FROM oee_entries WHERE id=%s FOR UPDATE",
            (entry_id,)
        )
        entry = cursor.fetchone()

        if (
            not entry
            or str(entry["record_status"] or "").lower()
            != "active"
        ):
            raise ValueError("Active OEE entry not found.")

        item_id = int(entry["job_card_item_id"] or 0)

        cursor.execute(
            "SELECT to_process "
            "FROM job_card_qty_movements "
            "WHERE job_card_item_id=%s "
            "AND source_type='OEE' AND source_id=%s "
            "FOR UPDATE",
            (item_id, entry_id)
        )
        rows = cursor.fetchall() or []

        if len(rows) != 1 or not rows[0]["to_process"]:
            raise ValueError(
                "Exactly one linked destination required."
            )

        result = _oee_restate_stage_pending_v1(
            cursor, item_id, rows[0]["to_process"]
        )

        # No COMMIT. Every test result is rolled back.
        conn.rollback()

        for change in result["changes"]:
            cursor.execute(
                "SELECT qty_pending_after "
                "FROM job_card_qty_movements WHERE id=%s",
                (change["movement_id"],)
            )
            row = cursor.fetchone()

            if (
                not row
                or int(row["qty_pending_after"])
                != change["before"]
            ):
                raise RuntimeError(
                    "Rollback verification failed."
                )

        result.update({
            "success": True,
            "rolled_back": True,
            "committed": False,
            "rollback_verified": True
        })

        return _utf8_jsonify(result), 200

    except ValueError as exc:
        if conn is not None:
            conn.rollback()

        return _utf8_jsonify({
            "success": False,
            "error": str(exc),
            "rolled_back": True
        }), 409

    except Exception as exc:
        if conn is not None:
            conn.rollback()

        return _utf8_jsonify({
            "success": False,
            "error": str(exc),
            "rolled_back": True
        }), 500

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

# JMS_OEE_APPLIED_REVIEW_API_V1
# Supervisory review of already-applied OEE corrections.
# These endpoints never update production quantities.

def _oee_applied_review_actor_v1():
    actor = _sess()
    role = str(actor.get("role") or "").strip().lower()

    try:
        uid = int(actor.get("user_id") or 0)
    except (ValueError, TypeError):
        uid = 0

    return actor, role, uid


def _oee_applied_review_json_v1(value):
    import json

    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, TypeError):
            return None

    return value


def _oee_applied_review_dates_v1(row):
    for field in ("saved_at", "reviewed_at", "created_at"):
        value = row.get(field)
        if value is not None:
            row[field] = str(value)
    return row


@oee_bp.route("/api/oee/applied-edit-reviews", methods=["GET"])
def oee_applied_edit_reviews_list_v1():
    actor, role, uid = _oee_applied_review_actor_v1()

    if role not in (
        "admin", "plant_head", "supervisor", "operator"
    ) or uid <= 0:
        return _utf8_jsonify({
            "success": False,
            "error": "OEE access denied."
        }), 403

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        where = ""
        params = ()

        if role not in ("admin", "plant_head"):
            where = " WHERE saved_by_user_id=%s"
            params = (uid,)

        cursor.execute(
            "SELECT id,oee_entry_id,job_card_no,process_name,"
            "changes_json,review_status,saved_by_user_id,"
            "saved_by_name,saved_at,reviewed_by_name,reviewed_at "
            "FROM oee_applied_edit_reviews"
            + where
            + " ORDER BY id DESC LIMIT 100",
            params
        )

        reviews = cursor.fetchall() or []

        for row in reviews:
            row["changes_json"] = (
                _oee_applied_review_json_v1(
                    row.get("changes_json")
                )
            )
            _oee_applied_review_dates_v1(row)

        count_where = (
            " WHERE review_status='pending_review'"
        )

        count_params = ()

        if role not in ("admin", "plant_head"):
            count_where += " AND saved_by_user_id=%s"
            count_params = (uid,)

        cursor.execute(
            "SELECT COUNT(*) AS n "
            "FROM oee_applied_edit_reviews"
            + count_where,
            count_params
        )

        pending = int(cursor.fetchone()["n"] or 0)

        return _utf8_jsonify({
            "success": True,
            "reviews": reviews,
            "pending_count": pending
        })

    except Exception:
        return _utf8_jsonify({
            "success": False,
            "error": "Unable to load applied OEE reviews."
        }), 500

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


@oee_bp.route(
    "/api/oee/applied-edit-review/detail",
    methods=["GET"]
)
def oee_applied_edit_review_detail_v1():
    actor, role, uid = _oee_applied_review_actor_v1()

    if role not in (
        "admin", "plant_head", "supervisor", "operator"
    ) or uid <= 0:
        return _utf8_jsonify({
            "success": False,
            "error": "OEE access denied."
        }), 403

    try:
        review_id = int(_args().get("review_id") or 0)
        if review_id <= 0:
            raise ValueError()
    except (ValueError, TypeError):
        return _utf8_jsonify({
            "success": False,
            "error": "Valid review_id required."
        }), 400

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            "SELECT * FROM oee_applied_edit_reviews "
            "WHERE id=%s",
            (review_id,)
        )

        review = cursor.fetchone()

        if review is None:
            return _utf8_jsonify({
                "success": False,
                "error": "Review not found."
            }), 404

        creator_id = int(
            review.get("saved_by_user_id") or 0
        )

        if role not in ("admin", "plant_head"):
            if creator_id != uid:
                return _utf8_jsonify({
                    "success": False,
                    "error": "Access denied."
                }), 403

        for field in ("changes_json", "reconciliation_json"):
            review[field] = _oee_applied_review_json_v1(
                review.get(field)
            )

        _oee_applied_review_dates_v1(review)

        cursor.execute(
            "SELECT id,review_id,action,previous_status,"
            "new_status,actor_user_id,actor_name,note,"
            "details_json,created_at "
            "FROM oee_applied_edit_review_events "
            "WHERE review_id=%s ORDER BY id",
            (review_id,)
        )

        events = cursor.fetchall() or []

        for event in events:
            event["details_json"] = (
                _oee_applied_review_json_v1(
                    event.get("details_json")
                )
            )
            _oee_applied_review_dates_v1(event)

        can_review = (
            role in ("admin", "plant_head")
            and (role == "admin" or creator_id != uid)  # JMS_OEE_ADMIN_SELF_REVIEW_V1
            and review["review_status"] == "pending_review"
        )

        return _utf8_jsonify({
            "success": True,
            "review": review,
            "events": events,
            "can_approve": can_review,
            "can_flag": can_review
        })

    except Exception:
        return _utf8_jsonify({
            "success": False,
            "error": "Unable to load review details."
        }), 500

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


@oee_bp.route(
    "/api/oee/applied-edit-review/decision",
    methods=["POST"]
)
def oee_applied_edit_review_decision_v1():
    import json

    actor, role, uid = _oee_applied_review_actor_v1()

    if role not in ("admin", "plant_head") or uid <= 0:
        return _utf8_jsonify({
            "success": False,
            "error": "Authorized reviewer required."
        }), 403

    data = _body()

    if (
        not isinstance(data, dict)
        or set(data) - {"review_id", "action", "note"}
    ):
        return _utf8_jsonify({
            "success": False,
            "error": "Invalid review decision format."
        }), 400

    try:
        raw_id = data.get("review_id")

        if isinstance(raw_id, bool):
            raise ValueError()

        review_id = int(raw_id)

        if review_id <= 0:
            raise ValueError()

    except (ValueError, TypeError):
        return _utf8_jsonify({
            "success": False,
            "error": "Valid review ID required."
        }), 400

    action = str(data.get("action") or "").strip().lower()
    note = str(data.get("note") or "").strip()

    if action not in ("approve", "flag"):
        return _utf8_jsonify({
            "success": False,
            "error": "Decision must be approve or flag."
        }), 400

    if not 8 <= len(note) <= 500:
        return _utf8_jsonify({
            "success": False,
            "error": "Reviewer note must be 8-500 characters."
        }), 400

    name = str(
        actor.get("username")
        or actor.get("user_name")
        or actor.get("name")
        or actor.get("full_name")
        or ("User #" + str(uid))
    )[:150]

    conn = None
    cursor = None

    try:
        conn = get_connection()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            "SELECT id,oee_entry_id,saved_by_user_id,"
            "review_status FROM oee_applied_edit_reviews "
            "WHERE id=%s FOR UPDATE",
            (review_id,)
        )

        review = cursor.fetchone()

        if review is None:
            conn.rollback()
            return _utf8_jsonify({
                "success": False,
                "error": "Review not found."
            }), 404

        if role != "admin" and int(review["saved_by_user_id"] or 0) == uid:
            conn.rollback()
            return _utf8_jsonify({
                "success": False,
                "error": "SELF_APPROVAL_NOT_ALLOWED"
            }), 403

        if review["review_status"] != "pending_review":
            conn.rollback()
            return _utf8_jsonify({
                "success": False,
                "error": "Review already decided."
            }), 409

        new_status = (
            "approved" if action == "approve" else "flagged"
        )

        cursor.execute(
            "UPDATE oee_applied_edit_reviews "
            "SET review_status=%s,reviewed_by_user_id=%s,"
            "reviewed_by_name=%s,reviewer_note=%s,"
            "reviewed_at=NOW(6) "
            "WHERE id=%s AND review_status='pending_review'",
            (
                new_status,
                uid,
                name,
                note,
                review_id
            )
        )

        if cursor.rowcount != 1:
            raise RuntimeError("Concurrent review decision.")

        cursor.execute(
            """
            INSERT INTO oee_applied_edit_review_events
            (
                review_id,action,previous_status,new_status,
                actor_user_id,actor_name,note,details_json
            )
            VALUES (%s,%s,'pending_review',%s,%s,%s,%s,%s)
            """,
            (
                review_id,
                action,
                new_status,
                uid,
                name,
                note,
                json.dumps({
                    "production_changed_by_review": False,
                    "correction_already_applied": True
                })
            )
        )

        conn.commit()

        return _utf8_jsonify({
            "success": True,
            "review_id": review_id,
            "review_status": new_status,
            "production_changed": False
        })

    except Exception:
        if conn is not None:
            conn.rollback()

        return _utf8_jsonify({
            "success": False,
            "error": "Review decision could not be saved."
        }), 500

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

# OEE_CORRECTION_REVIEW_QUEUE_V1
# Independent review workflow. Does not change OEE or Traceability.
@oee_bp.route('/api/oee/correction-requests', methods=['POST'])
def oee_correction_request_submit_v1():
    from decimal import Decimal, InvalidOperation
    actor = _sess()
    role = str(actor.get('role') or '').lower().strip()
    user_id = actor.get('user_id')
    if role not in ('admin', 'plant_head', 'supervisor', 'operator') or not user_id:
        return _utf8_jsonify({'success': False, 'error': 'OEE access denied.'}), 403

    data = _body()
    if not isinstance(data, dict) or set(data) - {'entry_id', 'proposed_data', 'reason', 'editor_operator'}:
        return _utf8_jsonify({'success': False, 'error': 'Invalid request format.'}), 400

    try:
        entry_id = int(data.get('entry_id'))
    except (ValueError, TypeError):
        entry_id = 0

    proposed = data.get('proposed_data')
    reason = str(data.get('reason') or '').strip()

    allowed = {
        'job_card_no', 'process_name', 'combined_processes', 'ok_qty',
        'rejected_qty', 'hold_qty', 'start_time', 'end_time',
        'cycle_minutes', 'cycle_seconds', 'load_unload_minutes',
        'load_unload_seconds', 'remarks'
    }

    if (entry_id <= 0 or not isinstance(proposed, dict) or not proposed
            or set(proposed) - allowed or not 8 <= len(reason) <= 500):
        return _utf8_jsonify({
            'success': False,
            'error': 'Entry, supported changes and a reason (8-500 characters) required.'
        }), 400

    def normal(field, value):
        if field in {
            'ok_qty', 'rejected_qty', 'hold_qty', 'cycle_minutes',
            'cycle_seconds', 'load_unload_minutes', 'load_unload_seconds'
        }:
            if isinstance(value, bool):
                raise ValueError('Quantity/time components must be nonnegative whole numbers.')
            try:
                d = Decimal(str(value).strip())
            except (InvalidOperation, ValueError):
                raise ValueError('Quantity/time components must be nonnegative whole numbers.')
            if not d.is_finite() or d < 0 or d != d.to_integral_value():
                raise ValueError('Quantity/time components must be nonnegative whole numbers.')
            n = int(d)
            if field.endswith('seconds') and n > 59:
                raise ValueError('Seconds must be between 0 and 59.')
            return n

        if field == 'combined_processes':
            if (not isinstance(value, list) or not 1 <= len(value) <= 20
                    or any(not isinstance(v, str) or not v.strip() or len(v) > 100 for v in value)):
                raise ValueError('Select 1-20 valid process names.')
            return [v.strip() for v in value]

        if not isinstance(value, str):
            raise ValueError('Text values must be strings.')

        v = value.strip()
        if field in ('start_time', 'end_time'):
            import re
            if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?', v):
                raise ValueError('Time must be HH:MM or HH:MM:SS.')
            return v if len(v) == 8 else v + ':00'

        if field != 'remarks' and not v:
            raise ValueError('A required field cannot be blank.')

        if len(v) > (500 if field == 'remarks' else 100):
            raise ValueError('Text value is too long.')

        return v

    conn = None
    cursor = None

    try:
        proposed = {k: normal(k, v) for k, v in proposed.items()}

        conn = get_connection()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            'SELECT * FROM oee_entries WHERE id=%s LIMIT 1 FOR UPDATE',
            (entry_id,)
        )
        entry = cursor.fetchone()

        if not entry:
            conn.rollback()
            return _utf8_jsonify({
                'success': False, 'error': 'OEE entry not found.'
            }), 404

        if str(entry.get('record_status') or '').lower() != 'active':
            conn.rollback()
            return _utf8_jsonify({
                'success': False, 'error': 'OEE entry is not active.'
            }), 409

        if role == 'operator':
            claimed = str(data.get('editor_operator') or '').strip().casefold()
            matches = [
                str(entry.get(k) or '').strip().casefold()
                for k in ('operator_master_id', 'operator_employee_no', 'operator_name')
            ]
            if not claimed or claimed not in matches:
                conn.rollback()
                return _utf8_jsonify({
                    'success': False,
                    'error': 'Select the recorded operator to submit a correction.'
                }), 403

        cursor.execute(
            'SELECT id FROM oee_correction_requests '
            'WHERE open_entry_id=%s LIMIT 1 FOR UPDATE',
            (entry_id,)
        )

        if cursor.fetchone():
            conn.rollback()
            return _utf8_jsonify({
                'success': False,
                'error': 'A correction for this entry is already awaiting review.'
            }), 409

        original = {
            'entry_id': entry_id,
            'job_card_no': entry.get('job_card_no'),
            'job_card_item_id': entry.get('job_card_item_id'),
            'process_name': entry.get('process_name'),
            'updated_at': str(entry.get('updated_at') or ''),
        }

        changes = []

        for k, v in proposed.items():
            if k == 'combined_processes':
                cursor.execute(
                    'SELECT process_name FROM oee_run_processes '
                    'WHERE oee_entry_id=%s ORDER BY route_sequence',
                    (entry_id,)
                )
                before = [
                    r['process_name']
                    for r in (cursor.fetchall() or [])
                ] or [entry.get('process_name')]
            else:
                before = entry.get(k)

                if k in ('start_time', 'end_time') and before is not None:
                    before = str(before)
                elif k in (
                    'ok_qty', 'rejected_qty', 'hold_qty',
                    'cycle_minutes', 'cycle_seconds',
                    'load_unload_minutes', 'load_unload_seconds'
                ):
                    before = int(before or 0)

            original[k] = before

            if before != v:
                changes.append({
                    'field': k,
                    'old': before,
                    'new': v
                })

        if not changes:
            conn.rollback()
            return _utf8_jsonify({
                'success': False,
                'error': 'There are no changed fields to review.'
            }), 400

        warnings = [{
            'code': 'PENDING_APPROVAL',
            'message': (
                'Requested changes are saved for review only; '
                'OEE and Traceability remain unchanged.'
            )
        }]

        changed = {x['field'] for x in changes}

        if changed & {'ok_qty', 'rejected_qty', 'hold_qty'}:
            cursor.execute(
                "SELECT COUNT(*) AS n FROM job_card_qty_movements "
                "WHERE UPPER(TRIM(source_type))='OEE' AND source_id=%s",
                (entry_id,)
            )
            n = int((cursor.fetchone() or {}).get('n') or 0)
            warnings.append({
                'code': 'QUANTITY_RECONCILIATION',
                'message': (
                    'Quantity edits require movement and downstream '
                    'validation before application.'
                ),
                'linked_movements': n
            })

        if changed & {'process_name', 'job_card_no', 'combined_processes'}:
            warnings.append({
                'code': 'ROUTE_REVIEW',
                'message': (
                    'Job Card/process changes require route and '
                    'item-link verification before application.'
                )
            })

        if changed & {
            'start_time', 'end_time', 'cycle_minutes',
            'cycle_seconds', 'load_unload_minutes',
            'load_unload_seconds'
        }:
            warnings.append({
                'code': 'OEE_RECALCULATION',
                'message': 'Calculated OEE metrics must be recomputed on approval.'
            })

        name = str(
            actor.get('full_name')
            or actor.get('username')
            or 'User ' + str(user_id)
        )[:120]

        cursor.execute(
            'INSERT INTO oee_correction_requests '
            '(oee_entry_id,job_card_no,job_card_item_id,process_name,original_updated_at,'
            'original_data,proposed_data,changed_fields,warnings,request_reason,'
            'requester_user_id,requester_name,status) '
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending_review')",
            (
                entry_id,
                entry['job_card_no'],
                entry.get('job_card_item_id'),
                entry['process_name'],
                entry.get('updated_at'),
                json.dumps(original, default=str),
                json.dumps(proposed),
                json.dumps(changes, default=str),
                json.dumps(warnings),
                reason,
                int(user_id),
                name
            )
        )

        rid = cursor.lastrowid

        cursor.execute(
            'INSERT INTO oee_correction_review_events '
            '(request_id,action,previous_status,new_status,'
            'actor_user_id,actor_name,note,details_json) '
            "VALUES (%s,'submitted',NULL,'pending_review',%s,%s,%s,%s)",
            (
                rid,
                int(user_id),
                name,
                reason,
                json.dumps({
                    'fields': [x['field'] for x in changes]
                })
            )
        )

        conn.commit()

        return _utf8_jsonify({
            'success': True,
            'request_id': rid,
            'status': 'pending_review',
            'changed_fields': changes,
            'warnings': warnings,
            'oee_data_modified': False
        }), 201

    except ValueError as exc:
        if conn is not None:
            conn.rollback()
        return _utf8_jsonify({
            'success': False, 'error': str(exc)
        }), 400

    except Exception as exc:
        if conn is not None:
            conn.rollback()
        if getattr(exc, 'errno', None) == 1062:
            return _utf8_jsonify({
                'success': False,
                'error': 'An open request already exists for this entry.'
            }), 409

        return _utf8_jsonify({
            'success': False,
            'error': 'Could not submit correction request.'
        }), 500

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


@oee_bp.route('/api/oee/correction-requests', methods=['GET'])
def oee_correction_requests_list_v1():
    actor = _sess()
    role = str(actor.get('role') or '').lower().strip()
    uid = actor.get('user_id')

    if role not in ('admin', 'plant_head', 'supervisor', 'operator') or not uid:
        return _utf8_jsonify({
            'success': False, 'error': 'OEE access denied.'
        }), 403

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        if role in ('admin', 'plant_head'):
            cursor.execute(
                'SELECT id,oee_entry_id,job_card_no,process_name,'
                'request_reason,status,requester_name,created_at,'
                'changed_fields,warnings '
                'FROM oee_correction_requests '
                'ORDER BY created_at DESC,id DESC LIMIT 50'
            )
        else:
            cursor.execute(
                'SELECT id,oee_entry_id,job_card_no,process_name,'
                'request_reason,status,requester_name,created_at,'
                'changed_fields,warnings '
                'FROM oee_correction_requests '
                'WHERE requester_user_id=%s '
                'ORDER BY created_at DESC,id DESC LIMIT 50',
                (int(uid),)
            )

        rows = cursor.fetchall() or []

        for row in rows:
            for key in ('changed_fields', 'warnings'):
                if isinstance(row.get(key), str):
                    row[key] = json.loads(row[key])

        return _utf8_jsonify({
            'success': True,
            'items': rows,
            'count': len(rows),
            'review_actions_enabled': False
        })

    except Exception:
        return _utf8_jsonify({
            'success': False,
            'error': 'Unable to load correction requests.'
        }), 500

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


# OEE_REVIEW_DECISIONS_V1
# Review decisions only. No OEE, WIP or movement updates.

@oee_bp.route('/api/oee/correction-review/detail', methods=['GET'])
def oee_correction_review_detail_v1():
    actor = _sess()
    role = str(actor.get('role') or '').strip().lower()
    uid = actor.get('user_id')

    if role not in (
        'admin', 'plant_head', 'supervisor', 'operator'
    ) or not uid:
        return _utf8_jsonify({
            'success': False, 'error': 'OEE access denied.'
        }), 403

    try:
        rid = int(_args().get('request_id') or 0)
    except (TypeError, ValueError):
        rid = 0

    if rid <= 0:
        return _utf8_jsonify({
            'success': False, 'error': 'Valid request_id required.'
        }), 400

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            'SELECT * FROM oee_correction_requests '
            'WHERE id=%s LIMIT 1',
            (rid,)
        )
        row = cursor.fetchone()

        if not row:
            return _utf8_jsonify({
                'success': False,
                'error': 'Review request not found.'
            }), 404

        if (
            role not in ('admin', 'plant_head')
            and int(row['requester_user_id']) != int(uid)
        ):
            return _utf8_jsonify({
                'success': False, 'error': 'Access denied.'
            }), 403

        for field in (
            'original_data', 'proposed_data',
            'changed_fields', 'warnings'
        ):
            if isinstance(row.get(field), str):
                row[field] = json.loads(row[field])

        cursor.execute(
            'SELECT id, action, previous_status, new_status, '
            'actor_user_id, actor_name, note, details_json, '
            'created_at FROM oee_correction_review_events '
            'WHERE request_id=%s ORDER BY id',
            (rid,)
        )

        events = cursor.fetchall() or []

        for event in events:
            if isinstance(event.get('details_json'), str):
                event['details_json'] = json.loads(
                    event['details_json']
                )

        return _utf8_jsonify({
            'success': True,
            'request': row,
            'events': events,
            'can_review': role in ('admin', 'plant_head'),
            # OEE_REVIEW_PERMISSIONS_V2
            'can_approve': (
                role in ('admin', 'plant_head')
                and int(row['requester_user_id']) != int(uid)
                and row['status'] == 'pending_review'
            ),
            'can_respond': (
                int(row['requester_user_id']) == int(uid)
                and row['status'] == 'clarification_required'
            ),
            'production_data_modified': False
        })

    except Exception:
        return _utf8_jsonify({
            'success': False,
            'error': 'Could not load review details.'
        }), 500

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


@oee_bp.route('/api/oee/correction-review/decision', methods=['POST'])
def oee_correction_review_decision_v1():
    actor = _sess()
    role = str(actor.get('role') or '').strip().lower()
    uid = actor.get('user_id')

    if role not in ('admin', 'plant_head') or not uid:
        return _utf8_jsonify({
            'success': False,
            'error': 'Reviewer access required.'
        }), 403

    data = _body()

    if (
        not isinstance(data, dict)
        or set(data) - {'request_id', 'action', 'note'}
    ):
        return _utf8_jsonify({
            'success': False,
            'error': 'Invalid decision request.'
        }), 400

    try:
        if isinstance(data.get('request_id'), bool):
            raise ValueError()
        rid = int(data.get('request_id') or 0)
    except (ValueError, TypeError):
        rid = 0

    action = str(data.get('action') or '').strip().lower()
    note = str(data.get('note') or '').strip()

    if (
        rid <= 0
        or action not in ('approve', 'reject', 'clarify')
        or not 8 <= len(note) <= 1000
    ):
        return _utf8_jsonify({
            'success': False,
            'error': (
                'Provide request_id, approve/reject/clarify '
                'and a note (8-1000 characters).'
            )
        }), 400

    new_status = {
        'approve': 'approved_pending_reconciliation',
        'reject': 'rejected',
        'clarify': 'clarification_required'
    }[action]

    permitted = {
        'approve': ('pending_review',),
        'reject': (
            'pending_review',
            'clarification_required',
            'approved_pending_reconciliation',
            'reconciliation_required'
        ),
        'clarify': ('pending_review',)
    }[action]

    actor_name = str(
        actor.get('full_name')
        or actor.get('username')
        or 'Reviewer'
    )[:120]

    conn = None
    cursor = None

    try:
        conn = get_connection()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            'SELECT id, oee_entry_id, requester_user_id, '
            'status, original_updated_at '
            'FROM oee_correction_requests '
            'WHERE id=%s FOR UPDATE',
            (rid,)
        )

        record = cursor.fetchone()

        if not record:
            conn.rollback()
            return _utf8_jsonify({
                'success': False,
                'error': 'Review request not found.'
            }), 404

        old_status = str(record.get('status') or '')

        if old_status not in permitted:
            conn.rollback()
            return _utf8_jsonify({
                'success': False,
                'error': (
                    'Request is no longer eligible '
                    'for this decision.'
                ),
                'current_status': old_status
            }), 409

        # OEE_REVIEW_WORKFLOW_V2
        # A requester cannot approve their own correction.
        if (
            action == 'approve'
            and int(record['requester_user_id']) == int(uid)
        ):
            conn.rollback()
            return _utf8_jsonify({
                'success': False,
                'error': (
                    'You cannot approve your own OEE correction. '
                    'Another authorized reviewer is required.'
                ),
                'classification': 'SELF_APPROVAL_NOT_ALLOWED'
            }), 403

        # Approval must not be based on an outdated OEE entry.
        if action == 'approve':
            cursor.execute(
                'SELECT updated_at, record_status '
                'FROM oee_entries WHERE id=%s LIMIT 1',
                (int(record['oee_entry_id']),)
            )

            entry = cursor.fetchone()

            if (
                not entry
                or str(
                    entry.get('record_status') or ''
                ).lower() != 'active'
                or (
                    record.get('original_updated_at') is not None
                    and entry.get('updated_at')
                    != record.get('original_updated_at')
                )
            ):
                conn.rollback()
                return _utf8_jsonify({
                    'success': False,
                    'error': (
                        'Original OEE entry changed since this '
                        'request. Refresh and reassess.'
                    ),
                    'classification': (
                        'STALE_OR_INACTIVE_ORIGINAL_ENTRY'
                    )
                }), 409

        cursor.execute(
            'UPDATE oee_correction_requests '
            'SET status=%s, reviewer_user_id=%s, '
            'reviewer_name=%s, reviewer_note=%s, '
            'reviewed_at=NOW() '
            'WHERE id=%s AND status=%s',
            (
                new_status,
                int(uid),
                actor_name,
                note,
                rid,
                old_status
            )
        )

        if cursor.rowcount != 1:
            raise RuntimeError(
                'Concurrent review change detected.'
            )

        cursor.execute(
            'INSERT INTO oee_correction_review_events '
            '(request_id, action, previous_status, '
            'new_status, actor_user_id, actor_name, '
            'note, details_json) '
            'VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
            (
                rid,
                action,
                old_status,
                new_status,
                int(uid),
                actor_name,
                note,
                json.dumps({
                    'physical_changes_applied': False,
                    'self_review': (
                        int(uid)
                        == int(record['requester_user_id'])
                    )
                })
            )
        )

        conn.commit()

        return _utf8_jsonify({
            'success': True,
            'request_id': rid,
            'status': new_status,
            'action': action,
            'production_data_modified': False,
            'message': (
                'Reviewer approved the request for '
                'reconciliation; no OEE or WIP values '
                'were applied.'
                if action == 'approve'
                else (
                    'Review decision recorded; '
                    'production values remain unchanged.'
                )
            )
        })

    except Exception:
        if conn is not None:
            conn.rollback()

        return _utf8_jsonify({
            'success': False,
            'error': 'Review decision could not be saved.'
        }), 500

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()



@oee_bp.route(
    '/api/oee/correction-review/clarification-response',
    methods=['POST']
)
def oee_correction_clarification_response_v2():
    actor = _sess()
    role = str(actor.get('role') or '').strip().lower()
    uid = actor.get('user_id')

    if role not in (
        'admin', 'plant_head', 'supervisor', 'operator'
    ) or not uid:
        return _utf8_jsonify({
            'success': False,
            'error': 'OEE access denied.'
        }), 403

    data = _body()

    if (
        not isinstance(data, dict)
        or set(data) - {'request_id', 'note'}
    ):
        return _utf8_jsonify({
            'success': False,
            'error': 'Invalid clarification request.'
        }), 400

    try:
        if isinstance(data.get('request_id'), bool):
            raise ValueError()

        rid = int(data.get('request_id') or 0)
    except (ValueError, TypeError):
        rid = 0

    note = str(data.get('note') or '').strip()

    if rid <= 0 or not 8 <= len(note) <= 1000:
        return _utf8_jsonify({
            'success': False,
            'error': (
                'Valid request ID and clarification '
                'of 8-1000 characters required.'
            )
        }), 400

    actor_name = str(
        actor.get('full_name')
        or actor.get('username')
        or 'Operator'
    )[:120]

    conn = None
    cursor = None

    try:
        conn = get_connection()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            'SELECT id, requester_user_id, status '
            'FROM oee_correction_requests '
            'WHERE id=%s LIMIT 1 FOR UPDATE',
            (rid,)
        )

        request = cursor.fetchone()

        if not request:
            conn.rollback()
            return _utf8_jsonify({
                'success': False,
                'error': 'Correction request not found.'
            }), 404

        if int(request['requester_user_id']) != int(uid):
            conn.rollback()
            return _utf8_jsonify({
                'success': False,
                'error': (
                    'Only the original requester '
                    'can submit clarification.'
                )
            }), 403

        if request['status'] != 'clarification_required':
            conn.rollback()
            return _utf8_jsonify({
                'success': False,
                'error': (
                    'This request is not awaiting clarification.'
                )
            }), 409

        cursor.execute(
            'UPDATE oee_correction_requests '
            "SET status='pending_review', "
            'reviewer_user_id=NULL, reviewer_name=NULL, '
            'reviewer_note=NULL, reviewed_at=NULL '
            'WHERE id=%s AND status=%s',
            (rid, 'clarification_required')
        )

        if cursor.rowcount != 1:
            raise RuntimeError('Concurrent review update detected.')

        cursor.execute(
            'INSERT INTO oee_correction_review_events '
            '(request_id, action, previous_status, '
            'new_status, actor_user_id, actor_name, '
            'note, details_json) '
            'VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
            (
                rid,
                'clarification_submitted',
                'clarification_required',
                'pending_review',
                int(uid),
                actor_name,
                note,
                json.dumps({
                    'production_data_modified': False
                })
            )
        )

        conn.commit()

        return _utf8_jsonify({
            'success': True,
            'request_id': rid,
            'status': 'pending_review',
            'message': (
                'Clarification submitted for review.'
            ),
            'production_data_modified': False
        })

    except Exception:
        if conn is not None:
            conn.rollback()

        return _utf8_jsonify({
            'success': False,
            'error': 'Clarification could not be saved.'
        }), 500

    finally:
        if cursor is not None:
            cursor.close()

        if conn is not None:
            conn.close()

@oee_bp.route("/api/oee/entry/update", methods=["POST"])
def oee_entry_update():
    """Update an OEE entry. Recompute derived metrics. Audit each changed field."""
    from routes.oee_calculations import calculate_confirmed_excel_fields
    from routes.oee_persistence import get_oee_formula_profile

    role = str(_sess().get("role") or "").strip().lower()
    user_id = _sess().get("user_id")
    user_name = _sess().get("full_name") or _sess().get("username") or ""

    if role not in ("operator", "supervisor", "admin", "plant_head"):
        return _utf8_jsonify({"success": False, "error": "OEE access denied."}), 403

    payload = _body()
    entry_id = payload.get("entry_id")
    if not entry_id:
        return _utf8_jsonify({"success": False, "error": "entry_id required."}), 400

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM oee_entries WHERE id = %s FOR UPDATE", (int(entry_id),))
        existing = cursor.fetchone()
        if not existing:
            return _utf8_jsonify({"success": False, "error": "OEE entry not found."}), 404
        if str(existing.get("record_status") or "").lower() != "active":
            return _utf8_jsonify({"success": False, "error": "OEE entry is not active."}), 410

        if not _oee_entry_can_edit_for(role, existing.get("operator_user_id"), existing.get("created_at")):
            return _utf8_jsonify({
                "success": False,
                "error": "Not authorized. Operators can only edit their own entries within 24 hours."
            }), 403

        # OEE_ENTRY_OPERATOR_IDENTITY_V1
        # An operator editing within 24h must identify himself by
        # name or code, because the zone login is shared. The value
        # must match the operator recorded on this entry.
        if role == "operator":
            claimed = str(payload.get("editor_operator") or "").strip()

            if not claimed:
                return _utf8_jsonify({
                    "success": False,
                    "error": (
                        "Select your name or enter your operator "
                        "code to edit this entry."
                    )
                }), 400

            entry_keys = []
            for _k in ("operator_master_id",
                       "operator_employee_no",
                       "operator_name"):
                _v = existing.get(_k)
                if _v is not None and str(_v).strip():
                    entry_keys.append(str(_v).strip().lower())

            if claimed.lower() not in entry_keys:
                return _utf8_jsonify({
                    "success": False,
                    "error": "This entry belongs to a different operator."
                }), 403

            # Audit should name the human, not the zone login.
            _op_name = str(existing.get("operator_name") or "").strip()
            if _op_name:
                user_name = _op_name + " (operator)"

        # OEE_ACTIVITY_EDIT_BACKEND_V1_START
        activity_type = str(
            existing.get("activity_type")
            or ""
        ).strip().upper()

        if activity_type in (
            "TOOL_ROOM",
            "DEVELOPMENT",
            "MACHINE_LOSS",
        ):
            entry_state = str(
                existing.get("entry_state")
                or ""
            ).strip().upper()

            if entry_state != "COMPLETED":
                return _utf8_jsonify({
                    "success": False,
                    "error": (
                        "Only completed activities can be edited "
                        "from OEE Summary."
                    )
                }), 409

            # OEE_ACTIVITY_IDENTITY_EDIT_V6
            activity_fields = [
                "entry_date",
                "shift_name",
                "machine_id",
                "operator_master_id",
                "item_name",
                "process_name",
                "start_time",
                "end_time",
                "remarks",
            ]

            activity_merged = dict(existing)

            for field in activity_fields:
                if field in payload:
                    activity_merged[field] = payload[field]

            # Machine identity is resolved from the machine master.
            if "machine_id" in payload:
                try:
                    activity_machine_id = int(
                        payload.get("machine_id")
                        or 0
                    )
                except (TypeError, ValueError):
                    activity_machine_id = 0

                if activity_machine_id <= 0:
                    return _utf8_jsonify({
                        "success": False,
                        "error": "Valid machine is required."
                    }), 400

                cursor.execute(
                    """
                    SELECT
                        id,
                        machine_no,
                        machine_name,
                        machine_category,
                        zone
                    FROM oee_machines
                    WHERE id = %s
                      AND is_active = 1
                    LIMIT 1
                    """,
                    (activity_machine_id,)
                )

                activity_machine = cursor.fetchone()

                if not activity_machine:
                    return _utf8_jsonify({
                        "success": False,
                        "error": (
                            "Selected machine is not active "
                            "or does not exist."
                        )
                    }), 400

                activity_merged["machine_id"] = (
                    activity_machine["id"]
                )
                activity_merged["machine_no"] = (
                    activity_machine.get("machine_no")
                )
                activity_merged["machine_name"] = (
                    activity_machine.get("machine_name")
                )
                activity_merged["machine_category"] = (
                    activity_machine.get(
                        "machine_category"
                    )
                )
                activity_merged["zone"] = (
                    activity_machine.get("zone")
                )

            # OEE_ACTIVITY_OPERATOR_RESOLVE_V6
            if "operator_master_id" in payload:
                try:
                    activity_operator_master_id = int(
                        payload.get("operator_master_id")
                        or 0
                    )
                except (TypeError, ValueError):
                    activity_operator_master_id = 0

                if activity_operator_master_id <= 0:
                    return _utf8_jsonify({
                        "success": False,
                        "error": "Valid operator is required."
                    }), 400

                cursor.execute(
                    """
                    SELECT
                        id,
                        employee_no,
                        operator_name
                    FROM oee_operator_master
                    WHERE id = %s
                      AND is_active = 1
                    LIMIT 1
                    """,
                    (activity_operator_master_id,)
                )

                activity_operator = cursor.fetchone()

                if not activity_operator:
                    return _utf8_jsonify({
                        "success": False,
                        "error": (
                            "Selected operator is not active "
                            "or does not exist."
                        )
                    }), 400

                activity_merged["operator_master_id"] = (
                    activity_operator["id"]
                )
                activity_merged["operator_employee_no"] = (
                    activity_operator.get("employee_no")
                )
                activity_merged["operator_name"] = (
                    activity_operator.get("operator_name")
                )

            def _activity_normalize_time(value):
                value = _oee_fmt_time_val(value)
                value = str(value or "").strip()

                parts = value.split(":")

                if len(parts) not in (2, 3):
                    raise ValueError(
                        "Time must be HH:MM or HH:MM:SS."
                    )

                try:
                    hour = int(parts[0])
                    minute = int(parts[1])
                    second = (
                        int(parts[2])
                        if len(parts) == 3
                        else 0
                    )
                except (TypeError, ValueError):
                    raise ValueError("Invalid time value.")

                if (
                    hour < 0
                    or hour > 23
                    or minute < 0
                    or minute > 59
                    or second < 0
                    or second > 59
                ):
                    raise ValueError("Invalid time value.")

                return "%02d:%02d:%02d" % (
                    hour,
                    minute,
                    second,
                )

            def _activity_seconds(value):
                normalized = _activity_normalize_time(
                    value
                )
                parts = normalized.split(":")
                return (
                    int(parts[0]) * 3600
                    + int(parts[1]) * 60
                    + int(parts[2])
                )

            try:
                activity_merged["start_time"] = (
                    _activity_normalize_time(
                        activity_merged.get(
                            "start_time"
                        )
                    )
                )

                activity_merged["end_time"] = (
                    _activity_normalize_time(
                        activity_merged.get(
                            "end_time"
                        )
                    )
                )
            except ValueError as time_error:
                return _utf8_jsonify({
                    "success": False,
                    "error": str(time_error)
                }), 400

            if activity_type == "MACHINE_LOSS":
                activity_merged["item_name"] = (
                    "Machine Loss"
                )
                activity_merged["process_name"] = (
                    "Machine Loss"
                )

            # Read the existing loss rows before any replacement.
            cursor.execute(
                """
                SELECT
                    loss_type_id,
                    loss_code_snapshot AS loss_code,
                    loss_name_snapshot AS loss_name,
                    loss_category_snapshot
                        AS loss_category,
                    loss_minutes
                FROM oee_entry_losses
                WHERE oee_entry_id = %s
                ORDER BY
                    CAST(
                        SUBSTRING(
                            loss_code_snapshot,
                            2
                        ) AS UNSIGNED
                    )
                """,
                (int(entry_id),)
            )

            old_activity_losses = (
                cursor.fetchall()
                or []
            )

            old_loss_map = {}

            for row in old_activity_losses:
                code = str(
                    row.get("loss_code")
                    or ""
                ).strip().upper()

                if not code:
                    continue

                try:
                    minutes = float(
                        row.get("loss_minutes")
                        or 0
                    )
                except (TypeError, ValueError):
                    minutes = 0.0

                old_loss_map[code] = minutes

            losses_were_supplied = (
                payload.get("losses")
                is not None
            )

            submitted_activity_losses = []

            if losses_were_supplied:
                raw_losses = payload.get("losses")

                if not isinstance(raw_losses, list):
                    return _utf8_jsonify({
                        "success": False,
                        "error": (
                            "Activity losses must be a list."
                        )
                    }), 400

                expected_codes = {
                    "A" + str(index)
                    for index in range(1, 28)
                }

                cursor.execute(
                    """
                    SELECT
                        id,
                        loss_code,
                        loss_name,
                        loss_category
                    FROM oee_loss_types
                    WHERE is_active = 1
                    """
                )

                loss_master = {}

                for master_row in (
                    cursor.fetchall()
                    or []
                ):
                    master_code = str(
                        master_row.get("loss_code")
                        or ""
                    ).strip().upper()

                    if master_code:
                        loss_master[
                            master_code
                        ] = master_row

                seen_codes = set()

                machine_loss_profile = None

                if activity_type == "MACHINE_LOSS":
                    try:
                        machine_loss_profile = (
                            get_oee_formula_profile(
                                str(
                                    activity_merged.get(
                                        "machine_no"
                                    )
                                    or ""
                                ).strip()
                            )
                        )
                    except Exception:
                        machine_loss_profile = {
                            "pr_loss_codes": set()
                        }

                for loss_row in raw_losses:
                    if not isinstance(
                        loss_row,
                        dict
                    ):
                        return _utf8_jsonify({
                            "success": False,
                            "error": (
                                "Invalid activity loss row."
                            )
                        }), 400

                    code = str(
                        loss_row.get("loss_code")
                        or ""
                    ).strip().upper()

                    if code not in expected_codes:
                        return _utf8_jsonify({
                            "success": False,
                            "error": (
                                "Invalid OEE loss code: "
                                + code
                            )
                        }), 400

                    if code in seen_codes:
                        return _utf8_jsonify({
                            "success": False,
                            "error": (
                                "Duplicate OEE loss code: "
                                + code
                            )
                        }), 400

                    seen_codes.add(code)

                    try:
                        minutes = float(
                            loss_row.get(
                                "loss_minutes"
                            )
                            or 0
                        )
                    except (
                        TypeError,
                        ValueError
                    ):
                        return _utf8_jsonify({
                            "success": False,
                            "error": (
                                code
                                + " loss minutes "
                                + "must be numeric."
                            )
                        }), 400

                    if minutes < 0:
                        return _utf8_jsonify({
                            "success": False,
                            "error": (
                                code
                                + " loss minutes cannot "
                                + "be negative."
                            )
                        }), 400

                    master_row = (
                        loss_master.get(code)
                        or {}
                    )

                    if activity_type == "MACHINE_LOSS":
                        pr_codes = set(
                            machine_loss_profile.get(
                                "pr_loss_codes"
                            )
                            or ()
                        )

                        category = (
                            "PR"
                            if code in pr_codes
                            else "AR"
                        )
                    else:
                        category = str(
                            master_row.get(
                                "loss_category"
                            )
                            or loss_row.get(
                                "loss_category"
                            )
                            or "AR"
                        ).strip().upper()

                    submitted_activity_losses.append({
                        "loss_type_id": (
                            master_row.get("id")
                            or loss_row.get(
                                "loss_type_id"
                            )
                        ),
                        "loss_code": code,
                        "loss_name": (
                            master_row.get(
                                "loss_name"
                            )
                            or loss_row.get(
                                "loss_name"
                            )
                            or code
                        ),
                        "loss_category": category,
                        "loss_minutes": minutes,
                    })

            else:
                submitted_activity_losses = [
                    {
                        "loss_type_id": (
                            row.get(
                                "loss_type_id"
                            )
                        ),
                        "loss_code": str(
                            row.get("loss_code")
                            or ""
                        ).strip().upper(),
                        "loss_name": (
                            row.get("loss_name")
                        ),
                        "loss_category": (
                            row.get(
                                "loss_category"
                            )
                        ),
                        "loss_minutes": float(
                            row.get(
                                "loss_minutes"
                            )
                            or 0
                        ),
                    }
                    for row in old_activity_losses
                ]

            new_loss_map = {
                str(
                    row.get("loss_code")
                    or ""
                ).strip().upper(): float(
                    row.get("loss_minutes")
                    or 0
                )
                for row in submitted_activity_losses
                if str(
                    row.get("loss_code")
                    or ""
                ).strip()
            }

            if (
                activity_type == "MACHINE_LOSS"
                and sum(
                    new_loss_map.values()
                ) <= 0
            ):
                return _utf8_jsonify({
                    "success": False,
                    "error": (
                        "Machine Loss must contain at "
                        "least one loss greater than zero."
                    )
                }), 400

            # OEE_MACHINE_LOSS_EXACT_TIME_V6
            if activity_type == "MACHINE_LOSS":
                def _machine_loss_seconds_v6(value):
                    parts = str(value or "").split(":")

                    if len(parts) != 3:
                        return None

                    try:
                        return (
                            int(parts[0]) * 3600
                            + int(parts[1]) * 60
                            + int(parts[2])
                        )
                    except (TypeError, ValueError):
                        return None

                ml_start_seconds = _machine_loss_seconds_v6(
                    activity_merged.get("start_time")
                )
                ml_end_seconds = _machine_loss_seconds_v6(
                    activity_merged.get("end_time")
                )

                if (
                    ml_start_seconds is None
                    or ml_end_seconds is None
                ):
                    return _utf8_jsonify({
                        "success": False,
                        "error": (
                            "Machine Loss requires valid "
                            "Start Time and End Time."
                        )
                    }), 400

                if ml_end_seconds >= ml_start_seconds:
                    ml_period_minutes = (
                        ml_end_seconds
                        - ml_start_seconds
                    ) / 60.0
                else:
                    ml_period_minutes = (
                        86400
                        - ml_start_seconds
                        + ml_end_seconds
                    ) / 60.0

                ml_total_loss = sum(
                    float(value or 0)
                    for value in new_loss_map.values()
                )

                if abs(
                    ml_period_minutes
                    - ml_total_loss
                ) >= 0.01:
                    return _utf8_jsonify({
                        "success": False,
                        "error": (
                            "Machine Loss time mismatch. "
                            "Start-End duration is "
                            + str(round(ml_period_minutes, 2))
                            + " minute(s), but A1-A27 total is "
                            + str(round(ml_total_loss, 2))
                            + " minute(s)."
                        )
                    }), 400

            # Update only activity-safe fields.
            activity_set = [
                field + " = %s"
                for field in activity_fields
            ]

            activity_params = [
                activity_merged.get(field)
                for field in activity_fields
            ]

            activity_set.append(
                "updated_at = NOW()"
            )
            activity_set.append(
                "updated_by = %s"
            )

            activity_params.append(user_id)
            activity_params.append(
                int(entry_id)
            )

            cursor.execute(
                (
                    "UPDATE oee_entries SET "
                    + ", ".join(activity_set)
                    + " WHERE id = %s"
                ),
                activity_params
            )

            # Replace activity loss rows only when the
            # edit form explicitly supplied losses.
            if losses_were_supplied:
                cursor.execute(
                    """
                    DELETE FROM oee_entry_losses
                    WHERE oee_entry_id = %s
                    """,
                    (int(entry_id),)
                )

                for loss_row in (
                    submitted_activity_losses
                ):
                    minutes = float(
                        loss_row.get(
                            "loss_minutes"
                        )
                        or 0
                    )

                    if minutes <= 0:
                        continue

                    cursor.execute(
                        """
                        INSERT INTO oee_entry_losses (
                            oee_entry_id,
                            loss_type_id,
                            loss_code_snapshot,
                            loss_name_snapshot,
                            loss_category_snapshot,
                            loss_minutes
                        )
                        VALUES (
                            %s, %s, %s,
                            %s, %s, %s
                        )
                        """,
                        (
                            int(entry_id),
                            loss_row.get(
                                "loss_type_id"
                            ),
                            loss_row.get(
                                "loss_code"
                            ),
                            loss_row.get(
                                "loss_name"
                            ),
                            loss_row.get(
                                "loss_category"
                            ),
                            minutes,
                        )
                    )

            # Tool Room and Development use their own
            # activity calculation, not Production OEE.
            if activity_type in (
                "TOOL_ROOM",
                "DEVELOPMENT",
            ):
                start_seconds = (
                    _activity_seconds(
                        activity_merged.get(
                            "start_time"
                        )
                    )
                )

                end_seconds = (
                    _activity_seconds(
                        activity_merged.get(
                            "end_time"
                        )
                    )
                )

                if end_seconds >= start_seconds:
                    planned_minutes = (
                        end_seconds
                        - start_seconds
                    ) / 60.0
                else:
                    planned_minutes = (
                        86400
                        - start_seconds
                        + end_seconds
                    ) / 60.0

                ar_loss_minutes = sum(
                    float(value or 0)
                    for value in (
                        new_loss_map.values()
                    )
                )

                utilization_minutes = max(
                    planned_minutes
                    - ar_loss_minutes,
                    0.0
                )

                ar_ratio = (
                    utilization_minutes
                    / planned_minutes
                    if planned_minutes > 0
                    else 0.0
                )

                cursor.execute(
                    """
                    UPDATE oee_entries
                    SET
                        planned_minutes = %s,
                        available_time_minutes = %s,
                        ar_loss_minutes = %s,
                        utilization_minutes = %s,
                        pr_loss_minutes = 0,
                        after_pr_minutes = %s,
                        total_loss_minutes = %s,
                        detailed_ar_ratio = %s,
                        detailed_pr_ratio = NULL,
                        detailed_qr_ratio = NULL,
                        detailed_oee_ratio = NULL,
                        updated_at = NOW(),
                        updated_by = %s
                    WHERE id = %s
                    """,
                    (
                        round(
                            planned_minutes,
                            2
                        ),
                        round(
                            planned_minutes,
                            2
                        ),
                        round(
                            ar_loss_minutes,
                            2
                        ),
                        round(
                            utilization_minutes,
                            2
                        ),
                        round(
                            utilization_minutes,
                            2
                        ),
                        round(
                            ar_loss_minutes,
                            2
                        ),
                        round(
                            ar_ratio,
                            8
                        ),
                        user_id,
                        int(entry_id),
                    )
                )

            def _activity_audit_value(
                field,
                value
            ):
                if value is None:
                    return ""

                if field in (
                    "start_time",
                    "end_time",
                ):
                    try:
                        return (
                            _activity_normalize_time(
                                value
                            )
                        )
                    except ValueError:
                        return str(value)

                return str(value)

            # Audit ordinary activity field changes.
            for field in activity_fields:
                old_value = (
                    _activity_audit_value(
                        field,
                        existing.get(field)
                    )
                )

                new_value = (
                    _activity_audit_value(
                        field,
                        activity_merged.get(
                            field
                        )
                    )
                )

                if old_value == new_value:
                    continue

                cursor.execute(
                    """
                    INSERT INTO oee_entry_audit_log
                        (
                            oee_entry_id,
                            action,
                            field_name,
                            old_value,
                            new_value,
                            changed_by,
                            changed_by_name,
                            changed_at
                        )
                    VALUES
                        (
                            %s,
                            'update',
                            %s,
                            %s,
                            %s,
                            %s,
                            %s,
                            NOW()
                        )
                    """,
                    (
                        int(entry_id),
                        field,
                        old_value,
                        new_value,
                        user_id,
                        user_name,
                    )
                )

            # Audit A1-A27 changes individually.
            if losses_were_supplied:
                all_loss_codes = sorted(
                    set(old_loss_map)
                    | set(new_loss_map),
                    key=lambda value: (
                        int(value[1:])
                        if (
                            value.startswith("A")
                            and value[1:].isdigit()
                        )
                        else 999
                    )
                )

                for code in all_loss_codes:
                    old_minutes = float(
                        old_loss_map.get(
                            code,
                            0
                        )
                        or 0
                    )

                    new_minutes = float(
                        new_loss_map.get(
                            code,
                            0
                        )
                        or 0
                    )

                    if (
                        abs(
                            old_minutes
                            - new_minutes
                        )
                        < 0.000001
                    ):
                        continue

                    cursor.execute(
                        """
                        INSERT INTO oee_entry_audit_log
                            (
                                oee_entry_id,
                                action,
                                field_name,
                                old_value,
                                new_value,
                                changed_by,
                                changed_by_name,
                                changed_at
                            )
                        VALUES
                            (
                                %s,
                                'update',
                                %s,
                                %s,
                                %s,
                                %s,
                                %s,
                                NOW()
                            )
                        """,
                        (
                            int(entry_id),
                            "loss_" + code,
                            str(
                                round(
                                    old_minutes,
                                    2
                                )
                            ),
                            str(
                                round(
                                    new_minutes,
                                    2
                                )
                            ),
                            user_id,
                            user_name,
                        )
                    )

            conn.commit()

            return _utf8_jsonify({
                "success": True,
                "entry_id": int(entry_id),
                "activity_type": activity_type,
                "activity_edit": True
            })

        # OEE_ACTIVITY_EDIT_BACKEND_V1_END
        EDITABLE_FIELDS = [
            "entry_date", "shift_name",
            "machine_id", "machine_no", "machine_name", "machine_category", "zone",
            # OEE_EDIT_OPERATOR_SYNC_V1
            # operator_master_id was sent by the form but missing
            # here, so the master id never changed while the name
            # and employee number did. The three then disagreed and
            # the next edit failed its identity check.
            "operator_user_id", "operator_master_id",
            "operator_name", "operator_employee_no",
            "job_card_no", "item_name", "process_name",
            "start_time", "end_time",
            "cycle_minutes", "cycle_seconds",
            "load_unload_minutes", "load_unload_seconds",
            "ok_qty", "rejected_qty", "hold_qty",
            "remarks"
        ]

        merged = dict(existing)
        for f in EDITABLE_FIELDS:
            if f in payload:
                merged[f] = payload[f]

        # Validate physical quantity changes before updating OEE or its audit.
        from decimal import Decimal
        import json as _reconcile_json

        def _jms_valid_whole(value):
            try:
                d = Decimal(str(
                    value if value is not None else 0
                ).strip())
            except (ValueError, TypeError, ArithmeticError):
                raise ValueError(
                    "Quantity must be a nonnegative whole number."
                )

            if (
                not d.is_finite()
                or d < 0
                or d != d.to_integral_value()
            ):
                raise ValueError(
                    "Quantity must be a nonnegative whole number."
                )

            return int(d)

        try:
            _old_ok = _jms_valid_whole(
                existing.get("ok_qty")
            )
            _new_ok = _jms_valid_whole(
                merged.get("ok_qty")
            )
            _old_rej = _jms_valid_whole(
                existing.get("rejected_qty")
            )
            _new_rej = _jms_valid_whole(
                merged.get("rejected_qty")
            )
            _old_hold = _jms_valid_whole(
                existing.get("hold_qty")
            )
            _new_hold = _jms_valid_whole(
                merged.get("hold_qty")
            )

        except ValueError as exc:
            conn.rollback()
            return _utf8_jsonify({
                "success": False,
                "error": str(exc)
            }), 400

        for field, quantity in (
            ("ok_qty", _new_ok), ("rejected_qty", _new_rej), ("hold_qty", _new_hold)
        ):
            if field in payload:
                merged[field] = quantity

        _reconciliation_status = "not_required"
        _reconciliation_exception_id = None
        _reconciliation_note = None
        _qty_result = None

        _old_jc = str(
            existing.get("job_card_no") or ""
        ).strip()
        _new_jc = str(
            merged.get("job_card_no") or ""
        ).strip()

        _old_proc = str(
            existing.get("process_name") or ""
        ).strip()
        _new_proc = str(
            merged.get("process_name") or ""
        ).strip()

        _production_change = (
            _old_ok != _new_ok
            or _old_rej != _new_rej
            or _old_hold != _new_hold
            or _old_jc != _new_jc
            or _old_proc != _new_proc
        )

        if _production_change:
            _pending_reason = None
            _item_id = int(
                existing.get("job_card_item_id") or 0
            )

            _same_identity = (
                _old_jc == _new_jc
                and _old_proc == _new_proc
                and existing.get("item_name") == merged.get("item_name")
            )

            if _item_id <= 0:
                _pending_reason = (
                    "Entry has no verified JC item linkage."
                )

            elif not _same_identity:
                _pending_reason = (
                    "JC or process identity changed; "
                    "movement remapping remains unresolved."
                )

            elif (
                _old_rej != _new_rej
                or _old_hold != _new_hold
            ):
                _pending_reason = (
                    "Rejection or rework quantity changed; "
                    "physical disposition requires reconciliation."
                )

            elif payload.get("combined_processes") is not None:
                _pending_reason = (
                    "Combined-process correction requires "
                    "route reconciliation."
                )

            elif _old_ok != _new_ok:
                try:
                    _qty_result = _oee_ledger_safe_delta_v1(cursor, existing, _new_ok)
                except ValueError as exc:
                    _pending_reason = str(exc)
                else:
                    _reconciliation_status = "reconciled"

            if _pending_reason and (
                (_old_ok, _old_rej, _old_hold) != (_new_ok, _new_rej, _new_hold)
            ):
                conn.rollback()
                return _utf8_jsonify({"success": False, "error": _pending_reason}), 409

            if _pending_reason:
                # Retain the existing discrepancy workflow for identity-only edits.
                _details = {
                    "old": {
                        "job_card_no": _old_jc,
                        "process_name": _old_proc,
                        "ok_qty": _old_ok,
                        "rejected_qty": _old_rej,
                        "hold_qty": _old_hold
                    },
                    "new": {
                        "job_card_no": _new_jc,
                        "process_name": _new_proc,
                        "ok_qty": _new_ok,
                        "rejected_qty": _new_rej,
                        "hold_qty": _new_hold
                    },
                    "physical_movements_modified": False,
                    "requires_reconciliation": True,
                    "combined_processes_requested": (
                        payload.get("combined_processes")
                    )
                }

                cursor.execute(
                    """
                    INSERT INTO oee_reconciliation_exceptions
                    (
                        oee_entry_id,
                        job_card_item_id,
                        job_card_no,
                        process_name,
                        old_ok_qty,
                        new_ok_qty,
                        reason,
                        details_json,
                        created_by_user_id,
                        created_by_name
                    )
                    VALUES
                    (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (
                        int(entry_id),
                        _item_id if _item_id > 0 else None,
                        _new_jc,
                        _new_proc,
                        _old_ok,
                        _new_ok,
                        str(_pending_reason)[:1000],
                        _reconcile_json.dumps(
                            _details, default=str
                        ),
                        user_id,
                        str(user_name or "")[:150]
                    )
                )

                _reconciliation_exception_id = int(
                    cursor.lastrowid
                )

                _reconciliation_status = (
                    "pending_reconciliation"
                )

                _reconciliation_note = str(
                    _pending_reason
                )[:1000]

        provided_losses = payload.get("losses")
        if provided_losses is None:
            cursor.execute(
                """
                SELECT loss_type_id,
                       loss_code_snapshot AS loss_code,
                       loss_name_snapshot AS loss_name,
                       loss_minutes
                FROM oee_entry_losses
                WHERE oee_entry_id = %s
                """,
                (int(entry_id),)
            )
            provided_losses = [
                {
                    "loss_type_id": r["loss_type_id"],
                    "loss_code": r["loss_code"],
                    "loss_name": r["loss_name"],
                    "loss_minutes": float(r["loss_minutes"] or 0.0)
                }
                for r in (cursor.fetchall() or [])
            ]

        machine_no_for_profile = str(merged.get("machine_no") or "").strip()
        try:
            formula_profile = get_oee_formula_profile(machine_no_for_profile)
        except Exception:
            formula_profile = {"pr_loss_codes": set(), "ar_loss_codes": set(), "target_deduct_code": "A1"}

        loss_map = {}
        for lo in provided_losses:
            code = str(lo.get("loss_code") or "").upper().strip()
            try:
                mins = float(lo.get("loss_minutes") or 0.0)
                if mins < 0:
                    mins = 0.0
            except (TypeError, ValueError):
                mins = 0.0
            if code:
                loss_map[code] = mins

        pr_loss_minutes = sum(loss_map.get(c, 0.0) for c in formula_profile.get("pr_loss_codes", []))
        ar_loss_minutes = sum(loss_map.get(c, 0.0) for c in formula_profile.get("ar_loss_codes", []))
        target_deduct_code = formula_profile.get("target_deduct_code") or "A1"
        target_deduct_min = loss_map.get(target_deduct_code, 0.0)

        def _int0(v):
            try:
                return int(v or 0)
            except (TypeError, ValueError):
                return 0

        calculated = calculate_confirmed_excel_fields(
            start_time=_oee_fmt_time_val(merged.get("start_time")) or "",
            end_time=_oee_fmt_time_val(merged.get("end_time")) or "",
            cycle_minutes=_int0(merged.get("cycle_minutes")),
            cycle_seconds=_int0(merged.get("cycle_seconds")),
            load_unload_minutes=_int0(merged.get("load_unload_minutes")),
            load_unload_seconds=_int0(merged.get("load_unload_seconds")),
            production_qty=_int0(merged.get("ok_qty")),
            rejection_qty=_int0(merged.get("rejected_qty")),
            rework_qty=_int0(merged.get("hold_qty")),
            ar_loss_minutes=ar_loss_minutes,
            pr_loss_minutes=pr_loss_minutes,
            target_deduction_minutes=target_deduct_min,
        )

        merged["planned_minutes"] = calculated.get("planned_minutes")
        merged["run_minutes"] = calculated.get("run_minutes")
        merged["total_loss_minutes"] = calculated.get("total_loss_minutes")
        merged["ideal_cycle_minutes"] = calculated.get("ideal_cycle_minutes")
        merged["target_qty"] = calculated.get("target_qty")
        merged["total_qty"] = calculated.get("total_qty")
        merged["plan_vs_actual"] = calculated.get("plan_vs_actual")
        merged["available_time_minutes"] = calculated.get("available_time_minutes")
        merged["ar_loss_minutes"] = calculated.get("ar_loss_minutes")
        merged["utilization_minutes"] = calculated.get("utilization_minutes")
        merged["pr_loss_minutes"] = calculated.get("pr_loss_minutes")
        merged["after_pr_minutes"] = calculated.get("after_pr_loss_minutes")
        merged["detailed_ar_ratio"] = calculated.get("ar_ratio")
        merged["detailed_pr_ratio"] = calculated.get("pr_ratio")
        merged["detailed_qr_ratio"] = calculated.get("qr_ratio")
        merged["detailed_oee_ratio"] = calculated.get("detailed_oee_ratio")

        derived_fields = [
            "planned_minutes", "run_minutes", "total_loss_minutes",
            "ideal_cycle_minutes", "target_qty", "total_qty", "plan_vs_actual",
            "available_time_minutes", "ar_loss_minutes", "utilization_minutes",
            "pr_loss_minutes", "after_pr_minutes",
            "detailed_ar_ratio", "detailed_pr_ratio", "detailed_qr_ratio",
            "detailed_oee_ratio"
        ]
        update_fields = EDITABLE_FIELDS + derived_fields

        set_clauses = [f"{f} = %s" for f in update_fields]
        params = [merged.get(f) for f in update_fields]
        set_clauses.append("updated_at = NOW()")
        set_clauses.append("updated_by = %s")
        params.append(user_id)
        params.append(int(entry_id))

        cursor.execute(
            f"UPDATE oee_entries SET {', '.join(set_clauses)} WHERE id = %s",
            params
        )

        if payload.get("losses") is not None:
            cursor.execute("DELETE FROM oee_entry_losses WHERE oee_entry_id = %s", (int(entry_id),))
            for lo in provided_losses:
                code = str(lo.get("loss_code") or "").upper().strip()
                if not code:
                    continue
                try:
                    mins = float(lo.get("loss_minutes") or 0.0)
                except (TypeError, ValueError):
                    mins = 0.0
                loss_category = "PR" if code in formula_profile.get("pr_loss_codes", []) else "AR"
                cursor.execute(
                    """
                    INSERT INTO oee_entry_losses (
                        oee_entry_id, loss_type_id, loss_code_snapshot,
                        loss_name_snapshot, loss_category_snapshot, loss_minutes
                    ) VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        int(entry_id),
                        lo.get("loss_type_id"),
                        code,
                        lo.get("loss_name") or code,
                        loss_category,
                        mins
                    )
                )

        for f in EDITABLE_FIELDS:
            old = existing.get(f)
            new = merged.get(f)
            old_s = "" if old is None else str(old)
            new_s = "" if new is None else str(new)
            if old_s != new_s:
                cursor.execute(
                    """
                    INSERT INTO oee_entry_audit_log
                        (oee_entry_id, action, field_name, old_value, new_value,
                         changed_by, changed_by_name, changed_at)
                    VALUES (%s, 'update', %s, %s, %s, %s, %s, NOW())
                    """,
                    (int(entry_id), f, old_s, new_s, user_id, user_name)
                )

        # OEE_SPAN_REFLOW_V1
        _spn_raw = payload.get("combined_processes")
        _spn_names = [str(x or "").strip() for x in _spn_raw if str(x or "").strip()] if isinstance(_spn_raw, list) else []
        if _spn_names:
            _spn_ok, _spn_err = _oee_span_reflow_v1(cursor, existing, merged, _spn_names)
            if not _spn_ok:
                conn.rollback()
                return _utf8_jsonify({"success": False, "error": _spn_err}), 409
        elif _spn_raw is not None:
            conn.rollback()
            return _utf8_jsonify({"success": False, "error": "Select at least one process."}), 409

        if not _qty_result:
            conn.commit()
        if _spn_names:
            from routes.dispatch_auto_approval import synchronize_after_process_completion
            synchronize_after_process_completion(conn, existing.get("job_card_no"))

        # Quantity edits publish their existing review records with the same
        # commit as OEE and WIP. Supervisory review remains post-save.
        _review_id = None
        _review_status = "not_required"
        _review_warning = None

        try:
            import json as _review_json

            _changes = {}

            for _field in EDITABLE_FIELDS:
                _before = existing.get(_field)
                _after = merged.get(_field)

                _before_text = (
                    "" if _before is None else str(_before)
                )
                _after_text = (
                    "" if _after is None else str(_after)
                )

                if _before_text != _after_text:
                    _changes[_field] = {
                        "before": _before_text,
                        "after": _after_text
                    }

            if _changes:
                _review_conn = None
                _review_cursor = cursor if _qty_result else None
                try:
                    if not _qty_result:
                        _review_conn = get_connection()
                        _review_conn.start_transaction()
                        _review_cursor = _review_conn.cursor(dictionary=True)

                    _reconciliation = {
                        "production_edit_already_applied": True,
                        "approval_required_to_apply": False,
                        "reconciliation_status": _reconciliation_status,
                        "reconciliation_exception_id": _reconciliation_exception_id,
                        "reconciliation_warning": _reconciliation_note,
                        "quantity_reconciliation": _qty_result
                    }

                    _review_cursor.execute(
                        """
                        INSERT INTO oee_applied_edit_reviews
                        (
                            oee_entry_id,
                            job_card_no,
                            process_name,
                            changes_json,
                            reconciliation_json,
                            review_status,
                            saved_by_user_id,
                            saved_by_name
                        )
                        VALUES
                        (
                            %s, %s, %s, %s, %s,
                            'pending_review', %s, %s
                        )
                        """,
                        (
                            int(entry_id),
                            str(merged.get("job_card_no") or ""),
                            str(merged.get("process_name") or ""),
                            _review_json.dumps(
                                _changes, default=str
                            ),
                            _review_json.dumps(
                                _reconciliation, default=str
                            ),
                            user_id,
                            user_name
                        )
                    )

                    _new_id = int(
                        _review_cursor.lastrowid
                    )

                    _review_cursor.execute(
                        """
                        INSERT INTO oee_applied_edit_review_events
                        (
                            review_id,
                            action,
                            previous_status,
                            new_status,
                            actor_user_id,
                            actor_name,
                            note,
                            details_json
                        )
                        VALUES
                        (
                            %s, 'saved', NULL,
                            'pending_review',
                            %s, %s, %s, %s
                        )
                        """,
                        (
                            _new_id,
                            user_id,
                            user_name,
                            "OEE correction already applied. "
                            "Supervisor review is post-save only.",
                            _review_json.dumps(
                                {
                                    "entry_id": int(entry_id),
                                    "changes": _changes
                                },
                                default=str
                            )
                        )
                    )

                    if _review_conn is not None:
                        _review_conn.commit()

                    _review_id = _new_id
                    _review_status = "pending_review"

                except Exception:
                    if _qty_result:
                        raise
                    if _review_conn is not None:
                        try:
                            _review_conn.rollback()
                        except Exception:
                            pass

                    _review_status = "notification_failed"
                    _review_warning = (
                        "OEE correction was applied, but "
                        "the review notification could not "
                        "be recorded."
                    )

                finally:
                    if _review_cursor is not None and _review_cursor is not cursor:
                        _review_cursor.close()
                    if _review_conn is not None:
                        _review_conn.close()

        except Exception:
            if _qty_result:
                raise
            _review_status = "notification_failed"
            _review_warning = (
                "OEE correction was applied, but "
                "review preparation failed."
            )

        if _qty_result:
            conn.commit()

        return _utf8_jsonify({
            "success": True,
            "entry_id": int(entry_id),
            "applied_review_id": _review_id,
            "applied_review_status": _review_status,
            "review_warning": _review_warning,
            "reconciliation_status": _reconciliation_status,
            "reconciliation_exception_id": _reconciliation_exception_id,
            "reconciliation_warning": _reconciliation_note,
            "message": (
                "Quantity updated successfully. Subsequent process balances remain valid."
                if _qty_result else "Entry updated. Metrics recomputed."
            )
        })
    except Exception as ex:
        try: conn.rollback()
        except Exception: pass
        return _utf8_jsonify({"success": False, "error": f"Update failed: {str(ex)}"}), 500
    finally:
        try: cursor.close()
        except Exception: pass
        try: conn.close()
        except Exception: pass


@oee_bp.route("/api/oee/entry/delete", methods=["POST"])
def oee_entry_delete():
    """Soft-delete an OEE entry. Supervisor/admin only. Reason required."""
    role = str(_sess().get("role") or "").strip().lower()
    user_id = _sess().get("user_id")
    user_name = _sess().get("full_name") or _sess().get("username") or ""

    if not _oee_entry_can_delete_for(role):
        return _utf8_jsonify({
            "success": False,
            "error": "Only supervisor or admin can delete OEE entries."
        }), 403

    payload = _body()
    entry_id = payload.get("entry_id")
    reason = str(payload.get("reason") or "").strip()

    if not entry_id:
        return _utf8_jsonify({"success": False, "error": "entry_id required."}), 400
    if not reason:
        return _utf8_jsonify({"success": False, "error": "reason required for deletion."}), 400

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT id, record_status FROM oee_entries WHERE id = %s LIMIT 1",
            (int(entry_id),)
        )
        row = cursor.fetchone()
        if not row:
            return _utf8_jsonify({"success": False, "error": "OEE entry not found."}), 404
        if str(row.get("record_status") or "").lower() != "active":
            return _utf8_jsonify({"success": False, "error": "OEE entry is already deleted."}), 410

        # OEE_DELETE_REVERSE_V1
        _rev_ok, _rev_err = _oee_reverse_movements_on_delete_v1(cursor, int(entry_id))
        if not _rev_ok:
            conn.rollback()
            return _utf8_jsonify({"success": False, "error": "Cannot delete: " + str(_rev_err)}), 409

        cursor.execute(
            """
            UPDATE oee_entries
            SET record_status = 'deleted',
                deleted_at = NOW(),
                deleted_by = %s
            WHERE id = %s
            """,
            (user_id, int(entry_id))
        )

        cursor.execute(
            """
            INSERT INTO oee_entry_audit_log
                (oee_entry_id, action, reason, changed_by, changed_by_name, changed_at)
            VALUES (%s, 'delete', %s, %s, %s, NOW())
            """,
            (int(entry_id), reason, user_id, user_name)
        )

        conn.commit()
        return _utf8_jsonify({"success": True, "entry_id": int(entry_id)})
    except Exception as ex:
        try: conn.rollback()
        except Exception: pass
        return _utf8_jsonify({"success": False, "error": f"Delete failed: {str(ex)}"}), 500
    finally:
        try: cursor.close()
        except Exception: pass
        try: conn.close()
        except Exception: pass

# OEE_ENTRY_AUDIT_READ_V1_START
@oee_bp.route("/api/oee/entry-audit", methods=["GET"])
def oee_entry_audit_read_v1():
    """
    Read-only change log for OEE entries.

    Supervisor / admin only, same gate as delete.

    Query params:
      entry_id   one entry's history
      date_from  YYYY-MM-DD on changed_at
      date_to    YYYY-MM-DD on changed_at
      action     'update' or 'delete'
      limit      default 200, max 1000
    """
    role = str(_sess().get("role") or "").strip().lower()

    if not _oee_entry_can_view_audit_for(role):
        return _utf8_jsonify({
            "success": False,
            "error": "Only admin can view the change log."
        }), 403

    entry_id = _args().get("entry_id")
    date_from = str(_args().get("date_from") or "").strip()
    date_to = str(_args().get("date_to") or "").strip()
    action = str(_args().get("action") or "").strip().lower()

    try:
        limit = int(_args().get("limit") or 200)
    except (TypeError, ValueError):
        limit = 200

    limit = max(1, min(limit, 1000))

    where = []
    params = []

    if entry_id:
        try:
            where.append("l.oee_entry_id = %s")
            params.append(int(entry_id))
        except (TypeError, ValueError):
            return _utf8_jsonify({
                "success": False,
                "error": "entry_id must be a number."
            }), 400

    if date_from:
        where.append("DATE(l.changed_at) >= %s")
        params.append(date_from)

    if date_to:
        where.append("DATE(l.changed_at) <= %s")
        params.append(date_to)

    if action in ("update", "delete"):
        where.append("l.action = %s")
        params.append(action)

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute(
            f"""
            SELECT
                l.id,
                l.oee_entry_id,
                l.action,
                l.field_name,
                l.old_value,
                l.new_value,
                l.reason,
                l.changed_by,
                l.changed_by_name,
                l.changed_at,
                e.job_card_no,
                e.item_name,
                e.process_name,
                e.machine_no,
                e.entry_date,
                e.shift_name,
                e.operator_name,
                e.record_status
            FROM oee_entry_audit_log l
            LEFT JOIN oee_entries e
                   ON e.id = l.oee_entry_id
            {where_sql}
            ORDER BY l.id DESC
            LIMIT {limit}
            """,
            tuple(params)
        )

        rows = cursor.fetchall() or []

        for r in rows:
            if r.get("changed_at") is not None:
                r["changed_at"] = str(r["changed_at"])
            if r.get("entry_date") is not None:
                r["entry_date"] = str(r["entry_date"])

        return _utf8_jsonify({
            "success": True,
            "count": len(rows),
            "rows": rows
        })

    except Exception as ex:
        return _utf8_jsonify({
            "success": False,
            "error": f"Change log read failed: {str(ex)}"
        }), 500

    finally:
        try: cursor.close()
        except Exception: pass
        try: conn.close()
        except Exception: pass
# OEE_ENTRY_AUDIT_READ_V1_END


# AUTO_OEE_ENTRY_CRUD_V1_END


# ============================================================
# OEE_LOSS_SETTLEMENT_V1
# User 40 (darshil) settles a shift's unaccounted minutes into
# the 27 loss codes. Separate layer: never alters oee_entries or
# OEE. Data lives in oee_loss_settlements.
# ============================================================
_OEE_SETTLE_USER_IDS = {40}
_OEE_SHIFT_CAPACITY_MIN = 660


def _oee_settle_guard():
    try:
        uid = int(session.get("user_id") or 0)
    except (TypeError, ValueError):
        uid = 0
    role = str(session.get("role") or "").strip().lower()
    return uid in _OEE_SETTLE_USER_IDS or role == "admin"


def _oee_settle_ensure_table(cursor):
    cursor.execute(
        "CREATE TABLE IF NOT EXISTS oee_loss_settlements ("
        "id BIGINT AUTO_INCREMENT PRIMARY KEY, "
        "entry_date DATE NOT NULL, "
        "shift_name VARCHAR(40) NOT NULL, "
        "machine_id INT NOT NULL, "
        "machine_no VARCHAR(50) NULL, "
        "operator_master_id INT NULL, "
        "oee_entry_id BIGINT NULL, "
        "loss_code VARCHAR(10) NOT NULL, "
        "loss_name VARCHAR(255) NULL, "
        "loss_category VARCHAR(10) NULL, "
        "loss_minutes INT NOT NULL DEFAULT 0, "
        "note VARCHAR(500) NULL, "
        "settled_by INT NOT NULL, "
        "settled_by_name VARCHAR(190) NULL, "
        "settled_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, "
        "INDEX idx_dsm (entry_date, shift_name, machine_id), "
        "INDEX idx_op (operator_master_id), "
        "INDEX idx_entry (oee_entry_id)"
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
    )


@oee_bp.route("/api/oee/settlement/context", methods=["GET"])
def oee_settlement_context():
    if not _oee_settle_guard():
        return _utf8_jsonify({"success": False, "error": "Loss settlement is restricted."}), 403
    entry_date = (request.args.get("entry_date") or "").strip()
    shift = (request.args.get("shift") or "").strip()
    if not entry_date or not shift:
        return _utf8_jsonify({"success": False, "error": "entry_date and shift are required."}), 400
    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        _oee_settle_ensure_table(cursor)
        cursor.execute(
            "SELECT machine_id, "
            "MAX(machine_no) AS machine_no, MAX(machine_name) AS machine_name, "
            "SUM(COALESCE(utilization_minutes,0)) AS util, "
            "SUM(COALESCE(ar_loss_minutes,0)) AS ar, "
            "SUM(COALESCE(pr_loss_minutes,0)) AS pr, "
            "COUNT(*) AS entries "
            "FROM oee_entries "
            "WHERE entry_date=%s AND TRIM(shift_name)=TRIM(%s) "
            "AND activity_type IS NULL AND COALESCE(record_status,'active')='active' "
            "GROUP BY machine_id ORDER BY MAX(machine_no)",
            (entry_date, shift),
        )
        rows = cursor.fetchall() or []

        cursor.execute(
            "SELECT machine_id, COALESCE(SUM(loss_minutes),0) AS settled "
            "FROM oee_loss_settlements WHERE entry_date=%s AND TRIM(shift_name)=TRIM(%s) "
            "GROUP BY machine_id",
            (entry_date, shift),
        )
        settled_map = {r["machine_id"]: int(r["settled"] or 0) for r in (cursor.fetchall() or [])}

        cursor.execute(
            "SELECT DISTINCT machine_id, operator_master_id, operator_name "
            "FROM oee_entries WHERE entry_date=%s AND TRIM(shift_name)=TRIM(%s) "
            "AND activity_type IS NULL AND COALESCE(record_status,'active')='active'",
            (entry_date, shift),
        )
        ops_map = {}
        for r in cursor.fetchall() or []:
            ops_map.setdefault(r["machine_id"], []).append(
                {"operator_master_id": r["operator_master_id"], "operator_name": r["operator_name"]}
            )

        cap = _OEE_SHIFT_CAPACITY_MIN
        machines = []
        for r in rows:
            mid = r["machine_id"]
            util = int(round(float(r["util"] or 0)))
            rec = int(round(float(r["ar"] or 0) + float(r["pr"] or 0)))
            settled = int(settled_map.get(mid, 0))
            unacc = cap - util - rec - settled
            if unacc < 0:
                unacc = 0
            machines.append({
                "machine_id": mid,
                "machine_no": r["machine_no"],
                "machine_name": r["machine_name"],
                "entries": int(r["entries"] or 0),
                "capacity": cap,
                "utilized": util,
                "recorded_loss": rec,
                "settled": settled,
                "unaccounted": unacc,
                "operators": ops_map.get(mid, []),
            })

        cursor.execute(
            "SELECT loss_code, loss_name, loss_category FROM oee_loss_types "
            "WHERE is_active=1 ORDER BY display_order"
        )
        loss_types = cursor.fetchall() or []

        return _utf8_jsonify({
            "success": True,
            "entry_date": entry_date,
            "shift": shift,
            "capacity": cap,
            "machines": machines,
            "loss_types": loss_types,
        })
    finally:
        cursor.close()
        conn.close()



@oee_bp.route("/api/oee/settlement/save", methods=["POST"])
def oee_settlement_save():
    # OEE_LOSS_SETTLEMENT_V1
    if not _oee_settle_guard():
        return _utf8_jsonify({"success": False, "error": "Loss settlement is restricted."}), 403
    data = request.get_json(silent=True) or {}
    entry_date = str(data.get("entry_date") or "").strip()
    shift = str(data.get("shift") or "").strip()
    try:
        machine_id = int(data.get("machine_id") or 0)
    except (TypeError, ValueError):
        machine_id = 0
    if not entry_date or not shift or machine_id <= 0:
        return _utf8_jsonify({"success": False, "error": "entry_date, shift and machine_id are required."}), 400

    try:
        operator_master_id = int(data.get("operator_master_id")) if data.get("operator_master_id") else None
    except (TypeError, ValueError):
        operator_master_id = None
    try:
        oee_entry_id = int(data.get("oee_entry_id")) if data.get("oee_entry_id") else None
    except (TypeError, ValueError):
        oee_entry_id = None
    note = str(data.get("note") or "").strip()[:500]

    raw = data.get("allocations") or []
    allocations = []
    for a in raw:
        code = str((a or {}).get("loss_code") or "").strip().upper()
        try:
            mins = int(round(float((a or {}).get("minutes") or 0)))
        except (TypeError, ValueError):
            mins = 0
        if code and mins > 0:
            allocations.append((code, mins))

    conn = get_connection()
    conn.start_transaction()
    cursor = conn.cursor(dictionary=True)
    try:
        _oee_settle_ensure_table(cursor)

        cursor.execute(
            "SELECT MAX(machine_no) AS machine_no, "
            "SUM(COALESCE(utilization_minutes,0)) AS util, "
            "SUM(COALESCE(ar_loss_minutes,0)) AS ar, "
            "SUM(COALESCE(pr_loss_minutes,0)) AS pr "
            "FROM oee_entries WHERE entry_date=%s AND TRIM(shift_name)=TRIM(%s) AND machine_id=%s "
            "AND activity_type IS NULL AND COALESCE(record_status,'active')='active'",
            (entry_date, shift, machine_id),
        )
        agg = cursor.fetchone() or {}
        if agg.get("machine_no") is None:
            conn.rollback()
            return _utf8_jsonify({"success": False, "error": "No entries for this machine, shift and date."}), 404
        util = int(round(float(agg.get("util") or 0)))
        rec = int(round(float(agg.get("ar") or 0) + float(agg.get("pr") or 0)))
        machine_no = agg.get("machine_no")
        unaccounted = _OEE_SHIFT_CAPACITY_MIN - util - rec
        if unaccounted < 0:
            unaccounted = 0

        total = sum(m for _, m in allocations)
        if total > unaccounted:
            conn.rollback()
            return _utf8_jsonify({"success": False, "error": "Assigned %d min exceeds the unaccounted %d min." % (total, unaccounted)}), 400

        cursor.execute(
            "SELECT loss_code, loss_name, loss_category FROM oee_loss_types WHERE is_active=1"
        )
        meta = {}
        for r in cursor.fetchall() or []:
            meta[str(r["loss_code"]).upper()] = (r["loss_name"], r["loss_category"])

        bad = [c for c, _ in allocations if c not in meta]
        if bad:
            conn.rollback()
            return _utf8_jsonify({"success": False, "error": "Unknown loss code(s): " + ", ".join(bad)}), 400

        cursor.execute(
            "DELETE FROM oee_loss_settlements WHERE entry_date=%s AND TRIM(shift_name)=TRIM(%s) AND machine_id=%s",
            (entry_date, shift, machine_id),
        )

        uid = int(session.get("user_id") or 0)
        uname = session.get("full_name") or session.get("username") or ("user %d" % uid)
        for code, mins in allocations:
            nm, cat = meta[code]
            cursor.execute(
                "INSERT INTO oee_loss_settlements "
                "(entry_date, shift_name, machine_id, machine_no, operator_master_id, oee_entry_id, "
                "loss_code, loss_name, loss_category, loss_minutes, note, settled_by, settled_by_name) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (entry_date, shift, machine_id, machine_no, operator_master_id, oee_entry_id,
                 code, nm, cat, mins, note or None, uid, uname),
            )
        conn.commit()
        return _utf8_jsonify({"success": True, "machine_id": machine_id, "settled_total": total,
                              "unaccounted_now": unaccounted - total})
    except Exception as exc:
        try: conn.rollback()
        except Exception: pass
        return _utf8_jsonify({"success": False, "error": str(exc)}), 500
    finally:
        cursor.close()
        conn.close()


_OEE_SETTLE_PAGE_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Loss Settlement - NMTG</title>
<style>
  :root{--bg:#eef2f7;--card:#fff;--ink:#16202e;--soft:#5c6778;--line:#d7dee8;--brand:#1d4ed8;--teal:#0e8c7d;--amber:#b45309;--danger:#c0392b;--field:#f8fafc}
  *{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 "Segoe UI",system-ui,sans-serif}
  .wrap{max-width:1120px;margin:0 auto;padding:22px 18px 60px}
  h1{font-size:1.5rem;margin:0 0 4px}.sub{color:var(--soft);margin:0 0 20px}
  .bar{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-end;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin-bottom:18px}
  .fld{display:flex;flex-direction:column;gap:5px}.fld label{font-size:.72rem;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:var(--soft)}
  input,select{font:inherit;color:var(--ink);background:var(--field);border:1.5px solid var(--line);border-radius:8px;padding:.5rem .7rem}
  input:focus,select:focus{outline:none;border-color:var(--brand)}
  .btn{font:inherit;font-weight:600;border:0;border-radius:8px;padding:.56rem 1.1rem;cursor:pointer}
  .btn.primary{background:var(--brand);color:#fff}.btn.ghost{background:var(--field);color:var(--ink);border:1px solid var(--line)}
  .btn.teal{background:var(--teal);color:#fff}.btn:disabled{opacity:.5;cursor:not-allowed}
  table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
  th,td{padding:10px 12px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}
  th{font-size:.72rem;text-transform:uppercase;letter-spacing:.03em;color:var(--soft);background:#f8fafc}
  td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
  .pill{display:inline-block;padding:2px 9px;border-radius:999px;font-weight:700;font-size:.8rem}
  .pill.z{background:#dcfce7;color:#166534}.pill.w{background:#fef3c7;color:#92400e}
  .muted{color:var(--soft)}
  .ov{position:fixed;inset:0;background:rgba(15,23,42,.5);display:none;align-items:stretch;justify-content:flex-end;z-index:50}
  .ov.open{display:flex}
  .drawer{width:min(560px,100%);height:100%;background:var(--card);overflow:auto;box-shadow:-10px 0 40px -20px rgba(0,0,0,.5)}
  .dh{position:sticky;top:0;background:var(--card);border-bottom:1px solid var(--line);padding:16px 18px;display:flex;justify-content:space-between;align-items:flex-start;gap:12px}
  .dh h2{margin:0;font-size:1.15rem}.x{border:0;background:var(--field);border-radius:8px;width:34px;height:34px;cursor:pointer;font-size:1.1rem}
  .db{padding:16px 18px}
  .cap{display:flex;gap:4px;height:14px;border-radius:7px;overflow:hidden;margin:6px 0 4px;background:#eef1f6}
  .cap i{display:block;height:100%}.cap .u{background:var(--teal)}.cap .r{background:#6c9a82}.cap .un{background:var(--amber)}
  .caplbl{display:flex;gap:14px;font-size:.78rem;color:var(--soft);margin-bottom:14px;flex-wrap:wrap}
  .caplbl b{color:var(--ink)}
  .remain{position:sticky;top:64px;background:#f8fafc;border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin-bottom:14px;display:flex;justify-content:space-between;font-weight:700}
  .remain.bad{border-color:var(--danger);color:var(--danger)}
  .grp{font-size:.72rem;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--soft);margin:14px 0 6px}
  .lrow{display:flex;align-items:center;gap:10px;padding:6px 0;border-bottom:1px solid #eef1f6}
  .lrow .code{font-weight:700;width:38px;flex:none}
  .lrow .nm{flex:1;min-width:0;font-size:.86rem;color:var(--soft);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .lrow input{width:78px;text-align:right}
  .tag{font-size:.75rem;padding:1px 7px;border-radius:5px;font-weight:700}
  .tag.AR{background:#e0ecff;color:#1e40af}.tag.PR{background:#fde8e8;color:#991b1b}
  .msg{padding:10px 12px;border-radius:8px;margin:12px 0;font-size:.88rem;display:none}
  .msg.err{background:#fde8e8;color:#991b1b;display:block}.msg.ok{background:#dcfce7;color:#166534;display:block}
  .empty{padding:30px;text-align:center;color:var(--soft)}
</style></head>
<body><div class="wrap">
  <h1>Loss Settlement</h1>
  <p class="sub">Assign a shift's unaccounted minutes to loss categories. OEE is not changed.</p>
  <div class="bar">
    <div class="fld"><label>Date</label><input type="date" id="f-date"></div>
    <div class="fld"><label>Shift</label><select id="f-shift"><option>Shift 1</option><option>Shift 2</option></select></div>
    <button class="btn primary" id="f-load">Load</button>
    <span class="muted" id="f-info" style="margin-left:auto"></span>
  </div>
  <div id="list"></div>
</div>

<div class="ov" id="ov"><div class="drawer">
  <div class="dh"><div><h2 id="d-title">Settle</h2><div class="muted" id="d-sub"></div></div><button class="x" id="d-close">&times;</button></div>
  <div class="db">
    <div class="cap" id="d-cap"></div>
    <div class="caplbl" id="d-caplbl"></div>
    <div class="fld" style="margin-bottom:12px"><label>Attribute to operator (optional)</label><select id="d-op"></select></div>
    <div class="fld" style="margin-bottom:12px"><label>Note (optional)</label><input type="text" id="d-note" placeholder="reason / remark"></div>
    <div class="remain" id="d-remain"></div>
    <div class="msg" id="d-msg"></div>
    <div id="d-codes"></div>
    <div style="display:flex;gap:10px;margin-top:18px">
      <button class="btn teal" id="d-save">Save settlement</button>
      <button class="btn ghost" id="d-clear">Clear all</button>
    </div>
  </div>
</div></div>

<script>
var API="/api/oee/settlement";
var ctx=null, cur=null, lossTypes=[];
function $(id){return document.getElementById(id);}
function pad(n){return String(n).padStart(2,"0");}
function hm(m){m=Math.max(0,Math.round(m||0));return Math.floor(m/60)+"h "+pad(m%60)+"m";}
(function(){var d=new Date();$("f-date").value=d.getFullYear()+"-"+pad(d.getMonth()+1)+"-"+pad(d.getDate());})();

$("f-load").onclick=load;
function load(){
  var date=$("f-date").value, shift=$("f-shift").value;
  $("list").innerHTML='<div class="empty">Loading...</div>';
  fetch(API+"/context?entry_date="+date+"&shift="+encodeURIComponent(shift))
    .then(function(r){return r.json();})
    .then(function(j){
      if(!j.success){$("list").innerHTML='<div class="empty">'+(j.error||"Error")+'</div>';return;}
      ctx=j; lossTypes=j.loss_types||[];
      $("f-info").textContent=j.machines.length+" machines - shift capacity "+j.capacity+" min";
      renderList();
    }).catch(function(){$("list").innerHTML='<div class="empty">Request failed.</div>';});
}
function renderList(){
  if(!ctx.machines.length){$("list").innerHTML='<div class="empty">No OEE entries for this date and shift.</div>';return;}
  var h='<table><thead><tr><th>Machine</th><th class="num">Entries</th><th class="num">Utilized</th><th class="num">Recorded Loss</th><th class="num">Settled</th><th class="num">Unaccounted</th><th></th></tr></thead><tbody>';
  ctx.machines.forEach(function(m,i){
    var pill=m.unaccounted<=0?'<span class="pill z">'+hm(m.unaccounted)+'</span>':'<span class="pill w">'+hm(m.unaccounted)+'</span>';
    h+='<tr><td><b>'+esc(m.machine_no)+'</b> <span class="muted">'+esc(m.machine_name||"")+'</span></td>'
      +'<td class="num">'+m.entries+'</td><td class="num">'+hm(m.utilized)+'</td><td class="num">'+hm(m.recorded_loss)+'</td>'
      +'<td class="num">'+hm(m.settled)+'</td><td class="num">'+pill+'</td>'
      +'<td class="num"><button class="btn ghost" data-i="'+i+'">Settle</button></td></tr>';
  });
  h+='</tbody></table>';
  $("list").innerHTML=h;
  $("list").querySelectorAll("button[data-i]").forEach(function(b){b.onclick=function(){openSettle(ctx.machines[+this.getAttribute("data-i")]);};});
}
function esc(s){s=String(s==null?"":s);return s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");}

function openSettle(m){
  cur=m;
  $("d-title").textContent="Settle - "+m.machine_no;
  $("d-sub").textContent=ctx.entry_date+" - "+ctx.shift+" - "+(m.machine_name||"");
  var cap=m.capacity, u=m.utilized, r=m.recorded_loss, un=m.unaccounted;
  $("d-cap").innerHTML='<i class="u" style="width:'+(u/cap*100)+'%"></i><i class="r" style="width:'+(r/cap*100)+'%"></i><i class="un" style="width:'+(un/cap*100)+'%"></i>';
  $("d-caplbl").innerHTML='<span>Utilized <b>'+hm(u)+'</b></span><span>Recorded <b>'+hm(r)+'</b></span><span>Unaccounted <b>'+hm(un)+'</b></span><span>Capacity <b>'+hm(cap)+'</b></span>';
  var ops='<option value="">Whole machine (unassigned)</option>';
  (m.operators||[]).forEach(function(o){ if(o.operator_master_id) ops+='<option value="'+o.operator_master_id+'">'+esc(o.operator_name||("#"+o.operator_master_id))+'</option>';});
  $("d-op").innerHTML=ops;
  $("d-note").value=""; $("d-msg").className="msg"; $("d-msg").textContent="";
  var ar=lossTypes.filter(function(l){return (l.loss_category||"").toUpperCase()!=="PR";});
  var pr=lossTypes.filter(function(l){return (l.loss_category||"").toUpperCase()==="PR";});
  var h='';
  function rows(list){var s='';list.forEach(function(l){s+='<div class="lrow"><span class="code">'+esc(l.loss_code)+'</span><span class="tag '+((l.loss_category||"AR").toUpperCase())+'">'+((l.loss_category||"AR").toUpperCase())+'</span><span class="nm" title="'+esc(l.loss_name)+'">'+esc(l.loss_name)+'</span><input type="number" min="0" step="1" value="0" data-code="'+esc(l.loss_code)+'"></div>';});return s;}
  h+='<div class="grp">Availability losses (AR)</div>'+rows(ar);
  h+='<div class="grp">Performance losses (PR)</div>'+rows(pr);
  $("d-codes").innerHTML=h;
  $("d-codes").querySelectorAll("input").forEach(function(inp){inp.oninput=recalc;});
  recalc();
  $("ov").classList.add("open");
}
function recalc(){
  var sum=0;
  $("d-codes").querySelectorAll("input").forEach(function(inp){var v=parseInt(inp.value||"0",10);if(isNaN(v)||v<0)v=0;sum+=v;});
  var un=cur.unaccounted, rem=un-sum;
  var el=$("d-remain");
  el.className="remain"+(rem<0?" bad":"");
  el.innerHTML='<span>Assigned '+sum+' / '+un+' min</span><span>Remaining '+rem+' min</span>';
  $("d-save").disabled=(sum<=0||rem<0);
}
$("d-clear").onclick=function(){$("d-codes").querySelectorAll("input").forEach(function(i){i.value="0";});recalc();};
$("d-close").onclick=function(){$("ov").classList.remove("open");};
$("ov").onclick=function(e){if(e.target===$("ov"))$("ov").classList.remove("open");};
$("d-save").onclick=function(){
  var allocs=[];
  $("d-codes").querySelectorAll("input").forEach(function(inp){var v=parseInt(inp.value||"0",10);if(v>0)allocs.push({loss_code:inp.getAttribute("data-code"),minutes:v});});
  if(!allocs.length)return;
  $("d-save").disabled=true;
  fetch(API+"/save",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({
    entry_date:ctx.entry_date,shift:ctx.shift,machine_id:cur.machine_id,
    operator_master_id:$("d-op").value||null,note:$("d-note").value,allocations:allocs
  })}).then(function(r){return r.json();}).then(function(j){
    var msg=$("d-msg");
    if(!j.success){msg.className="msg err";msg.textContent=j.error||"Save failed";$("d-save").disabled=false;return;}
    msg.className="msg ok";msg.textContent="Saved. "+j.settled_total+" min settled, "+j.unaccounted_now+" min still unaccounted.";
    load();
    setTimeout(function(){$("ov").classList.remove("open");},900);
  }).catch(function(){$("d-msg").className="msg err";$("d-msg").textContent="Request failed.";$("d-save").disabled=false;});
};
load();
</script>
</body></html>"""


@oee_bp.route("/oee-loss-settlement", methods=["GET"])
def oee_loss_settlement_page():
    if not _oee_settle_guard():
        return Response("<h3 style='font-family:sans-serif;padding:40px'>Access restricted.</h3>",
                        content_type="text/html; charset=utf-8"), 403
    return render_template("oee_loss_settlement.html")



# ============================================================
# OEE_DELETE_REVERSE_V1
# Deleting an OEE entry returns its moved quantity to the
# traceability ledger, so the freed pieces can be re-run.
# Self-contained: no dependency on edit/relink helpers.
# ============================================================
def _oee_reverse_movements_on_delete_v1(cursor, entry_id):
    cursor.execute(
        "SELECT id, job_card_item_id, job_card_no, from_process, to_process, "
        "COALESCE(qty_moved,0) AS qm, COALESCE(qty_rejected,0) AS qr, "
        "COALESCE(qty_hold,0) AS qh "
        "FROM job_card_qty_movements "
        "WHERE UPPER(TRIM(source_type))='OEE' AND source_id=%s ORDER BY id DESC",
        (int(entry_id),),
    )
    moves = cursor.fetchall() or []
    if not moves:
        return True, None

    def _stage(item_id, proc):
        cursor.execute(
            "SELECT id, COALESCE(qty_available,0) AS a, COALESCE(qty_hold,0) AS h, "
            "COALESCE(qty_rejected,0) AS r, COALESCE(qty_moved_out,0) AS m "
            "FROM job_card_stage_qty WHERE job_card_item_id=%s "
            "AND LOWER(TRIM(process_name))=LOWER(TRIM(%s)) LIMIT 1 FOR UPDATE",
            (item_id, proc),
        )
        return cursor.fetchone()

    # Safety: every movement must be cleanly reversible, else refuse.
    for mv in moves:
        item_id = int(mv["job_card_item_id"] or 0)
        to = (mv["to_process"] or "").strip()
        ok = int(mv["qm"] or 0)
        if item_id <= 0:
            continue
        if to and ok > 0:
            tgt = _stage(item_id, to)
            if not tgt:
                return False, "destination stage row missing for " + to
            if (int(tgt["m"]) > 0 or int(tgt["r"]) > 0 or int(tgt["h"]) > 0
                    or int(tgt["a"]) < ok):
                return False, "quantity has already moved past " + to + "; reverse it in Traceability first"

    touched = set()
    for mv in moves:
        item_id = int(mv["job_card_item_id"] or 0)
        frm = (mv["from_process"] or "").strip()
        to = (mv["to_process"] or "").strip()
        ok = int(mv["qm"] or 0)
        rej = int(mv["qr"] or 0)
        hold = int(mv["qh"] or 0)
        total = ok + rej + hold
        if item_id <= 0 or not frm:
            cursor.execute("DELETE FROM job_card_qty_movements WHERE id=%s", (mv["id"],))
            continue
        if to and ok > 0:
            tgt = _stage(item_id, to)
            if tgt:
                cursor.execute(
                    "UPDATE job_card_stage_qty SET qty_available=GREATEST(qty_available-%s,0), "
                    "updated_at=NOW() WHERE id=%s",
                    (ok, tgt["id"]),
                )
        src = _stage(item_id, frm)
        if src:
            cursor.execute(
                "UPDATE job_card_stage_qty SET qty_available=qty_available+%s, "
                "qty_moved_out=GREATEST(qty_moved_out-%s,0), "
                "qty_hold=GREATEST(qty_hold-%s,0), "
                "qty_rejected=GREATEST(qty_rejected-%s,0), updated_at=NOW() WHERE id=%s",
                (total, ok, hold, rej, src["id"]),
            )
        cursor.execute("DELETE FROM job_card_qty_movements WHERE id=%s", (mv["id"],))
        touched.add(item_id)

    for item_id in touched:
        cursor.execute(
            "SELECT process_name FROM job_card_stage_qty WHERE job_card_item_id=%s "
            "AND COALESCE(qty_available,0) > 0 ORDER BY id LIMIT 1",
            (item_id,),
        )
        w = cursor.fetchone()
        if w and w.get("process_name"):
            cursor.execute(
                "UPDATE job_card_items SET wip_status=%s WHERE id=%s",
                (w["process_name"], item_id),
            )
    return True, None


# COMBINED_EDIT_REFLOW_V1
# Edit an entry's combined span with full ledger re-flow. The entry's
# own process stays the anchor; this reverses the entry's current
# movement, reopens the old span, validates and closes the new span,
# moves the quantity to the stage after the new span, and rebuilds
# oee_run_processes. The re-apply is the inverse of the reverse helper.
def _oee_cre_key(v):
    return " ".join(str(v or "").strip().lower().split())


def _oee_combined_edit_reflow_v1(cursor, existing, new_names):
    entry_id = int(existing["id"])
    item_id = int(existing.get("job_card_item_id") or 0)
    jc = str(existing.get("job_card_no") or "").strip()
    anchor = str(existing.get("process_name") or "").strip()
    ok = int(existing.get("ok_qty") or 0)
    rej = int(existing.get("rejected_qty") or 0)
    hold = int(existing.get("hold_qty") or 0)
    total = ok + rej + hold

    if item_id <= 0:
        return False, "This entry has no job card item link."
    if not new_names or _oee_cre_key(new_names[0]) != _oee_cre_key(anchor):
        return False, "Combined edit must start with the entry's own process '%s'." % anchor

    cursor.execute(
        "SELECT id, process_name, COALESCE(is_subcontract,0) AS sub "
        "FROM job_card_process_days WHERE job_card_no=%s "
        "AND process_name IS NOT NULL AND TRIM(process_name)<>'' ORDER BY id",
        (jc,),
    )
    route = cursor.fetchall() or []
    keys = [_oee_cre_key(r["process_name"]) for r in route]
    try:
        anchor_idx = keys.index(_oee_cre_key(anchor))
    except ValueError:
        return False, "The entry's process is not in the job card route."

    new_rows = []
    last_idx = anchor_idx - 1
    for pos, name in enumerate(new_names):
        search_from = anchor_idx if pos == 0 else last_idx + 1
        found = None
        for ri in range(search_from, len(route)):
            if _oee_cre_key(route[ri]["process_name"]) == _oee_cre_key(name):
                found = ri
                break
        if found is None:
            return False, "Process '%s' is not available later in the route." % name
        rr = route[found]
        rn = str(rr["process_name"]).strip()
        if int(rr["sub"] or 0) == 1:
            return False, "Subcontract process '%s' cannot be combined." % rn
        kk = _oee_cre_key(rn)
        if kk == _oee_cre_key("Quality Check") or kk.startswith("store"):
            return False, "'%s' cannot be combined." % rn
        new_rows.append({"pday_id": rr["id"], "name": rn, "seq": found + 1, "idx": found})
        last_idx = found
    new_end_idx = new_rows[-1]["idx"]

    rok, rerr = _oee_reverse_movements_on_delete_v1(cursor, entry_id)
    if not rok:
        return False, rerr

    cursor.execute(
        "SELECT process_name FROM oee_run_processes WHERE oee_entry_id=%s",
        (entry_id,),
    )
    old_end_idx = anchor_idx
    for rp in cursor.fetchall() or []:
        kk = _oee_cre_key(rp["process_name"])
        if kk in keys:
            old_end_idx = max(old_end_idx, keys.index(kk))

    for ri in range(anchor_idx + 1, old_end_idx + 1):
        cursor.execute(
            "UPDATE job_card_process_days SET is_completed=0, out_time=NULL "
            "WHERE id=%s",
            (route[ri]["id"],),
        )

    for ri in range(anchor_idx + 1, new_end_idx + 1):
        cursor.execute(
            "UPDATE job_card_process_days SET in_time=COALESCE(in_time,NOW()), "
            "out_time=NOW(), is_completed=1, end_date=CURDATE() WHERE id=%s",
            (route[ri]["id"],),
        )

    def _stage(proc):
        cursor.execute(
            "SELECT id, COALESCE(qty_available,0) AS a, COALESCE(qty_hold,0) AS h, "
            "COALESCE(qty_rejected,0) AS r, COALESCE(qty_moved_out,0) AS m "
            "FROM job_card_stage_qty WHERE job_card_item_id=%s "
            "AND LOWER(TRIM(process_name))=LOWER(TRIM(%s)) LIMIT 1 FOR UPDATE",
            (item_id, proc),
        )
        return cursor.fetchone()

    after_name = ""
    if (new_end_idx + 1) < len(route):
        after_name = str(route[new_end_idx + 1]["process_name"]).strip()

    if after_name and ok > 0:
        src = _stage(anchor)
        if not src:
            return False, "Source stage row for '%s' is missing." % anchor
        if int(src["a"]) < total:
            return False, "Not enough quantity available at '%s' to move." % anchor
        cursor.execute(
            "UPDATE job_card_stage_qty SET qty_available=qty_available-%s, "
            "qty_moved_out=qty_moved_out+%s, qty_hold=qty_hold+%s, "
            "qty_rejected=qty_rejected+%s, updated_at=NOW() WHERE id=%s",
            (total, ok, hold, rej, src["id"]),
        )
        dest = _stage(after_name)
        if dest:
            cursor.execute(
                "UPDATE job_card_stage_qty SET qty_available=qty_available+%s, "
                "updated_at=NOW() WHERE id=%s",
                (ok, dest["id"]),
            )
        else:
            cursor.execute(
                "INSERT INTO job_card_stage_qty (job_card_item_id, job_card_no, "
                "process_name, qty_available) VALUES (%s,%s,%s,%s)",
                (item_id, jc, after_name, ok),
            )
        cursor.execute(
            "INSERT INTO job_card_qty_movements (job_card_item_id, job_card_no, "
            "from_process, to_process, qty_moved, qty_rejected, qty_hold, "
            "qty_pending_after, source_type, source_id, created_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'OEE',%s,NOW())",
            (item_id, jc, anchor, after_name, ok, rej, hold,
             max(int(src["a"]) - total, 0), entry_id),
        )
        cursor.execute(
            "UPDATE job_card_items SET wip_status=%s WHERE id=%s",
            (after_name, item_id),
        )

    cursor.execute("DELETE FROM oee_run_processes WHERE oee_entry_id=%s", (entry_id,))
    for i, nr in enumerate(new_rows):
        cursor.execute(
            "INSERT INTO oee_run_processes (oee_entry_id, job_card_no, "
            "job_card_item_id, process_day_id, process_name, route_sequence, "
            "is_start_process, is_end_process) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (entry_id, jc, item_id, nr["pday_id"], nr["name"], nr["seq"],
             1 if i == 0 else 0, 1 if i == len(new_rows) - 1 else 0),
        )
    return True, None
