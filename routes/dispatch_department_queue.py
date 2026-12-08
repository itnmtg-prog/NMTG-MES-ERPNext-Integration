# NMTG_DISPATCH_DEPARTMENT_QUEUE_V1
# FG-level department work queues.
# Read-only API. Uses canonical FG item identity.

from flask import Blueprint, jsonify, request, session
from db import get_connection

bp = Blueprint("dispatch_department_queue", __name__)

ALLOWED_DEPARTMENTS = (
    "ppc",
    "quality",
    "sales",
    "assembly",
    "packaging",
    "store",
)


def _allowed(department):
    role = str(session.get("role") or "").strip().lower()
    return role == "admin" or role == department


@bp.get("/api/dispatch-planning/department-queue")
def department_queue():
    if not session.get("user_id"):
        return jsonify(
            success=False,
            error="Login required"
        ), 401

    department = str(
        request.args.get("department") or ""
    ).strip().lower()

    if department not in ALLOWED_DEPARTMENTS:
        return jsonify(
            success=False,
            error="Unsupported department"
        ), 400

    if not _allowed(department):
        return jsonify(
            success=False,
            error="Permission denied"
        ), 403


    # NMTG_DEPARTMENT_QUEUE_PAGINATION_V2
    try:
        page = int(request.args.get("page", 1))
        page_size = int(request.args.get("page_size", 100))
    except (ValueError, TypeError):
        return jsonify(
            success=False,
            error="Invalid pagination parameters"
        ), 400

    if page < 1 or page_size < 1 or page_size > 500:
        return jsonify(
            success=False,
            error="Page must be >= 1 and page_size between 1 and 500"
        ), 400

    offset = (page - 1) * page_size

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        # NMTG_DEPARTMENT_QUEUE_SQL_FILTER_V4
        # Canonical FG grouping first; department filtering second.

        department_condition = ""

        if department == "packaging":
            department_condition = """
                AND (
                    fa.operation_status = 'Completed'
                    OR fp.operation_status IN (
                        'In Progress', 'Completed'
                    )
                )
            """

        elif department == "store":
            department_condition = """
                AND (
                    fm.movement_route = 'Store'
                    OR fm.store_received_at IS NOT NULL
                    OR fp.operation_status='Completed'
                    OR EXISTS (
                        SELECT 1 FROM dispatch_fg_stage_qty sq
                        WHERE sq.job_card_item_id=fg.item_id
                          AND sq.department IN ('Store Pending','Store Received')
                          AND sq.qty_available>0
                    )
                )
            """

        query = """
            SELECT
                fg.item_id,
                fg.so_no,
                fg.work_order_no,
                fg.customer_name,
                fg.parent_code,
                fg.assembly_name,
                fg.group_is_dispatched,
                COALESCE(dp_primary.ppc_status, 'Pending')
                    AS ppc_status,
                COALESCE(dp_primary.quality_status, 'Pending')
                    AS quality_status,
                COALESCE(dp_primary.sales_status, 'Not Done')
                    AS sales_status
            FROM (
                SELECT
                    MIN(ji.id) AS item_id,
                    jc.so_no,
                    jc.work_order_no,
                    jc.customer_name,
                    jc.parent_code,
                    jc.assembly_name,
                    MAX(COALESCE(dp.is_dispatched, 0))
                        AS group_is_dispatched
                FROM job_cards jc
                JOIN job_card_items ji
                  ON ji.job_card_no = jc.job_card_no
                LEFT JOIN dispatch_planning_approvals dp
                  ON dp.job_card_item_id = ji.id
                WHERE COALESCE(ji.is_deleted, 0) = 0
                  AND NULLIF(TRIM(jc.so_no), '') IS NOT NULL
                  AND NULLIF(TRIM(jc.work_order_no), '') IS NOT NULL
                  AND NULLIF(TRIM(jc.assembly_name), '') IS NOT NULL
                  AND jc.assembly_name NOT LIKE 'BOM No.:%'
                  AND TRIM(jc.assembly_name) <> 'WItem Desc'
                GROUP BY
                    jc.so_no,
                    jc.work_order_no,
                    jc.customer_name,
                    jc.parent_code,
                    jc.assembly_name
            ) fg
            LEFT JOIN dispatch_planning_approvals dp_primary
              ON dp_primary.job_card_item_id = fg.item_id
            LEFT JOIN dispatch_fg_operations fa
              ON fa.job_card_item_id = fg.item_id
             AND fa.department = 'Assembly'
            LEFT JOIN dispatch_fg_operations fp
              ON fp.job_card_item_id = fg.item_id
             AND fp.department = 'Packaging'
            LEFT JOIN dispatch_fg_movement fm
              ON fm.job_card_item_id = fg.item_id
            WHERE fg.group_is_dispatched = 0
        """ + department_condition + """
            ORDER BY fg.item_id DESC
            LIMIT %s OFFSET %s
        """

        cur.execute(query, (page_size, offset))
        groups = cur.fetchall() or []

        # NMTG_QUEUE_EMPTY_RESPONSE_V2
        if not groups:
            return jsonify(
                success=True,
                department=department,
                data=[],
                total=0,
                page=page,
                page_size=page_size,
                has_more=False
            )

        item_ids = [int(row["item_id"]) for row in groups]
        placeholders = ",".join(["%s"] * len(item_ids))

        cur.execute(
            """
            SELECT
                job_card_item_id,
                department,
                operation_status
            FROM dispatch_fg_operations
            WHERE job_card_item_id IN (""" +
            placeholders + ")",
            tuple(item_ids)
        )

        operation_map = {}

        for row in cur.fetchall() or []:
            operation_map[
                (
                    int(row["job_card_item_id"]),
                    row["department"]
                )
            ] = row["operation_status"]

        cur.execute(
            """
            SELECT
                job_card_item_id,
                movement_route,
                store_received_at
            FROM dispatch_fg_movement
            WHERE job_card_item_id IN (""" +
            placeholders + ")",
            tuple(item_ids)
        )

        movement_map = {
            int(row["job_card_item_id"]): row
            for row in cur.fetchall() or []
        }

        result = []

        for group in groups:
            item_id = int(group["item_id"])

            assembly = operation_map.get(
                (item_id, "Assembly"),
                "Not Started"
            )

            packaging = operation_map.get(
                (item_id, "Packaging"),
                "Not Started"
            )

            movement = movement_map.get(item_id) or {}
            route = movement.get("movement_route") or "Undecided"

            # NMTG_DEPARTMENT_APPROVAL_QUEUES_V1
            status_detail = ""

            if department == "ppc":
                status_detail = str(
                    group.get("ppc_status") or "Pending"
                ).strip()

                state = (
                    "completed"
                    if status_detail == "Approved"
                    else "pending"
                )

            elif department == "quality":
                status_detail = str(
                    group.get("quality_status") or "Pending"
                ).strip()

                state = (
                    "completed"
                    if status_detail == "Approved"
                    else "pending"
                )

            elif department == "sales":
                status_detail = str(
                    group.get("sales_status") or "Not Done"
                ).strip()

                state = (
                    "completed"
                    if status_detail == "Done"
                    else "pending"
                )

            elif department == "assembly":
                state = {
                    "Not Started": "pending",
                    "In Progress": "progress",
                    "Completed": "completed"
                }.get(assembly, "pending")

            elif department == "packaging":
                if packaging == "Completed":
                    state = "completed"
                elif packaging == "In Progress":
                    state = "progress"
                elif assembly == "Completed":
                    state = "pending"
                else:
                    continue

            else:
                state = (
                    "completed"
                    if movement.get("store_received_at")
                    else "pending"
                )

            public_group = {
                key: value
                for key, value in group.items()
                if key != "group_is_dispatched"
            }

            result.append({
                **public_group,
                "workspace_status": state,
                "status_detail": status_detail,
                "assembly_operation": assembly,
                "packaging_operation": packaging,
                "movement_route": route
            })

        return jsonify(
            success=True,
            department=department,
            data=result,
            total=len(result),
            page=page,
            page_size=page_size,
            has_more=len(groups) == page_size
        )

    finally:
        cur.close()
        conn.close()
