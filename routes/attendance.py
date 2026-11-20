"""JMS attendance pages and API. All routes require an explicit user grant."""

from datetime import datetime, timezone
import json

from flask import Blueprint, Response, current_app, g, jsonify, redirect, render_template, request, url_for
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge

from attendance_access import connection_factory, csrf_is_valid, csrf_token, selected_user, session_user_id
from attendance_module.domain import APIError, ValidationError
from attendance_module.store import AttendanceStore

bp = Blueprint("attendance", __name__, url_prefix="/attendance")


def _error(message, status, code):
    return jsonify(error=message, code=code), status


@bp.before_request
def _authorize():
    if session_user_id() is None:
        if request.path.startswith("/attendance/api/"):
            return _error("Your JMS session has expired. Sign in to JMS again.", 401, "login_required")
        return redirect(url_for("auth.login"))
    try:
        identity = selected_user()
    except Exception:
        current_app.logger.exception("Attendance permission lookup failed")
        return _error("Attendance access could not be checked. Please try again.", 503, "access_unavailable")
    if identity is None:
        return _error("Attendance access is not enabled for this JMS account. Ask your administrator.", 403, "forbidden")
    g.attendance_user = identity
    g.attendance_can_edit = identity["role"] != "plant_head"
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        if not g.attendance_can_edit:
            return _error("Plant Head access is read-only. Attendance changes are not permitted.", 403, "read_only")
        if not csrf_is_valid():
            return _error("The attendance session check failed. Refresh the page before saving.", 403, "csrf")


@bp.after_request
def _private_response(response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.vary.add("Cookie")
    return response


@bp.errorhandler(APIError)
def _domain_error(error):
    return _error(str(error), error.status, error.code)


@bp.errorhandler(BadRequest)
@bp.errorhandler(RequestEntityTooLarge)
def _bad_request(error):
    return _error("The attendance request is invalid or too large.", 400, "validation")


@bp.errorhandler(Exception)
def _unexpected_error(error):
    current_app.logger.exception("Attendance request failed")
    return _error("Attendance could not be loaded or saved. Please try again or contact your administrator.", 500, "server_error")


def _store():
    return AttendanceStore(connection_factory=connection_factory())


def _archived():
    values = request.args.getlist("include_archived") or ["0"]
    if len(values) != 1 or values[0] not in ("0", "1"):
        raise ValidationError("include_archived must be 0 or 1.")
    return values[0] == "1"


@bp.get("")
@bp.get("/")
def index():
    return render_template("attendance.html", active_page="attendance")


@bp.get("/api/health")
def health():
    return jsonify(ok=True, storage="MySQL")


@bp.get("/api/bootstrap")
def bootstrap():
    payload = _store().bootstrap()
    identity = g.attendance_user
    payload.update(
        csrf_token=csrf_token(),
        can_edit=g.attendance_can_edit,
        current_user={key: identity[key] for key in ("id", "username", "full_name")},
    )
    return jsonify(payload)


@bp.route("/api/attendance", methods=["GET", "PUT"])
def attendance_day():
    store = _store()
    if request.method in ("GET", "HEAD"):
        return jsonify(store.day(request.args.get("date")))
    if not request.is_json:
        raise ValidationError("Send attendance as an application/json request.")
    if request.content_length is not None and request.content_length > 512_000:
        raise ValidationError("The attendance request is too large.")
    # Bound reads even when a client omits Content-Length.
    content = request.stream.read(512_001)
    if len(content) > 512_000:
        raise ValidationError("The attendance request is too large.")
    try:
        payload = json.loads(content)
    except (ValueError, UnicodeDecodeError):
        raise ValidationError("Attendance request is not valid JSON.") from None
    identity = g.attendance_user
    actor = identity.get("full_name") or identity["username"]
    return jsonify(store.save(payload, actor=actor, actor_user_id=identity["id"]))


@bp.get("/api/report")
def report():
    return jsonify(_store().report(request.args.get("from"), request.args.get("to"), include_archived=_archived()))


@bp.get("/api/records")
def records():
    return jsonify(_store().records(
        request.args.get("from"), request.args.get("to"), request.args.get("person_id"), include_archived=_archived()
    ))


@bp.get("/api/audit")
def audit():
    return jsonify(_store().audit(request.args.get("date")))


@bp.get("/api/export")
def export():
    start, end, mode = request.args.get("from"), request.args.get("to"), request.args.get("mode", "detail")
    text = _store().csv_export(start, end, mode, include_archived=_archived())
    return Response(text, mimetype="text/csv", headers={
        "Content-Disposition": f'attachment; filename="attendance-{mode}-{start}-to-{end}.csv"'
    })


@bp.get("/api/backup")
def backup():
    response = jsonify(_store().backup())
    today = datetime.now(timezone.utc).date().isoformat()
    response.headers["Content-Disposition"] = f'attachment; filename="attendance-backup-{today}.json"'
    return response
