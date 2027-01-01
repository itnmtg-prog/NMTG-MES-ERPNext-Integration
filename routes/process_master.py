"""
BOM Tree & Process Master routes.
Replaces the old flat process_master CRUD with a normalized
tree-based system (items, bom_links, item_processes, processes).
"""

import hashlib
import json
from flask import Blueprint, jsonify, request, session
from mysql.connector import Error

from db import get_connection


def _clean_cutting_size(value):
    """
    Convert imported cutting size text like:
    'CUTTING SIZE - 23mm / nan' -> '23 mm'
    '23mm' -> '23 mm'
    'nan' / blank -> None
    """
    import re

    if value is None:
        return None

    s = str(value).strip()
    if not s or s.lower() in ("nan", "none", "null", "-"):
        return None

    # Remove / nan part
    s = re.sub(r"/\s*nan\s*$", "", s, flags=re.IGNORECASE).strip()

    # Extract number before mm
    m = re.search(r"(\d+(?:\.\d+)?)\s*mm", s, flags=re.IGNORECASE)
    if m:
        num = m.group(1)
        return f"{num} mm"

    # Extract number after CUTTING SIZE -
    m = re.search(r"CUTTING\s*SIZE\s*-\s*(\d+(?:\.\d+)?)", s, flags=re.IGNORECASE)
    if m:
        num = m.group(1)
        return f"{num} mm"

    return s


process_master_bp = Blueprint("process_master", __name__)


# ── Helpers ───────────────────────────────────────────────────────────────

def _item_row_to_dict(row):
    """Convert a dict-cursor item row, appending its process routing."""
    if row.get("created_at"):
        row["created_at"] = row["created_at"].strftime("%Y-%m-%d")
    if row.get("updated_at"):
        row["updated_at"] = row["updated_at"].strftime("%Y-%m-%d")
    return row


def _get_processes_for_items(cursor, item_codes):
    """Return {item_code: [{step_no, process_name}, ...]} for a list of codes."""
    if not item_codes:
        return {}
    placeholders = ",".join(["%s"] * len(item_codes))
    cursor.execute(f"""
        SELECT ip.item_code, ip.step_no, p.process_name
        FROM item_processes ip
        JOIN processes p ON p.id = ip.process_id
        WHERE ip.item_code IN ({placeholders})
        ORDER BY ip.item_code, ip.step_no
    """, tuple(item_codes))
    result = {}
    for r in cursor.fetchall():
        code = r["item_code"]
        if code not in result:
            result[code] = []
        result[code].append({
            "step_no": r["step_no"],
            "process_name": r["process_name"],
        })
    return result


def _get_child_counts(cursor, item_codes):
    """Return {item_code: child_count} for a list of parent codes."""
    if not item_codes:
        return {}
    placeholders = ",".join(["%s"] * len(item_codes))
    cursor.execute(f"""
        SELECT parent_code, COUNT(*) AS cnt
        FROM bom_links
        WHERE parent_code IN ({placeholders})
        GROUP BY parent_code
    """, tuple(item_codes))
    return {r["parent_code"]: r["cnt"] for r in cursor.fetchall()}


def _enrich_items(cursor, items):
    """Add processes and child_count to a list of item dicts."""
    codes = [i["item_code"] for i in items]
    proc_map = _get_processes_for_items(cursor, codes)
    child_map = _get_child_counts(cursor, codes)
    for item in items:
        code = item["item_code"]
        item["processes"] = proc_map.get(code, [])
        item["child_count"] = child_map.get(code, 0)
    return items


def _json_default(value):
    """Make date/time and decimal values safe for JSON change logs."""
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _ensure_change_log_table(cursor):
    """Create the process master audit table without touching existing data."""
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS process_master_change_log (
            id INT AUTO_INCREMENT PRIMARY KEY,
            item_code VARCHAR(30) NOT NULL,
            action_type VARCHAR(50) NOT NULL,
            old_data JSON NULL,
            new_data JSON NULL,
            change_remark TEXT NOT NULL,
            changed_by VARCHAR(100) NULL,
            changed_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_pmcl_item_changed (item_code, changed_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """)


def _get_item_snapshot(cursor, item_code):
    """Return item fields with ordered process routing for audit logging."""
    cursor.execute("SELECT * FROM items WHERE item_code = %s", (item_code,))
    item = cursor.fetchone()
    if not item:
        return None
    _item_row_to_dict(item)
    _enrich_items(cursor, [item])
    return item


def _parse_json_column(value):
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


# ── ROOTS (top-level assemblies) ──────────────────────────────────────────

@process_master_bp.route("/api/bom/roots", methods=["GET"])
def get_roots():
    """Return top-level assemblies (items that are parents but never children)."""
    try:
        page = int(request.args.get("page", 1))
        per_page = int(request.args.get("per_page", 200))
        offset = (page - 1) * per_page

        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT COUNT(DISTINCT bl.parent_code) AS cnt
            FROM bom_links bl
            WHERE bl.parent_code NOT IN (SELECT DISTINCT child_code FROM bom_links)
        """)
        total = cursor.fetchone()["cnt"]

        cursor.execute("""
            SELECT i.*
            FROM items i
            WHERE i.item_code IN (
                SELECT DISTINCT bl.parent_code
                FROM bom_links bl
                WHERE bl.parent_code NOT IN (SELECT DISTINCT child_code FROM bom_links)
            )
            ORDER BY i.item_code
            LIMIT %s OFFSET %s
        """, (per_page, offset))
        items = [_item_row_to_dict(r) for r in cursor.fetchall()]
        _enrich_items(cursor, items)

        cursor.close()
        conn.close()
        return jsonify({
            "success": True,
            "items": items,
            "total": total,
            "page": page,
            "per_page": per_page,
        })
    except Error as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ── CHILDREN (lazy-load on expand) ───────────────────────────────────────

@process_master_bp.route("/api/bom/tree/children/<item_code>", methods=["GET"])
def get_children(item_code):
    """Return direct children of a parent item."""
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT i.*, bl.sr_no, bl.make_buy, bl.quantity, bl.uom, bl.id AS link_id, bl.bom_no AS bom_no
            FROM bom_links bl
            JOIN items i ON i.item_code = bl.child_code
            WHERE bl.parent_code = %s
            ORDER BY bl.sr_no, i.item_code
        """, (item_code,))
        children = [_item_row_to_dict(r) for r in cursor.fetchall()]
        _enrich_items(cursor, children)

        _ensure_bom_review_tables(cursor)
        conn.commit()
        line_reviews = _get_link_reviews(cursor, [c["link_id"] for c in children])
        assembly_reviews = _get_assembly_reviews(
            cursor, [item_code] + [c["item_code"] for c in children])
        for child in children:
            child["review"] = line_reviews.get(child["link_id"])
            child["assembly_review"] = assembly_reviews.get(child["item_code"])

        cursor.close()
        conn.close()
        return jsonify({
            "success": True,
            "children": children,
            "assembly_review": assembly_reviews.get(item_code),
        })
    except Error as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ── SEARCH ────────────────────────────────────────────────────────────────

@process_master_bp.route("/api/bom/search", methods=["GET"])
def search_items():
    """Search items by code, description, material, or process name."""
    try:
        q = request.args.get("q", "").strip()
        limit = int(request.args.get("limit", 100))
        if not q:
            return jsonify({"success": True, "items": [], "total": 0})

        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        search_term = f"%{q}%"
        # Search across item fields + process names
        cursor.execute("""
            SELECT DISTINCT i.*
            FROM items i
            LEFT JOIN item_processes ip ON ip.item_code = i.item_code
            LEFT JOIN processes p ON p.id = ip.process_id
            WHERE i.item_code LIKE %s
               OR i.item_description LIKE %s
               OR i.material LIKE %s
               OR i.part_name LIKE %s
               OR p.process_name LIKE %s
            ORDER BY i.item_code
            LIMIT %s
        """, (search_term, search_term, search_term, search_term, search_term, limit))
        items = [_item_row_to_dict(r) for r in cursor.fetchall()]
        _enrich_items(cursor, items)

        # Also find which root assemblies contain these items
        if items:
            codes = [i["item_code"] for i in items]
            placeholders = ",".join(["%s"] * len(codes))
            cursor.execute(f"""
                WITH RECURSIVE ancestors AS (
                    SELECT child_code AS item, parent_code AS ancestor
                    FROM bom_links
                    WHERE child_code IN ({placeholders})
                    UNION
                    SELECT a.item, bl.parent_code
                    FROM ancestors a
                    JOIN bom_links bl ON bl.child_code = a.ancestor
                )
                SELECT DISTINCT a.ancestor
                FROM ancestors a
                WHERE a.ancestor NOT IN (SELECT DISTINCT child_code FROM bom_links)
                LIMIT 200
            """, tuple(codes))
            root_codes = [r["ancestor"] for r in cursor.fetchall()]
        else:
            root_codes = []

        cursor.close()
        conn.close()
        return jsonify({
            "success": True,
            "items": items,
            "total": len(items),
            "root_codes": root_codes,
        })
    except Error as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ── ITEM DETAIL ───────────────────────────────────────────────────────────

@process_master_bp.route("/api/bom/item/<item_code>", methods=["GET"])
def get_item(item_code):
    """Return full detail for a single item including processes and parents."""
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            "SELECT * FROM items WHERE item_code = %s", (item_code,))
        item = cursor.fetchone()
        if not item:
            cursor.close()
            conn.close()
            return jsonify({"success": False, "error": "Item not found"}), 404

        _item_row_to_dict(item)
        _enrich_items(cursor, [item])

        # Get parent assemblies this item belongs to
        cursor.execute("""
            SELECT i.item_code, i.item_description, bl.sr_no, bl.make_buy, bl.quantity, bl.uom
            FROM bom_links bl
            JOIN items i ON i.item_code = bl.parent_code
            WHERE bl.child_code = %s
            ORDER BY i.item_code
        """, (item_code,))
        item["parents"] = cursor.fetchall()

        cursor.close()
        conn.close()
        return jsonify({"success": True, "item": item})
    except Error as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ── ADD ITEM ──────────────────────────────────────────────────────────────

@process_master_bp.route("/api/bom/item", methods=["POST"])
def add_item():
    """Create a new item with optional process routing."""
    if _central_pm_enabled():
        return _central_pm_add_item()
    try:
        data = request.json
        item_code = (data.get("item_code") or "").strip()
        if not item_code:
            return jsonify({"success": False, "error": "Item code is required"}), 400

        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        # Check duplicate
        cursor.execute(
            "SELECT item_code FROM items WHERE item_code = %s", (item_code,))
        if cursor.fetchone():
            cursor.close()
            conn.close()
            return jsonify({"success": False, "error": f"Item '{item_code}' already exists"}), 400

        cursor.execute("""
            INSERT INTO items (item_code, item_description, item_type, make_default, material, size, part_name)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (
            item_code,
            data.get("item_description") or None,
            data.get("item_type", "PART"),
            data.get("make_default") or None,
            data.get("material") or None,
            data.get("size") or None,
            data.get("part_name") or None,
        ))

        # Add processes if provided
        processes = data.get("processes", [])
        if processes:
            _save_item_processes(cursor, item_code, processes)

        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True, "message": f"Item '{item_code}' created!"})
    except Error as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ── UPDATE ITEM ───────────────────────────────────────────────────────────

@process_master_bp.route("/api/bom/item/<item_code>", methods=["PUT"])
def update_item(item_code):
    """Update item details and process routing."""
    if _central_pm_enabled() and not _central_pm_oee_request(request.json or {}):
        return _central_pm_update_item(item_code)
    conn = None
    cursor = None
    try:
        data = request.json or {}
        change_remark = (data.get("change_remark") or "").strip()
        if not change_remark:
            return jsonify({"success": False, "error": "Remark / reason for change is required."}), 400

        # PROCESS_MASTER_OEE_ACTIVE_TAIL_SYNC_V4
        # When Process Master is opened from OEE, synchronize only
        # the originating Job Card instead of every historical JC.
        oee_job_card_no = str(
            data.get("oee_job_card_no")
            or ""
        ).strip()

        # PROCESS_MASTER_OEE_NO_ZONE_PROMOTE_V7
        oee_no_zone = str(
            data.get("oee_no_zone")
            or ""
        ).strip().lower() in (
            "1",
            "true",
            "yes",
        )

        oee_current_wip = str(
            data.get("oee_current_wip")
            or ""
        ).strip()

        oee_no_zone_target_process = str(
            data.get(
                "oee_no_zone_target_process"
            )
            or ""
        ).strip()

        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        old_data = _get_item_snapshot(cursor, item_code)
        if not old_data:
            cursor.close()
            conn.close()
            return jsonify({"success": False, "error": "Item not found"}), 404

        _ensure_change_log_table(cursor)

        cursor.execute("""
            UPDATE items
            SET item_description = %s,
                item_type = %s,
                make_default = %s,
                material = %s,
                size = %s,
                part_name = %s
            WHERE item_code = %s
        """, (
            data.get("item_description") or None,
            data.get("item_type", "PART"),
            data.get("make_default") or None,
            data.get("material") or None,
            data.get("size") or None,
            data.get("part_name") or None,
            item_code,
        ))

        # Replace processes if provided
        removed_from_existing_jcs = 0
        added_to_existing_jcs = 0
        synced_existing_jcs = 0

        if "processes" in data:

            # PROCESS_MASTER_JC_ROUTE_SYNC_V3_LOCAL

            # -----------------------------------------------
            # Read OLD Process Master route
            # -----------------------------------------------
            cursor.execute("""
                SELECT p.process_name
                FROM item_processes ip
                JOIN processes p
                  ON p.id = ip.process_id
                WHERE ip.item_code = %s
                ORDER BY ip.step_no, ip.id
            """, (item_code,))

            old_processes = [
                (r.get("process_name") or "").strip()
                for r in (cursor.fetchall() or [])
                if (r.get("process_name") or "").strip()
            ]

            old_route_keys = {
                p.casefold()
                for p in old_processes
            }

            # -----------------------------------------------
            # Read NEW submitted Process Master route
            # -----------------------------------------------
            processes = [
                (p or "").strip()
                for p in data.get("processes", [])
                if (p or "").strip()
            ]

            # Save Process Master normally
            _save_item_processes(
                cursor,
                item_code,
                processes
            )

            # -----------------------------------------------
            # Process Master route used for JC sync
            #
            # Assembly must NEVER return to Job Cards.
            # Drawing / RM are JC fixed stages.
            # QC / Store remain terminal JC stages.
            # -----------------------------------------------
            fixed_keys = {
                "drawing",
                "raw material",
            }

            tail_keys = {
                "quality check",
                "store",
            }

            skip_keys = (
                fixed_keys
                | tail_keys
                | {"assembly"}
            )

            pm_middle = []
            pm_seen = set()

            for pname in processes:

                key = pname.casefold()

                if key in skip_keys:
                    continue

                if key in pm_seen:
                    continue

                pm_middle.append(pname)
                pm_seen.add(key)

            new_route_keys = {
                p.casefold()
                for p in pm_middle
            }

            # -----------------------------------------------
            # Default process days
            # -----------------------------------------------
            cursor.execute("""
                SELECT
                    process_name,
                    default_days
                FROM process_default_days
                WHERE process_name IS NOT NULL
                  AND TRIM(process_name) <> ''
            """)

            default_days = {}

            for row in (cursor.fetchall() or []):

                key = (
                    row.get("process_name")
                    or ""
                ).strip().casefold()

                if key:
                    default_days[key] = int(
                        row.get("default_days")
                        or 0
                    )

            # -----------------------------------------------
            # Find existing Job Cards for this PM item
            #
            # Process Master item_code = job_cards.child_code
            # -----------------------------------------------
            if oee_job_card_no:
                cursor.execute("""
                    SELECT
                        job_card_no,
                        COALESCE(final_status, '') AS final_status
                    FROM job_cards
                    WHERE job_card_no = %s
                      AND TRIM(
                            COALESCE(child_code, '')
                          ) = TRIM(%s)
                    LIMIT 1
                """, (
                    oee_job_card_no,
                    item_code,
                ))
            else:
                cursor.execute("""
                    SELECT
                        job_card_no,
                        COALESCE(final_status, '') AS final_status
                    FROM job_cards
                    WHERE TRIM(
                        COALESCE(child_code, '')
                    ) = TRIM(%s)
                    ORDER BY id
                """, (item_code,))

            jc_rows = cursor.fetchall() or []

            if oee_job_card_no and not jc_rows:
                conn.rollback()
                cursor.close()
                conn.close()

                return jsonify({
                    "success": False,
                    "error": (
                        "The OEE Job Card does not belong to "
                        "this Process Master item."
                    )
                }), 409

            for jc in jc_rows:

                jc_no = (
                    jc.get("job_card_no")
                    or ""
                ).strip()

                if not jc_no:
                    continue

                if oee_job_card_no:

                    # OEE direct route editing currently supports
                    # one JC item only. Multi-item JCs share one
                    # route and need a separate controlled workflow.
                    cursor.execute("""
                        SELECT COUNT(*) AS item_count
                        FROM job_card_items
                        WHERE job_card_no = %s
                          AND COALESCE(is_deleted, 0) = 0
                    """, (jc_no,))

                    item_count = int(
                        (cursor.fetchone() or {}).get(
                            "item_count"
                        )
                        or 0
                    )

                    if item_count != 1:
                        conn.rollback()
                        cursor.close()
                        conn.close()

                        return jsonify({
                            "success": False,
                            "error": (
                                "OEE Process Master sync requires "
                                "exactly one active JC item."
                            )
                        }), 409

                    # Split-quantity routing can have quantity at
                    # multiple stages simultaneously. Do not alter
                    # that route using this legacy single-WIP sync.
                    cursor.execute("""
                        SELECT COUNT(*) AS stage_qty_rows
                        FROM job_card_stage_qty sq
                        JOIN job_card_items jci
                          ON jci.id = sq.job_card_item_id
                        WHERE jci.job_card_no = %s
                          AND COALESCE(jci.is_deleted, 0) = 0
                    """, (jc_no,))

                    stage_qty_rows = int(
                        (cursor.fetchone() or {}).get(
                            "stage_qty_rows"
                        )
                        or 0
                    )

                    if stage_qty_rows > 0:
                        conn.rollback()
                        cursor.close()
                        conn.close()

                        return jsonify({
                            "success": False,
                            "error": (
                                "This Job Card uses split-quantity "
                                "routing and cannot be synchronized "
                                "through this OEE route editor."
                            )
                        }), 409

                # -------------------------------------------
                # Read current JC route
                # -------------------------------------------
                cursor.execute("""
                    SELECT
                        id,
                        process_name,
                        days,
                        COALESCE(
                            is_completed,
                            0
                        ) AS is_completed,
                        lead_date,
                        end_date,
                        in_time,
                        out_time,
                        actual_days,
                        COALESCE(
                            is_subcontract,
                            0
                        ) AS is_subcontract,
                        vendor_name,
                        subcontract_lead_days,
                        subcontract_start_date,
                        subcontract_expected_date
                    FROM job_card_process_days
                    WHERE job_card_no = %s
                    ORDER BY id
                """, (jc_no,))

                all_rows = cursor.fetchall() or []

                if not all_rows:
                    continue

                # -------------------------------------------
                # Normal PM edit:
                #   completed/current rows remain protected.
                #
                # OEE direct edit:
                #   completed history remains protected,
                #   but the ONE currently-started unfinished
                #   row becomes the head of the editable tail.
                # -------------------------------------------
                protected_keys = set()
                future_rows = []
                active_rows = []

                for row in all_rows:

                    pname = (
                        row.get("process_name")
                        or ""
                    ).strip()

                    key = pname.casefold()

                    completed = int(
                        row.get("is_completed")
                        or 0
                    ) == 1

                    started = (
                        row.get("in_time")
                        is not None
                    )

                    if (
                        oee_job_card_no
                        and not completed
                        and started
                    ):
                        active_rows.append(
                            dict(row)
                        )
                        continue

                    is_future = (
                        not completed
                        and not started
                    )

                    if is_future:
                        future_rows.append(
                            dict(row)
                        )
                    elif key:
                        protected_keys.add(key)

                if (
                    oee_job_card_no
                    and len(active_rows) > 1
                ):
                    conn.rollback()
                    cursor.close()
                    conn.close()

                    return jsonify({
                        "success": False,
                        "error": (
                            "More than one started unfinished "
                            "process exists on this Job Card."
                        )
                    }), 409

                active_row = (
                    active_rows[0]
                    if active_rows
                    else None
                )

                if not future_rows and not active_row:
                    continue

                original_future_keys = []

                if active_row:
                    active_key = (
                        active_row.get("process_name")
                        or ""
                    ).strip().casefold()

                    if active_key:
                        original_future_keys.append(
                            active_key
                        )

                original_future_keys.extend([
                    (
                        row.get("process_name")
                        or ""
                    ).strip().casefold()
                    for row in future_rows
                    if (
                        row.get("process_name")
                        or ""
                    ).strip()
                ])

                # Map existing pending rows so their
                # days / lead dates etc. can be reused.
                future_map = {}

                for row in future_rows:

                    key = (
                        row.get("process_name")
                        or ""
                    ).strip().casefold()

                    if key and key not in future_map:
                        future_map[key] = row

                desired_rows = []
                desired_seen = set()

                def add_existing(row):

                    pname = (
                        row.get("process_name")
                        or ""
                    ).strip()

                    key = pname.casefold()

                    if not key:
                        return

                    if key == "assembly":
                        return

                    if key in desired_seen:
                        return

                    desired_rows.append(row)
                    desired_seen.add(key)

                def add_process(pname):

                    pname = (
                        pname
                        or ""
                    ).strip()

                    key = pname.casefold()

                    if not key:
                        return

                    if key == "assembly":
                        return

                    # Already completed/current.
                    if key in protected_keys:
                        return

                    if key in desired_seen:
                        return

                    old = future_map.get(key)

                    if old:
                        desired_rows.append(old)

                    else:
                        desired_rows.append({
                            "process_name":
                                pname,

                            "days":
                                default_days.get(
                                    key,
                                    0
                                ),

                            "is_completed":
                                0,

                            "lead_date":
                                None,

                            "end_date":
                                None,

                            "in_time":
                                None,

                            "out_time":
                                None,

                            "actual_days":
                                None,

                            "is_subcontract":
                                0,

                            "vendor_name":
                                None,

                            "subcontract_lead_days":
                                None,

                            "subcontract_start_date":
                                None,

                            "subcontract_expected_date":
                                None,
                        })

                    desired_seen.add(key)

                # -------------------------------------------
                # A. Keep pending Drawing / Raw Material
                # if they exist.
                # -------------------------------------------
                for key in (
                    "drawing",
                    "raw material",
                ):

                    row = future_map.get(key)

                    if row:
                        add_existing(row)

                # -------------------------------------------
                # B. Latest Process Master route
                # -------------------------------------------
                for pname in pm_middle:
                    add_process(pname)

                # -------------------------------------------
                # C. Preserve JC-specific extra pending
                # processes which were never part of the old
                # PM route.
                #
                # But do NOT preserve a process that was
                # removed from Process Master.
                # -------------------------------------------
                for row in future_rows:

                    pname = (
                        row.get("process_name")
                        or ""
                    ).strip()

                    key = pname.casefold()

                    if not key:
                        continue

                    if key in fixed_keys:
                        continue

                    if key in tail_keys:
                        continue

                    if key == "assembly":
                        continue

                    # Old PM process removed from new PM:
                    # do not retain it.
                    if (
                        key in old_route_keys
                        and key not in new_route_keys
                    ):
                        continue

                    if key in new_route_keys:
                        continue

                    add_existing(row)

                # -------------------------------------------
                # D. Quality Check + Store at the end
                # -------------------------------------------
                for key in (
                    "quality check",
                    "store",
                ):

                    row = future_map.get(key)

                    if row:
                        add_existing(row)

                desired_keys = [
                    (
                        row.get("process_name")
                        or ""
                    ).strip().casefold()
                    for row in desired_rows
                    if (
                        row.get("process_name")
                        or ""
                    ).strip()
                ]

                # Already correct
                if desired_keys == original_future_keys:
                    continue

                original_set = set(
                    original_future_keys
                )

                desired_set = set(
                    desired_keys
                )

                removed_here = len(
                    original_set - desired_set
                )

                added_here = len(
                    desired_set - original_set
                )

                rows_to_insert = desired_rows

                if oee_job_card_no and active_row:

                    if not desired_rows:
                        conn.rollback()
                        cursor.close()
                        conn.close()

                        return jsonify({
                            "success": False,
                            "error": (
                                "The edited Process Master route "
                                "has no unfinished process available."
                            )
                        }), 409

                    current_row = desired_rows[0]

                    new_current_process = (
                        current_row.get(
                            "process_name"
                        )
                        or ""
                    ).strip()

                    if (
                        new_current_process.casefold()
                        in tail_keys
                    ):
                        conn.rollback()
                        cursor.close()
                        conn.close()

                        return jsonify({
                            "success": False,
                            "error": (
                                "The OEE route must contain an "
                                "unfinished manufacturing process "
                                "before Quality Check / Store."
                            )
                        }), 409

                    # Preserve the active JC row ID and original
                    # in_time. Only its process identity and
                    # standard process days are changed.
                    cursor.execute("""
                        UPDATE job_card_process_days
                        SET process_name = %s,
                            days = %s
                        WHERE id = %s
                          AND job_card_no = %s
                          AND COALESCE(
                                is_completed,
                                0
                              ) = 0
                    """, (
                        new_current_process,
                        int(
                            current_row.get("days")
                            or 0
                        ),
                        active_row.get("id"),
                        jc_no,
                    ))

                    # Legacy single-WIP JC must point to the
                    # same process as the active route row.
                    cursor.execute("""
                        UPDATE job_card_items
                        SET wip_status = %s
                        WHERE job_card_no = %s
                          AND COALESCE(
                                is_deleted,
                                0
                              ) = 0
                    """, (
                        new_current_process,
                        jc_no,
                    ))

                    # First desired row is now represented by
                    # the preserved active row.
                    rows_to_insert = (
                        desired_rows[1:]
                    )

                # -------------------------------------------
                # Delete ONLY future/not-started route.
                # Completed rows and the preserved active OEE
                # row are never deleted.
                # -------------------------------------------
                cursor.execute("""
                    DELETE
                    FROM job_card_process_days
                    WHERE job_card_no = %s
                      AND COALESCE(
                          is_completed,
                          0
                      ) = 0
                      AND in_time IS NULL
                """, (jc_no,))

                # -------------------------------------------
                # Reinsert future route in latest sequence.
                # -------------------------------------------
                insert_sql = """
                    INSERT INTO job_card_process_days (
                        job_card_no,
                        process_name,
                        days,
                        is_completed,
                        lead_date,
                        end_date,
                        in_time,
                        out_time,
                        actual_days,
                        is_subcontract,
                        vendor_name,
                        subcontract_lead_days,
                        subcontract_start_date,
                        subcontract_expected_date
                    )
                    VALUES (
                        %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s
                    )
                """

                for row in rows_to_insert:

                    cursor.execute(
                        insert_sql,
                        (
                            jc_no,

                            row.get(
                                "process_name"
                            ),

                            int(
                                row.get("days")
                                or 0
                            ),

                            int(
                                row.get(
                                    "is_completed"
                                )
                                or 0
                            ),

                            row.get(
                                "lead_date"
                            ),

                            row.get(
                                "end_date"
                            ),

                            row.get(
                                "in_time"
                            ),

                            row.get(
                                "out_time"
                            ),

                            row.get(
                                "actual_days"
                            ),

                            int(
                                row.get(
                                    "is_subcontract"
                                )
                                or 0
                            ),

                            row.get(
                                "vendor_name"
                            ),

                            row.get(
                                "subcontract_lead_days"
                            ),

                            row.get(
                                "subcontract_start_date"
                            ),

                            row.get(
                                "subcontract_expected_date"
                            ),
                        )
                    )

                # --------------------------------------------------
                # PROCESS_MASTER_OEE_NO_ZONE_PROMOTE_V7
                # PM_OEE_FREE_CNC_POSITION_V8
                #
                # Zero-CNC Process Master editing:
                #
                # - CNC/VMC process may be placed anywhere.
                # - If newly-added process is immediately after
                #   Current WIP, Current WIP completes and the
                #   new process becomes current.
                # - If positioned later in the route, only the
                #   route is saved. Current WIP is unchanged.
                #
                # This prevents automatic skipping/completion of
                # Normalising, Heat Treatment, Grinding, etc.
                # --------------------------------------------------
                if (
                    oee_job_card_no
                    and oee_no_zone
                    and active_row
                ):

                    active_name = (
                        active_row.get("process_name")
                        or ""
                    ).strip()

                    if (
                        oee_current_wip
                        and
                        active_name.casefold()
                        !=
                        oee_current_wip.casefold()
                    ):
                        conn.rollback()
                        cursor.close()
                        conn.close()

                        return jsonify({
                            "success": False,
                            "error": (
                                "Current WIP changed while "
                                "Process Master was being edited. "
                                "Fetch the Job Card again."
                            )
                        }), 409


                    # Find processes newly added to Process Master.
                    newly_added_processes = [
                        pname
                        for pname in processes
                        if (
                            pname.casefold()
                            not in old_route_keys
                            and
                            pname.casefold()
                            not in skip_keys
                        )
                    ]


                    if newly_added_processes:

                        target_process = (
                            newly_added_processes[0]
                            or ""
                        ).strip()

                        active_pm_index = None
                        target_pm_index = None

                        for idx, pname in enumerate(processes):

                            pkey = str(
                                pname or ""
                            ).strip().casefold()

                            if (
                                active_pm_index is None
                                and
                                pkey
                                ==
                                active_name.casefold()
                            ):
                                active_pm_index = idx

                            if (
                                target_pm_index is None
                                and
                                pkey
                                ==
                                target_process.casefold()
                            ):
                                target_pm_index = idx


                        promote_now = (
                            active_pm_index is not None
                            and
                            target_pm_index is not None
                            and
                            target_pm_index
                            ==
                            active_pm_index + 1
                        )


                        if promote_now:

                            cursor.execute("""
                                SELECT id
                                FROM job_card_process_days
                                WHERE job_card_no = %s
                                  AND COALESCE(
                                        is_completed,
                                        0
                                      ) = 0
                                  AND in_time IS NULL
                                  AND LOWER(
                                        TRIM(process_name)
                                      ) = LOWER(TRIM(%s))
                                ORDER BY id
                                LIMIT 1
                            """, (
                                jc_no,
                                target_process,
                            ))

                            target_row = cursor.fetchone()


                            if not target_row:
                                conn.rollback()
                                cursor.close()
                                conn.close()

                                return jsonify({
                                    "success": False,
                                    "error": (
                                        "The newly-added CNC/VMC "
                                        "process could not be found "
                                        "on the Job Card route."
                                    )
                                }), 409


                            # Complete Current WIP.
                            # Preserve subcontract/vendor history.
                            cursor.execute("""
                                UPDATE job_card_process_days
                                SET out_time = NOW(),
                                    end_date = CURDATE(),
                                    is_completed = 1,
                                    actual_days =
                                        DATEDIFF(
                                            NOW(),
                                            COALESCE(
                                                in_time,
                                                NOW()
                                            )
                                        )
                                WHERE id = %s
                                  AND job_card_no = %s
                                  AND COALESCE(
                                        is_completed,
                                        0
                                      ) = 0
                            """, (
                                active_row.get("id"),
                                jc_no,
                            ))


                            # Start newly-added CNC/VMC stage.
                            cursor.execute("""
                                UPDATE job_card_process_days
                                SET in_time =
                                        COALESCE(
                                            in_time,
                                            NOW()
                                        ),
                                    out_time = NULL,
                                    end_date = NULL,
                                    is_completed = 0,
                                    actual_days = NULL,
                                    is_subcontract = 0,
                                    vendor_name = NULL
                                WHERE id = %s
                                  AND job_card_no = %s
                            """, (
                                target_row.get("id"),
                                jc_no,
                            ))


                            cursor.execute("""
                                UPDATE job_card_items
                                SET wip_status = %s,
                                    wip_stage_days = 0
                                WHERE job_card_no = %s
                                  AND COALESCE(
                                        is_deleted,
                                        0
                                      ) = 0
                            """, (
                                target_process,
                                jc_no,
                            ))


                            promoted_by = (
                                session.get("username")
                                or session.get("full_name")
                                or "System"
                            )


                            cursor.execute("""
                                INSERT INTO audit_trail
                                (
                                    job_card_no,
                                    item_name,
                                    old_stage,
                                    new_stage,
                                    changed_by,
                                    changed_at
                                )
                                SELECT
                                    job_card_no,
                                    item_name,
                                    %s,
                                    %s,
                                    %s,
                                    NOW()
                                FROM job_card_items
                                WHERE job_card_no = %s
                                  AND COALESCE(
                                        is_deleted,
                                        0
                                      ) = 0
                                LIMIT 1
                            """, (
                                active_name,
                                target_process,
                                promoted_by,
                                jc_no,
                            ))
                removed_from_existing_jcs += (
                    removed_here
                )

                added_to_existing_jcs += (
                    added_here
                )

                synced_existing_jcs += 1

        new_data = _get_item_snapshot(cursor, item_code)
        changed_by = (
            session.get("username")
            or session.get("full_name")
            or "System"
        )

        cursor.execute("""
            INSERT INTO process_master_change_log
                (item_code, action_type, old_data, new_data, change_remark, changed_by)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (
            item_code,
            "UPDATE_ITEM",
            json.dumps(old_data, default=_json_default),
            json.dumps(new_data, default=_json_default),
            change_remark,
            changed_by,
        ))

        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({
            "success": True,
            "message": "Item updated!",
            "existing_job_card_process_rows_removed":
                removed_from_existing_jcs,
        })
    except Error as e:
        if conn:
            conn.rollback()
        if cursor:
            cursor.close()
        if conn:
            conn.close()
        return jsonify({"success": False, "error": str(e)}), 500


# ── DELETE ITEM ───────────────────────────────────────────────────────────

@process_master_bp.route("/api/bom/item/<item_code>/changes", methods=["GET"])
def get_item_changes(item_code):
    """Return latest process master change log entries for an item."""
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        _ensure_change_log_table(cursor)
        cursor.execute("""
            SELECT id, changed_at, changed_by, change_remark, action_type, old_data, new_data
            FROM process_master_change_log
            WHERE item_code = %s
            ORDER BY changed_at DESC, id DESC
            LIMIT 20
        """, (item_code,))
        rows = cursor.fetchall()
        for row in rows:
            if row.get("changed_at"):
                row["changed_at"] = row["changed_at"].strftime(
                    "%Y-%m-%d %H:%M:%S")
            row["old_data"] = _parse_json_column(row.get("old_data"))
            row["new_data"] = _parse_json_column(row.get("new_data"))

        cursor.close()
        conn.close()
        return jsonify({"success": True, "changes": rows})
    except Error as e:
        return jsonify({"success": False, "error": str(e)}), 500


@process_master_bp.route("/api/bom/item/<item_code>", methods=["DELETE"])
def delete_item(item_code):
    """Delete an item and all its BOM links + processes (CASCADE)."""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM items WHERE item_code = %s", (item_code,))
        if cursor.rowcount == 0:
            cursor.close()
            conn.close()
            return jsonify({"success": False, "error": "Item not found"}), 404
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True, "message": f"Item '{item_code}' deleted!"})
    except Error as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ── PROCESS HELPERS ───────────────────────────────────────────────────────

def _save_item_processes(cursor, item_code, process_names):
    """Replace all process steps for an item. process_names = ['Cutting', 'Heat Treatment', ...]"""
    cursor.execute(
        "DELETE FROM item_processes WHERE item_code = %s", (item_code,))
    for step_no, pname in enumerate(process_names, 1):
        pname = (pname or "").strip()
        if not pname:
            continue
        # Get or create process
        cursor.execute(
            "SELECT id FROM processes WHERE process_name = %s", (pname,))
        row = cursor.fetchone()
        if row:
            pid = row["id"] if isinstance(row, dict) else row[0]
        else:
            cursor.execute(
                "INSERT INTO processes (process_name) VALUES (%s)", (pname,))
            pid = cursor.lastrowid
        cursor.execute("""
            INSERT INTO item_processes (item_code, step_no, process_id)
            VALUES (%s, %s, %s)
        """, (item_code, step_no, pid))


# -- PROCESS MASTER ROUTE DRAFTS --

def _pm_draft_clean_route_v1(route):
    """Return an ordered, display-safe process route without changing occurrences."""
    if not isinstance(route, (list, tuple)):
        return []

    cleaned = []

    for value in route:
        if isinstance(value, dict):
            value = (
                value.get("process_name")
                or value.get("name")
                or ""
            )

        name = " ".join(str(value or "").strip().split())

        if name:
            cleaned.append(name)

    return cleaned


def _pm_draft_route_keys_v1(route):
    """Case-insensitive ordered keys. Duplicate process occurrences are preserved."""
    return [
        name.casefold()
        for name in _pm_draft_clean_route_v1(route)
    ]


def _pm_draft_signature_v1(route):
    """Stable SHA-256 signature for an ordered proposed route."""
    payload = json.dumps(
        _pm_draft_route_keys_v1(route),
        ensure_ascii=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(
        payload.encode("utf-8")
    ).hexdigest()


def _pm_draft_master_route_v1(cursor, item_code):
    """Read the current normalized Process Master route for one item."""
    cursor.execute("""
        SELECT p.process_name
        FROM item_processes ip
        JOIN processes p
          ON p.id = ip.process_id
        WHERE ip.item_code = %s
        ORDER BY ip.step_no, ip.id
    """, (item_code,))

    return _pm_draft_clean_route_v1([
        row.get("process_name")
        for row in (cursor.fetchall() or [])
    ])


def _pm_draft_source_jcs_v1(value):
    """Normalize the JSON source Job Card list stored on a draft."""
    if value is None:
        return []

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            value = []

    if not isinstance(value, list):
        return []

    result = []

    for job_card_no in value:
        job_card_no = str(job_card_no or "").strip()

        if job_card_no and job_card_no not in result:
            result.append(job_card_no)

    return result


def create_or_reuse_process_master_route_draft_v1(
    item_code,
    proposed_route,
    source_type,
    source_job_card_no=None,
    item_name=None,
    machine_no=None,
    created_by=None,
):
    """
    Compare an OEE-produced route with Process Master.

    MATCH:
        No draft is created.

    DIFFERENT:
        Create one PENDING draft, or reuse the same pending
        item_code + proposed-route signature.

    This helper never updates Process Master or Job Card routes.
    """

    from pathlib import Path

    if (
        Path(__file__).resolve().parents[1]
        / ".jms_oee_draft_review_paused"
    ).is_file():
        return {
            "success": True,
            "status": "REVIEW_DISABLED",
            "draft_created": False,
            "draft_reused": False,
            "draft_id": None,
            "message": "OEE draft review temporarily disabled."
        }
    conn = None
    cursor = None

    item_code = str(item_code or "").strip()
    item_name = str(item_name or "").strip()
    source_type = str(source_type or "").strip().upper()
    source_job_card_no = str(source_job_card_no or "").strip()
    machine_no = str(machine_no or "").strip()
    created_by = str(created_by or "").strip() or "System"
    proposed_route = _pm_draft_clean_route_v1(proposed_route)

    if not item_code:
        raise ValueError("item_code is required")

    if not proposed_route:
        raise ValueError("proposed_route must contain at least one process")

    if source_type not in {
        "OEE_AUTO_JC",
        "OEE_ROUTE_CHANGE",
    }:
        raise ValueError(
            "source_type must be OEE_AUTO_JC or OEE_ROUTE_CHANGE"
        )

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT item_description
            FROM items
            WHERE item_code = %s
            LIMIT 1
        """, (item_code,))

        item_row = cursor.fetchone()

        if item_row and not item_name:
            item_name = str(
                item_row.get("item_description")
                or ""
            ).strip()

        master_route = _pm_draft_master_route_v1(
            cursor,
            item_code,
        )

        if (
            _pm_draft_route_keys_v1(master_route)
            == _pm_draft_route_keys_v1(proposed_route)
        ):
            return {
                "success": True,
                "status": "MATCH",
                "draft_created": False,
                "draft_reused": False,
                "draft_id": None,
                "item_code": item_code,
                "master_route": master_route,
                "proposed_route": proposed_route,
            }

        route_signature = _pm_draft_signature_v1(
            proposed_route
        )

        cursor.execute("""
            SELECT
                id,
                source_type,
                source_job_card_no,
                source_job_cards
            FROM process_master_route_drafts
            WHERE item_code = %s
              AND route_signature = %s
              AND status = 'PENDING'
            ORDER BY id DESC
            LIMIT 1
        """, (
            item_code,
            route_signature,
        ))

        existing = cursor.fetchone()

        source_job_cards = []

        if existing:
            source_job_cards = _pm_draft_source_jcs_v1(
                existing.get("source_job_cards")
            )

            existing_first_jc = str(
                existing.get("source_job_card_no")
                or ""
            ).strip()

            if (
                existing_first_jc
                and existing_first_jc not in source_job_cards
            ):
                source_job_cards.insert(
                    0,
                    existing_first_jc,
                )

        if (
            source_job_card_no
            and source_job_card_no not in source_job_cards
        ):
            source_job_cards.append(
                source_job_card_no
            )

        if existing:
            existing_source_type = str(
                existing.get("source_type")
                or ""
            ).strip().upper()

            merged_source_type = (
                source_type
                if existing_source_type in ("", source_type)
                else "OEE_MIXED"
            )

            cursor.execute("""
                UPDATE process_master_route_drafts
                SET
                    source_type = %s,
                    source_job_card_no = COALESCE(
                        source_job_card_no,
                        NULLIF(%s, '')
                    ),
                    source_job_cards = %s,
                    item_name = COALESCE(
                        NULLIF(%s, ''),
                        item_name
                    ),
                    machine_no = COALESCE(
                        machine_no,
                        NULLIF(%s, '')
                    ),
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
            """, (
                merged_source_type,
                source_job_card_no,
                json.dumps(source_job_cards),
                item_name,
                machine_no,
                existing["id"],
            ))

            conn.commit()

            return {
                "success": True,
                "status": "DRAFT_REUSED",
                "draft_created": False,
                "draft_reused": True,
                "draft_id": existing["id"],
                "item_code": item_code,
                "master_route": master_route,
                "proposed_route": proposed_route,
                "source_job_cards": source_job_cards,
            }

        cursor.execute("""
            INSERT INTO process_master_route_drafts
            (
                item_code,
                item_name,
                source_type,
                source_job_card_no,
                source_job_cards,
                machine_no,
                master_route,
                proposed_route,
                route_signature,
                status,
                created_by
            )
            VALUES
            (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, 'PENDING', %s
            )
        """, (
            item_code,
            item_name or None,
            source_type,
            source_job_card_no or None,
            json.dumps(source_job_cards),
            machine_no or None,
            json.dumps(master_route),
            json.dumps(proposed_route),
            route_signature,
            created_by,
        ))

        draft_id = cursor.lastrowid
        conn.commit()

        return {
            "success": True,
            "status": "DRAFT_CREATED",
            "draft_created": True,
            "draft_reused": False,
            "draft_id": draft_id,
            "item_code": item_code,
            "master_route": master_route,
            "proposed_route": proposed_route,
            "source_job_cards": source_job_cards,
      }

    except Exception:
        if conn:
            conn.rollback()
        raise

    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


@process_master_bp.route(
    "/api/bom/process-route-draft/propose",
    methods=["POST"],
)
def propose_process_master_route_draft_v1():
    """HTTP wrapper used to test and later integrate the OEE draft engine."""
    try:
        data = request.get_json(silent=True) or {}

        created_by = (
            session.get("username")
            or session.get("full_name")
            or data.get("created_by")
            or "System"
        )

        result = create_or_reuse_process_master_route_draft_v1(
            item_code=data.get("item_code"),
            item_name=data.get("item_name"),
            proposed_route=data.get("proposed_route"),
            source_type=data.get("source_type"),
            source_job_card_no=data.get("source_job_card_no"),
            machine_no=data.get("machine_no"),
            created_by=created_by,
        )

        return jsonify(result)

    except ValueError as exc:
        return jsonify({
            "success": False,
            "error": str(exc),
        }), 400

    except Exception as exc:
        return jsonify({
            "success": False,
            "error": str(exc),
        }), 500



# ── PROCESS LOOKUP ────────────────────────────────────────────────────────

@process_master_bp.route("/api/bom/processes", methods=["GET"])
def get_processes():
    """Return all process names for dropdowns."""
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        if _central_pm_enabled():
            cursor.execute("SELECT id, process_name FROM processes WHERE LOWER(TRIM(process_name)) NOT IN ('cnc machining 2st side', 'cnc machining') ORDER BY process_name")
        else:
            cursor.execute("SELECT id, process_name FROM processes ORDER BY process_name")
        rows = cursor.fetchall()
        cursor.close()
        conn.close()
        return jsonify({"success": True, "processes": rows})
    except Error as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ── BOM LINK CRUD ─────────────────────────────────────────────────────────

# Every assembly above one item. Shared by add link and move link.
_BOM_ANCESTORS_CTE = """
    WITH RECURSIVE ancestors AS (
        SELECT parent_code AS ancestor FROM bom_links WHERE child_code = %s
        UNION
        SELECT bl.parent_code FROM ancestors a JOIN bom_links bl ON bl.child_code = a.ancestor
    )
"""


@process_master_bp.route("/api/bom/link", methods=["POST"])
def add_bom_link():
    """Add a parent-child BOM link."""
    try:
        data = request.json
        parent = (data.get("parent_code") or "").strip()
        child = (data.get("child_code") or "").strip()

        if not parent or not child:
            return jsonify({"success": False, "error": "Parent and child codes are required"}), 400
        if parent == child:
            return jsonify({"success": False, "error": "Item cannot be its own child"}), 400

        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        # Verify both items exist
        cursor.execute(
            "SELECT item_code FROM items WHERE item_code IN (%s, %s)", (parent, child))
        found = {r["item_code"] for r in cursor.fetchall()}
        if parent not in found:
            cursor.close()
            conn.close()
            return jsonify({"success": False, "error": f"Parent '{parent}' not found"}), 404
        if child not in found:
            cursor.close()
            conn.close()
            return jsonify({"success": False, "error": f"Child '{child}' not found"}), 404

        # Check for circular reference: child must not be an ancestor of parent
        cursor.execute(
            _BOM_ANCESTORS_CTE + "SELECT 1 FROM ancestors WHERE ancestor = %s LIMIT 1",
            (parent, child))
        if cursor.fetchone():
            cursor.close()
            conn.close()
            return jsonify({"success": False, "error": "Cannot add: this would create a circular reference"}), 400

        # Check duplicate
        cursor.execute(
            "SELECT id FROM bom_links WHERE parent_code = %s AND child_code = %s",
            (parent, child)
        )
        if cursor.fetchone():
            cursor.close()
            conn.close()
            return jsonify({"success": False, "error": "This link already exists"}), 400

        # Get next sr_no
        cursor.execute(
            "SELECT COALESCE(MAX(sr_no), 0) + 1 AS next_sr FROM bom_links WHERE parent_code = %s",
            (parent,)
        )
        next_sr = cursor.fetchone()["next_sr"]

        cursor.execute("""
            INSERT INTO bom_links (parent_code, child_code, sr_no, make_buy, quantity, uom)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (
            parent, child, next_sr,
            data.get("make_buy") or None,
            data.get("quantity", 1),
            data.get("uom", "NOS"),
        ))

        conn.commit()
        link_id = cursor.lastrowid
        cursor.close()
        conn.close()
        return jsonify({"success": True, "message": "BOM link added!", "link_id": link_id})
    except Error as e:
        return jsonify({"success": False, "error": str(e)}), 500


@process_master_bp.route("/api/bom/link/<int:link_id>", methods=["PUT"])
def update_bom_link(link_id):
    """Update a BOM link (sr_no, make_buy, quantity, uom)."""
    try:
        data = request.json
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE bom_links
            SET sr_no = %s, make_buy = %s, quantity = %s, uom = %s
            WHERE id = %s
        """, (
            data.get("sr_no"),
            data.get("make_buy") or None,
            data.get("quantity", 1),
            data.get("uom", "NOS"),
            link_id,
        ))
        if cursor.rowcount == 0:
            cursor.close()
            conn.close()
            return jsonify({"success": False, "error": "Link not found"}), 404
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True, "message": "BOM link updated!"})
    except Error as e:
        return jsonify({"success": False, "error": str(e)}), 500


@process_master_bp.route("/api/bom/link/<int:link_id>", methods=["DELETE"])
def delete_bom_link(link_id):
    """Delete a BOM link."""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM bom_links WHERE id = %s", (link_id,))
        if cursor.rowcount == 0:
            cursor.close()
            conn.close()
            return jsonify({"success": False, "error": "Link not found"}), 404
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True, "message": "BOM link removed!"})
    except Error as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ── UPLOAD EXCEL (preview + confirm) ─────────────────────────────────────

@process_master_bp.route("/api/bom/upload_preview", methods=["POST"])
def upload_preview():
    """Parse an uploaded Excel file and return preview data."""
    try:
        import re

        import openpyxl

        file = request.files.get("file")
        if not file:
            return jsonify({"success": False, "error": "No file uploaded"}), 400

        def clean_value(val):
            if val is None:
                return ""
            s = str(val).strip()
            s = re.sub(r"\s+", " ", s)
            if s.lower() in ("none", "nan", "nat", "-"):
                return ""
            return s

        def clean_header(val):
            return clean_value(val).lower().replace("_", " ").strip()

        def find_col(headers, keywords):
            cleaned = [clean_header(h) for h in headers]
            for kw in keywords:
                kw_c = clean_header(kw)
                for i, h in enumerate(cleaned):
                    if h == kw_c:
                        return i
            for kw in keywords:
                kw_c = clean_header(kw)
                for i, h in enumerate(cleaned):
                    if kw_c and kw_c in h:
                        return i
            return None

        # Read Excel
        wb = openpyxl.load_workbook(file, read_only=True, data_only=True)
        ws = wb.active
        rows = []
        for row in ws.iter_rows(values_only=True):
            rows.append(list(row))
        wb.close()

        if len(rows) < 2:
            return jsonify({"success": False, "error": "File appears empty"}), 400

        # Detect header row
        header_idx = None
        for i, row in enumerate(rows[:20]):
            joined = " ".join([clean_header(c) for c in row])
            has_item = any(k in joined for k in [
                           "item code", "child code", "parent", "model"])
            has_proc = any(re.fullmatch(
                r"p\d+", clean_header(c).replace(" ", "")) for c in row)
            if has_item or has_proc:
                header_idx = i
                break

        if header_idx is None:
            return jsonify({"success": False, "error": "Cannot detect header row"}), 400

        headers = [clean_value(c) for c in rows[header_idx]]
        data_rows = rows[header_idx + 1:]

        # Column mapping
        col_code = find_col(
            headers, ["item code", "item_code", "child code", "child_code", "code"])
        col_desc = find_col(headers, [
                            "description", "item description", "item desc", "model name", "model_name"])
        col_type = find_col(headers, ["item type", "type"])
        col_flag = find_col(
            headers, ["a=mk,i=by", "make buy", "mk/by", "make_buy"])
        col_mat = find_col(headers, ["material", "grade"])
        col_size = find_col(headers, ["size", "model size"])
        col_part = find_col(headers, ["part name", "part_name"])
        col_parent = find_col(
            headers, ["parent", "parent code", "parent_code"])
        col_child = find_col(headers, ["child", "child code", "child_code"])
        col_qty = find_col(headers, ["quantity", "qty"])
        col_uom = find_col(headers, ["uom", "unit"])
        col_cutting = find_col(headers, [
            "cutting size",
            "cutting_size",
            "cuttingsize",
            "cut size",
            "cut_size",
            "cutting"
        ])

        # Process columns (P1-P25)
        p_cols = []
        for i, h in enumerate(headers):
            h_c = clean_header(h).replace(" ", "")
            if h_c and h_c[0] == "p" and h_c[1:].isdigit():
                p_cols.append(i)

        # Fetch existing items
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT item_code FROM items")
        existing = {r["item_code"] for r in cursor.fetchall()}
        cursor.close()
        conn.close()

        # Parse rows
        preview = []
        for row in data_rows:
            def cell(idx):
                if idx is None or idx >= len(row):
                    return ""
                return clean_value(row[idx])

            # Determine item code — try dedicated code column, fall back to parent/child
            code = cell(col_code)
            if not code and col_child is not None:
                code = cell(col_child)
            if not code:
                continue

            entry = {
                "item_code": code,
                "item_description": cell(col_desc),
                "item_type": cell(col_type) or "PART",
                "make_buy": cell(col_flag),
                "material": cell(col_mat),
                "size": cell(col_size),
                "part_name": cell(col_part),
                "parent_code": cell(col_parent),
                "quantity": cell(col_qty) or "1",
                "uom": cell(col_uom) or "NOS",
                "cutting_size": cell(col_cutting),
                "is_existing": code in existing,
            }

            # Processes
            procs = []
            for pi in p_cols:
                v = cell(pi)
                if v:
                    procs.append(v)
            entry["processes"] = procs

            preview.append(entry)

        if not preview:
            return jsonify({"success": False, "error": "No valid rows found"}), 400

        new_count = sum(1 for r in preview if not r["is_existing"])
        existing_count = sum(1 for r in preview if r["is_existing"])

        return jsonify({
            "success": True,
            "preview": preview,
            "new_count": new_count,
            "existing_count": existing_count,
            "has_bom": col_parent is not None,
        })
    except Exception as e:
        import traceback
        return jsonify({"success": False, "error": str(e), "trace": traceback.format_exc()}), 500


@process_master_bp.route("/api/bom/upload_confirm", methods=["POST"])
def upload_confirm():
    """Save uploaded preview data to database."""
    if _central_pm_enabled():
        return _central_pm_upload_confirm()
    try:
        rows = request.json.get("rows", [])
        if not rows:
            return jsonify({"success": False, "error": "No data to save"}), 400

        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        inserted = updated = links_added = errors = 0

        for r in rows:
            code = (r.get("item_code") or "").strip()
            if not code:
                continue
            try:
                # Upsert item
                cursor.execute(
                    "SELECT item_code FROM items WHERE item_code = %s", (code,))
                if cursor.fetchone():
                    cursor.execute("""
                        UPDATE items
                        SET item_description = COALESCE(NULLIF(%s,''), item_description),
                            material = COALESCE(NULLIF(%s,''), material),
                            size = COALESCE(NULLIF(%s,''), size),
                            part_name = COALESCE(NULLIF(%s,''), part_name)
                        WHERE item_code = %s
                    """, (
                        r.get("item_description", ""),
                        r.get("material", ""),
                        r.get("size", ""),
                        r.get("part_name", ""),
                        code,
                    ))
                    updated += 1
                else:
                    item_type = r.get("item_type", "PART")
                    if item_type not in ("ASSEMBLY", "PART", "RAW_MATERIAL"):
                        item_type = "PART"
                    cursor.execute("""
                        INSERT INTO items (item_code, item_description, item_type, make_default, material, size, part_name)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """, (
                        code,
                        r.get("item_description") or None,
                        item_type,
                        r.get("make_buy") if r.get(
                            "make_buy") in ("A", "I") else None,
                        r.get("material") or None,
                        r.get("size") or None,
                        r.get("part_name") or None,
                    ))
                    inserted += 1

                # Save processes
                procs = r.get("processes", [])
                if procs:
                    _save_item_processes(cursor, code, procs)

                # Save BOM link if parent provided
                parent = (r.get("parent_code") or "").strip()
                if parent and parent != code:
                    # Ensure parent exists
                    cursor.execute(
                        "SELECT item_code FROM items WHERE item_code = %s", (parent,))
                    if not cursor.fetchone():
                        cursor.execute(
                            "INSERT INTO items (item_code, item_type) VALUES (%s, 'ASSEMBLY')",
                            (parent,)
                        )
                    # Check link doesn't exist
                    cursor.execute(
                        "SELECT id FROM bom_links WHERE parent_code = %s AND child_code = %s",
                        (parent, code)
                    )
                    if not cursor.fetchone():
                        try:
                            qty = float(r.get("quantity", 1))
                        except (ValueError, TypeError):
                            qty = 1.0
                        cutting_size = _clean_cutting_size(
                            r.get("cutting_size")
                            or r.get("cutting size")
                            or r.get("CUTTING SIZE")
                            or r.get("Cutting Size")
                        )

                        cursor.execute("""
                            INSERT INTO bom_links (parent_code, child_code, make_buy, quantity, uom, cutting_size)
                            VALUES (%s, %s, %s, %s, %s, %s)
                        """, (
                            parent, code,
                            r.get("make_buy") if r.get(
                                "make_buy") in ("A", "I") else None,
                            qty,
                            r.get("uom", "NOS"),
                            cutting_size,
                        ))
                        links_added += 1

            except Exception:
                errors += 1

        conn.commit()
        cursor.close()
        conn.close()

        return jsonify({
            "success": True,
            "message": f"{inserted} new, {updated} updated, {links_added} links added, {errors} errors.",
            "inserted": inserted,
            "updated": updated,
            "links_added": links_added,
            "errors": errors,
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ── STATS ─────────────────────────────────────────────────────────────────

@process_master_bp.route("/api/bom/stats", methods=["GET"])
def get_stats():
    """Return summary counts for the header."""
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT COUNT(*) AS cnt FROM items")
        total_items = cursor.fetchone()["cnt"]

        cursor.execute("""
            SELECT COUNT(DISTINCT parent_code) AS cnt
            FROM bom_links
            WHERE parent_code NOT IN (SELECT DISTINCT child_code FROM bom_links)
        """)
        total_assemblies = cursor.fetchone()["cnt"]

        cursor.execute("SELECT COUNT(*) AS cnt FROM processes")
        total_processes = cursor.fetchone()["cnt"]

        cursor.close()
        conn.close()
        return jsonify({
            "success": True,
            "total_items": total_items,
            "total_assemblies": total_assemblies,
            "total_processes": total_processes,
        })
    except Error as e:
        return jsonify({"success": False, "error": str(e)}), 500
# ── BOM Tree (grouped by BOM No) ─────────────────────────────────────────────


@process_master_bp.route("/api/bom/bom_tree", methods=["GET"])
def get_bom_tree():
    """
    Returns BOM Nos with their parent + children.
    Grouped: BOM No → Parent → Children (with qty, uom, make_buy)
    """
    try:
        page = int(request.args.get("page", 1))
        per_page = int(request.args.get("per_page", 50))
        offset = (page - 1) * per_page
        q = (request.args.get("q") or "").strip()
        f_make = request.args.get("make")    # 'A' or 'I'
        f_proc = request.args.get("process")  # 'yes' or 'no'

        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        # ── Build WHERE clause ────────────────────────────────────────────────
        where = ["bl.bom_no IS NOT NULL", "bl.bom_no != ''"]
        params = []

        if q:
            # If query looks like a BOM No (starts with B followed by digits)
            import re
            if re.match(r'^B\d+$', q, re.IGNORECASE):
                where.append("bl.bom_no = %s")
                params.append(q.upper())
            else:
                where.append("""(
                    bl.parent_code LIKE %s OR
                    bl.child_code LIKE %s OR
                    pi.item_description LIKE %s OR
                    ci.item_description LIKE %s
                )""")
                like = f"%{q}%"
                params.extend([like, like, like, like])

        if f_make in ("A", "I"):
            where.append("bl.make_buy = %s")
            params.append(f_make)

        if f_proc == "yes":
            where.append("""EXISTS (
                SELECT 1 FROM item_processes ip WHERE ip.item_code = bl.child_code
            )""")
        elif f_proc == "no":
            where.append("""NOT EXISTS (
                SELECT 1 FROM item_processes ip WHERE ip.item_code = bl.child_code
            )""")

        where_sql = "WHERE " + " AND ".join(where) if where else ""

        # ── Total BOM Nos count ───────────────────────────────────────────────
        cursor.execute(f"""
            SELECT COUNT(DISTINCT bl.bom_no) AS cnt
            FROM bom_links bl
            LEFT JOIN items pi ON pi.item_code = bl.parent_code
            LEFT JOIN items ci ON ci.item_code = bl.child_code
            {where_sql}
        """, params)
        total = cursor.fetchone()["cnt"]

        # ── Fetch BOM Nos for this page ───────────────────────────────────────
        cursor.execute(f"""
            SELECT DISTINCT bl.bom_no
            FROM bom_links bl
            LEFT JOIN items pi ON pi.item_code = bl.parent_code
            LEFT JOIN items ci ON ci.item_code = bl.child_code
            {where_sql}
            ORDER BY bl.bom_no ASC
            LIMIT %s OFFSET %s
        """, params + [per_page, offset])
        bom_nos = [r["bom_no"] for r in cursor.fetchall()]

        if not bom_nos:
            cursor.close()
            conn.close()
            return jsonify({"success": True, "total": total, "page": page, "per_page": per_page, "data": []})

        # ── Fetch all links for these BOM Nos ─────────────────────────────────
        fmt = ",".join(["%s"] * len(bom_nos))
        cursor.execute(f"""
            SELECT
                bl.bom_no,
                bl.parent_code,
                bl.child_code,
                bl.make_buy,
                bl.quantity,
                bl.uom,
                bl.cutting_size,
                bl.is_alternate,
                pi.item_description AS parent_desc,
                ci.item_description AS child_desc,
                ci.item_type        AS child_type,
                ci.size             AS child_size,
                ci.part_name        AS child_part,
                ci.material         AS child_material
            FROM bom_links bl
            LEFT JOIN items pi ON pi.item_code = bl.parent_code
            LEFT JOIN items ci ON ci.item_code = bl.child_code
            WHERE bl.bom_no IN ({fmt})
            ORDER BY bl.bom_no ASC, bl.make_buy ASC, bl.child_code ASC
        """, bom_nos)
        rows = cursor.fetchall()

        # ── Group into tree structure ─────────────────────────────────────────
        from collections import OrderedDict
        tree = OrderedDict()

        for row in rows:
            bno = row["bom_no"]
            if bno not in tree:
                tree[bno] = {
                    "bom_no":      bno,
                    "parent_code": row["parent_code"],
                    "parent_desc": row["parent_desc"] or "",
                    "children":    []
                }
            tree[bno]["children"].append({
                "child_code":     row["child_code"],
                "child_desc":     row["child_desc"] or "",
                "child_type":     row["child_type"] or "",
                "child_size":     row["child_size"] or "",
                "child_part":     row["child_part"] or "",
                "child_material": row["child_material"] or "",
                "make_buy":       row["make_buy"] or "",
                "quantity":       str(row["quantity"] or "1"),
                "uom":            row["uom"] or "Nos.",
                "cutting_size":   row.get("cutting_size") or "",
                "is_alternate":   int(row.get("is_alternate") or 0),
            })

        cursor.close()
        conn.close()

        return jsonify({
            "success":  True,
            "total":    total,
            "page":     page,
            "per_page": per_page,
            "data":     list(tree.values()),
        })

    except Error as e:
        return jsonify({"success": False, "error": str(e)}), 500
# ── Nested BOM Tree UI API ────────────────────────────────────────────────────


@process_master_bp.route("/api/bom/bom_tree_nested", methods=["GET"])
def get_bom_tree_nested():
    """
    Returns BOM data in UI-friendly nested format:

    BOM No / Parent
    ├── I / BUY ITEMS
    └── A / MAKE ITEMS
        ├── Process Routing
        └── Raw Material / Raw Material Options

    This is a new safe API and does not disturb existing /api/bom/bom_tree.
    """
    conn = None
    cursor = None

    try:
        page = int(request.args.get("page", 1))
        per_page = int(request.args.get("per_page", 50))
        offset = (page - 1) * per_page

        q = (request.args.get("q") or "").strip()
        bom_level = (request.args.get("bom_level") or "top").strip()
        make_buy = (request.args.get("make_buy") or "").strip()
        process_status = (request.args.get("process_status") or "").strip()
        raw_material = (request.args.get("raw_material") or "").strip()
        item_type = (request.args.get("item_type") or "").strip()
        process_name = (request.args.get("process_name") or "").strip()
        material = (request.args.get("material") or "").strip()
        size = (request.args.get("size") or "").strip()
        updated = (request.args.get("updated") or "").strip()

        # Backward compatibility for the previous quick-filter query params.
        legacy_make = request.args.get("make")
        legacy_process = request.args.get("process")
        if not make_buy and legacy_make in ("A", "I"):
            make_buy = legacy_make
        if not process_status and legacy_process == "yes":
            process_status = "has_process"
        elif not process_status and legacy_process == "no":
            process_status = "no_process"

        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        where = [
            "bl.bom_no IS NOT NULL",
            "bl.bom_no != ''",
        ]
        params = []

        if bom_level in ("", "top", "all"):
            if bom_level != "all":
                where.append("""
                    bl.parent_code NOT IN (
                        SELECT DISTINCT child_code
                        FROM bom_links
                        WHERE child_code IS NOT NULL
                          AND child_code != ''
                    )
                """)
        elif bom_level == "child":
            where.append("""
                bl.parent_code IN (
                    SELECT DISTINCT child_code
                    FROM bom_links
                    WHERE child_code IS NOT NULL
                      AND child_code != ''
                )
            """)
        elif bom_level == "raw":
            where.append("""
                bl.child_code NOT IN (
                    SELECT DISTINCT parent_code
                    FROM bom_links
                    WHERE parent_code IS NOT NULL
                      AND parent_code != ''
                )
            """)

        if q:
            import re

            if re.match(r"^B\d+$", q, re.IGNORECASE):
                where.append("bl.bom_no = %s")
                params.append(q.upper())
            else:
                where.append("""(
                    bl.parent_code LIKE %s OR
                    bl.child_code LIKE %s OR
                    pi.item_description LIKE %s OR
                    ci.item_description LIKE %s
                )""")
                like = f"%{q}%"
                params.extend([like, like, like, like])

        if make_buy in ("A", "I"):
            where.append("bl.make_buy = %s")
            params.append(make_buy)

        if process_status == "has_process":
            where.append("""EXISTS (
                SELECT 1
                FROM item_processes ip
                WHERE ip.item_code = bl.child_code
            )""")
        elif process_status == "no_process":
            where.append("""NOT EXISTS (
                SELECT 1
                FROM item_processes ip
                WHERE ip.item_code = bl.child_code
            )""")
        elif process_status == "incomplete_process":
            required_processes = [
                "Drawing",
                "Raw Material",
                "Cutting",
                "Quality Check",
                "Assembly",
                "Store",
            ]
            where.append("""EXISTS (
                SELECT 1
                FROM item_processes ip
                WHERE ip.item_code = bl.child_code
            )""")
            missing_clauses = []
            for required in required_processes:
                missing_clauses.append("""NOT EXISTS (
                    SELECT 1
                    FROM item_processes ip_req
                    JOIN processes p_req ON p_req.id = ip_req.process_id
                    WHERE ip_req.item_code = bl.child_code
                      AND LOWER(TRIM(p_req.process_name)) = LOWER(TRIM(%s))
                )""")
                params.append(required)
            where.append("(" + " OR ".join(missing_clauses) + ")")

        if raw_material == "has_raw_material":
            where.append("""bl.make_buy = 'A' AND EXISTS (
                SELECT 1
                FROM bom_links raw_bl
                WHERE raw_bl.parent_code = bl.child_code
            )""")
        elif raw_material == "no_raw_material":
            where.append("""bl.make_buy = 'A' AND NOT EXISTS (
                SELECT 1
                FROM bom_links raw_bl
                WHERE raw_bl.parent_code = bl.child_code
            )""")
        elif raw_material == "multiple_raw_material":
            where.append("""bl.make_buy = 'A' AND (
                SELECT COUNT(*)
                FROM bom_links raw_bl
                WHERE raw_bl.parent_code = bl.child_code
            ) >= 2""")
        elif raw_material == "cutting_missing":
            where.append("""bl.make_buy = 'A' AND EXISTS (
                SELECT 1
                FROM bom_links raw_bl
                WHERE raw_bl.parent_code = bl.child_code
                  AND (raw_bl.cutting_size IS NULL OR TRIM(raw_bl.cutting_size) = '')
            )""")

        if item_type in ("ASSEMBLY", "PART", "RAW_MATERIAL"):
            where.append("(ci.item_type = %s OR pi.item_type = %s)")
            params.extend([item_type, item_type])

        if process_name:
            where.append("""EXISTS (
                SELECT 1
                FROM item_processes ip_proc
                JOIN processes p_proc ON p_proc.id = ip_proc.process_id
                WHERE ip_proc.item_code = bl.child_code
                  AND p_proc.process_name = %s
            )""")
            params.append(process_name)

        if material:
            like = f"%{material}%"
            where.append("""(
                pi.material LIKE %s
                OR ci.material LIKE %s
                OR EXISTS (
                    SELECT 1
                    FROM bom_links raw_bl
                    LEFT JOIN items raw_i ON raw_i.item_code = raw_bl.child_code
                    WHERE raw_bl.parent_code = bl.child_code
                      AND (
                          raw_i.material LIKE %s
                          OR raw_i.item_description LIKE %s
                      )
                )
            )""")
            params.extend([like, like, like, like])

        if size:
            like = f"%{size}%"
            where.append("""(
                pi.size LIKE %s
                OR ci.size LIKE %s
                OR EXISTS (
                    SELECT 1
                    FROM bom_links raw_bl
                    LEFT JOIN items raw_i ON raw_i.item_code = raw_bl.child_code
                    WHERE raw_bl.parent_code = bl.child_code
                      AND raw_i.size LIKE %s
                )
            )""")
            params.extend([like, like, like])

        if updated == "today":
            where.append("(DATE(pi.updated_at) = CURDATE() OR DATE(ci.updated_at) = CURDATE())")
        elif updated == "week":
            where.append("(pi.updated_at >= DATE_SUB(CURDATE(), INTERVAL 7 DAY) OR ci.updated_at >= DATE_SUB(CURDATE(), INTERVAL 7 DAY))")
        elif updated == "month":
            where.append("(pi.updated_at >= DATE_SUB(CURDATE(), INTERVAL 30 DAY) OR ci.updated_at >= DATE_SUB(CURDATE(), INTERVAL 30 DAY))")
        elif updated == "never":
            where.append("""(
                pi.updated_at IS NULL
                OR ci.updated_at IS NULL
                OR pi.updated_at = pi.created_at
                OR ci.updated_at = ci.created_at
            )""")

        where_sql = "WHERE " + " AND ".join(where)

        # 1) Total BOM count
        cursor.execute(f"""
            SELECT COUNT(DISTINCT bl.bom_no) AS cnt
            FROM bom_links bl
            LEFT JOIN items pi ON pi.item_code = bl.parent_code
            LEFT JOIN items ci ON ci.item_code = bl.child_code
            {where_sql}
        """, params)

        total = cursor.fetchone()["cnt"]

        # 2) BOM numbers for current page
        cursor.execute(f"""
            SELECT DISTINCT bl.bom_no
            FROM bom_links bl
            LEFT JOIN items pi ON pi.item_code = bl.parent_code
            LEFT JOIN items ci ON ci.item_code = bl.child_code
            {where_sql}
            ORDER BY bl.bom_no ASC
            LIMIT %s OFFSET %s
        """, params + [per_page, offset])

        bom_nos = [row["bom_no"] for row in cursor.fetchall()]

        if not bom_nos:
            return jsonify({
                "success": True,
                "total": total,
                "page": page,
                "per_page": per_page,
                "data": [],
            })

        bom_placeholders = ",".join(["%s"] * len(bom_nos))

        # 3) First get root parent details for selected top-level BOM Nos.
        # Important:
        # Some direct Buy rows under the same parent have blank bom_no.
        # So after finding top-level parent_code, fetch children by parent_code,
        # not only by bom_no.
        cursor.execute(f"""
            SELECT DISTINCT
                bl.bom_no AS root_bom_no,
                bl.parent_code,
                pi.item_description AS parent_desc,
                pi.size AS parent_size,
                pi.material AS parent_material,
                pi.part_name AS parent_part,
                pi.item_type AS parent_type
            FROM bom_links bl
            LEFT JOIN items pi ON pi.item_code = bl.parent_code
            WHERE bl.bom_no IN ({bom_placeholders})
            ORDER BY bl.bom_no ASC
        """, bom_nos)

        root_rows = cursor.fetchall()

        root_meta_by_parent = {}
        for row in root_rows:
            parent_code = row.get("parent_code")
            if not parent_code:
                continue

            if parent_code not in root_meta_by_parent:
                root_meta_by_parent[parent_code] = {
                    "bom_no": row.get("root_bom_no") or "",
                    "parent_code": parent_code,
                    "parent_desc": row.get("parent_desc") or "",
                    "parent_size": row.get("parent_size") or "",
                    "parent_material": row.get("parent_material") or "",
                    "parent_part": row.get("parent_part") or "",
                    "parent_type": row.get("parent_type") or "",
                }

        root_parent_codes = list(root_meta_by_parent.keys())

        if not root_parent_codes:
            return jsonify({
                "success": True,
                "total": total,
                "page": page,
                "per_page": per_page,
                "data": [],
            })

        parent_placeholders = ",".join(["%s"] * len(root_parent_codes))

        # 3B) Fetch ALL direct children of the root parent.
        # This includes:
        # - A / Make rows with bom_no
        # - I / Buy rows with blank bom_no
        cursor.execute(f"""
            SELECT
                bl.id AS link_id,
                bl.bom_no AS child_bom_no,
                bl.parent_code,
                bl.child_code,
                bl.make_buy,
                bl.quantity,
                bl.uom,
                bl.cutting_size,
                bl.is_alternate,

                ci.item_description AS child_desc,
                ci.size AS child_size,
                ci.material AS child_material,
                ci.part_name AS child_part,
                ci.item_type AS child_type
            FROM bom_links bl
            LEFT JOIN items ci ON ci.item_code = bl.child_code
            WHERE bl.parent_code IN ({parent_placeholders})
            ORDER BY
                bl.parent_code ASC,
                CASE WHEN bl.make_buy = 'I' THEN 0 ELSE 1 END,
                COALESCE(bl.sr_no, 999999),
                bl.id,
                bl.child_code
        """, root_parent_codes)

        direct_rows = cursor.fetchall()

        make_codes = [
            row["child_code"]
            for row in direct_rows
            if row.get("make_buy") == "A" and row.get("child_code")
        ]

        process_map = _get_processes_for_items(cursor, make_codes)

        # 4) Raw material / child rows under every Make item
        raw_map = {}

        if make_codes:
            make_placeholders = ",".join(["%s"] * len(make_codes))

            cursor.execute(f"""
                SELECT
                    bl.id AS link_id,
                    bl.bom_no,
                    bl.parent_code,
                    bl.child_code,
                    bl.make_buy,
                    bl.quantity,
                    bl.uom,
                    bl.cutting_size,
                    bl.is_alternate,

                    ci.item_description AS child_desc,
                    ci.size AS child_size,
                    ci.material AS child_material,
                    ci.part_name AS child_part,
                    ci.item_type AS child_type
                FROM bom_links bl
                LEFT JOIN items ci ON ci.item_code = bl.child_code
                WHERE bl.parent_code IN ({make_placeholders})
                ORDER BY
                    bl.parent_code,
                    CASE WHEN bl.make_buy = 'I' THEN 0 ELSE 1 END,
                    COALESCE(bl.sr_no, 999999),
                    bl.id,
                    bl.child_code
            """, make_codes)

            for row in cursor.fetchall():
                parent_code = row.get("parent_code")
                raw_map.setdefault(parent_code, []).append({
                    "link_id": row.get("link_id"),
                    "bom_no": row.get("bom_no") or "",
                    "child_code": row.get("child_code") or "",
                    "child_desc": row.get("child_desc") or "",
                    "child_size": row.get("child_size") or "",
                    "child_material": row.get("child_material") or "",
                    "child_part": row.get("child_part") or "",
                    "child_type": row.get("child_type") or "",
                    "make_buy": row.get("make_buy") or "",
                    "quantity": str(row.get("quantity") or "1"),
                    "uom": row.get("uom") or "Nos.",
                    "cutting_size": row.get("cutting_size") or "",
                    "is_alternate": int(row.get("is_alternate") or 0),
                })

        # 5) Build UI-friendly nested structure
        from collections import OrderedDict

        tree = OrderedDict()

        # Create root BOM rows first
        for parent_code, meta in root_meta_by_parent.items():
            root_bom_no = meta.get("bom_no") or parent_code

            tree[root_bom_no] = {
                "bom_no": meta.get("bom_no") or "",
                "parent_code": parent_code,
                "parent_desc": meta.get("parent_desc") or "",
                "parent_size": meta.get("parent_size") or "",
                "parent_material": meta.get("parent_material") or "",
                "parent_part": meta.get("parent_part") or "",
                "parent_type": meta.get("parent_type") or "",
                "buy_items": [],
                "make_items": [],
            }

        for row in direct_rows:
            parent_code = row.get("parent_code") or ""
            meta = root_meta_by_parent.get(parent_code)

            if not meta:
                continue
            if make_buy in ("A", "I") and row.get("make_buy") != make_buy:
                continue

            root_bom_no = meta.get("bom_no") or parent_code

            child_bom_no = row.get("child_bom_no") or ""

            child = {
                "link_id": row.get("link_id"),
                "bom_no": child_bom_no,
                "child_code": row.get("child_code") or "",
                "child_desc": row.get("child_desc") or "",
                "child_size": row.get("child_size") or "",
                "child_material": row.get("child_material") or "",
                "child_part": row.get("child_part") or "",
                "child_type": row.get("child_type") or "",
                "make_buy": row.get("make_buy") or "",
                "quantity": str(row.get("quantity") or "1"),
                "uom": row.get("uom") or "Nos.",
                "cutting_size": row.get("cutting_size") or "",
                "is_alternate": int(row.get("is_alternate") or 0),
            }

            if row.get("make_buy") == "A":
                raw_materials = raw_map.get(row.get("child_code"), [])

                # Prefer child BOM No from raw-material BOM if available.
                # Example:
                # NAINR0000304 raw material belongs to B0000017,
                # so show B0000017 under the make item.
                if raw_materials:
                    child["bom_no"] = raw_materials[0].get("bom_no") or child_bom_no

                child["processes"] = process_map.get(row.get("child_code"), [])
                raw_bom_no = ""
                
                for raw in raw_materials:
                    if raw.get("bom_no"):
                        raw_bom_no = raw.get("bom_no")
                        break
                if raw_bom_no:
                    child["bom_no"] = raw_bom_no
                elif child_bom_no:
                    child["bom_no"] = child_bom_no
                child["raw_materials"] = raw_materials
                child["raw_material_title"] = (
                    "RAW MATERIAL OPTIONS"
                    if len(raw_materials) > 1
                    else "RAW MATERIAL"
                    if len(raw_materials) == 1
                    else "NO RAW MATERIAL FOUND"
                )

                tree[root_bom_no]["make_items"].append(child)

            else:
                tree[root_bom_no]["buy_items"].append(child)

        # 6) Review verdicts, so the UI needs no extra round trips
        _ensure_bom_review_tables(cursor)
        conn.commit()
        raw_rows = [raw for rows in raw_map.values() for raw in rows]
        line_reviews = _get_link_reviews(
            cursor, [r["link_id"] for r in direct_rows + raw_rows])
        assembly_reviews = _get_assembly_reviews(
            cursor, root_parent_codes + make_codes)
        for raw in raw_rows:
            raw["review"] = line_reviews.get(raw["link_id"])
        for bom in tree.values():
            bom["assembly_review"] = assembly_reviews.get(bom["parent_code"])
            for child in bom["buy_items"] + bom["make_items"]:
                child["review"] = line_reviews.get(child["link_id"])
                child["assembly_review"] = assembly_reviews.get(child["child_code"])

        return jsonify({
            "success": True,
            "permissions": _bom_review_permissions(),
            "total": total,
            "page": page,
            "per_page": per_page,
            "data": list(tree.values()),
        })

    except Error as e:
        return jsonify({"success": False, "error": str(e)}), 500

    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


# ── BOM Manufacturing Process Flow API ─────────────────────────────────────
# Bottom-up process sequence:
# childest - C item process first, then upper MAKE item processes.

@process_master_bp.route("/api/bom/process_flow/<bom_no>", methods=["GET"])
def get_bom_process_flow(bom_no):
    """
    Return manufacturing process sequence for a BOM No.

    Rule:
    1. Deepest / childest - C MAKE item processes first
    2. Then parent MAKE item processes
    3. Then upper parent MAKE item processes
    4. Root assembly can go to Store / Assembly after all sequence completes
    """
    conn = None
    cursor = None

    try:
        bom_no = (bom_no or "").strip().upper()

        if not bom_no:
            return jsonify({
                "success": False,
                "error": "BOM No is required"
            }), 400

        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            WITH RECURSIVE bom_tree AS (
                SELECT
                    bl.bom_no,
                    bl.parent_code,
                    pi.item_description AS parent_description,
                    bl.child_code,
                    ci.item_description AS child_description,
                    bl.make_buy,
                    bl.quantity,
                    bl.uom,
                    bl.cutting_size,
                    1 AS level_no,
                    CAST(CONCAT(bl.parent_code, ' > ', bl.child_code) AS CHAR(2000)) AS path_text
                FROM bom_links bl
                LEFT JOIN items pi
                    ON pi.item_code = bl.parent_code
                LEFT JOIN items ci
                    ON ci.item_code = bl.child_code
                WHERE bl.bom_no = %s

                UNION ALL

                SELECT
                    bl2.bom_no,
                    bl2.parent_code,
                    pi2.item_description AS parent_description,
                    bl2.child_code,
                    ci2.item_description AS child_description,
                    bl2.make_buy,
                    bl2.quantity,
                    bl2.uom,
                    bl2.cutting_size,
                    bt.level_no + 1 AS level_no,
                    CAST(CONCAT(bt.path_text, ' > ', bl2.child_code) AS CHAR(2000)) AS path_text
                FROM bom_tree bt
                JOIN bom_links bl2
                    ON bl2.parent_code = bt.child_code
                LEFT JOIN items pi2
                    ON pi2.item_code = bl2.parent_code
                LEFT JOIN items ci2
                    ON ci2.item_code = bl2.child_code
            ),

            ranked_items AS (
                SELECT
                    bt.*,
                    ROW_NUMBER() OVER (
                        PARTITION BY bt.child_code
                        ORDER BY bt.level_no DESC, LENGTH(bt.path_text) DESC
                    ) AS rn
                FROM bom_tree bt
                WHERE bt.make_buy = 'A'
            ),

            unique_items AS (
                SELECT *
                FROM ranked_items
                WHERE rn = 1
            ),

            process_flow AS (
                SELECT
                    ui.level_no,
                    ui.bom_no,
                    ui.parent_code,
                    ui.parent_description,
                    ui.child_code AS item_code,
                    ui.child_description AS item_description,
                    ui.make_buy,
                    CASE
                        WHEN TRIM(ui.child_description) REGEXP '[[:space:]]-[[:space:]]*C$'
                            THEN 'CHILDEST - C ITEM'
                        ELSE 'UPPER LEVEL ITEM'
                    END AS item_level_type,
                    ip.step_no,
                    p.process_name,
                    ui.path_text
                FROM unique_items ui
                JOIN item_processes ip
                    ON ip.item_code = ui.child_code
                JOIN processes p
                    ON p.id = ip.process_id
            )

            SELECT
                ROW_NUMBER() OVER (
                    ORDER BY
                        level_no DESC,
                        item_code,
                        step_no
                ) AS process_sequence,
                level_no,
                bom_no,
                parent_code,
                parent_description,
                item_code,
                item_description,
                item_level_type,
                step_no,
                process_name,
                path_text
            FROM process_flow
            ORDER BY
                level_no DESC,
                item_code,
                step_no
        """, (bom_no,))

        rows = cursor.fetchall()

        cursor.close()
        conn.close()

        return jsonify({
            "success": True,
            "bom_no": bom_no,
            "total_processes": len(rows),
            "process_flow": rows
        })

    except Error as e:
        if cursor:
            cursor.close()
        if conn:
            conn.close()
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500

# DEV-only central route integration. Original server OEE route editing stays intact.
from services.process_route_service import RouteError
from auth_utils import api_required, current_access

def _central_pm_enabled():
    from routes.job_cards import _central_route_release_enabled
    return _central_route_release_enabled()

def _central_pm_oee_request(data):
    # Every OEE context field emitted by the existing server editor is recognized.
    # The server UI always sends these keys, using null for ordinary PM edits.
    return (bool(str(data.get("oee_job_card_no") or "").strip())
            or str(data.get("oee_no_zone") or "").strip().lower() in ("1", "true", "yes")
            or bool(str(data.get("oee_current_wip") or "").strip())
            or bool(str(data.get("oee_no_zone_target_process") or "").strip()))

@api_required("page2")
def _central_pm_add_item():
    """Create a new item with optional process routing."""
    conn = cursor = None
    try:
        data = request.json
        item_code = (data.get("item_code") or "").strip()
        if not item_code:
            return jsonify({"success": False, "error": "Item code is required"}), 400

        conn = get_connection()
        conn.start_transaction(isolation_level="REPEATABLE READ")
        cursor = conn.cursor(dictionary=True)
        from services.process_route_sync import assert_safe_schema
        assert_safe_schema(cursor)

        # Check duplicate
        cursor.execute(
            "SELECT item_code FROM items WHERE item_code = %s FOR UPDATE", (item_code,))
        if cursor.fetchone():
            conn.rollback()
            return jsonify({"success": False, "error": f"Item '{item_code}' already exists"}), 400

        cursor.execute("""
            INSERT INTO items (item_code, item_description, item_type, make_default, material, size, part_name)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (
            item_code,
            data.get("item_description") or None,
            data.get("item_type", "PART"),
            data.get("make_default") or None,
            data.get("material") or None,
            data.get("size") or None,
            data.get("part_name") or None,
        ))

        # Add processes if provided
        processes = data.get("processes", [])
        sync = None
        if processes:
            sync = _central_save_item_processes(cursor, item_code, processes, origin="NEW_ITEM", remark="New Process Master item")

        conn.commit()
        return jsonify({"success": True, "message": f"Item '{item_code}' created!", "route_sync": sync})
    except Exception as e:
        if conn:
            conn.rollback()
        return jsonify({"success": False, "error": str(e)}), (409 if isinstance(e, RouteError) else 500)
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


@api_required("page2")
def _central_pm_update_item(item_code):
    """Update item details and process routing."""
    conn = None
    cursor = None
    try:
        data = request.json or {}
        change_remark = (data.get("change_remark") or "").strip()
        if not change_remark:
            return jsonify({"success": False, "error": "Remark / reason for change is required."}), 400

        # PROCESS_MASTER_OEE_ACTIVE_TAIL_SYNC_V4
        # When Process Master is opened from OEE, synchronize only
        # the originating Job Card instead of every historical JC.
        oee_job_card_no = str(
            data.get("oee_job_card_no")
            or ""
        ).strip()

        # PROCESS_MASTER_OEE_NO_ZONE_PROMOTE_V7
        oee_no_zone = str(
            data.get("oee_no_zone")
            or ""
        ).strip().lower() in (
            "1",
            "true",
            "yes",
        )

        oee_current_wip = str(
            data.get("oee_current_wip")
            or ""
        ).strip()


        conn = get_connection()
        conn.start_transaction(isolation_level="REPEATABLE READ")
        cursor = conn.cursor(dictionary=True)

        from services.process_route_sync import assert_safe_schema, update_master_route, sync_message
        assert_safe_schema(cursor)
        cursor.execute("SELECT item_code FROM items WHERE item_code = %s FOR UPDATE", (item_code,))
        cursor.fetchall()
        old_data = _get_item_snapshot(cursor, item_code)
        if not old_data:
            conn.rollback()
            return jsonify({"success": False, "error": "Item not found"}), 404

        # Existing audit table verified; no implicit-commit DDL here.

        cursor.execute("""
            UPDATE items
            SET item_description = %s,
                item_type = %s,
                make_default = %s,
                material = %s,
                size = %s,
                part_name = %s
            WHERE item_code = %s
        """, (
            data.get("item_description") or None,
            data.get("item_type", "PART"),
            data.get("make_default") or None,
            data.get("material") or None,
            data.get("size") or None,
            data.get("part_name") or None,
            item_code,
        ))

        # CENTRAL_MASTER_UPDATE_SYNC_V1: one guarded route writer.
        sync = {"synced": [], "legacy_deferred": [], "completed_preserved": [], "matching": [], "removed": 0, "added": 0}
        if "processes" in data:
            sync = update_master_route(
                cursor, item_code, data["processes"],
                actor=session.get("username") or session.get("full_name") or "System",
                remark=change_remark, origin="PROCESS_MASTER",
                oee_context=bool(oee_job_card_no),
            )

        new_data = _get_item_snapshot(cursor, item_code)
        changed_by = (
            session.get("username")
            or session.get("full_name")
            or "System"
        )

        cursor.execute("""
            INSERT INTO process_master_change_log
                (item_code, action_type, old_data, new_data, change_remark, changed_by)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (
            item_code,
            "UPDATE_ITEM",
            json.dumps(old_data, default=_json_default),
            json.dumps(new_data, default=_json_default),
            change_remark,
            changed_by,
        ))

        conn.commit()
        return jsonify({
            "success": True,
            "message": sync_message(sync),
            "route_sync": sync,
            "existing_job_card_process_rows_removed":
                sync["removed"],
        })
    except Exception as e:
        if conn:
            conn.rollback()
        return jsonify({"success": False, "error": str(e)}), (409 if isinstance(e, RouteError) else 500)
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


@api_required("page2")
def _central_pm_upload_confirm():
    """Save uploaded preview data to database."""
    conn = cursor = None
    code = ""
    try:
        rows = request.json.get("rows", [])
        if not rows:
            return jsonify({"success": False, "error": "No data to save"}), 400

        conn = get_connection()
        conn.start_transaction(isolation_level="REPEATABLE READ")
        cursor = conn.cursor(dictionary=True)
        _central_assert_bulk_route_schema(cursor)

        inserted = updated = links_added = errors = 0
        route_sync = []
        from services.process_route_sync import validate, keys
        from services.process_route_service import incoming_process_name
        seen_routes = {}
        for r in rows:
            code = (r.get("item_code") or "").strip()
            procs = r.get("processes", [])
            if code and procs:
                names = validate(tuple(incoming_process_name(n) for n in validate(procs)))
                k = code.casefold()
                if k in seen_routes and seen_routes[k] != keys(names):
                    raise RouteError("Conflicting bulk routes for " + code)
                seen_routes[k] = keys(names)

        for r in rows:
            code = (r.get("item_code") or "").strip()
            if not code:
                continue
            # Upsert item
            cursor.execute(
                "SELECT item_code FROM items WHERE item_code = %s FOR UPDATE", (code,))
            if cursor.fetchone():
                cursor.execute("""
                    UPDATE items
                    SET item_description = COALESCE(NULLIF(%s,''), item_description),
                        material = COALESCE(NULLIF(%s,''), material),
                        size = COALESCE(NULLIF(%s,''), size),
                        part_name = COALESCE(NULLIF(%s,''), part_name)
                    WHERE item_code = %s
                """, (
                    r.get("item_description", ""),
                    r.get("material", ""),
                    r.get("size", ""),
                    r.get("part_name", ""),
                    code,
                ))
                updated += 1
            else:
                item_type = r.get("item_type", "PART")
                if item_type not in ("ASSEMBLY", "PART", "RAW_MATERIAL"):
                    item_type = "PART"
                cursor.execute("""
                    INSERT INTO items (item_code, item_description, item_type, make_default, material, size, part_name)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                """, (
                    code,
                    r.get("item_description") or None,
                    item_type,
                    r.get("make_buy") if r.get(
                        "make_buy") in ("A", "I") else None,
                    r.get("material") or None,
                    r.get("size") or None,
                    r.get("part_name") or None,
                ))
                inserted += 1

            # Save processes
            procs = r.get("processes", [])
            if procs:
                route_sync.append({"item_code": code, **_central_save_item_processes(cursor, code, procs, origin="BULK_BOM", remark="Bulk BOM upload")})

            # Save BOM link if parent provided
            parent = (r.get("parent_code") or "").strip()
            if parent and parent != code:
                # Ensure parent exists
                cursor.execute(
                    "SELECT item_code FROM items WHERE item_code = %s", (parent,))
                if not cursor.fetchone():
                    cursor.execute(
                        "INSERT INTO items (item_code, item_type) VALUES (%s, 'ASSEMBLY')",
                        (parent,)
                    )
                # Check link doesn't exist
                cursor.execute(
                    "SELECT id FROM bom_links WHERE parent_code = %s AND child_code = %s",
                    (parent, code)
                )
                if not cursor.fetchone():
                    try:
                        qty = float(r.get("quantity", 1))
                    except (ValueError, TypeError):
                        qty = 1.0
                    cutting_size = _clean_cutting_size(
                        r.get("cutting_size")
                        or r.get("cutting size")
                        or r.get("CUTTING SIZE")
                        or r.get("Cutting Size")
                    )

                    cursor.execute("""
                        INSERT INTO bom_links (parent_code, child_code, make_buy, quantity, uom, cutting_size)
                        VALUES (%s, %s, %s, %s, %s, %s)
                    """, (
                        parent, code,
                        r.get("make_buy") if r.get(
                            "make_buy") in ("A", "I") else None,
                        qty,
                        r.get("uom", "NOS"),
                        cutting_size,
                    ))
                    links_added += 1



        conn.commit()

        return jsonify({
            "success": True,
            "message": f"{inserted} new, {updated} updated, {links_added} links added, {errors} errors.",
            "inserted": inserted,
            "updated": updated,
            "links_added": links_added,
            "errors": errors,
            "route_sync": route_sync,
        })
    except Exception as e:
        if conn:
            conn.rollback()
        return jsonify({"success": False, "error": f"Bulk BOM rolled back ({code}): {e}"}), (409 if isinstance(e, RouteError) else 500)
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


def _central_save_item_processes(cursor, item_code, process_names, *, origin, remark):
    """All new and bulk Process Master route writes use the shared service."""
    from services.process_route_sync import update_master_route
    return update_master_route(
        cursor, item_code, process_names,
        actor=session.get("username") or session.get("full_name") or "System",
        remark=remark, origin=origin,
    )


def _central_assert_bulk_route_schema(cursor):
    from services.process_route_sync import assert_safe_schema
    assert_safe_schema(cursor)
    cursor.execute("SELECT ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='bom_links'")
    row = cursor.fetchone()
    if not row or str(row.get("ENGINE") or "").lower() != "innodb":
        raise RouteError("Bulk BOM requires transactional bom_links.")
    cursor.execute("SELECT TRIGGER_NAME FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=DATABASE() AND EVENT_OBJECT_TABLE='bom_links'")
    if cursor.fetchall():
        raise RouteError("Unverified trigger on bom_links; bulk upload blocked.")


# ── BOM REVIEW + NODE MOVE ────────────────────────────────────────────────
# BOM_REVIEW_MOVE_V1
# Two capabilities: a verdict per BOM line plus an assembly sign-off, and
# moving a line to another parent. Moves apply at once, are logged in
# process_master_change_log as BOM_LINK_MOVE, and can be reverted from there.

BOM_REVIEW_KEY = "bom_review"
BOM_MOVE_KEY = "bom_move"
BOM_MOVE_ACTION = "BOM_LINK_MOVE"
_BOM_FINAL_STATUSES = ("CORRECT", "INCORRECT", "CORRECTED")
_bom_review_schema_ready = False


class BomMoveError(Exception):
    """A rejected review or move. The message is shown to the user."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _ensure_bom_review_tables(cursor):
    """Create the review tables and rights keys. The caller must commit."""
    global _bom_review_schema_ready
    if _bom_review_schema_ready:
        return

    _ensure_change_log_table(cursor)
    # parent_code and child_code are copied in so a verdict survives the
    # line being deleted later.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS bom_link_review (
            id INT AUTO_INCREMENT PRIMARY KEY,
            bom_link_id INT NOT NULL,
            parent_code VARCHAR(30),
            child_code VARCHAR(30),
            verdict ENUM('CORRECT','INCORRECT') NOT NULL,
            remark VARCHAR(1000) NULL,
            reviewed_by INT,
            reviewed_at DATETIME,
            UNIQUE KEY uq_blr_link (bom_link_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS bom_review (
            id INT AUTO_INCREMENT PRIMARY KEY,
            item_code VARCHAR(30) NOT NULL,
            bom_no VARCHAR(20) NULL,
            status ENUM('PENDING','IN_REVIEW','CORRECT','INCORRECT','CORRECTED') NOT NULL,
            remark VARCHAR(1000) NULL,
            reviewed_by INT,
            reviewed_at DATETIME,
            structure_version INT NOT NULL DEFAULT 0,
            UNIQUE KEY uq_br_item (item_code)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """)
    # Listed in Page Rights so Admin can grant each one separately.
    for key, label, order in (
        (BOM_REVIEW_KEY, "Process Master: BOM Review", 110),
        (BOM_MOVE_KEY, "Process Master: BOM Move", 111),
    ):
        cursor.execute("""
            INSERT IGNORE INTO system_pages
                (page_key, label, group_name, group_order, sort_order)
            VALUES (%s, %s, 'Existing JMS', 20, %s)
        """, (key, label, order))
        cursor.execute("""
            INSERT IGNORE INTO role_page_permissions (role, page_key, can_access)
            VALUES ('admin', %s, 1)
        """, (key,))
    _bom_review_schema_ready = True


def _bom_review_permissions():
    """What the signed-in user may do, for rendering only."""
    # app.py blocks every Plant Head write, so never offer the controls.
    if str(session.get("role") or "").strip().lower() == "plant_head":
        return {"review": False, "move": False}
    return {
        "review": current_access(BOM_REVIEW_KEY) == "full",
        "move": current_access(BOM_MOVE_KEY) == "full",
    }


def _bom_in(codes):
    return ",".join(["%s"] * len(codes))


def _get_link_reviews(cursor, link_ids):
    """Return {link_id: verdict details} for the given lines."""
    link_ids = [i for i in link_ids if i]
    if not link_ids:
        return {}
    cursor.execute(f"""
        SELECT r.bom_link_id, r.verdict, r.remark, r.reviewed_by, r.reviewed_at,
               COALESCE(NULLIF(u.full_name, ''), u.username) AS reviewer
        FROM bom_link_review r
        LEFT JOIN users u ON u.id = r.reviewed_by
        WHERE r.bom_link_id IN ({_bom_in(link_ids)})
    """, tuple(link_ids))
    return {
        r["bom_link_id"]: {
            "verdict": r["verdict"],
            "remark": r["remark"] or "",
            "reviewed_by": r["reviewed_by"],
            "reviewer": r["reviewer"] or "",
            "reviewed_at": r["reviewed_at"].strftime("%Y-%m-%d %H:%M")
            if r["reviewed_at"] else "",
        }
        for r in cursor.fetchall()
    }


def _get_assembly_reviews(cursor, item_codes):
    """Return {item_code: status, progress and structure_version}."""
    item_codes = list(dict.fromkeys(c for c in item_codes if c))
    if not item_codes:
        return {}
    marks = _bom_in(item_codes)
    result = {
        code: {
            "status": "PENDING", "structure_version": 0, "total": 0,
            "reviewed": 0, "incorrect": 0, "remark": "",
            "reviewer": "", "reviewed_at": "",
        }
        for code in item_codes
    }
    cursor.execute(f"""
        SELECT bl.parent_code, COUNT(*) AS total,
               COUNT(r.id) AS reviewed,
               COALESCE(SUM(r.verdict = 'INCORRECT'), 0) AS incorrect
        FROM bom_links bl
        LEFT JOIN bom_link_review r ON r.bom_link_id = bl.id
        WHERE bl.parent_code IN ({marks})
        GROUP BY bl.parent_code
    """, tuple(item_codes))
    for r in cursor.fetchall():
        if r["parent_code"] in result:
            result[r["parent_code"]].update(
                total=int(r["total"]), reviewed=int(r["reviewed"]),
                incorrect=int(r["incorrect"]))
    cursor.execute(f"""
        SELECT b.item_code, b.status, b.remark, b.reviewed_at, b.structure_version,
               COALESCE(NULLIF(u.full_name, ''), u.username) AS reviewer
        FROM bom_review b
        LEFT JOIN users u ON u.id = b.reviewed_by
        WHERE b.item_code IN ({marks})
    """, tuple(item_codes))
    for r in cursor.fetchall():
        if r["item_code"] in result:
            result[r["item_code"]].update(
                status=r["status"],
                structure_version=int(r["structure_version"]),
                remark=r["remark"] or "",
                reviewer=r["reviewer"] or "",
                reviewed_at=r["reviewed_at"].strftime("%Y-%m-%d %H:%M")
                if r["reviewed_at"] else "")
    for info in result.values():
        # A line added after sign-off reopens the review.
        if info["reviewed"] < info["total"] or not info["total"]:
            info["status"] = "IN_REVIEW" if info["reviewed"] else "PENDING"
        elif info["status"] == "PENDING":
            info["status"] = "IN_REVIEW"
    return result


def _bom_clean_text(value, label, required=False):
    text = str(value or "").strip()
    if required and not text:
        raise BomMoveError(f"{label} is required.")
    if len(text) > 1000:
        raise BomMoveError(f"{label} must be 1000 characters or fewer.")
    return text


def _bom_endpoint(work):
    """Run one review/move request in a transaction with uniform errors."""
    conn = cursor = None
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            data = {}
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        _ensure_bom_review_tables(cursor)
        conn.commit()
        payload = work(cursor, data)
        conn.commit()
        return jsonify({"success": True, **payload})
    except BomMoveError as e:
        if conn:
            conn.rollback()
        return jsonify({"success": False, "error": str(e)}), e.status
    except Error as e:
        if conn:
            conn.rollback()
        if getattr(e, "errno", None) == 1062:
            return jsonify({"success": False, "error":
                            "The target assembly already contains this item."}), 409
        return jsonify({"success": False, "error": str(e)}), 500
    finally:
        # Closing the connection also releases the move lock.
        if cursor:
            cursor.close()
        if conn:
            conn.close()


@process_master_bp.route("/api/bom/link/<int:link_id>/review", methods=["POST"])
@api_required(BOM_REVIEW_KEY)
def review_bom_link(link_id):
    """Record a CORRECT or INCORRECT verdict on one BOM line."""
    def work(cursor, data):
        verdict = str(data.get("verdict") or "").strip().upper()
        if verdict not in ("CORRECT", "INCORRECT"):
            raise BomMoveError("Verdict must be CORRECT or INCORRECT.")
        remark = str(data.get("remark") or "").strip()
        if verdict == "INCORRECT" and not remark:
            raise BomMoveError("A remark is required when a line is marked incorrect.")
        remark = _bom_clean_text(remark, "Remark")

        cursor.execute(
            "SELECT id, parent_code, child_code, bom_no FROM bom_links WHERE id = %s FOR UPDATE",
            (link_id,))
        link = cursor.fetchone()
        if not link:
            raise BomMoveError("BOM line not found. Reload the page.", 404)
        seen_parent = str(data.get("parent_code") or "").strip()
        if seen_parent and seen_parent != link["parent_code"]:
            raise BomMoveError(
                f"This line has moved to {link['parent_code']} since you opened the page. Reload and review it there.", 409)

        cursor.execute("""
            INSERT INTO bom_link_review
                (bom_link_id, parent_code, child_code, verdict, remark, reviewed_by, reviewed_at)
            VALUES (%s, %s, %s, %s, %s, %s, NOW())
            ON DUPLICATE KEY UPDATE
                parent_code = VALUES(parent_code), child_code = VALUES(child_code),
                verdict = VALUES(verdict), remark = VALUES(remark),
                reviewed_by = VALUES(reviewed_by), reviewed_at = VALUES(reviewed_at)
        """, (link_id, link["parent_code"], link["child_code"], verdict,
              remark or None, session.get("user_id")))
        # Any new verdict reopens an assembly that was already signed off.
        _set_bom_review_status(cursor, link["parent_code"], "IN_REVIEW")
        return {
            "link_id": link_id,
            "parent_code": link["parent_code"],
            "review": _get_link_reviews(cursor, [link_id]).get(link_id),
            "assembly_review": _get_assembly_reviews(
                cursor, [link["parent_code"]])[link["parent_code"]],
        }
    return _bom_endpoint(work)


def _bom_no_of(cursor, parent_code):
    cursor.execute("""
        SELECT MAX(NULLIF(bom_no, '')) AS bom_no FROM bom_links WHERE parent_code = %s
    """, (parent_code,))
    return cursor.fetchone()["bom_no"]


def _set_bom_review_status(cursor, item_code, status, remark=None, signed=False):
    cursor.execute("""
        INSERT INTO bom_review (item_code, bom_no, status, remark, reviewed_by, reviewed_at)
        VALUES (%s, %s, %s, %s, %s, IF(%s, NOW(), NULL))
        ON DUPLICATE KEY UPDATE
            bom_no = VALUES(bom_no), status = VALUES(status), remark = VALUES(remark),
            reviewed_by = VALUES(reviewed_by), reviewed_at = VALUES(reviewed_at)
    """, (item_code, _bom_no_of(cursor, item_code), status, remark or None,
          session.get("user_id") if signed else None, 1 if signed else 0))


def _bom_structure_was_corrected(cursor, item_code):
    """True when logged moves leave this assembly different from how it began."""
    cursor.execute("""
        SELECT old_data, new_data FROM process_master_change_log
        WHERE action_type = %s ORDER BY id
    """, (BOM_MOVE_ACTION,))
    span = {}
    for row in cursor.fetchall():
        old = _parse_json_column(row["old_data"]) or {}
        new = _parse_json_column(row["new_data"]) or {}
        first = span.get(old.get("link_id"), (old.get("parent_code"),))[0]
        span[old.get("link_id")] = (first, new.get("parent_code"))
    return any(a != b and item_code in (a, b) for a, b in span.values())


@process_master_bp.route("/api/bom/item/<item_code>/review", methods=["POST"])
@api_required(BOM_REVIEW_KEY)
def review_bom_assembly(item_code):
    """Sign off one assembly once every line directly under it has a verdict."""
    def work(cursor, data):
        remark = _bom_clean_text(data.get("remark"), "Remark")
        cursor.execute("""
            SELECT bl.id, bl.parent_code, r.verdict
            FROM bom_links bl LEFT JOIN bom_link_review r ON r.bom_link_id = bl.id
            WHERE bl.parent_code = %s FOR UPDATE
        """, (item_code,))
        lines = cursor.fetchall()
        if not lines:
            raise BomMoveError(f"{item_code} has no BOM lines to review.", 404)
        code = lines[0]["parent_code"]
        missing = sum(1 for r in lines if not r["verdict"])
        if missing:
            raise BomMoveError(
                f"{missing} of {len(lines)} lines under {code} have no verdict yet.")
        if any(r["verdict"] == "INCORRECT" for r in lines):
            status = "INCORRECT"
        elif _bom_structure_was_corrected(cursor, code):
            status = "CORRECTED"
        else:
            status = "CORRECT"
        _set_bom_review_status(cursor, code, status, remark, signed=True)
        return {
            "item_code": code,
            "assembly_review": _get_assembly_reviews(cursor, [code])[code],
        }
    return _bom_endpoint(work)


# ── Move validation ───────────────────────────────────────────────────────

def _get_bom_ancestors(cursor, item_code):
    cursor.execute(
        _BOM_ANCESTORS_CTE + "SELECT ancestor FROM ancestors", (item_code,))
    return {r["ancestor"] for r in cursor.fetchall()}


def _get_top_levels(cursor, codes):
    codes = list(codes)
    cursor.execute(
        f"SELECT DISTINCT child_code FROM bom_links WHERE child_code IN ({_bom_in(codes)})",
        tuple(codes))
    return set(codes) - {r["child_code"] for r in cursor.fetchall()}


def _get_bom_link(cursor, link_id, lock=False):
    cursor.execute(
        "SELECT * FROM bom_links WHERE id = %s" + (" FOR UPDATE" if lock else ""),
        (link_id,))
    link = cursor.fetchone()
    if not link:
        raise BomMoveError("BOM line not found. Reload the page.", 404)
    return link


def _get_move_group(cursor, link):
    """The line plus the alternates that must travel with it, primary first."""
    if int(link.get("is_alternate") or 0):
        raise BomMoveError(
            f"{link['child_code']} is an alternate. Alternates follow their primary, so move the primary line instead.")
    cursor.execute("""
        SELECT * FROM bom_links
        WHERE parent_code = %s AND make_buy <=> %s
        ORDER BY COALESCE(sr_no, 999999), id
    """, (link["parent_code"], link["make_buy"]))
    siblings = cursor.fetchall()
    alternates = [r for r in siblings if int(r["is_alternate"] or 0)]
    if alternates and len(siblings) - len(alternates) > 1:
        # bom_links does not record which primary an alternate belongs to.
        kind = {"A": "MAKE", "I": "BUY"}.get(link["make_buy"], "")
        names = ", ".join(r["child_code"] for r in alternates)
        raise BomMoveError(
            f"Cannot move {link['child_code']}: {link['parent_code']} has several {kind} lines and alternate {names}, "
            "and the BOM does not record which line the alternate belongs to.")
    return [link] + alternates


def _check_move_target(cursor, group, target_code):
    """Validate the target for every line in the group. Returns its real code."""
    cursor.execute("""
        SELECT i.item_code, i.item_type, i.make_default,
               EXISTS(SELECT 1 FROM bom_links a WHERE a.child_code = i.item_code AND a.make_buy = 'A') AS used_make,
               EXISTS(SELECT 1 FROM bom_links b WHERE b.child_code = i.item_code AND b.make_buy = 'I') AS used_buy
        FROM items i WHERE i.item_code = %s
    """, (target_code,))
    item = cursor.fetchone()
    if not item:
        raise BomMoveError(f"Target parent '{target_code}' was not found in items.", 404)
    target = item["item_code"]
    made = item["make_default"] == "A" or item["used_make"]
    bought = item["make_default"] == "I" or item["used_buy"]
    if item["item_type"] == "RAW_MATERIAL":
        raise BomMoveError(f"{target} is a raw material and cannot hold BOM lines.")
    if bought and not made:
        raise BomMoveError(f"{target} is a BUY item and cannot hold BOM lines.")
    if item["item_type"] != "ASSEMBLY" and not made:
        raise BomMoveError(f"{target} is not an assembly or a MAKE part, so it cannot hold BOM lines.")

    if target == group[0]["parent_code"]:
        raise BomMoveError(f"{group[0]['child_code']} is already under {target}.")
    above_target = _get_bom_ancestors(cursor, target) | {target}
    for row in group:
        if row["child_code"] in above_target:
            raise BomMoveError(
                f"Cannot move {row['child_code']} under {target}: this would create a circular reference.")
    for row in group:
        cursor.execute(
            "SELECT 1 AS found FROM bom_links WHERE parent_code = %s AND child_code = %s",
            (target, row["child_code"]))
        if cursor.fetchone():
            raise BomMoveError(
                f"{target} already contains {row['child_code']}. Nothing was moved or merged.", 409)
    return target, above_target


def _bom_order_ids(cursor, parent_code):
    """Line ids of a parent in display order, locked for the move."""
    cursor.execute("""
        SELECT id FROM bom_links WHERE parent_code = %s
        ORDER BY COALESCE(sr_no, 999999), id FOR UPDATE
    """, (parent_code,))
    return [r["id"] for r in cursor.fetchall()]


def _resequence_bom_lines(cursor, ordered_ids):
    for sr_no, link_id in enumerate(ordered_ids, start=1):
        cursor.execute(
            "UPDATE bom_links SET sr_no = %s WHERE id = %s AND NOT (sr_no <=> %s)",
            (sr_no, link_id, sr_no))


def _bom_link_snapshot(link, position):
    return {
        "link_id": link["id"],
        "parent_code": link["parent_code"],
        "bom_no": link["bom_no"],
        "sr_no": link["sr_no"],
        "position": position,
        "quantity": str(link["quantity"]),
        "uom": link["uom"],
        "cutting_size": link["cutting_size"],
    }


def _find_move_by_request(cursor, request_id):
    """The logged result of an earlier move call, or None."""
    cursor.execute("""
        SELECT id, item_code, old_data, new_data FROM process_master_change_log
        WHERE action_type = %s
          AND JSON_UNQUOTE(JSON_EXTRACT(new_data, '$.request_id')) = %s
        ORDER BY id
    """, (BOM_MOVE_ACTION, request_id))
    rows = cursor.fetchall()
    if not rows:
        return None
    old = _parse_json_column(rows[0]["old_data"])
    new = _parse_json_column(rows[0]["new_data"])
    return {
        "change_id": rows[0]["id"],
        "change_ids": [r["id"] for r in rows],
        "link_id": old["link_id"],
        "moved": [r["item_code"] for r in rows],
        "old_parent_code": old["parent_code"],
        "new_parent_code": new["parent_code"],
        "root_code": new["root_code"],
        "structure_version": new["structure_version"],
        "affected_top_level": new["affected_top_level"],
        "reverts_change_id": new.get("reverts_change_id"),
    }


def _take_bom_move_lock(cursor):
    """One structural change at a time, released when the connection closes.

    Two moves that are each valid alone could otherwise form a loop together.
    Must run before any other read, so the transaction sees the latest data.
    """
    cursor.execute("SELECT GET_LOCK('jms_bom_link_move', 10) AS got")
    if not cursor.fetchone()["got"]:
        raise BomMoveError("Another BOM move is in progress. Try again.", 409)


def _run_bom_move(cursor, data, link_id, target_code, revert=None):
    """Validate and apply one move. revert is the parsed log row being undone."""
    reason = _bom_clean_text(data.get("reason"), "Reason", required=True)
    request_id = str(data.get("request_id") or "").strip()
    if not request_id or len(request_id) > 64:
        raise BomMoveError("request_id is required (64 characters or fewer).")
    target_code = str(target_code or "").strip()
    if not target_code:
        raise BomMoveError("new_parent_code is required.")
    try:
        seen_version = int(data.get("structure_version"))
    except (TypeError, ValueError):
        raise BomMoveError("structure_version is required.")

    # A repeat of a request that already succeeded returns that result.
    done = _find_move_by_request(cursor, request_id)
    if done:
        same = (done["link_id"] == link_id
                and done["new_parent_code"].upper() == target_code.upper()
                and done["reverts_change_id"] == (revert["id"] if revert else None))
        if not same:
            raise BomMoveError("This request_id was already used for a different move.", 409)
        return {**done, "replayed": True}

    link = _get_bom_link(cursor, link_id, lock=True)
    old_parent = link["parent_code"]
    above_old = _get_bom_ancestors(cursor, old_parent) | {old_parent}

    # The assembly the user was looking at. Without it, it must be unambiguous.
    root = str(data.get("root_code") or (revert or {}).get("root_code") or "").strip()
    if not root:
        tops = _get_top_levels(cursor, above_old)
        if len(tops) != 1:
            raise BomMoveError(
                f"{old_parent} is used by {len(tops)} top-level assemblies. Send root_code to say which one is open.")
        root = tops.pop()
    stale = BomMoveError(
        f"The structure of {root} has changed since you opened it. Reload the page and try again.", 409)
    if root not in above_old:
        raise stale
    cursor.execute(
        "SELECT structure_version FROM bom_review WHERE item_code = %s FOR UPDATE", (root,))
    row = cursor.fetchone()
    if seen_version != (int(row["structure_version"]) if row else 0):
        raise stale

    if revert:
        # The log already says exactly which lines travelled together.
        if revert["reverted_by"]:
            raise BomMoveError(
                f"Change #{revert['id']} was already reverted by change #{revert['reverted_by']}.", 409)
        group = [link] + [
            _get_bom_link(cursor, i, lock=True) for i in revert["alternate_link_ids"]]
        if any(r["parent_code"] != revert["new_parent_code"] for r in group):
            raise BomMoveError(
                f"{link['child_code']} has been moved again since change #{revert['id']}. Revert the later move first.", 409)
    else:
        group = _get_move_group(cursor, link)

    target, above_target = _check_move_target(cursor, group, target_code)
    if root not in above_target:
        raise BomMoveError(f"{target} is not part of {root}. Choose a parent inside the same assembly.")

    moved_ids = [r["id"] for r in group]
    old_order = _bom_order_ids(cursor, old_parent)
    new_order = _bom_order_ids(cursor, target)
    before = [_bom_link_snapshot(r, old_order.index(r["id"]) + 1) for r in group]
    if revert:
        for place, moved_id in sorted(
                (revert["positions"][i], i) for i in moved_ids):
            new_order.insert(place - 1, moved_id)
    else:
        new_order += moved_ids

    # bom_no names the parent's BOM, so a numbered line takes its new parent's.
    target_bom_no = _bom_no_of(cursor, target)
    for r in group:
        bom_no = revert["bom_nos"][r["id"]] if revert else (
            target_bom_no if r["bom_no"] else r["bom_no"])
        cursor.execute(
            "UPDATE bom_links SET parent_code = %s, bom_no = %s WHERE id = %s",
            (target, bom_no, r["id"]))
    _resequence_bom_lines(cursor, [i for i in old_order if i not in moved_ids])
    _resequence_bom_lines(cursor, new_order)

    # Every assembly above either parent now has a different structure.
    affected = above_old | above_target
    for code in sorted(affected):
        cursor.execute("""
            INSERT INTO bom_review (item_code, status, structure_version)
            VALUES (%s, 'PENDING', 1)
            ON DUPLICATE KEY UPDATE structure_version = structure_version + 1
        """, (code,))
    cursor.execute("""
        DELETE r FROM bom_link_review r JOIN bom_links bl ON bl.id = r.bom_link_id
        WHERE bl.parent_code IN (%s, %s)
    """, (old_parent, target))
    for code in (old_parent, target):
        _set_bom_review_status(cursor, code, "PENDING")
    cursor.execute("SELECT structure_version FROM bom_review WHERE item_code = %s", (root,))
    new_version = int(cursor.fetchone()["structure_version"])
    top_count = len(_get_top_levels(cursor, affected))

    for index, r in enumerate(group):
        after = _bom_link_snapshot(
            _get_bom_link(cursor, r["id"]), new_order.index(r["id"]) + 1)
        after.update(
            request_id=request_id, root_code=root, structure_version=new_version,
            affected_top_level=top_count)
        if index == 0:
            after["alternate_link_ids"] = moved_ids[1:]
            if revert:
                after["reverts_change_id"] = revert["id"]
        else:
            after["primary_link_id"] = group[0]["id"]
        cursor.execute("""
            INSERT INTO process_master_change_log
                (item_code, action_type, old_data, new_data, change_remark, changed_by)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (
            r["child_code"], BOM_MOVE_ACTION,
            json.dumps(before[index], default=_json_default),
            json.dumps(after, default=_json_default),
            reason,
            session.get("username") or session.get("full_name") or "System",
        ))
    return {**_find_move_by_request(cursor, request_id), "replayed": False}


@process_master_bp.route("/api/bom/link/<int:link_id>/move", methods=["POST"])
@api_required(BOM_MOVE_KEY)
def move_bom_link(link_id):
    """Move a BOM line, with its alternates, to another parent."""
    def work(cursor, data):
        _take_bom_move_lock(cursor)
        return _run_bom_move(cursor, data, link_id, data.get("new_parent_code"))
    return _bom_endpoint(work)


@process_master_bp.route("/api/bom/change/<int:change_log_id>/revert", methods=["POST"])
@api_required(BOM_MOVE_KEY)
def revert_bom_change(change_log_id):
    """Undo one BOM_LINK_MOVE by applying and logging the inverse move."""
    def work(cursor, data):
        _take_bom_move_lock(cursor)
        cursor.execute("""
            SELECT id, action_type, old_data, new_data
            FROM process_master_change_log WHERE id = %s
        """, (change_log_id,))
        row = cursor.fetchone()
        if not row:
            raise BomMoveError(f"Change #{change_log_id} was not found.", 404)
        if row["action_type"] != BOM_MOVE_ACTION:
            raise BomMoveError(f"Change #{change_log_id} is not a BOM move and cannot be reverted here.")
        old = _parse_json_column(row["old_data"])
        new = _parse_json_column(row["new_data"])
        if new.get("primary_link_id"):
            raise BomMoveError(
                "This row is an alternate that moved with its primary. Revert the primary's change instead.")
        cursor.execute("""
            SELECT id, old_data, new_data FROM process_master_change_log
            WHERE action_type = %s AND JSON_EXTRACT(new_data, '$.request_id') = JSON_EXTRACT(%s, '$.request_id')
        """, (BOM_MOVE_ACTION, json.dumps({"request_id": new["request_id"]})))
        olds = [_parse_json_column(r["old_data"]) for r in cursor.fetchall()]
        cursor.execute("""
            SELECT MAX(id) AS id FROM process_master_change_log
            WHERE action_type = %s AND JSON_EXTRACT(new_data, '$.reverts_change_id') = %s
        """, (BOM_MOVE_ACTION, change_log_id))
        reverted_by = cursor.fetchone()["id"]
        return _run_bom_move(
            cursor, data, old["link_id"], old["parent_code"],
            revert={
                "id": change_log_id,
                "reverted_by": reverted_by,
                "root_code": new["root_code"],
                "new_parent_code": new["parent_code"],
                "alternate_link_ids": new.get("alternate_link_ids") or [],
                "positions": {o["link_id"]: o["position"] for o in olds},
                "bom_nos": {o["link_id"]: o["bom_no"] for o in olds},
            })
    return _bom_endpoint(work)


@process_master_bp.route("/api/bom/link/<int:link_id>/move-options", methods=["GET"])
@api_required(BOM_MOVE_KEY)
def get_bom_move_options(link_id):
    """Possible parents inside one assembly, with the quantity effect of each."""
    def work(cursor, data):
        from decimal import Decimal
        root = (request.args.get("root_code") or "").strip()
        link = _get_bom_link(cursor, link_id)
        group = _get_move_group(cursor, link)
        above_old = _get_bom_ancestors(cursor, link["parent_code"]) | {link["parent_code"]}
        if root not in above_old:
            raise BomMoveError("This line is no longer part of that assembly. Reload the page.", 409)

        cursor.execute("""
            WITH RECURSIVE below AS (
                SELECT child_code AS code FROM bom_links WHERE parent_code = %s
                UNION
                SELECT bl.child_code FROM below b JOIN bom_links bl ON bl.parent_code = b.code
            )
            SELECT parent_code, child_code, quantity FROM bom_links
            WHERE parent_code = %s OR parent_code IN (SELECT code FROM below)
        """, (root, root))
        used_in = {}
        codes = {root}
        for r in cursor.fetchall():
            used_in.setdefault(r["child_code"], []).append((r["parent_code"], r["quantity"]))
            codes.add(r["child_code"])

        memo = {root: Decimal(1)}

        def per_root(code, path=()):
            """How many of an item one top assembly needs, over all its paths."""
            if code not in memo:
                if code in path:
                    return Decimal(0)
                memo[code] = sum(
                    (per_root(p, path + (code,)) * (q or 0) for p, q in used_in.get(code, [])),
                    Decimal(0))
            return memo[code]

        cursor.execute(
            f"SELECT item_code, item_description FROM items WHERE item_code IN ({_bom_in(codes)})",
            tuple(codes))
        names = {r["item_code"]: r["item_description"] or "" for r in cursor.fetchall()}

        targets = []
        for code in sorted(codes, key=lambda c: (c != root, c)):
            if code == link["parent_code"]:
                continue
            entry = {"item_code": code, "description": names.get(code, "")}
            try:
                _, above = _check_move_target(cursor, group, code)
            except BomMoveError as e:
                # Duplicates stay visible so it is clear why they are not offered.
                if e.status != 409:
                    continue
                entry["unavailable"] = str(e)
            else:
                entry["effective_after"] = str(per_root(code) * (link["quantity"] or 0))
                entry["affected_top_level"] = len(_get_top_levels(cursor, above_old | above))
            targets.append(entry)

        cursor.execute("""
            SELECT COUNT(*) AS n FROM bom_links
            WHERE parent_code = %s AND NULLIF(bom_no, '') IS NOT NULL
              AND id NOT IN (""" + _bom_in(group) + ")",
            (link["parent_code"], *[r["id"] for r in group]))
        return {
            "link": {
                "link_id": link["id"], "child_code": link["child_code"],
                "description": names.get(link["child_code"], ""),
                "parent_code": link["parent_code"],
                "quantity": str(link["quantity"]), "uom": link["uom"] or "Nos.",
            },
            "root_code": root,
            "effective_before": str(per_root(link["parent_code"]) * (link["quantity"] or 0)),
            "alternates": [r["child_code"] for r in group[1:]],
            # The tree lists parents by BOM number, so losing it hides them.
            "hides_old_parent": bool(link["bom_no"]) and not cursor.fetchone()["n"],
            "targets": targets,
        }
    return _bom_endpoint(work)
