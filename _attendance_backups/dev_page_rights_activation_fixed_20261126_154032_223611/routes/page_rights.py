"""Page rights allocation screen. NMTG_PAGE_RIGHTS_SERVER_V1"""
from flask import Blueprint, jsonify, render_template, request, session

from db import get_connection
from auth_utils import (
    PAGE_ACCESS,
    SYSTEM_PAGE_LABELS,
    get_system_pages,
)
from permission_utils import is_gaurang_special_user

bp = Blueprint('page_rights', __name__)

LOCKED_PAGES = {'user_management'}


def _is_admin():
    role = str(session.get('role') or '').strip().lower()
    return bool(session.get('user_id')) and role == 'admin' \
        and not is_gaurang_special_user()


def _deny():
    return jsonify({'success': False, 'error': 'Admin only'}), 403


def _pages():
    rows = []
    seen = set()
    for row in get_system_pages() or []:
        key = str(row.get('page_name') or '').strip()
        if not key or key in seen:
            continue
        seen.add(key)
        rows.append({'page_name': key, 'label': row.get('label') or key})
    for key, label in SYSTEM_PAGE_LABELS.items():
        if key not in seen:
            seen.add(key)
            rows.append({'page_name': key, 'label': label})
    rows.sort(key=lambda r: r['label'].lower())
    return rows


@bp.route('/page-rights')
def page():
    if not _is_admin():
        return _deny()
    return render_template('page_rights.html', active_page='page_rights')


@bp.route('/api/page-rights/catalog')
def catalog():
    if not _is_admin():
        return _deny()

    conn = get_connection()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("""
            SELECT u.id, u.username, u.full_name, u.role, u.is_active,
                   COUNT(p.user_id) AS rights_rows,
                   SUM(CASE WHEN p.can_access = 1 THEN 1 ELSE 0 END) AS pages_on
            FROM users u
            LEFT JOIN user_page_permissions p ON p.user_id = u.id
            GROUP BY u.id, u.username, u.full_name, u.role, u.is_active
            ORDER BY u.role, u.full_name, u.username
        """)
        users = cur.fetchall() or []
    finally:
        conn.close()

    for u in users:
        u['rights_rows'] = int(u['rights_rows'] or 0)
        u['pages_on'] = int(u['pages_on'] or 0)
        u['configured'] = u['rights_rows'] > 0

    return jsonify({
        'success': True,
        'pages': _pages(),
        'users': users,
        'locked_pages': sorted(LOCKED_PAGES),
    })


@bp.route('/api/page-rights/user/<int:user_id>')
def get_user(user_id):
    if not _is_admin():
        return _deny()

    conn = get_connection()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT id, username, full_name, role FROM users WHERE id = %s",
                    (user_id,))
        user = cur.fetchone()
        if not user:
            return jsonify({'success': False, 'error': 'User not found'}), 404
        cur.execute("""
            SELECT page_name, can_access FROM user_page_permissions
            WHERE user_id = %s
        """, (user_id,))
        rows = cur.fetchall() or []
    finally:
        conn.close()

    role = str(user.get('role') or '').strip().lower()
    stored = {str(r['page_name']).strip(): bool(r['can_access']) for r in rows}
    configured = len(rows) > 0

    access = {}
    for p in _pages():
        key = p['page_name']
        if configured:
            access[key] = stored.get(key, False)
        else:
            access[key] = bool(PAGE_ACCESS.get(key, {}).get(role))

    return jsonify({
        'success': True,
        'user': user,
        'configured': configured,
        'access': access,
        'pages': _pages(),
    })


@bp.route('/api/page-rights/user/<int:user_id>', methods=['POST'])
def save_user(user_id):
    if not _is_admin():
        return _deny()

    payload = request.get_json(silent=True) or {}
    wanted = payload.get('access') or {}
    if not isinstance(wanted, dict):
        return jsonify({'success': False, 'error': 'Bad payload'}), 400

    rows = []
    for p in _pages():
        key = p['page_name']
        if key in LOCKED_PAGES:
            continue
        rows.append((user_id, key, 1 if wanted.get(key) else 0))

    if not rows:
        return jsonify({'success': False, 'error': 'No pages to save'}), 400

    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM users WHERE id = %s", (user_id,))
        if not cur.fetchone():
            return jsonify({'success': False, 'error': 'User not found'}), 404
        cur.execute("DELETE FROM user_page_permissions WHERE user_id = %s",
                    (user_id,))
        cur.executemany("""
            INSERT INTO user_page_permissions (user_id, page_name, can_access)
            VALUES (%s, %s, %s)
        """, rows)
        conn.commit()
    finally:
        conn.close()

    on = sum(1 for r in rows if r[2] == 1)
    return jsonify({'success': True, 'saved': len(rows), 'pages_on': on})


@bp.route('/api/page-rights/user/<int:user_id>/reset', methods=['POST'])
def reset_user(user_id):
    """Remove all rows so the user falls back to legacy role access."""
    if not _is_admin():
        return _deny()

    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM user_page_permissions WHERE user_id = %s",
                    (user_id,))
        removed = cur.rowcount
        conn.commit()
    finally:
        conn.close()

    return jsonify({'success': True, 'removed': removed})