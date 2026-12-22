"""Attendance permission adapter for SERVER JMS.

Uses the existing user_page_permissions table.
Does not replace auth_utils or the server Page Rights system.
"""

from auth_utils import register_system_page

ATTENDANCE_PAGES = (
    "attendance",
    "attendance_dashboard",
)

register_system_page("attendance", "Attendance")
register_system_page("attendance_dashboard", "Attendance Dashboard")


def resolve_pages(cur, user_id, role=None):
    """Return Attendance pages explicitly granted to this user.

    Unlike the server's normal Admin fallback, Attendance
    requires an individual can_access=1 permission.
    """

    try:
        uid = int(user_id)
    except (ValueError, TypeError):
        return []

    if uid <= 0:
        return []

    cur.execute(
        """
        SELECT page_name,
               MIN(can_access) AS can_access
        FROM user_page_permissions
        WHERE user_id = %s
          AND page_name IN (%s, %s)
        GROUP BY page_name
        """,
        (uid, *ATTENDANCE_PAGES),
    )

    results = []

    for row in cur.fetchall() or []:
        page = str(row.get("page_name") or "").strip()

        if (
            page in ATTENDANCE_PAGES
            and int(row.get("can_access") or 0) == 1
        ):
            results.append({"page_key": page})

    return results