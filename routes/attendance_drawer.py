"""Independent detail API for the JMS Attendance P/A drawer.

The existing attendance batch API remains unchanged until Vue cutover.
"""

import json
import secrets
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, current_app, jsonify, request, session
from db import get_connection
from routes.attendance import (
    ADJUSTMENTS, SHIFTS, AttendanceConflict, InvalidAttendance,
    _authorized, _identity, _parse_date,
)

bp = Blueprint('attendance_drawer', __name__)

FIELDS = (
    'status', 'shift', 'overtime_minutes', 'short_leave_minutes',
    'remarks', 'actual_in_at', 'actual_out_at', 'gate_pass_type',
    'gate_out_at', 'gate_in_at', 'prior_late_intimation',
    'hod_notes', 'absence_reason',
)

PAYLOAD = {'date', 'employee_id', 'expected_revision', *FIELDS}
# NMTG_ATTENDANCE_LATE_COMING_V1
LATE_FIELDS = {'late_coming', 'late_minutes'}
PAYLOAD_WITH_LATE = PAYLOAD | LATE_FIELDS
# NMTG_ATTENDANCE_LATE_INTIMATION_BACKEND_V2
PAYLOAD_WITH_INTIMATION = (
    PAYLOAD_WITH_LATE | {'late_intimation_status'}
)

TIME_FIELDS = (
    'actual_in_at', 'actual_out_at',
    'gate_out_at', 'gate_in_at'
)

TEXT_LIMITS = {
    'remarks': 1000,
    'prior_late_intimation': 500,
    'hod_notes': 1000,
    'absence_reason': 1000,
}


def _failure(error):
    if isinstance(error, InvalidAttendance):
        return jsonify(success=False, error=str(error)), 400

    if isinstance(error, AttendanceConflict):
        return jsonify(success=False, error=str(error)), 409

    if getattr(error, 'errno', None) == 1062:
        return jsonify(
            success=False,
            error='Attendance changed. Refresh and retry.'
        ), 409

    current_app.logger.exception('Attendance drawer API failed')
    return jsonify(
        success=False,
        error='Unable to process attendance'
    ), 500


def _timestamp(value, field, selected):
    if value is None or value == '':
        return None

    if not isinstance(value, str) or len(value) not in (16, 19):
        raise InvalidAttendance(
            field + ' must be YYYY-MM-DDTHH:MM'
        )

    if value[10] != 'T':
        raise InvalidAttendance(
            field + ' must contain a date and time'
        )

    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        raise InvalidAttendance('Invalid ' + field) from None

    if (
        stamp.tzinfo is not None
        or stamp.microsecond
        or stamp.date() not in (
            selected, selected + timedelta(days=1)
        )
    ):
        raise InvalidAttendance(
            field + ' must use the attendance date or next day'
        )

    if field == 'actual_in_at' and stamp.date() != selected:
        raise InvalidAttendance(
            'Actual IN must be on the attendance date'
        )

    return stamp.strftime('%Y-%m-%d %H:%M:%S')


def _validate(data):
    if not isinstance(data, dict) or set(data) not in (
        PAYLOAD, PAYLOAD_WITH_LATE, PAYLOAD_WITH_INTIMATION
    ):
        raise InvalidAttendance(
            'Attendance drawer fields are missing or unexpected'
        )

    selected = _parse_date(data['date'])
    employee_id = data['employee_id']
    revision = data['expected_revision']

    if type(employee_id) is not int or employee_id < 1:
        raise InvalidAttendance('Invalid employee ID')

    if type(revision) is not int or revision < 0:
        raise InvalidAttendance('Invalid expected revision')

    status = data['status']
    shift = data['shift']
    overtime = data['overtime_minutes']
    leave = data['short_leave_minutes']

    if type(overtime) is not int or overtime not in ADJUSTMENTS:
        raise InvalidAttendance('Invalid overtime option')

    if type(leave) is not int or leave not in ADJUSTMENTS:
        raise InvalidAttendance('Invalid short-leave option')

    values = {}

    for field, limit in TEXT_LIMITS.items():
        value = data[field]

        if not isinstance(value, str) or len(value) > limit:
            raise InvalidAttendance(
                field + ' must be text up to ' +
                str(limit) + ' characters'
            )

        values[field] = value.strip()

    for field in TIME_FIELDS:
        values[field] = _timestamp(
            data[field], field, selected
        )

    gate = data['gate_pass_type']

    # Existing Step 36 clients can submit the original payload.
    # Missing late fields must not erase saved values.
    legacy_late = set(data) == PAYLOAD
    late_coming = None
    late_minutes = None
    late_intimation_status = None

    if not legacy_late:
        late_coming = data['late_coming']
        late_minutes = data['late_minutes']

        if type(late_coming) is not int or late_coming not in (0, 1):
            raise InvalidAttendance('Late Coming must be Yes or No')

        if type(late_minutes) is not int or not 0 <= late_minutes <= 1440:
            raise InvalidAttendance(
                'Late minutes must be between 0 and 1440'
            )

        if late_coming == 0 and late_minutes != 0:
            raise InvalidAttendance(
                'No late coming requires zero late minutes'
            )

        if late_coming == 1 and late_minutes == 0:
            raise InvalidAttendance(
                'Enter minutes when Late Coming is Yes'
            )

        if status == 'Absent' and late_coming:
            raise InvalidAttendance(
                'Absent entries cannot have late coming'
            )

    if 'late_intimation_status' in data:
        late_intimation_status = data['late_intimation_status']

        if late_coming == 1:
            if late_intimation_status not in (
                'Informed', 'Uninformed'
            ):
                raise InvalidAttendance(
                    'Select Informed or Uninformed for Late Coming'
                )
        elif late_intimation_status is not None:
            raise InvalidAttendance(
                'Late Intimation requires Late Coming'
            )

    if status == 'Present':
        if not isinstance(shift, str) or shift not in SHIFTS:
            raise InvalidAttendance(
                'Select General, Day or Night for Present'
            )

        if (
            not isinstance(gate, str)
            or gate not in ('None', 'Personal', 'Company')
        ):
            raise InvalidAttendance('Select a valid Gate Pass Type')

        if values['absence_reason']:
            raise InvalidAttendance(
                'Present entries cannot contain an absence reason'
            )

        if gate == 'None' and (
            values['gate_out_at'] or values['gate_in_at']
        ):
            raise InvalidAttendance(
                'No Gate Pass cannot contain gate timings'
            )

        if gate != 'None' and not (
            values['gate_out_at'] and values['gate_in_at']
        ):
            raise InvalidAttendance(
                'Gate Pass OUT and IN are required'
            )

        shift_minutes = SHIFTS[shift]

    elif status == 'Absent':
        if not values['absence_reason']:
            raise InvalidAttendance('Absence reason is mandatory')

        if (
            shift is not None
            or overtime
            or leave
            or gate != 'None'
            or any(values[field] for field in TIME_FIELDS)
            or values['prior_late_intimation']
            or values['hod_notes']
            or values['remarks']
        ):
            raise InvalidAttendance(
                'Absent entries may contain only an absence reason'
            )

        shift_minutes = 0

    else:
        raise InvalidAttendance(
            'Status must be Present or Absent'
        )

    def interval(start_field, end_field, label):
        start = values[start_field]
        end = values[end_field]

        if start and end:
            a = datetime.strptime(
                start, '%Y-%m-%d %H:%M:%S'
            )
            b = datetime.strptime(
                end, '%Y-%m-%d %H:%M:%S'
            )

            if b <= a or b - a > timedelta(hours=24):
                raise InvalidAttendance(
                    label +
                    ' duration must be positive and at most 24 hours'
                )

    interval(
        'actual_in_at', 'actual_out_at', 'Actual work'
    )
    interval(
        'gate_out_at', 'gate_in_at', 'Gate Pass'
    )

    if all(values[field] for field in TIME_FIELDS):
        if not (
            values['actual_in_at']
            <= values['gate_out_at']
            < values['gate_in_at']
            <= values['actual_out_at']
        ):
            raise InvalidAttendance(
                'Gate Pass must fall within actual work times'
            )

    state = dict(
        status=status,
        shift=shift,
        overtime_minutes=overtime,
        short_leave_minutes=leave,
        gate_pass_type=gate,
        late_coming=late_coming,
        late_minutes=late_minutes,
        late_intimation_status=late_intimation_status,
        **values
    )

    return selected, employee_id, revision, shift_minutes, state


def _iso(value):
    if isinstance(value, datetime):
        return value.strftime('%Y-%m-%d %H:%M:%S')
    return value


def _state(row):
    if row is None:
        return None

    result = {
        'status': row['attendance_status'],
        'shift': row['shift_name'],
        'overtime_minutes': int(row['overtime_minutes']),
        'short_leave_minutes': int(row['short_leave_minutes']),
        'remarks': row['remarks'] or '',
        'gate_pass_type': row['gate_pass_type'],
        'late_coming': int(row['late_coming']),
        'late_minutes': int(row['late_minutes']),
        'late_intimation_status': row['late_intimation_status'],
        'prior_late_intimation': (
            row['prior_late_intimation'] or ''
        ),
        'hod_notes': row['hod_notes'] or '',
        'absence_reason': row['absence_reason'] or '',
    }

    for field in TIME_FIELDS:
        result[field] = _iso(row[field])

    return result


def _existing(cur, employee_id, selected, lock=False):
    cur.execute('''
        SELECT id, revision, attendance_status, shift_name,
               overtime_minutes, short_leave_minutes, remarks,
               actual_in_at, actual_out_at, gate_pass_type,
               gate_out_at, gate_in_at, prior_late_intimation,
               hod_notes, absence_reason, late_coming, late_minutes, late_intimation_status,
               change_history
        FROM employee_daily_attendance
        WHERE employee_id=%s AND attendance_date=%s
    ''' + (' FOR UPDATE' if lock else ''),
    (employee_id, selected))

    return cur.fetchone()


@bp.get('/api/attendance/drawer')
def get_drawer():
    if not _identity()[0]:
        return jsonify(
            success=False, error='Login required'
        ), 401

    conn = cur = None

    try:
        selected = _parse_date(request.args.get('date'))

        try:
            employee_id = int(
                request.args.get('employee_id', '')
            )
        except (TypeError, ValueError):
            raise InvalidAttendance('Invalid employee ID') from None

        if employee_id < 1:
            raise InvalidAttendance('Invalid employee ID')

        conn = get_connection()
        cur = conn.cursor(dictionary=True)

        if not _authorized(cur):
            return jsonify(
                success=False,
                error='Attendance access denied'
            ), 403

        cur.execute('''
            SELECT id, employee_name, department, is_active
            FROM attendance_employee_master
            WHERE id=%s
        ''', (employee_id,))

        employee = cur.fetchone()
        record = _existing(cur, employee_id, selected)

        if employee is None or (
            not employee['is_active'] and record is None
        ):
            raise InvalidAttendance(
                'Employee not found for this attendance date'
            )

        if not session.get('attendance_csrf'):
            session['attendance_csrf'] = (
                secrets.token_urlsafe(32)
            )

        return jsonify(
            success=True,
            date=selected.isoformat(),
            employee={
                'id': employee['id'],
                'name': employee['employee_name'],
                'department': employee['department'],
                'active': bool(employee['is_active'])
            },
            expected_revision=(
                int(record['revision']) if record else 0
            ),
            entry=_state(record),
            csrf_token=session['attendance_csrf']
        )

    except Exception as error:
        return _failure(error)

    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()


@bp.post('/api/attendance/drawer')
def save_drawer():
    if not _identity()[0]:
        return jsonify(
            success=False, error='Login required'
        ), 401

    if str(
        session.get('role') or ''
    ).strip().lower() == 'plant_head':
        return jsonify(
            success=False,
            error='Plant Head is read-only'
        ), 403

    token = session.get('attendance_csrf')
    supplied = request.headers.get(
        'X-Attendance-CSRF', ''
    )

    if not token or not secrets.compare_digest(
        str(token), supplied
    ):
        return jsonify(
            success=False,
            error='Refresh Attendance before saving'
        ), 403

    conn = cur = None

    try:
        (
            selected, employee_id,
            revision, shift_minutes, state
        ) = _validate(request.get_json(silent=True))

        conn = get_connection()
        cur = conn.cursor(dictionary=True)

        if not _authorized(cur):
            return jsonify(
                success=False,
                error='Attendance access denied'
            ), 403

        actor_id, _ = _identity()

        actor_name = str(
            session.get('full_name')
            or session.get('username')
            or ''
        )[:100]

        if not actor_name:
            raise InvalidAttendance(
                'Current JMS user name unavailable'
            )

        cur.execute('''
            SELECT id, employee_name, department, is_active
            FROM attendance_employee_master
            WHERE id=%s FOR UPDATE
        ''', (employee_id,))

        employee = cur.fetchone()

        if not employee or not employee['is_active']:
            raise InvalidAttendance('Employee is not active')

        previous = _existing(
            cur, employee_id, selected, lock=True
        )

        previous_revision = (
            int(previous['revision']) if previous else 0
        )

        if revision != previous_revision:
            raise AttendanceConflict(
                'Attendance changed. Refresh date and retry.'
            )

        if state['late_coming'] is None:
            if previous and state['status'] == 'Present':
                state['late_coming'] = int(previous['late_coming'])
                state['late_minutes'] = int(previous['late_minutes'])
            else:
                state['late_coming'] = 0
                state['late_minutes'] = 0

        if state['late_coming'] == 0:
            state['late_intimation_status'] = None
        elif (
            state['late_intimation_status'] is None
            and previous is not None
            and state['status'] == 'Present'
        ):
            state['late_intimation_status'] = (
                previous['late_intimation_status']
            )

        if (
            state['late_coming'] == 1
            and state['late_intimation_status'] is None
        ):
            raise InvalidAttendance(
                'Select Informed or Uninformed for Late Coming'
            )

        old = _state(previous)

        if old == state:
            return jsonify(
                success=True,
                date=selected.isoformat(),
                employee_id=employee_id,
                revision=revision,
                changed=False
            )

        history = (
            json.loads(previous['change_history'])
            if isinstance(
                previous['change_history'], str
            )
            else previous['change_history']
        ) if previous else []

        if not isinstance(history, list):
            raise RuntimeError(
                'Invalid existing attendance history'
            )

        history.append({
            'at': datetime.now(
                timezone.utc
            ).isoformat(),
            'actor_id': actor_id,
            'actor': actor_name,
            'old': old,
            'new': state
        })

        columns = (
            'attendance_status',
            'shift_name',
            'shift_minutes',
            'overtime_minutes',
            'short_leave_minutes',
            'remarks',
            'actual_in_at',
            'actual_out_at',
            'gate_pass_type',
            'gate_out_at',
            'gate_in_at',
            'prior_late_intimation',
            'hod_notes',
            'absence_reason',
            'late_coming',
            'late_minutes',
            'late_intimation_status',
            'employee_name_snapshot',
            'department_snapshot',
            'updated_by',
            'updated_by_name',
            'change_history',
        )

        vals = [
            state['status'],
            state['shift'],
            shift_minutes,
            state['overtime_minutes'],
            state['short_leave_minutes'],
            state['remarks'],
            state['actual_in_at'],
            state['actual_out_at'],
            state['gate_pass_type'],
            state['gate_out_at'],
            state['gate_in_at'],
            state['prior_late_intimation'],
            state['hod_notes'],
            state['absence_reason'],
            state['late_coming'],
            state['late_minutes'],
            state['late_intimation_status'],
            employee['employee_name'],
            employee['department'],
            actor_id,
            actor_name,
            json.dumps(history)
        ]

        if previous:
            assignments = ', '.join(
                '`' + col + '`=%s'
                for col in columns
            )

            cur.execute(
                'UPDATE employee_daily_attendance SET ' +
                assignments +
                ', `revision`=`revision`+1 '
                'WHERE id=%s AND revision=%s',
                vals + [previous['id'], revision]
            )

            if cur.rowcount != 1:
                raise AttendanceConflict(
                    'Attendance revision changed. Refresh and retry.'
                )

        else:
            all_cols = (
                'employee_id',
                'attendance_date',
                'revision',
                'created_by',
                'created_by_name'
            ) + columns

            all_vals = [
                employee_id,
                selected,
                1,
                actor_id,
                actor_name
            ] + vals

            cur.execute(
                'INSERT INTO employee_daily_attendance (' +
                ', '.join(
                    '`' + col + '`'
                    for col in all_cols
                ) +
                ') VALUES (' +
                ', '.join('%s' for _ in all_cols) +
                ')',
                all_vals
            )

        conn.commit()

        return jsonify(
            success=True,
            date=selected.isoformat(),
            employee_id=employee_id,
            revision=revision + 1,
            changed=True
        )

    except Exception as error:
        if conn is not None:
            conn.rollback()
        return _failure(error)

    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()