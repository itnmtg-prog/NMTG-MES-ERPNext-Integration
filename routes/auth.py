from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from datetime import datetime, timedelta
import hashlib
import socket
import subprocess
from werkzeug.security import check_password_hash
from db import get_connection
from permission_utils import is_gaurang_special_user

auth_bp = Blueprint("auth", __name__)


# ADMIN_SESSION_PASSWORD_VERSION_V1
def _password_fingerprint(password_hash):
    return hashlib.sha256(
        str(password_hash or "").encode("utf-8")
    ).hexdigest()


@auth_bp.before_app_request
def invalidate_stale_admin_session():
    """
    Invalidate existing username='admin' sessions whenever the
    admin password hash changes.

    Existing admin sessions created before this feature also have
    no fingerprint, so they are invalidated once immediately.
    """
    if session.get("username") != "admin":
        return None

    user_id = session.get("user_id")

    if not user_id:
        return None

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT username, password_hash, is_active
            FROM users
            WHERE id = %s
              AND BINARY username = 'admin'
            LIMIT 1
            """,
            (user_id,),
        )

        user = cursor.fetchone()

    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

    current_fingerprint = (
        _password_fingerprint(user["password_hash"])
        if user and user.get("is_active") == 1
        else ""
    )

    session_fingerprint = session.get(
        "admin_password_fingerprint"
    )

    if (
        not user
        or user.get("is_active") != 1
        or not session_fingerprint
        or session_fingerprint != current_fingerprint
    ):
        session.clear()

        if request.endpoint != "auth.login":
            flash(
                "Admin password has changed. "
                "Please log in again."
            )
            return redirect(url_for("auth.login"))

    return None


# GAURANG_RAHUL_PASSWORD_SESSION_V1
@auth_bp.before_app_request
def invalidate_stale_gaurang_rahul_session():
    tracked_users = {"gaurang", "rahul"}

    username = str(
        session.get("username") or ""
    ).strip().lower()

    if username not in tracked_users:
        return None

    user_id = session.get("user_id")

    if not user_id:
        return None

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT username, password_hash, is_active
            FROM users
            WHERE id = %s
            LIMIT 1
            """,
            (user_id,),
        )

        user = cursor.fetchone()

    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

    db_username = str(
        (user or {}).get("username") or ""
    ).strip().lower()

    current_fingerprint = (
        _password_fingerprint(user["password_hash"])
        if (
            user
            and user.get("is_active") == 1
            and db_username == username
        )
        else ""
    )

    session_fingerprint = session.get(
        "user_password_fingerprint"
    )

    if (
        not user
        or user.get("is_active") != 1
        or db_username != username
        or not session_fingerprint
        or session_fingerprint != current_fingerprint
    ):
        session.clear()

        if request.endpoint != "auth.login":
            flash(
                "Your password has changed. "
                "Please log in again."
            )
            return redirect(url_for("auth.login"))

    return None



# LOGIN_ACTIVITY_TRACKING_SERVER_V1

def _now_ist():
    return (
        datetime.utcnow()
        + timedelta(
            hours=5,
            minutes=30,
        )
    )


def _local_lan_ip():
    sock = None

    try:
        sock = socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM,
        )

        sock.connect(
            ("8.8.8.8", 80)
        )

        ip_address = (
            sock.getsockname()[0]
        )

        if (
            ip_address
            and not ip_address.startswith(
                "127."
            )
            and not ip_address.startswith(
                "169.254."
            )
            and ip_address != "0.0.0.0"
        ):
            return ip_address

    except Exception:
        pass

    finally:
        if sock:
            try:
                sock.close()
            except Exception:
                pass


    try:
        hostname = socket.gethostname()

        for result in socket.getaddrinfo(
            hostname,
            None,
            family=socket.AF_INET,
        ):
            ip_address = result[4][0]

            if (
                ip_address
                and not ip_address.startswith(
                    "127."
                )
                and not ip_address.startswith(
                    "169.254."
                )
                and ip_address != "0.0.0.0"
            ):
                return ip_address

    except Exception:
        pass


    return "127.0.0.1"


def _client_ip():

    forwarded = (
        request.headers.get(
            "X-Forwarded-For",
            "",
        )
        or ""
    ).strip()

    remote_ip = (
        request.remote_addr
        or ""
    ).strip()


    if remote_ip.startswith(
        "::ffff:"
    ):
        remote_ip = (
            remote_ip[7:]
        )


    # Trust X-Forwarded-For only when the request
    # itself came from a local reverse proxy.
    if (
        forwarded
        and remote_ip in (
            "127.0.0.1",
            "::1",
            "",
        )
    ):
        ip_address = (
            forwarded.split(",")[0]
            .strip()
        )

        if ip_address:
            return ip_address


    if remote_ip not in (
        "",
        "127.0.0.1",
        "::1",
    ):
        return remote_ip


    return _local_lan_ip()



# LOGIN_ACTIVITY_DEVICE_NAME_SAFE_SERVER_V3
def _looks_like_ipv4(value):

    value = str(
        value or ""
    ).strip()

    parts = value.split(".")

    if len(parts) != 4:
        return False

    try:
        numbers = [
            int(part)
            for part in parts
        ]
    except ValueError:
        return False

    return all(
        0 <= number <= 255
        for number in numbers
    )


def _short_hostname(value):

    value = str(
        value or ""
    ).strip()

    if not value:
        return ""

    value = value.rstrip(".")

    if _looks_like_ipv4(value):
        return ""

    if "." in value:
        value = value.split(
            ".",
            1,
        )[0]

    return value


def _resolve_device_name(
    ip_address
):

    ip_address = str(
        ip_address or ""
    ).strip()


    # Local login on the JMS server itself.
    if ip_address in (
        "",
        "127.0.0.1",
        "::1",
        _local_lan_ip(),
    ):
        try:
            local_name = (
                _short_hostname(
                    socket.gethostname()
                )
            )

            if local_name:
                return local_name

        except Exception:
            pass


    # Reverse DNS.
    try:
        host_name = (
            socket.gethostbyaddr(
                ip_address
            )[0]
        )

        host_name = (
            _short_hostname(
                host_name
            )
        )

        if host_name:
            return host_name

    except Exception:
        pass


    # FQDN lookup.
    try:
        host_name = (
            socket.getfqdn(
                ip_address
            )
        )

        host_name = (
            _short_hostname(
                host_name
            )
        )

        if (
            host_name
            and host_name
                != ip_address
        ):
            return host_name

    except Exception:
        pass


    # Windows NetBIOS fallback.
    try:
        result = subprocess.run(
            [
                "nbtstat",
                "-A",
                ip_address,
            ],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=getattr(
                subprocess,
                "CREATE_NO_WINDOW",
                0,
            ),
        )

        for line in (
            result.stdout
            or ""
        ).splitlines():

            if (
                "<00>" in line
                and "UNIQUE" in line.upper()
            ):
                candidate = (
                    line.split(
                        "<00>",
                        1,
                    )[0]
                    .strip()
                )

                candidate = (
                    _short_hostname(
                        candidate
                    )
                )

                if (
                    candidate
                    and not _looks_like_ipv4(
                        candidate
                    )
                ):
                    return candidate

    except Exception:
        pass


    return "Unknown Device"


def _automatic_device_id(
    device_name,
    ip_address,
):

    source = (
        str(device_name or "")
        .strip()
        .lower()
    )

    if (
        not source
        or source
            == "unknown device"
    ):
        source = (
            str(ip_address or "")
            .strip()
            .lower()
        )

    return hashlib.sha256(
        source.encode(
            "utf-8"
        )
    ).hexdigest()


def _record_successful_login(
    user
):

    conn = None
    cursor = None

    try:
        now = _now_ist()

        ip_address = (
            _client_ip()
        )

        device_name = (
            _resolve_device_name(
                ip_address
            )
        )

        device_id = (
            _automatic_device_id(
                device_name,
                ip_address,
            )
        )

        user_agent = (
            request.headers.get(
                "User-Agent",
                "",
            )
            or ""
        )

        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute(
            """
            UPDATE users
            SET last_login = %s
            WHERE id = %s
            """,
            (
                now,
                user["id"],
            ),
        )

        cursor.execute(
            """
            INSERT INTO user_login_activity
            (
                user_id,
                device_id,
                device_name,
                ip_address,
                login_at,
                last_seen_at,
                logout_at,
                user_agent
            )
            VALUES
            (
                %s,
                %s,
                %s,
                %s,
                %s,
                %s,
                NULL,
                %s
            )
            """,
            (
                user["id"],
                device_id,
                device_name,
                ip_address,
                now,
                now,
                user_agent,
            ),
        )

        activity_id = (
            cursor.lastrowid
        )

        conn.commit()

        return activity_id

    except Exception as exc:

        if conn:
            try:
                conn.rollback()
            except Exception:
                pass

        print(
            "LOGIN ACTIVITY LOGIN ERROR:",
            exc,
        )

        # Tracking must never prevent
        # a valid JMS login.
        return None

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()


def _record_logout():

    activity_id = (
        session.get(
            "login_activity_id"
        )
    )

    user_id = (
        session.get(
            "user_id"
        )
    )

    if (
        not activity_id
        or not user_id
    ):
        return


    conn = None
    cursor = None

    try:
        now = _now_ist()

        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute(
            """
            UPDATE user_login_activity
            SET
                last_seen_at = %s,
                logout_at = %s
            WHERE id = %s
              AND user_id = %s
              AND logout_at IS NULL
            """,
            (
                now,
                now,
                activity_id,
                user_id,
            ),
        )

        conn.commit()

    except Exception as exc:

        if conn:
            try:
                conn.rollback()
            except Exception:
                pass

        print(
            "LOGIN ACTIVITY LOGOUT ERROR:",
            exc,
        )

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()



def redirect_by_role(role):
    # Special operational access for gaurang user_id=5; excludes user management.
    if is_gaurang_special_user():
        return redirect(url_for("pages.page5"))

    if role == "admin":
        return redirect(url_for("pages.page5"))

    # NMTG_SALES_ROLE_PUJA_V1
    if role == "sales":
        from auth_utils import current_access

        if current_access("dispatch_planning"):
            return redirect("/dispatch-planning/records")

        if current_access("dispatch_traceability"):
            return redirect("/dispatch-planning/traceability")

        return redirect(url_for("pages.welcome"))

    if role == "supervisor":
        return redirect(url_for("pages.page5"))

    # PLANT_HEAD_LOGIN_REDIRECT_V1
    if role == "plant_head":
        return redirect(url_for("pages.page5"))

    if role == "operator":
        return redirect(url_for("pages.page3"))

    # PURCHASE_LOGIN_REDIRECT_V1
    # Purchase users land directly on Material Planning.
    # Actual page access is still enforced by has_page_access().
    if role == "purchase":
        return redirect(
            url_for("raw_material_shortage.index")
        )

    return redirect(url_for("auth.login"))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id") and request.method == "GET":
        return redirect_by_role(session.get("role"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT id, username, password_hash, role, full_name, is_active
            FROM users
            WHERE BINARY username = %s
            LIMIT 1
        """, (username,))

        user = cursor.fetchone()
        cursor.close()
        conn.close()

        if user and user["is_active"] == 1 and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["full_name"] = user["full_name"]
            session["role"] = user["role"]

            # ZONE_LOGIN_REDIRECT_V1
            try:
                _zc = get_connection()
                _zcur = _zc.cursor()
                _zcur.execute(
                    "SELECT 1 FROM oee_zone_logins WHERE user_id=%s AND is_active=1 LIMIT 1",
                    (user["id"],),
                )
                _zrow = _zcur.fetchone()
                _zcur.close()
                _zc.close()
                if _zrow:
                    return redirect("/oee-machine/operator")
            except Exception:
                pass
            session["show_welcome"] = True

            if user["username"] == "admin":
                session["admin_password_fingerprint"] = (
                    _password_fingerprint(
                        user["password_hash"]
                    )
                )
            else:
                session.pop(
                    "admin_password_fingerprint",
                    None,
                )

            if str(user["username"]).strip().lower() in {"gaurang", "rahul"}:
                session["user_password_fingerprint"] = (
                    _password_fingerprint(
                        user["password_hash"]
                    )
                )
            else:
                session.pop(
                    "user_password_fingerprint",
                    None,
                )

            login_activity_id = (
                _record_successful_login(
                    user
                )
            )

            if login_activity_id:
                session[
                    "login_activity_id"
                ] = login_activity_id
            else:
                session.pop(
                    "login_activity_id",
                    None,
                )

            return redirect_by_role(user["role"])

        flash("Invalid username or password")
        return redirect(url_for("auth.login"))

    return render_template("login.html")


@auth_bp.route("/logout")
def logout():
    _record_logout()
    session.clear()
    return redirect(url_for("auth.login"))
