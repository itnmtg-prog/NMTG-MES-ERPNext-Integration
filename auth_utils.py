from functools import wraps

from flask import jsonify, redirect, session, url_for

from db import get_connection

from permission_utils import is_gaurang_special_user

PAGE_ACCESS = {
    "page1": {
        "admin": "full",
        "plant_head": "full",
        "supervisor": "full",
    },
    "page2": {
        "admin": "full",
        "plant_head": "full",
        "supervisor": "full",
        "operator": "full",
    },
    "page3": {
        "admin": "full",
        "plant_head": "full",
        "supervisor": "full",
        "operator": "read",
    },
    "page4": {
        "admin": "full",
        "plant_head": "full",
        "supervisor": "full",
    },
    "page5": {
        "admin": "full",
        "plant_head": "full",
        "supervisor": "read",
    },
    "oee_page": {
        "admin": "full",
        "plant_head": "full",
        "supervisor": "read",
        "operator": "read",
    },
    "operator_dashboard": {
        "operator": "full",
    },
    "supervisor_dashboard": {
        "supervisor": "full",
    },
    "admin_dashboard": {
        "admin": "full",
    },
    "user_management": {
        "admin": "full",
    },
    "dispatch_tracker": {
        "admin": "full",
        "plant_head": "full",
        "supervisor": "full",
    },
    # NMTG_PAGE_KEYS_EXPAND_V1
    "dispatch_planning": {
        "admin": "full", "plant_head": "full", "supervisor": "full",
    },
    "dispatch_traceability": {
        "admin": "full", "plant_head": "full", "supervisor": "full",
    },
    "oee_dashboard": {
        "admin": "full", "plant_head": "full", "supervisor": "full",
    },
    "oee_summary": {
        "admin": "full", "plant_head": "full", "supervisor": "full",
        "operator": "full",
    },
    "tool_list": {
        "admin": "full", "plant_head": "full", "supervisor": "full",
    },
}

GAURANG_OPERATIONAL_PAGES = {
    "supervisor_dashboard",
    "page1",
    "page2",
    "page3",
    "page4",
    "page5",
}

GAURANG_EXCLUDED_PAGES = {
    "admin_dashboard",
    "user_management",
}


# SYSTEM_PAGE_REGISTRY_V1
SYSTEM_PAGE_REGISTRY = {}


SYSTEM_PAGE_LABELS = {
    "page1": "PPC",
    "page2": "Process Master",
    "page3": "Traceability",
    "page4": "Analytics",
    "page5": "Data View",
    "oee_page": "OEE Management",
    "smart_upload": "Smart Upload",
    "user_management": "User Management",
    "dispatch_tracker": "Dispatch Tracker",
    "cutting_plan": "Cutting Plan",
    "raw_material_shortage": "Material Planning",
    "subcontracting_planning": "Subcontracting Planning",
    # NMTG_PAGE_KEYS_EXPAND_V1
    "dispatch_planning": "Dispatch Planning",
    "dispatch_traceability": "Dispatch Traceability",
    "oee_dashboard": "OEE Dashboard",
    "oee_summary": "OEE Summary",
    "tool_list": "Tool List",
}


def _system_page_label(page_name):
    page_name = str(page_name or "").strip()

    if not page_name:
        return ""

    return SYSTEM_PAGE_LABELS.get(
        page_name,
        page_name.replace("_", " ").title(),
    )


def register_system_page(page_name, label=None):
    page_name = str(page_name or "").strip()

    if not page_name:
        return

    SYSTEM_PAGE_REGISTRY[page_name] = {
        "page_name": page_name,
        "label": str(
            label
            or _system_page_label(page_name)
        ).strip(),
    }


def get_system_pages():
    return sorted(
        SYSTEM_PAGE_REGISTRY.values(),
        key=lambda row: (
            str(row.get("label") or "").lower(),
            str(row.get("page_name") or "").lower(),
        ),
    )


# Register every known system page immediately.
# Future pages using @page_required(...) register automatically.
for _page_name in SYSTEM_PAGE_LABELS:
    register_system_page(_page_name)


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("auth.login"))
        return fn(*args, **kwargs)
    return wrapper


def page_required(page_name, label=None):
    register_system_page(
        page_name,
        label=label,
    )

    def decorator(fn):
        fn._jms_page_name = page_name
        fn._jms_page_label = (
            label
            or _system_page_label(page_name)
        )

        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not session.get("user_id"):
                return redirect(url_for("auth.login"))

            access = current_access(page_name)
            if not access:
                return redirect(url_for("auth.login"))

            return fn(*args, **kwargs)

        wrapper._jms_page_name = page_name
        wrapper._jms_page_label = (
            label
            or _system_page_label(page_name)
        )

        return wrapper

    return decorator


def api_required(page_name, allowed_modes=("full",)):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not session.get("user_id"):
                return jsonify({"success": False, "error": "Login required"}), 401

            access = current_access(page_name)
            if access not in allowed_modes:
                return jsonify({"success": False, "error": "Unauthorized access"}), 403

            return fn(*args, **kwargs)
        return wrapper
    return decorator


# USER_PAGE_PERMISSION_ENGINE_V1
def _load_user_page_permissions(user_id):
    if not user_id:
        return None

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT page_name, can_access
            FROM user_page_permissions
            WHERE user_id = %s
        """, (user_id,))

        rows = cursor.fetchall()

        # No rows means this user has not yet been configured in
        # User Management. Keep legacy role access until Save Rights
        # is used for that user.
        if not rows:
            return None

        return {
            str(row["page_name"]).strip(): bool(row["can_access"])
            for row in rows
            if row.get("page_name")
        }

    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


def current_access(page_name):
    page_name = str(page_name or "").strip()
    role = (session.get("role") or "").strip().lower()
    user_id = session.get("user_id")

    if not user_id:
        return None

    # User Management remains Admin-only.
    if page_name == "user_management":
        return "full" if role == "admin" and not is_gaurang_special_user() else None

    # Normal Admin keeps full system access.
    if role == "admin" and not is_gaurang_special_user():
        return "full"

    # Preserve existing special Gaurang operational access.
    if is_gaurang_special_user():
        if page_name in GAURANG_EXCLUDED_PAGES:
            return None
        if page_name in GAURANG_OPERATIONAL_PAGES:
            return "full"

    permissions = _load_user_page_permissions(user_id)

    if permissions is not None:
        if not permissions.get(page_name, False):
            return None

        return PAGE_ACCESS.get(page_name, {}).get(role) or "full"

    # Legacy fallback only for users whose rights have never been saved.
    return PAGE_ACCESS.get(page_name, {}).get(role)


def allowed_pages(role=None):
    role = (
        role
        or session.get("role")
        or ""
    ).strip().lower()

    user_id = session.get("user_id")

    if not user_id:
        return {}

    if role == "admin" and not is_gaurang_special_user():
        return {
            page_name: PAGE_ACCESS.get(page_name, {}).get(role) or "full"
            for page_name in SYSTEM_PAGE_REGISTRY
        }

    permissions = _load_user_page_permissions(user_id)

    if permissions is None:
        pages = {
            page_name: access
            for page_name, role_access in PAGE_ACCESS.items()
            for role_name, access in role_access.items()
            if role_name == role
        }
    else:
        pages = {
            page_name: PAGE_ACCESS.get(page_name, {}).get(role) or "full"
            for page_name, enabled in permissions.items()
            if enabled and page_name != "user_management"
        }

    if is_gaurang_special_user():
        pages = {
            k: v
            for k, v in pages.items()
            if k not in GAURANG_EXCLUDED_PAGES
        }
        pages.update({
            page_name: "full"
            for page_name in GAURANG_OPERATIONAL_PAGES
        })

    return pages

# NMTG_SERVER_DEV_PAGE_RIGHTS_BRIDGE_V2

_pr_original_current_access = current_access
_pr_original_allowed_pages = allowed_pages


def _pr_migrated_flags():
    from flask import g

    try:
        uid = int(session.get('user_id') or 0)
    except (TypeError, ValueError):
        uid = 0

    if uid <= 0:
        return {}

    role = str(session.get('role') or '').strip().lower()
    identity = (uid, role)

    cached = getattr(
        g, '_nmtg_migrated_page_flags', None
    )

    if cached is not None and cached[0] == identity:
        return cached[1]

    conn = get_connection()
    cur = None

    try:
        cur = conn.cursor(dictionary=True)

        cur.execute("""
            SELECT sp.page_key,
                   COALESCE(
                       uo.can_access,
                       rp.can_access,
                       0
                   ) AS allowed
            FROM system_pages sp
            LEFT JOIN role_page_permissions rp
              ON rp.role = %s
             AND rp.page_key = sp.page_key
            LEFT JOIN user_page_overrides uo
              ON uo.user_id = %s
             AND uo.page_key = sp.page_key
            WHERE sp.is_active = 1
        """, (role, uid))

        flags = {
            str(row['page_key']): bool(row['allowed'])
            for row in (cur.fetchall() or [])
        }

        g._nmtg_migrated_page_flags = (identity, flags)

        return flags

    finally:
        if cur is not None:
            cur.close()

        conn.close()


def _pr_migrated_mode(page_name, flags, role):
    key = str(page_name or '').strip()

    if key not in flags:
        return _pr_original_current_access(key)

    if not flags[key]:
        return None

    special = is_gaurang_special_user()

    if (
        key == 'user_management'
        and (role != 'admin' or special)
    ):
        return None

    if special and key in GAURANG_EXCLUDED_PAGES:
        return None

    if special and key in GAURANG_OPERATIONAL_PAGES:
        return 'full'

    if role == 'admin' and not special:
        return 'full'

    return PAGE_ACCESS.get(key, {}).get(role) or 'full'


def current_access(page_name):
    if not session.get('user_id'):
        return None

    role = str(session.get('role') or '').strip().lower()

    return _pr_migrated_mode(
        page_name,
        _pr_migrated_flags(),
        role
    )


def allowed_pages(role=None):
    if not session.get('user_id'):
        return {}

    role = str(session.get('role') or '').strip().lower()

    flags = _pr_migrated_flags()
    result = {}

    for page in flags:
        mode = _pr_migrated_mode(page, flags, role)

        if mode:
            result[page] = mode

    # Preserve custom pages outside the new catalogue.
    for page, mode in _pr_original_allowed_pages().items():
        if (
            page not in flags
            and page not in (
                'attendance',
                'attendance_dashboard'
            )
        ):
            result[page] = mode

    return result
