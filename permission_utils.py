import time

from flask import session

# PERF_BOOTSTRAP_GUARD_V1
# ensure_permission_tables() and seed_default_permissions() were being called
# from 16 request handlers across data_view.py, users.py and quality_check.py.
# Over 16 days of production that was 615 DDL statements and 1,897 seeding
# INSERTs on hot paths. Guarding them here leaves every call site unchanged.
_TABLES_READY = False
_SEED_LAST_RUN = 0.0
_SEED_TTL_SECONDS = 600   # set to 0 to seed on every call, as before

PAGE5_PPC = "page5_ppc"
PAGE3_TRACEABILITY = "page3_traceability"
PAGE_RAW_MATERIAL_PLANNING = "raw_material_shortage"

PAGE5_BASE_FIELDS = {
    "job_card_no",
    "so_no",
    "customer_name",
    "work_order_no",
    "parent_code",
    "child_code",
    "item_name",
    "material",
    "so_qty",
    "is_priority",
}

PROCESS_FIELDS = {
    "actual_qty",
    "remarks",
    "vendor_name",
    "subcontractor_name",
}


def is_gaurang_special_identity(user_id=None, username=None):
    try:
        if str(user_id or "").strip() in {"5", "33"}:
            return True
    except Exception:
        pass
    return (username or "").strip().lower() == "gaurang"


def is_gaurang_special_user():
    """Special operational access for gaurang user_id=5; excludes user management."""
    return is_gaurang_special_identity(
        session.get("user_id"),
        session.get("username"),
    )


def ensure_permission_tables(cursor):
    # PERF_BOOTSTRAP_GUARD_V1 - pure DDL, idempotent, so run once per process.
    global _TABLES_READY
    if _TABLES_READY:
        return

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_field_permissions (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            page_name VARCHAR(100) NOT NULL,
            field_name VARCHAR(100) NOT NULL,
            can_view TINYINT DEFAULT 1,
            can_edit TINYINT DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_user_page_field (user_id, page_name, field_name)
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_page_permissions (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            page_name VARCHAR(100) NOT NULL,
            can_access TINYINT DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_user_page (user_id, page_name)
        )
    """)

    _TABLES_READY = True


def seed_default_permissions(cursor):
    # PERF_BOOTSTRAP_GUARD_V1 - rate limited rather than run-once, so a newly
    # created supervisor is still seeded within _SEED_TTL_SECONDS.
    global _SEED_LAST_RUN
    if _SEED_TTL_SECONDS and (time.monotonic() - _SEED_LAST_RUN) < _SEED_TTL_SECONDS:
        return

    supervisor_fields = [
        (PAGE3_TRACEABILITY, "actual_qty"),
        (PAGE3_TRACEABILITY, "remarks"),
        (PAGE3_TRACEABILITY, "vendor_name"),
        (PAGE5_PPC, "actual_qty"),
        (PAGE5_PPC, "remarks"),
        (PAGE5_PPC, "vendor_name"),
        (PAGE5_PPC, "subcontractor_name"),
    ]
    for page_name, field_name in supervisor_fields:
        cursor.execute("""
            INSERT IGNORE INTO user_field_permissions
                (user_id, page_name, field_name, can_view, can_edit)
            SELECT id, %s, %s, 1, 1
            FROM users
            WHERE role = 'supervisor'
        """, (page_name, field_name))

    for field_name in sorted(PAGE5_BASE_FIELDS):
        cursor.execute("""
            INSERT IGNORE INTO user_field_permissions
                (user_id, page_name, field_name, can_view, can_edit)
            SELECT id, %s, %s, 1, 1
            FROM users
            WHERE LOWER(TRIM(username)) = 'gaurang'
        """, (PAGE5_PPC, field_name))

    _SEED_LAST_RUN = time.monotonic()


def has_process_access(cursor, user_id, process_name):
    if is_gaurang_special_identity(user_id):
        return True
    cursor.execute("""
        SELECT 1
        FROM supervisor_process_access
        WHERE user_id = %s
          AND LOWER(TRIM(process_name)) = LOWER(TRIM(%s))
        LIMIT 1
    """, (user_id, process_name or ""))
    return cursor.fetchone() is not None


def has_page_access(cursor, role, user_id, page_name):
    """
    User-wise page access.

    Admin, Plant Head and special Gaurang identity retain access.
    Other users require an explicit enabled row in
    user_page_permissions.
    """
    role = (role or "").strip().lower()

    if role in {"admin", "plant_head"} or is_gaurang_special_identity(user_id):
        return True

    if not user_id or not page_name:
        return False

    cursor.execute("""
        SELECT 1
        FROM user_page_permissions
        WHERE user_id = %s
          AND page_name = %s
          AND can_access = 1
        LIMIT 1
    """, (user_id, page_name))

    return cursor.fetchone() is not None

def has_field_edit_access(cursor, user_id, page_name, field_name):
    cursor.execute("""
        SELECT 1
        FROM user_field_permissions
        WHERE user_id = %s
          AND page_name = %s
          AND field_name = %s
          AND can_edit = 1
        LIMIT 1
    """, (user_id, page_name, field_name))
    return cursor.fetchone() is not None


def has_field_view_access(cursor, user_id, page_name, field_name):
    cursor.execute("""
        SELECT 1
        FROM user_field_permissions
        WHERE user_id = %s
          AND page_name = %s
          AND field_name = %s
          AND (can_view = 1 OR can_edit = 1)
        LIMIT 1
    """, (user_id, page_name, field_name))
    return cursor.fetchone() is not None


def can_user_view_field(cursor, role, user_id, page_name, field_name):
    role = (role or "").strip().lower()
    if role in {"admin", "plant_head"} or is_gaurang_special_identity(user_id):
        return True
    if role == "operator":
        return False
    if role == "supervisor":
        return has_field_view_access(cursor, user_id, page_name, field_name)
    return False


def can_user_edit_field(cursor, role, user_id, page_name, field_name):
    role = (role or "").strip().lower()
    if role == "admin" or is_gaurang_special_identity(user_id):
        return True
    if role == "plant_head":
        return False
    if role == "operator":
        return False
    if role == "supervisor":
        return has_field_edit_access(cursor, user_id, page_name, field_name)
    return False
