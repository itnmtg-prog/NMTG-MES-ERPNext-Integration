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
        cursor.execute("SELECT * FROM oee_entries WHERE id = %s LIMIT 1", (int(entry_id),))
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

        # OEE_LEDGER_EDIT_BOUNDARY_V1
        # Prevent unsynchronized quantity changes until ledger
        # reconciliation is installed. Time-only edits remain allowed.
        from decimal import Decimal, InvalidOperation

        def _oee_edit_qty_v1(value):
            if isinstance(value, bool):
                raise ValueError("Invalid OEE quantity.")
            try:
                number = Decimal(str(0 if value is None else value).strip())
            except (InvalidOperation, ValueError):
                raise ValueError("Invalid OEE quantity.")
            if (not number.is_finite() or number < 0
                    or number != number.to_integral_value()):
                raise ValueError("Quantities must be non-negative whole numbers.")
            return int(number)

        try:
            _oee_qty_changed_v1 = any(
                _oee_edit_qty_v1(merged.get(field))
                != _oee_edit_qty_v1(existing.get(field))
                for field in ("ok_qty", "rejected_qty", "hold_qty")
            )
        except ValueError as qty_error:
            return _utf8_jsonify({
                "success": False,
                "error": str(qty_error)
            }), 400

        if (_oee_qty_changed_v1
                and int(existing.get("job_card_item_id") or 0) > 0):
            return _utf8_jsonify({
                "success": False,
                "error": (
                    "Production quantity edits are temporarily paused "
                    "until synchronized ledger correction is installed."
                )
            }), 409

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

        conn.commit()
        return _utf8_jsonify({"success": True, "entry_id": int(entry_id)})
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
