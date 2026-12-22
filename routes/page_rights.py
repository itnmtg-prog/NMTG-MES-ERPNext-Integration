# NMTG_PAGE_RIGHTS_API_V1
"""
Admin API for page rights allocation.

Reads and writes:
    system_pages           the page catalogue
    role_page_permissions  per role defaults
    user_page_overrides    per user exceptions

Rule, matching routes/page_access.py:
    user override, else role default, else denied.

A user override is stored ONLY where it differs from the role
default. Ticking a page back to its role value deletes the
override so the user resumes inheriting, which is what keeps a
later role change flowing through to everybody.
"""

from flask import (Blueprint, jsonify, request, session,
                   render_template, redirect, url_for)
from db import get_connection

bp = Blueprint("page_rights", __name__)


def _is_admin():
    return str(session.get("role") or "").strip().lower() == "admin"


def _guard():
    if not session.get("user_id"):
        return jsonify(success=False, error="Login required"), 401
    if not _is_admin():
        return jsonify(success=False, error="Admin access required"), 403
    return None


def _catalog(cur):
    cur.execute("""
        SELECT page_key, label, group_name, group_order, sort_order
        FROM system_pages
        WHERE is_active = 1
        ORDER BY group_order, sort_order, label
    """)
    pages = cur.fetchall() or []

    groups = []
    index = {}
    for page in pages:
        name = str(page.get("group_name") or "Other")
        if name not in index:
            index[name] = {"group": name, "pages": []}
            groups.append(index[name])
        index[name]["pages"].append({
            "page_key": page["page_key"],
            "label": page["label"],
        })
    return pages, groups


def _roles(cur):
    cur.execute("""
        SELECT LOWER(TRIM(role)) AS role, COUNT(*) AS users
        FROM users
        WHERE NULLIF(TRIM(role), '') IS NOT NULL
        GROUP BY LOWER(TRIM(role))
        ORDER BY role
    """)
    return [
        {"role": r["role"], "users": int(r["users"] or 0)}
        for r in (cur.fetchall() or [])
    ]


@bp.get("/api/page-rights/catalog")
def catalog():
    blocked = _guard()
    if blocked:
        return blocked

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        pages, groups = _catalog(cur)
        return jsonify(
            success=True,
            groups=groups,
            page_count=len(pages),
            roles=_roles(cur),
        )
    finally:
        cur.close()
        conn.close()


@bp.get("/api/page-rights/roles")
def role_matrix():
    blocked = _guard()
    if blocked:
        return blocked

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT role, page_key
            FROM role_page_permissions
            WHERE can_access = 1
        """)
        matrix = {}
        for row in cur.fetchall() or []:
            matrix.setdefault(row["role"], []).append(row["page_key"])
        return jsonify(success=True, matrix=matrix)
    finally:
        cur.close()
        conn.close()


@bp.post("/api/page-rights/roles")
def save_role_matrix():
    blocked = _guard()
    if blocked:
        return blocked

    payload = request.get_json(silent=True) or {}
    role = str(payload.get("role") or "").strip().lower()
    keys = payload.get("page_keys")

    if not role:
        return jsonify(success=False, error="Role is required"), 400
    if not isinstance(keys, list):
        return jsonify(success=False, error="page_keys must be a list"), 400

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT page_key FROM system_pages WHERE is_active = 1
        """)
        valid = {r["page_key"] for r in (cur.fetchall() or [])}
        wanted = {str(k).strip() for k in keys} & valid

        cur.execute(
            "DELETE FROM role_page_permissions WHERE role = %s", (role,)
        )
        for key in sorted(wanted):
            cur.execute("""
                INSERT INTO role_page_permissions (role, page_key, can_access)
                VALUES (%s, %s, 1)
            """, (role, key))

        conn.commit()
        return jsonify(success=True, role=role, granted=len(wanted))
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


@bp.get("/api/page-rights/user/<int:user_id>")
def user_rights(user_id):
    blocked = _guard()
    if blocked:
        return blocked

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT id, username, full_name, LOWER(TRIM(role)) AS role
            FROM users WHERE id = %s
        """, (user_id,))
        user = cur.fetchone()
        if not user:
            return jsonify(success=False, error="User not found"), 404

        cur.execute("""
            SELECT sp.page_key,
                   COALESCE(rp.can_access, 0) AS role_default,
                   uo.can_access             AS override
            FROM system_pages sp
            LEFT JOIN role_page_permissions rp
              ON rp.role = %s AND rp.page_key = sp.page_key
            LEFT JOIN user_page_overrides uo
              ON uo.user_id = %s AND uo.page_key = sp.page_key
            WHERE sp.is_active = 1
        """, (user["role"], user_id))

        state = {}
        for row in cur.fetchall() or []:
            role_default = int(row["role_default"] or 0)
            override = row["override"]
            effective = (
                int(override) if override is not None else role_default
            )
            state[row["page_key"]] = {
                "role_default": role_default,
                "overridden": override is not None,
                "allowed": effective,
            }

        return jsonify(success=True, user=user, state=state)
    finally:
        cur.close()
        conn.close()


@bp.post("/api/page-rights/user/<int:user_id>")
def save_user_rights(user_id):
    blocked = _guard()
    if blocked:
        return blocked

    payload = request.get_json(silent=True) or {}
    allowed = payload.get("allowed")
    if not isinstance(allowed, list):
        return jsonify(success=False, error="allowed must be a list"), 400

    wanted = {str(k).strip() for k in allowed}

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT LOWER(TRIM(role)) AS role FROM users WHERE id = %s
        """, (user_id,))
        row = cur.fetchone()
        if not row:
            return jsonify(success=False, error="User not found"), 404
        role = row["role"]

        cur.execute("""
            SELECT sp.page_key, COALESCE(rp.can_access, 0) AS role_default
            FROM system_pages sp
            LEFT JOIN role_page_permissions rp
              ON rp.role = %s AND rp.page_key = sp.page_key
            WHERE sp.is_active = 1
        """, (role,))

        kept = 0
        cleared = 0

        for page in cur.fetchall() or []:
            key = page["page_key"]
            role_default = int(page["role_default"] or 0)
            desired = 1 if key in wanted else 0

            if desired == role_default:
                cur.execute("""
                    DELETE FROM user_page_overrides
                    WHERE user_id = %s AND page_key = %s
                """, (user_id, key))
                cleared += 1
            else:
                cur.execute("""
                    INSERT INTO user_page_overrides
                        (user_id, page_key, can_access, note)
                    VALUES (%s, %s, %s, 'set from Page Rights')
                    ON DUPLICATE KEY UPDATE
                        can_access = VALUES(can_access),
                        note = VALUES(note)
                """, (user_id, key, desired))
                kept += 1

        conn.commit()
        return jsonify(
            success=True, overrides=kept, inherited=cleared
        )
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()

@bp.get("/api/page-rights/users")
def users_list():
    blocked = _guard()
    if blocked:
        return blocked

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT id, username, full_name, LOWER(TRIM(role)) AS role
            FROM users
            WHERE NULLIF(TRIM(username), '') IS NOT NULL
            ORDER BY LOWER(TRIM(role)), username
        """)
        return jsonify(success=True, users=cur.fetchall() or [])
    finally:
        cur.close()
        conn.close()


@bp.get("/page-rights")
def page_rights_screen():
    if not session.get("user_id"):
        return redirect(url_for("auth.login"))
    if not _is_admin():
        return redirect(url_for("pages.welcome"))
    return render_template("page_rights.html", active_page="page_rights")


# NMTG_SERVER_PAGE_RIGHTS_ENDPOINT_COMPAT_V2
bp.add_url_rule(
    '/page-rights',
    endpoint='page',
    view_func=page_rights_screen
)
