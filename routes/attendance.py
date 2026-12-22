"""Independent Attendance API. Access requires the Attendance page grant."""

import json
import secrets
from datetime import date, datetime, timezone

from flask import Blueprint, current_app, jsonify, request, session
from db import get_connection
from routes.page_access import resolve_pages

bp = Blueprint('attendance', __name__)
PAGE_KEY = 'attendance'
SHIFTS = {'General': 570, 'Day': 480, 'Night': 480}
ADJUSTMENTS = {0, 30, 45, 60, 90, 120, 150, 180, 240, 300, 360}


class InvalidAttendance(ValueError):
    pass


class AttendanceConflict(Exception):
    pass


def _parse_date(raw):
    if not isinstance(raw, str) or len(raw) != 10:
        raise InvalidAttendance('Date must be YYYY-MM-DD')
    try:
        result = date.fromisoformat(raw)
    except ValueError:
        raise InvalidAttendance('Invalid attendance date') from None
    if result.isoformat() != raw:
        raise InvalidAttendance('Date must be YYYY-MM-DD')
    return result


def _identity():
    try:
        uid = int(session.get('user_id'))
    except (ValueError, TypeError):
        uid = 0
    return uid, str(session.get('role') or '').strip().lower()


def _authorized(cur):
    uid, role = _identity()
    if not uid:
        return False
    return any(page.get('page_key') == PAGE_KEY
               for page in resolve_pages(cur, uid, role))


def _base_guard():
    if not _identity()[0]:
        return jsonify(success=False, error='Login required'), 401
    return None


def _normalize(entry):
    if not isinstance(entry, dict):
        raise InvalidAttendance('Each entry must be an object')
    if set(entry) != {'employee_id', 'expected_revision', 'status', 'shift',
                      'overtime_minutes', 'short_leave_minutes', 'remarks'}:
        raise InvalidAttendance('Attendance entry has missing or unexpected fields')

    eid = entry['employee_id']
    revision = entry['expected_revision']

    if type(eid) is not int or eid <= 0:
        raise InvalidAttendance('Invalid employee ID')
    if type(revision) is not int or revision < 0:
        raise InvalidAttendance('Invalid expected revision')

    status, shift = entry['status'], entry['shift']
    overtime, leave = entry['overtime_minutes'], entry['short_leave_minutes']

    if type(overtime) is not int or overtime not in ADJUSTMENTS:
        raise InvalidAttendance('Invalid overtime option')
    if type(leave) is not int or leave not in ADJUSTMENTS:
        raise InvalidAttendance('Invalid short-leave option')

    if status == 'Present':
        if not isinstance(shift, str) or shift not in SHIFTS:
            raise InvalidAttendance('Select General, Day or Night for Present')
        minutes = SHIFTS[shift]
    elif status == 'Absent':
        if shift is not None or overtime or leave:
            raise InvalidAttendance('Absent entries cannot contain a shift or adjustments')
        minutes = 0
    else:
        raise InvalidAttendance('Status must be Present or Absent')

    remarks = entry['remarks']
    if not isinstance(remarks, str) or len(remarks) > 1000:
        raise InvalidAttendance('Remarks must contain at most 1000 characters')

    return {
        'employee_id': eid,
        'revision': revision,
        'status': status,
        'shift': shift,
        'shift_minutes': minutes,
        'overtime': overtime,
        'leave': leave,
        'remarks': remarks
    }


def _error(exc):
    if isinstance(exc, InvalidAttendance):
        return jsonify(success=False, error=str(exc)), 400
    if isinstance(exc, AttendanceConflict):
        return jsonify(success=False, error=str(exc)), 409
    current_app.logger.exception('Attendance API failed')
    return jsonify(success=False, error='Attendance request failed'), 500


@bp.get('/api/attendance/day')
def day():
    blocked = _base_guard()
    if blocked is not None:
        return blocked

    conn = cur = None
    try:
        selected = _parse_date(request.args.get('date'))
        conn = get_connection()
        cur = conn.cursor(dictionary=True)

        if not _authorized(cur):
            return jsonify(success=False, error='Attendance access denied'), 403

        cur.execute('''
            SELECT e.id AS employee_id, e.employee_name, e.department,
                   d.attendance_status AS status, d.shift_name AS shift,
                   d.shift_minutes, d.overtime_minutes, d.short_leave_minutes,
                   d.net_minutes, d.remarks, d.revision
              FROM attendance_employee_master e
         LEFT JOIN employee_daily_attendance d
                ON d.employee_id=e.id AND d.attendance_date=%s
             WHERE e.is_active=1 OR d.id IS NOT NULL
             ORDER BY e.sort_order, e.id
        ''', (selected,))

        rows = cur.fetchall() or []

        totals = {
            'total': len(rows),
            'present': 0,
            'absent': 0,
            'unrecorded': 0,
            'overtime_minutes': 0,
            'short_leave_minutes': 0,
            'net_minutes': 0
        }

        for row in rows:
            status = row['status']
            totals[status.lower() if status else 'unrecorded'] += 1

            for field in ('overtime_minutes', 'short_leave_minutes', 'net_minutes'):
                totals[field] += int(row.get(field) or 0)

        token = session.get('attendance_csrf')
        if not token:
            token = secrets.token_urlsafe(32)
            session['attendance_csrf'] = token

        response = jsonify(
            success=True,
            date=selected.isoformat(),
            rows=rows,
            summary=totals,
            csrf_token=token,
            can_edit=str(session.get('role') or '').lower() != 'plant_head',
            shifts=SHIFTS,
            adjustments=sorted(ADJUSTMENTS)
        )
        response.headers['Cache-Control'] = 'no-store'
        return response

    except Exception as exc:
        return _error(exc)
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@bp.post('/api/attendance/day')
def save_day():
    blocked = _base_guard()
    if blocked is not None:
        return blocked

    if str(session.get('role') or '').strip().lower() == 'plant_head':
        return jsonify(success=False, error='Plant Head is read-only'), 403

    token = session.get('attendance_csrf')
    supplied = request.headers.get('X-Attendance-CSRF', '')

    if not token or not secrets.compare_digest(str(token), supplied):
        return jsonify(success=False, error='Refresh Attendance before saving'), 403

    conn = cur = None

    try:
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or set(payload) != {'date', 'entries'}:
            raise InvalidAttendance('Supply date and entries')

        selected = _parse_date(payload['date'])
        entries = payload['entries']

        if not isinstance(entries, list) or not 1 <= len(entries) <= 200:
            raise InvalidAttendance('Supply 1 to 200 changed employees')

        changes = [_normalize(e) for e in entries]
        ids = [e['employee_id'] for e in changes]

        if len(ids) != len(set(ids)):
            raise InvalidAttendance('An employee can appear only once in a save')

        conn = get_connection()
        cur = conn.cursor(dictionary=True)

        if not _authorized(cur):
            return jsonify(success=False, error='Attendance access denied'), 403

        actor_id, _ = _identity()
        actor_name = str(session.get('full_name') or session.get('username') or '')[:100]

        if not actor_name:
            raise InvalidAttendance('Current JMS user name unavailable')

        # Save the entire submitted batch in one transaction.
        # If any entry conflicts, all submitted changes roll back.
        for change in sorted(changes, key=lambda c: c['employee_id']):
            cur.execute('''
                SELECT id, employee_name, department, is_active
                  FROM attendance_employee_master
                 WHERE id=%s FOR UPDATE
            ''', (change['employee_id'],))

            employee = cur.fetchone()

            if not employee or not employee['is_active']:
                raise InvalidAttendance(
                    'Employee not active: ' + str(change['employee_id'])
                )

            cur.execute('''
                SELECT id, revision, attendance_status, shift_name,
                       overtime_minutes, short_leave_minutes, remarks,
                       change_history
                  FROM employee_daily_attendance
                 WHERE employee_id=%s AND attendance_date=%s
                 FOR UPDATE
            ''', (change['employee_id'], selected))

            before = cur.fetchone()
            revision = int(before['revision']) if before else 0

            if revision != change['revision']:
                raise AttendanceConflict(
                    'Attendance changed for employee ID ' +
                    str(change['employee_id']) +
                    '. Refresh date and retry.'
                )

            new_state = {
                'status': change['status'],
                'shift': change['shift'],
                'overtime_minutes': change['overtime'],
                'short_leave_minutes': change['leave'],
                'remarks': change['remarks']
            }

            old_state = ({
                'status': before['attendance_status'],
                'shift': before['shift_name'],
                'overtime_minutes': before['overtime_minutes'],
                'short_leave_minutes': before['short_leave_minutes'],
                'remarks': before['remarks']
            } if before else None)

            if old_state == new_state:
                continue

            history = (
                json.loads(before['change_history'])
                if isinstance(before['change_history'], str)
                else before['change_history']
            ) if before else []

            if not isinstance(history, list):
                raise RuntimeError('Invalid existing attendance change history')

            history.append({
                'at': datetime.now(timezone.utc).isoformat(),
                'actor_id': actor_id,
                'actor': actor_name,
                'old': old_state,
                'new': new_state
            })

            if before:
                cur.execute('''
                    UPDATE employee_daily_attendance
                       SET attendance_status=%s,
                           shift_name=%s,
                           shift_minutes=%s,
                           overtime_minutes=%s,
                           short_leave_minutes=%s,
                           remarks=%s,
                           employee_name_snapshot=%s,
                           department_snapshot=%s,
                           revision=revision+1,
                           updated_by=%s,
                           updated_by_name=%s,
                           change_history=%s
                     WHERE id=%s AND revision=%s
                ''', (
                    change['status'], change['shift'],
                    change['shift_minutes'], change['overtime'],
                    change['leave'], change['remarks'],
                    employee['employee_name'], employee['department'],
                    actor_id, actor_name, json.dumps(history),
                    before['id'], revision
                ))

                if cur.rowcount != 1:
                    raise AttendanceConflict('Revision changed. Refresh and retry.')

            else:
                cur.execute('''
                    INSERT INTO employee_daily_attendance
                        (employee_id, attendance_date, attendance_status,
                         shift_name, shift_minutes, overtime_minutes,
                         short_leave_minutes, employee_name_snapshot,
                         department_snapshot, remarks, revision,
                         created_by, updated_by, created_by_name,
                         updated_by_name, change_history)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,1,%s,%s,%s,%s,%s)
                ''', (
                    change['employee_id'], selected,
                    change['status'], change['shift'],
                    change['shift_minutes'], change['overtime'],
                    change['leave'], employee['employee_name'],
                    employee['department'], change['remarks'],
                    actor_id, actor_id, actor_name, actor_name,
                    json.dumps(history)
                ))

        conn.commit()

        return jsonify(
            success=True,
            date=selected.isoformat(),
            processed=len(changes)
        )

    except Exception as exc:
        if conn:
            conn.rollback()

        if getattr(exc, 'errno', None) == 1062:
            return jsonify(
                success=False,
                error='Attendance was saved by someone else. Refresh and retry.'
            ), 409

        return _error(exc)

    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()

# NMTG_ATTENDANCE_SCREEN_V1
@bp.get('/attendance')
def attendance_screen():
    from flask import make_response, redirect, render_template, url_for

    if not _identity()[0]:
        return redirect(url_for('auth.login'))

    conn = cur = None
    try:
        conn = get_connection()
        cur = conn.cursor(dictionary=True)
        if not _authorized(cur):
            return 'Attendance access denied', 403
        response = make_response(
            render_template('attendance.html', active_page='attendance')
        )
        response.headers['Cache-Control'] = 'no-store'
        return response
    except Exception as exc:
        return _error(exc)
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


# NMTG_ATTENDANCE_EMPLOYEE_MASTER_API_V1
# Archive preserves employee identity and all past attendance records.


def _master_guard(cur, write=False):
    if not _authorized(cur):
        return jsonify(success=False, error='Attendance access denied'), 403

    if write:
        uid, role = _identity()

        if role != 'admin':
            return jsonify(
                success=False,
                error='Admin permission required'
            ), 403

        token = session.get('attendance_csrf')
        supplied = request.headers.get('X-Attendance-CSRF', '')

        if not token or not secrets.compare_digest(
            str(token), str(supplied)
        ):
            return jsonify(
                success=False,
                error='Refresh Attendance before making changes'
            ), 403

    return None


def _master_payload(required):
    payload = request.get_json(silent=True)

    if not isinstance(payload, dict) or set(payload) != set(required):
        raise InvalidAttendance(
            'Employee request contains missing or unexpected fields'
        )

    return payload


def _master_text(payload, field, limit):
    value = payload.get(field)

    if not isinstance(value, str):
        raise InvalidAttendance(field + ' must be text')

    value = value.strip()

    if not value or len(value) > limit:
        raise InvalidAttendance(
            field + ' must contain 1 to ' + str(limit) + ' characters'
        )

    return value


def _master_revision(payload):
    revision = payload.get('expected_revision')

    if type(revision) is not int or revision < 1:
        raise InvalidAttendance('Valid employee revision required')

    return revision


@bp.get('/api/attendance/employees')
def attendance_employees_list():
    blocked = _base_guard()
    if blocked is not None:
        return blocked

    conn = cur = None

    try:
        conn = get_connection()
        cur = conn.cursor(dictionary=True)

        blocked = _master_guard(cur)
        if blocked is not None:
            return blocked

        cur.execute("""
            SELECT id, employee_name, department,
                   is_active, sort_order, revision
            FROM attendance_employee_master
            ORDER BY is_active DESC, sort_order, id
        """)

        return jsonify(
            success=True,
            employees=cur.fetchall() or [],
            can_manage=_identity()[1] == 'admin'
        )

    except Exception as exc:
        return _error(exc)

    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@bp.post('/api/attendance/employees')
def attendance_employee_create():
    blocked = _base_guard()
    if blocked is not None:
        return blocked

    conn = cur = None

    try:
        payload = _master_payload(
            ('employee_name', 'department')
        )

        name = _master_text(payload, 'employee_name', 255)
        department = _master_text(payload, 'department', 100)

        conn = get_connection()
        cur = conn.cursor(dictionary=True)

        blocked = _master_guard(cur, write=True)
        if blocked is not None:
            return blocked

        actor_id, _ = _identity()

        cur.execute("""
            INSERT INTO attendance_employee_master
                (employee_name, department, sort_order,
                 created_by, updated_by)
            SELECT %s, %s, COALESCE(MAX(sort_order), 0) + 1,
                   %s, %s
            FROM attendance_employee_master
        """, (name, department, actor_id, actor_id))

        employee_id = cur.lastrowid

        if cur.rowcount != 1:
            raise RuntimeError('Employee creation failed')

        cur.execute("""
            SELECT id, employee_name, department,
                   is_active, sort_order, revision
            FROM attendance_employee_master
            WHERE id=%s
        """, (employee_id,))

        employee = cur.fetchone()
        conn.commit()

        return jsonify(
            success=True,
            employee=employee
        ), 201

    except Exception as exc:
        if conn:
            conn.rollback()
        return _error(exc)

    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@bp.route(
    '/api/attendance/employees/<int:employee_id>',
    methods=['PATCH']
)
def attendance_employee_update(employee_id):
    blocked = _base_guard()
    if blocked is not None:
        return blocked

    conn = cur = None

    try:
        payload = _master_payload(
            ('employee_name', 'department', 'expected_revision')
        )

        name = _master_text(payload, 'employee_name', 255)
        department = _master_text(payload, 'department', 100)
        revision = _master_revision(payload)

        conn = get_connection()
        cur = conn.cursor(dictionary=True)

        blocked = _master_guard(cur, write=True)
        if blocked is not None:
            return blocked

        cur.execute("""
            SELECT employee_name, department, revision
            FROM attendance_employee_master
            WHERE id=%s FOR UPDATE
        """, (employee_id,))

        previous = cur.fetchone()

        if not previous:
            raise InvalidAttendance('Employee not found')

        if previous['revision'] != revision:
            raise AttendanceConflict(
                'Employee changed. Refresh and retry.'
            )

        if (
            previous['employee_name'] == name and
            previous['department'] == department
        ):
            conn.rollback()
            return jsonify(
                success=True,
                id=employee_id,
                revision=revision,
                unchanged=True
            )

        actor_id, _ = _identity()

        cur.execute("""
            UPDATE attendance_employee_master
            SET employee_name=%s,
                department=%s,
                revision=revision+1,
                updated_by=%s
            WHERE id=%s AND revision=%s
        """, (
            name, department, actor_id,
            employee_id, revision
        ))

        if cur.rowcount != 1:
            raise AttendanceConflict(
                'Employee changed. Refresh and retry.'
            )

        conn.commit()

        return jsonify(
            success=True,
            id=employee_id,
            revision=revision+1
        )

    except Exception as exc:
        if conn:
            conn.rollback()
        return _error(exc)

    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def _employee_set_active(employee_id, active):
    blocked = _base_guard()
    if blocked is not None:
        return blocked

    conn = cur = None

    try:
        payload = _master_payload(('expected_revision',))
        revision = _master_revision(payload)

        conn = get_connection()
        cur = conn.cursor(dictionary=True)

        blocked = _master_guard(cur, write=True)
        if blocked is not None:
            return blocked

        cur.execute("""
            SELECT is_active, revision
            FROM attendance_employee_master
            WHERE id=%s FOR UPDATE
        """, (employee_id,))

        previous = cur.fetchone()

        if not previous:
            raise InvalidAttendance('Employee not found')

        if previous['revision'] != revision:
            raise AttendanceConflict(
                'Employee changed. Refresh and retry.'
            )

        if bool(previous['is_active']) == active:
            raise AttendanceConflict(
                'Employee is already in the requested state'
            )

        actor_id, _ = _identity()

        cur.execute("""
            UPDATE attendance_employee_master
            SET is_active=%s,
                revision=revision+1,
                updated_by=%s
            WHERE id=%s AND revision=%s
        """, (
            1 if active else 0,
            actor_id,
            employee_id,
            revision
        ))

        if cur.rowcount != 1:
            raise AttendanceConflict(
                'Employee changed. Refresh and retry.'
            )

        conn.commit()

        return jsonify(
            success=True,
            id=employee_id,
            is_active=1 if active else 0,
            revision=revision+1
        )

    except Exception as exc:
        if conn:
            conn.rollback()
        return _error(exc)

    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@bp.post('/api/attendance/employees/<int:employee_id>/archive')
def attendance_employee_archive(employee_id):
    return _employee_set_active(employee_id, False)


@bp.post('/api/attendance/employees/<int:employee_id>/reactivate')
def attendance_employee_reactivate(employee_id):
    return _employee_set_active(employee_id, True)
