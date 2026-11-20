# NMTG_PAGE_RIGHTS_API_V1
"""
Admin API for page rights allocation.

Reads and writes:
    system_pages           the page catalogue
    role_page_permissions  per role defaults
    user_page_overrides    per user exceptions

Rule, matching routes/page_access.py:
    user override, else role default, else denied.
Attendance is selected by user only: it never inherits a role grant.

A user override is stored ONLY where it differs from the role
default. Ticking a page back to its role value deletes the
override so the user resumes inheriting, which is what keeps a
later role change flowing through to everybody. Attendance always
uses a denied role default, so an explicit grant is retained.
"""

import secrets
from hmac import compare_digest
from urllib.parse import urlsplit

from flask import (Blueprint, jsonify, request, session,
                   render_template, redirect, url_for)
from db import get_connection

bp = Blueprint("page_rights", __name__)
USER_ONLY_PAGES = frozenset({"attendance"})
CSRF_SESSION_KEY = "_page_rights_csrf"


@bp.after_request
def _no_cache(response):
    # Permission state and the session-bound CSRF token must not be cached.
    response.headers["Cache-Control"] = "no-store"
    return response


def _is_admin():
    """Recheck the account, including role changes made after login."""
    user_id = session.get("user_id")
    if isinstance(user_id, bool):
        return False
    try:
        user_id = int(user_id)
    except (TypeError, ValueError):
        return False
    if user_id <= 0:
        return False
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT LOWER(TRIM(role)) AS role, is_active
            FROM users WHERE id = %s
        """, (user_id,))
        user = cur.fetchone()
        return bool(user and user.get("is_active") == 1
                    and user.get("role") == "admin")
    finally:
        cur.close()
        conn.close()


def _csrf_token():
    token = session.get(CSRF_SESSION_KEY)
    if not isinstance(token, str) or not token:
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def _require_csrf():
    """Require the session token and reject an explicitly foreign origin."""
    origin = request.headers.get("Origin")
    if origin is not None:
        try:
            parsed = urlsplit(origin)
            same_host = (parsed.scheme in {"http", "https"}
                         and parsed.netloc.lower() == request.host.lower()
                         and not parsed.username and not parsed.password
                         and not parsed.path and not parsed.query
                         and not parsed.fragment)
        except ValueError:
            same_host = False
        if not same_host:
            return jsonify(success=False, error="Save Page Rights from this website."), 403
    expected = session.get(CSRF_SESSION_KEY)
    supplied = request.headers.get("X-CSRF-Token", "")
    if (not isinstance(expected, str) or not expected or not supplied
            or not expected.isascii() or not supplied.isascii()
            or not compare_digest(expected.encode("utf-8"), supplied.encode("utf-8"))):
        return jsonify(success=False, error="Page Rights session expired. Reload the page and try again."), 403
    return None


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
            "user_only": page["page_key"] in USER_ONLY_PAGES,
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
            csrf_token=_csrf_token(),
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
            WHERE can_access = 1 AND page_key <> 'attendance'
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
    blocked = _require_csrf()
    if blocked:
        return blocked

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify(success=False, error="Submit a JSON object"), 400
    role = str(payload.get("role") or "").strip().lower()
    keys = payload.get("page_keys")

    if not role:
        return jsonify(success=False, error="Role is required"), 400
    if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
        return jsonify(success=False, error="page_keys must be a list of page keys"), 400
    if any(k.strip().lower() in USER_ONLY_PAGES for k in keys):
        return jsonify(success=False, error="Attendance must be selected on the By User tab; role grants are not allowed."), 400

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
            SELECT id, username, full_name, LOWER(TRIM(role)) AS role, is_active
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
            user_only = row["page_key"] in USER_ONLY_PAGES
            role_default = 0 if user_only else int(row["role_default"] or 0)
            override = row["override"]
            if user_only:
                effective = int(override == 1 and user["is_active"] == 1)
            else:
                effective = int(override) if override is not None else role_default
            state[row["page_key"]] = {
                "role_default": role_default,
                "overridden": override is not None,
                "allowed": effective,
                "user_only": user_only,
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
    blocked = _require_csrf()
    if blocked:
        return blocked

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify(success=False, error="Submit a JSON object"), 400
    allowed = payload.get("allowed")
    if not isinstance(allowed, list) or not all(isinstance(k, str) for k in allowed):
        return jsonify(success=False, error="allowed must be a list of page keys"), 400

    wanted = {str(k).strip() for k in allowed}

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT LOWER(TRIM(role)) AS role, is_active FROM users WHERE id = %s
        """, (user_id,))
        row = cur.fetchone()
        if not row:
            return jsonify(success=False, error="User not found"), 404
        role = row["role"]
        if wanted & USER_ONLY_PAGES and row["is_active"] != 1:
            return jsonify(success=False, error="Attendance can only be granted to an active user account."), 400

        cur.execute("""
            SELECT sp.page_key, COALESCE(rp.can_access, 0) AS role_default
            FROM system_pages sp
            LEFT JOIN role_page_permissions rp
              ON rp.role = %s AND rp.page_key = sp.page_key
            WHERE sp.is_active = 1
        """, (role,))

        pages = cur.fetchall() or []
        if wanted & USER_ONLY_PAGES and not (wanted & USER_ONLY_PAGES).issubset({p["page_key"] for p in pages}):
            return jsonify(success=False, error="Attendance is not active in the page catalogue."), 400

        kept = 0
        cleared = 0
        explicit = 0

        for page in pages:
            key = page["page_key"]
            user_only = key in USER_ONLY_PAGES
            role_default = 0 if user_only else int(page["role_default"] or 0)
            desired = 1 if key in wanted else 0

            if desired == role_default:
                cur.execute("""
                    DELETE FROM user_page_overrides
                    WHERE user_id = %s AND page_key = %s
                """, (user_id, key))
                if not user_only:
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
                if user_only:
                    explicit += 1

        conn.commit()
        return jsonify(
            success=True, overrides=kept, inherited=cleared, selected_user_grants=explicit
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
            SELECT id, username, full_name, LOWER(TRIM(role)) AS role, is_active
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
