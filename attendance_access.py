"""Attendance access uses explicit JMS user grants, with no role bypass."""

import secrets
from urllib.parse import urlsplit

from flask import current_app, request, session

PAGE_KEY = "attendance"


def connection_factory():
    """Allow an isolated connection factory in tests; production uses JMS db.py."""
    factory = current_app.config.get("ATTENDANCE_CONNECTION_FACTORY")
    if factory is not None:
        return factory
    from db import get_connection
    return get_connection


def session_user_id():
    value = session.get("user_id")
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    try:
        identity = int(value)
    except (TypeError, ValueError):
        return None
    return identity if 0 < identity <= 2**63 - 1 else None


def selected_user():
    """Read the current account and grant on every request, including downloads.

    An admin, special identity, or role grant alone does not grant attendance.
    Account deactivation and permission revocation take effect immediately.
    """
    identity = session_user_id()
    if identity is None:
        return None
    conn = connection_factory()()
    cur = None
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("""
            SELECT u.id, u.username, u.full_name, LOWER(TRIM(u.role)) AS role
            FROM users u
            JOIN user_page_overrides p ON p.user_id = u.id
                AND p.page_key = %s AND p.can_access = 1
            JOIN system_pages s ON s.page_key = p.page_key AND s.is_active = 1
            WHERE u.id = %s AND u.is_active = 1
            LIMIT 1
        """, (PAGE_KEY, identity))
        return cur.fetchone()
    finally:
        if cur is not None:
            cur.close()
        conn.close()


def csrf_token():
    """The nonce is tied to the current JMS account, including after re-login."""
    identity = session_user_id()
    existing = session.get("_attendance_csrf")
    if not isinstance(existing, dict) or existing.get("user_id") != identity:
        existing = {"user_id": identity, "token": secrets.token_urlsafe(32)}
        session["_attendance_csrf"] = existing
    return existing["token"]


def csrf_is_valid():
    stored = session.get("_attendance_csrf")
    received = request.headers.get("X-CSRF-Token", "")
    if (
        not isinstance(stored, dict)
        or stored.get("user_id") != session_user_id()
        or not isinstance(stored.get("token"), str)
        or not received
        or len(received) > 200
        or not received.isascii()
        or not secrets.compare_digest(stored["token"], received)
    ):
        return False
    origin = request.headers.get("Origin")
    if origin is not None:
        try:
            supplied = urlsplit(origin)
            expected = urlsplit(request.host_url)
            if (
                supplied.scheme not in ("http", "https")
                or supplied.netloc.lower() != expected.netloc.lower()
                or supplied.path not in ("", "/")
                or supplied.query
                or supplied.fragment
            ):
                return False
        except ValueError:
            return False
    return request.headers.get("Sec-Fetch-Site") != "cross-site"
