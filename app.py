"""
Demo 2 â€” Flask application entry point.
"""

import os
import time
from flask import Flask
from flask_cors import CORS

# Load .env for local development; production sets env vars through the server config.
_env_path = os.path.join(os.path.dirname(__file__), ".env")
if os.path.exists(_env_path):
    with open(_env_path) as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _, _v = _line.partition("=")
                os.environ.setdefault(_k.strip(), _v.strip())

from routes.auth           import auth_bp
from routes.analytics      import analytics_bp
from routes.audit_trail    import audit_trail_bp
from routes.data_view      import data_view_bp
from routes.job_cards      import job_cards_bp
from routes.pages          import pages_bp
from routes.process_master import process_master_bp
from routes.quality_check  import quality_check_bp
from routes.oee_dashboard import oee_dashboard_bp
from routes.oee_machine_summary import oee_machine_summary_bp
from routes.oee import oee_bp
from routes.users          import users_bp
from routes.bom            import bom_bp
from routes.system_backup import system_backup_bp
from routes.cutting_plan   import cutting_plan_bp
from routes.raw_material_shortage import raw_material_shortage_bp
from routes.subcontracting_planning import subcontracting_planning_bp
# DISPATCH_BLUEPRINT_IMPORTS_OFFLINE_REVIEW_V1
from routes.dispatch_planning import bp as dispatch_planning_bp
from routes.dispatch_fg_traceability import bp as dispatch_fg_traceability_bp
from routes.dispatch_department_queue import bp as dispatch_department_queue_bp
from routes.dispatch_fg_journey import bp as dispatch_fg_journey_bp
from routes.dispatch_fg_search import bp as dispatch_fg_search_bp
from routes.dispatch_fg_stage_flow import bp as dispatch_fg_stage_flow_bp
from routes.dispatch_imported_traceability import bp as imported_traceability_bp
from routes.department_planning import bp as department_planning_bp

app = Flask(__name__)


# LOGIN_ACTIVITY_LAST_SEEN_SERVER_V1
@app.before_request
def login_activity_last_seen_server_v1():
    from datetime import datetime, timedelta
    from flask import session
    from db import get_connection

    activity_id = session.get(
        "login_activity_id"
    )

    user_id = session.get(
        "user_id"
    )

    if (
        not activity_id
        or not user_id
    ):
        return None


    now_epoch = time.time()

    last_touch = session.get(
        "_login_activity_last_touch"
    )

    try:
        last_touch = float(
            last_touch or 0
        )
    except (
        TypeError,
        ValueError,
    ):
        last_touch = 0


    # Update at most once every 5 minutes.
    if (
        now_epoch
        - last_touch
        < 300
    ):
        return None


    conn = None
    cursor = None

    try:
        now_ist = (
            datetime.utcnow()
            + timedelta(
                hours=5,
                minutes=30,
            )
        )

        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute(
            """
            UPDATE user_login_activity
            SET last_seen_at = %s
            WHERE id = %s
              AND user_id = %s
              AND logout_at IS NULL
            """,
            (
                now_ist,
                activity_id,
                user_id,
            ),
        )

        conn.commit()

        session[
            "_login_activity_last_touch"
        ] = now_epoch

    except Exception as exc:

        if conn:
            try:
                conn.rollback()
            except Exception:
                pass

        print(
            "LOGIN ACTIVITY LAST SEEN ERROR:",
            exc,
        )

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()


    return None


# PLANT_HEAD_GLOBAL_READ_ONLY_V1
@app.before_request
def plant_head_global_read_only_v1():
    from flask import request, session, jsonify

    role = str(
        session.get("role") or ""
    ).strip().lower()

    if role != "plant_head":
        return None

    # PLANT_HEAD_RM_SHORTAGE_FULL_ACCESS_V1
    # Plant Head has full access to the complete
    # Raw Material Shortage / Material Planning module.
    if (
        request.path == "/raw-material-shortage"
        or request.path.startswith(
            "/raw-material-shortage/"
        )
    ):
        return None

    if request.method in (
        "GET",
        "HEAD",
        "OPTIONS",
    ):
        return None

    # PLANT_HEAD_DATA_VIEW_REMARKS_GLOBAL_ALLOW_V2
    # This POST is allowed through only so Data View can apply
    # its own strict Plant Head Remarks-only validation.
    if request.method == "POST" and request.path == "/api/job_card/update_fields":
        return None

    # PLANT_HEAD_RM_PLANNING_EDIT_ALLOW_V1
    # Plant Head may edit ERP Stock and Planning Remark
    # only through the Raw Material Purchase Planning route.
    if (
        request.method == "POST"
        and request.path == "/raw-material-shortage/update-planning-row"
    ):
        return None

    # PLANT_HEAD_RM_STOCK_UPLOAD_ALLOW_V1
    # Plant Head may upload the ERP Raw Material stock snapshot.
    if (
        request.method == "POST"
        and request.path == "/raw-material-shortage/upload-stock"
    ):
        return None

    return jsonify({
        "success": False,
        "error": "Plant Head has read-only access.",
    }), 403


# MATERIAL_PLANNING_SIDEBAR_ACCESS_V1
@app.context_processor
def inject_material_planning_sidebar_access():
    from flask import session
    from db import get_connection
    from permission_utils import (
        has_page_access,
        PAGE_RAW_MATERIAL_PLANNING,
    )

    allowed = False
    conn = None
    cursor = None

    try:
        user_id = session.get("user_id")
        role = session.get("role")

        if user_id:
            conn = get_connection()
            cursor = conn.cursor()

            allowed = has_page_access(
                cursor,
                role,
                user_id,
                PAGE_RAW_MATERIAL_PLANNING,
            )

    except Exception:
        allowed = False

    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

    return {
        "material_planning_sidebar_access": allowed
    }

# SYSTEM_PAGE_SIDEBAR_CONTEXT_V1
@app.context_processor
def inject_system_page_access():
    from auth_utils import allowed_pages

    try:
        page_access = allowed_pages()
    except Exception:
        page_access = {}

    return {
        "system_page_access": page_access
    }

app.secret_key = os.environ["FLASK_SECRET_KEY"]
CORS(app)

app.config["TEMPLATES_AUTO_RELOAD"]  = True
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

from routes.jobwork_challan import bp as jobwork_challan_bp
app.register_blueprint(jobwork_challan_bp)
app.register_blueprint(pages_bp)
app.register_blueprint(job_cards_bp)
app.register_blueprint(process_master_bp)
app.register_blueprint(quality_check_bp)
app.register_blueprint(oee_dashboard_bp)
app.register_blueprint(oee_machine_summary_bp)
app.register_blueprint(oee_bp)
app.register_blueprint(analytics_bp)
app.register_blueprint(data_view_bp)
app.register_blueprint(audit_trail_bp)
app.register_blueprint(auth_bp)
app.register_blueprint(users_bp)
app.register_blueprint(bom_bp)
app.register_blueprint(system_backup_bp)
app.register_blueprint(cutting_plan_bp)
app.register_blueprint(raw_material_shortage_bp)
app.register_blueprint(subcontracting_planning_bp)
# DISPATCH_BLUEPRINT_REGISTRATION_OFFLINE_REVIEW_V1
app.register_blueprint(dispatch_planning_bp)
# NMTG_SO_MATCH_SERVER_API_V3
from routes.so_source_lookup import bp as dispatch_so_source_bp
app.register_blueprint(dispatch_so_source_bp)
# NMTG_DISPATCH_ONLY_ADDON_V1 -- isolated import/JC link endpoints.
from routes.dispatch_only_features import bp as dispatch_only_features_bp
from routes.dispatch_so_two_file_import import bp as dispatch_so_two_file_import_bp
app.register_blueprint(dispatch_only_features_bp)
app.register_blueprint(dispatch_so_two_file_import_bp)
app.register_blueprint(dispatch_fg_traceability_bp)
app.register_blueprint(dispatch_department_queue_bp)
app.register_blueprint(dispatch_fg_journey_bp)
app.register_blueprint(dispatch_fg_search_bp)
app.register_blueprint(dispatch_fg_stage_flow_bp)
app.register_blueprint(imported_traceability_bp)
app.register_blueprint(department_planning_bp)
# NMTG_PAGE_RIGHTS_SERVER_V1
from routes.page_rights import bp as page_rights_bp
app.register_blueprint(page_rights_bp)
# NMTG_SERVER_ATTENDANCE_ROUTES_V1
from routes.attendance import bp as attendance_bp
from routes.attendance_drawer import bp as attendance_drawer_bp
from routes.attendance_dashboard import bp as attendance_dashboard_bp

app.register_blueprint(attendance_bp)
app.register_blueprint(attendance_drawer_bp)
app.register_blueprint(attendance_dashboard_bp)
# NMTG_ATTENDANCE_RANGE_EXCEL_V1
from routes.attendance_excel import bp as attendance_excel_bp
app.register_blueprint(attendance_excel_bp)

# NMTG_SERVER_ATTENDANCE_SIDEBAR_CONTEXT_V1
@app.context_processor
def inject_attendance_sidebar_grants():
    from flask import session
    from db import get_connection
    from routes.page_access import resolve_pages

    grants = ()
    conn = None
    cur = None

    try:
        uid = session.get('user_id')

        if uid:
            conn = get_connection()
            cur = conn.cursor(dictionary=True)

            rows = resolve_pages(
                cur,
                uid,
                session.get('role')
            )

            grants = tuple(
                row['page_key']
                for row in rows
                if row.get('page_key') in (
                    'attendance',
                    'attendance_dashboard'
                )
            )

    except Exception:
        app.logger.exception(
            'Attendance sidebar permission lookup failed'
        )

    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()

    return {
        'attendance_explicit_sidebar_access': grants
    }





@app.after_request
def add_no_cache_headers(response):
    if app.debug:
        response.headers["Cache-Control"] = (
            "no-store, no-cache, must-revalidate, "
            "post-check=0, pre-check=0, max-age=0"
        )
        response.headers["Pragma"]  = "no-cache"
        response.headers["Expires"] = "-1"
    return response


@app.context_processor
def inject_version():
    from flask import session
    from db import get_connection

    oee_sidebar_access = False

    role = (
        session.get("role") or ""
    ).strip().lower()

    user_id = session.get("user_id")

    if role in ("admin", "operator"):
        oee_sidebar_access = True

    elif role == "supervisor" and user_id:
        conn = None
        cursor = None

        try:
            conn = get_connection()
            cursor = conn.cursor()

            cursor.execute(
                """
                SELECT 1
                FROM supervisor_process_access
                WHERE user_id = %s
                  AND (
                    LOWER(TRIM(process_name))
                        LIKE 'cnc machining%%'
                    OR
                    LOWER(TRIM(process_name))
                        LIKE 'vmc machining%%'
                  )
                LIMIT 1
                """,
                (user_id,),
            )

            oee_sidebar_access = (
                cursor.fetchone() is not None
            )

        except Exception:
            oee_sidebar_access = False

        finally:
            if cursor:
                cursor.close()

            if conn:
                conn.close()

    return {
        "version": int(time.time()),
        "oee_sidebar_access": oee_sidebar_access,
    }


if __name__ == "__main__":
    app.run(
        debug=True,
        use_reloader=True,
        reloader_type="stat",
        extra_files=[
            "templates/page1.html",
            "templates/page2.html",
            "templates/page3.html",
            "templates/page4.html",
            "templates/page5.html",
            "templates/base.html",
            "static/css/base.css",
            "static/css/page1.css",
            "static/css/page2.css",
            "static/css/page3.css",
            "static/css/page5.css",
            "static/js/base.js",
            "static/js/page1.js",
            "static/js/page2.js",
            "static/js/page3.js",
            "static/js/page5.js",
            "static/js/upload.js",
        ],
        port=5000,
    )
