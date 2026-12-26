from flask import Blueprint, render_template, session
from auth_utils import page_required
from db import get_connection

pages_bp = Blueprint("pages", __name__)


def get_process_master_process_names():
    process_columns = [f"p{i}" for i in range(1, 26)]
    union_sql = " UNION ALL ".join(
        f"SELECT {idx} AS process_order, {col} AS process_name FROM process_master "
        f"WHERE {col} IS NOT NULL AND TRIM({col}) != ''"
        for idx, col in enumerate(process_columns, start=1)
    )

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute(
        f"SELECT process_name FROM ({union_sql}) p ORDER BY process_order, process_name")

    names = []
    seen = set()
    for row in cursor.fetchall():
        name = (row.get("process_name") or "").strip()
        key = name.casefold()
        if name and key not in seen:
            seen.add(key)
            names.append(name)

    cnc_fifth = "CNC Machining 5th"
    cnc_fourth_key = "CNC Machining 4th".casefold()
    if cnc_fifth.casefold() not in seen:
        insert_at = next(
            (idx + 1 for idx, name in enumerate(names)
             if name.casefold() == cnc_fourth_key),
            len(names),
        )
        names.insert(insert_at, cnc_fifth)

    cursor.close()
    conn.close()
    return names


@pages_bp.route("/")
@page_required("page1")
def index():
    return render_template("page1.html", active_page="page1")


@pages_bp.route("/page2")
@page_required("page2")
def page2():
    return render_template(
        "page2.html",
        active_page="page2",
        process_names=get_process_master_process_names(),
    )


@pages_bp.route("/page3")
@page_required("page3")
def page3():
    # TRACEABILITY_CHALLAN_V1
    # Job Work challan upload. Same checks as the challan API
    # (@api_required("page1") needs "full") and the former PPC panel
    # (hidden for Plant Head).
    # JOBWORK_CHALLAN_ACCESS_V1: shared check, Supervisor included.
    from routes.jobwork_challan import can_use_challan as _can_use_challan
    can_use_challan = _can_use_challan()
    return render_template("page3.html", active_page="page3", can_use_challan=can_use_challan)


@pages_bp.route("/page4")
@page_required("page4")
def page4():
    return render_template("page4.html", active_page="page4")


@pages_bp.route("/page5")
def page5():
    from db import get_connection
    dispatch_access = False
    if session.get("role") == "supervisor" and session.get("username") != "admin":
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT 1 FROM supervisor_process_access
            WHERE user_id = %s AND LOWER(TRIM(process_name)) = 'dispatch'
            LIMIT 1
        """, (session.get("user_id"),))
        dispatch_access = cursor.fetchone() is not None
        cursor.close()
        conn.close()
    # NMTG_DATA_VIEW_LIVE_V1
    from routes.data_view import is_gaurang_special_user

    role = (session.get("role") or "").strip().lower()

    return render_template(
        "page5_vue.html",
        active_page="page5",
        dispatch_access=dispatch_access,
        can_delete_job_card=(
            role == "admin" or is_gaurang_special_user()
        )
    )




# ============================================================
# CUTTING PLAN PAGE - ADMIN + GAURANG ONLY
# ============================================================

@pages_bp.route("/cutting-plan")
def cutting_plan():

    # Cutting Plan login protection
    if not session.get("username"):
        return redirect(url_for("auth.login"))

    role = (session.get("role") or "").strip().lower()
    username = (session.get("username") or "").strip().lower()

    is_gaurang = (
        str(session.get("user_id")) == "5"
        or username == "gaurang"
    )

    # PLANT_HEAD_ALL_PAGE_READ_ONLY_V2
    if role not in ("admin", "plant_head") and not is_gaurang:
        return redirect(url_for("pages.page5"))

    return render_template(
        "cutting_plan.html",
        active_page="cutting_plan"
    )


# REMOVED: operator_dashboard route


# REMOVED: supervisor_dashboard route


# REMOVED: admin_dashboard route


@pages_bp.route("/smart-upload")
@page_required("smart_upload")
def smart_upload():
    return render_template(
        "smart_upload.html",
        active_page="smart_upload"
    )


@pages_bp.route("/user-management")
@page_required("user_management")
def user_management():
    return render_template(
        "user_management.html",
        active_page="user_management"
    )



# LOGIN_ACTIVITY_PAGE_SERVER_V1
@pages_bp.route("/login-activity")
@page_required("user_management")
def login_activity():
    from flask import abort
    from permission_utils import (
        is_gaurang_special_user,
    )

    if (
        session.get("role") != "admin"
        or is_gaurang_special_user()
    ):
        abort(403)

    return render_template(
        "login_activity.html",
        active_page="login_activity",
    )


@pages_bp.route("/dispatch-tracker")
@page_required("dispatch_tracker")
def dispatch_tracker():
    from flask import session
    from db import get_connection
    dispatch_access = False
    if session.get("role") == "supervisor":
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT 1 FROM supervisor_process_access
            WHERE user_id = %s AND LOWER(TRIM(process_name)) = 'dispatch'
            LIMIT 1
        """, (session.get("user_id"),))
        dispatch_access = cursor.fetchone() is not None
        cursor.close()
        conn.close()
    elif session.get("role") == "admin":
        dispatch_access = True
    return render_template("dispatch_tracker.html", active_page="dispatch_tracker", dispatch_access=dispatch_access)


# WELCOME_ROUTE_V1
@pages_bp.route("/welcome")
def welcome():
    from flask import redirect, url_for, session, render_template
    from db import get_connection
    if not session.get("user_id"):
        return redirect(url_for("auth.login"))
    is_zone_login = False
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT 1 FROM oee_zone_logins WHERE user_id=%s AND is_active=1 LIMIT 1",
            (session.get("user_id"),),
        )
        is_zone_login = cursor.fetchone() is not None
    except Exception:
        pass
    finally:
        try:
            if cursor: cursor.close()
        except Exception:
            pass
        try:
            if conn: conn.close()
        except Exception:
            pass
    # NMTG_WELCOME_EFFECTIVE_PAGE_RIGHTS_V1
    # Use the same role defaults and user overrides as Page Rights.
    # Preserve the separate OEE zone-login launcher.
    welcome_pages = []
    if not is_zone_login:
        from routes.page_access import current_pages
        welcome_pages, _ = current_pages()

    return render_template(
        "welcome.html",
        is_zone_login=is_zone_login,
        welcome_pages=welcome_pages,
    )


@pages_bp.route("/jc_review")
@page_required("page1")
def jc_review():
    from flask import request, abort
    from routes.job_cards import _central_review_staging_enabled
    if not _central_review_staging_enabled():
        abort(404)
    return render_template("jc_review.html", active_page="page1", token=request.args.get("token", ""))
