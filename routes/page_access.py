# NMTG_PAGE_ACCESS_V1
"""
Central page access resolution for the JMS sidebar and routes.

Resolution order, highest wins:
    1. user_page_overrides.can_access   (per user exception)
    2. role_page_permissions.can_access (per role default)
    3. denied

Runtime gates that already exist, oee_sidebar_access and
can_tool_uid, are deliberately NOT applied here. They stay where
they are today so this phase changes no behaviour. They get folded
in only once the sidebar is driven from this module and verified.

Nothing in this module writes.
"""

from flask import session, url_for


def _current_identity():
    user_id = session.get("user_id")
    role = str(session.get("role") or "").strip().lower()
    try:
        user_id = int(user_id)
    except (TypeError, ValueError):
        user_id = 0
    return user_id, role


def _page_url(page):
    """Prefer the Flask endpoint, fall back to the stored path."""
    endpoint = str(page.get("endpoint") or "").strip()
    if endpoint:
        try:
            return url_for(endpoint)
        except Exception:
            pass
    return str(page.get("path") or "") or "#"


def resolve_pages(cur, user_id, role):
    """Ordered list of page rows this identity may see. Read only."""
    if not role and not user_id:
        return []

    cur.execute("""
        SELECT sp.page_key, sp.label, sp.endpoint, sp.path,
               sp.active_key, sp.active_paths, sp.icon,
               sp.group_name, sp.group_order, sp.sort_order
        FROM system_pages sp
        LEFT JOIN role_page_permissions rp
          ON rp.role = %s AND rp.page_key = sp.page_key
        LEFT JOIN user_page_overrides uo
          ON uo.user_id = %s AND uo.page_key = sp.page_key
        WHERE sp.is_active = 1
          AND COALESCE(uo.can_access, rp.can_access, 0) = 1
        ORDER BY sp.group_order, sp.sort_order, sp.label
    """, (role, user_id))

    pages = []
    for row in cur.fetchall() or []:
        item = dict(row)
        item["url"] = _page_url(item)
        item["active_paths"] = [
            p.strip()
            for p in str(item.get("active_paths") or "").split(",")
            if p.strip()
        ]
        pages.append(item)

    return pages


def grouped_pages(pages):
    """Collapse an ordered page list into ordered groups."""
    groups = []
    index = {}

    for page in pages:
        name = str(page.get("group_name") or "Other")
        if name not in index:
            index[name] = {"group": name, "pages": []}
            groups.append(index[name])
        index[name]["pages"].append(page)

    return groups


def current_pages():
    """Resolve for the signed in session. Returns ([], []) when out."""
    user_id, role = _current_identity()
    if not user_id:
        return [], []

    from db import get_connection

    conn = None
    cur = None
    try:
        conn = get_connection()
        cur = conn.cursor(dictionary=True)
        pages = resolve_pages(cur, user_id, role)
        return pages, grouped_pages(pages)
    except Exception:
        # Never take a page down over a permissions lookup.
        return [], []
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def can_access_page(cur, user_id, role, page_key):
    """True when this identity may open one page. Read only."""
    if not page_key or (not role and not user_id):
        return False

    cur.execute("""
        SELECT COALESCE(uo.can_access, rp.can_access, 0) AS allowed
        FROM system_pages sp
        LEFT JOIN role_page_permissions rp
          ON rp.role = %s AND rp.page_key = sp.page_key
        LEFT JOIN user_page_overrides uo
          ON uo.user_id = %s AND uo.page_key = sp.page_key
        WHERE sp.is_active = 1 AND sp.page_key = %s
        LIMIT 1
    """, (role, user_id, page_key))

    row = cur.fetchone()
    if not row:
        return False
    value = row["allowed"] if isinstance(row, dict) else row[0]
    return int(value or 0) == 1

def register(app):
    """Inject allowed pages into every template."""

    @app.context_processor
    def _inject_page_access():
        pages, groups = current_pages()
        return {
            "nmtg_pages": pages,
            "nmtg_page_groups": groups,
            "nmtg_page_keys": {p["page_key"] for p in pages},
        }
