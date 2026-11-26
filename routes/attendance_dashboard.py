"""NMTG Attendance Dashboard - read-only workforce analytics."""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import date, timedelta

from flask import (
    Blueprint, Response, current_app, jsonify,
    request, session
)
from db import get_connection
from routes.page_access import resolve_pages

bp = Blueprint('attendance_dashboard', __name__)

PAGE_KEY = 'attendance_dashboard'
SHIFTS = ('General', 'Day', 'Night')
PERIOD_DAYS = {'today': 1, 'week': 7, 'month': 30}
TREND_DAYS = (7, 14, 30)


class BadFilter(ValueError):
    pass


def _actor():
    try:
        uid = int(session.get('user_id'))
    except (ValueError, TypeError):
        uid = 0

    role = str(session.get('role') or '').strip().lower()
    return uid, role


def _authorized(cur):
    uid, role = _actor()

    return bool(uid and any(
        page.get('page_key') == PAGE_KEY
        for page in resolve_pages(cur, uid, role)
    ))


def _parse_filters():
    raw_date = (
        request.args.get('date') or date.today().isoformat()
    ).strip()

    if len(raw_date) != 10:
        raise BadFilter('Date must be YYYY-MM-DD')

    try:
        day = date.fromisoformat(raw_date)
    except ValueError:
        raise BadFilter('Invalid reporting date') from None

    if day.isoformat() != raw_date:
        raise BadFilter('Date must be YYYY-MM-DD')

    period = str(
        request.args.get('period') or 'today'
    ).strip().lower()

    if period not in PERIOD_DAYS:
        raise BadFilter('Period must be today, week or month')

    try:
        trend_days = int(request.args.get('trend_days') or 14)
    except (TypeError, ValueError):
        raise BadFilter('Invalid trend days') from None

    if trend_days not in TREND_DAYS:
        raise BadFilter('Trend days must be 7, 14 or 30')

    department = str(
        request.args.get('department') or ''
    ).strip()

    if len(department) > 100:
        raise BadFilter('Invalid department filter')

    shift = str(
        request.args.get('shift') or ''
    ).strip()

    if shift and shift not in SHIFTS:
        raise BadFilter('Invalid shift filter')

    return dict(
        day=day,
        period=period,
        trend_days=trend_days,
        department=department,
        shift=shift,
        start=day - timedelta(days=PERIOD_DAYS[period] - 1),
        trend_start=day - timedelta(days=trend_days - 1)
    )


def _load_rows(cur, params):
    cur.execute("""
        SELECT id, employee_name, department, is_active
        FROM attendance_employee_master
        ORDER BY sort_order, id
    """)

    staff = cur.fetchall() or []
    active = [r for r in staff if r['is_active']]
    all_staff = {int(r['id']): r for r in staff}

    earliest = min(
        params['start'], params['trend_start']
    )

    cur.execute("""
        SELECT employee_id, attendance_date,
               attendance_status, shift_name,
               overtime_minutes, short_leave_minutes,
               net_minutes, employee_name_snapshot,
               department_snapshot
        FROM employee_daily_attendance
        WHERE attendance_date BETWEEN %s AND %s
        ORDER BY attendance_date, employee_id
    """, (earliest, params['day']))

    stored = cur.fetchall() or []
    by_date = defaultdict(dict)

    for item in stored:
        when = item['attendance_date']

        if isinstance(when, str):
            when = date.fromisoformat(when)

        by_date[when][int(item['employee_id'])] = item

    def selected(date_value):
        saved = by_date.get(date_value, {})

        # Active employees are included even when unrecorded.
        # Archived employees are included when saved history exists.
        staff_ids = (
            {int(emp['id']) for emp in active} |
            set(saved)
        )

        records = []

        for emp_id in sorted(staff_ids):
            employee = all_staff.get(emp_id)
            entry = saved.get(emp_id)

            if employee is None and entry is None:
                continue

            dept = (
                (entry.get('department_snapshot') or '')
                if entry else ''
            ) or (
                employee['department'] if employee else ''
            )

            name = (
                (entry.get('employee_name_snapshot') or '')
                if entry else ''
            ) or (
                employee['employee_name'] if employee else ''
            )

            status = (
                entry['attendance_status']
                if entry else 'Unrecorded'
            )

            shift = (
                entry['shift_name'] if entry else None
            )

            if (
                params['department'] and
                dept != params['department']
            ):
                continue

            # Shift-specific analysis includes matching
            # recorded shift entries only.
            if params['shift'] and shift != params['shift']:
                continue

            records.append(dict(
                date=date_value.isoformat(),
                employee_id=emp_id,
                employee_name=name,
                department=dept,
                status=status,
                shift=shift,
                overtime_minutes=(
                    int(entry['overtime_minutes'] or 0)
                    if entry else 0
                ),
                short_leave_minutes=(
                    int(entry['short_leave_minutes'] or 0)
                    if entry else 0
                ),
                net_minutes=(
                    int(entry['net_minutes'] or 0)
                    if entry else 0
                )
            ))

        return records

    return staff, selected


def _aggregate(rows):
    present = sum(
        r['status'] == 'Present' for r in rows
    )
    absent = sum(
        r['status'] == 'Absent' for r in rows
    )
    unrecorded = sum(
        r['status'] == 'Unrecorded' for r in rows
    )

    recorded = present + absent

    return dict(
        total=len(rows),
        present=present,
        absent=absent,
        unrecorded=unrecorded,
        rate=(
            round(100 * present / recorded, 1)
            if recorded else 0.0
        ),
        overtime=sum(
            r['overtime_minutes'] for r in rows
        ),
        shortleave=sum(
            r['short_leave_minutes'] for r in rows
        ),
        net=sum(
            r['net_minutes'] for r in rows
        )
    )


def _series(start, end, selected):
    current = start

    while current <= end:
        yield current, selected(current)
        current += timedelta(days=1)


def _compute(cur, params, include_export_rows=False):
    staff, selected = _load_rows(cur, params)

    dates_and_rows = list(
        _series(params['start'], params['day'], selected)
    )

    report_rows = [
        row
        for _, rows in dates_and_rows
        for row in rows
    ]

    summary = _aggregate(report_rows)

    trend = []

    for day, rows in _series(
        params['trend_start'],
        params['day'],
        selected
    ):
        agg = _aggregate(rows)
        total = agg['total']

        trend.append(dict(
            date=day.isoformat(),
            **agg,
            p=(
                round(100 * agg['present'] / total, 2)
                if total else 0
            ),
            a=(
                round(100 * agg['absent'] / total, 2)
                if total else 0
            ),
            u=(
                round(100 * agg['unrecorded'] / total, 2)
                if total else 0
            )
        ))

    grouped = defaultdict(list)

    for row in report_rows:
        grouped[row['department']].append(row)

    departments = [
        dict(department=name, **_aggregate(items))
        for name, items in grouped.items()
    ]

    departments.sort(
        key=lambda row: (
            -row['total'], row['department']
        )
    )

    shifts = [
        dict(
            name=name,
            duration=(
                '9.5h' if name == 'General' else '8h'
            ),
            **_aggregate([
                row for row in report_rows
                if row['shift'] == name
            ])
        )
        for name in SHIFTS
    ]

    exceptions = [
        row for row in report_rows
        if row['status'] != 'Present'
    ]

    exceptions.sort(
        key=lambda row: (
            row['date'],
            row['status'],
            row['employee_name']
        ),
        reverse=True
    )

    result = dict(
        success=True,
        filters=dict(
            date=params['day'].isoformat(),
            period=params['period'],
            trend_days=params['trend_days'],
            department=params['department'],
            shift=params['shift'],
            from_date=params['start'].isoformat(),
            to_date=params['day'].isoformat()
        ),
        departments_available=sorted({
            row['department'] for row in staff
        }),
        summary=summary,
        trend=trend,
        departments=departments,
        shifts=shifts,
        exceptions=exceptions[:80],
        exception_count=len(exceptions),
        notes=dict(
            no_shift_for_absent=True,
            unrecorded_not_absent=True,
            archived_records_preserved=True,
            historical_unrecorded_uses_current_active_roster=True
        )
    )

    if include_export_rows:
        result['records'] = report_rows

    return result


def _problem(error):
    if isinstance(error, BadFilter):
        return jsonify(
            success=False, error=str(error)
        ), 400

    current_app.logger.exception(
        'Attendance Dashboard read failed'
    )

    return jsonify(
        success=False,
        error='Dashboard request failed'
    ), 500


def _run_query(include_export_rows=False):
    if not _actor()[0]:
        return None, (
            jsonify(
                success=False,
                error='Login required'
            ), 401
        )

    conn = cur = None

    try:
        params = _parse_filters()

        conn = get_connection()
        cur = conn.cursor(dictionary=True)

        if not _authorized(cur):
            return None, (
                jsonify(
                    success=False,
                    error='Attendance Dashboard access denied'
                ), 403
            )

        # Read-only: no INSERT, UPDATE, DELETE or DDL.
        result = _compute(
            cur, params, include_export_rows
        )

        return result, None

    except Exception as error:
        return None, _problem(error)

    finally:
        if cur is not None:
            cur.close()

        if conn is not None:
            conn.close()


@bp.get('/api/attendance-dashboard/overview')
def overview():
    result, error = _run_query()

    if error is not None:
        return error

    response = jsonify(result)
    response.headers['Cache-Control'] = 'no-store'
    return response


def _csv_safe(value):
    if value is None:
        return ''

    text = str(value)

    # Protect spreadsheet applications from formulas
    # embedded in employee/department text.
    if text.lstrip().startswith((
        '=', '+', '-', '@', '\t', '\r', '\n'
    )):
        return "'" + text

    return text


@bp.get('/api/attendance-dashboard/export.csv')
def export_csv():
    result, error = _run_query(
        include_export_rows=True
    )

    if error is not None:
        return error

    view = str(
        request.args.get('view') or 'records'
    ).strip().lower()

    if view not in ('records', 'departments'):
        return jsonify(
            success=False,
            error='Report view must be records or departments'
        ), 400

    out = io.StringIO(newline='')
    writer = csv.writer(
        out, lineterminator='\r\n'
    )

    if view == 'records':
        writer.writerow([
            'Date', 'Employee', 'Department',
            'Shift', 'Status',
            'Overtime (minutes)',
            'Short Leave (minutes)',
            'Net Time (minutes)'
        ])

        for row in result['records']:
            writer.writerow([
                _csv_safe(row['date']),
                _csv_safe(row['employee_name']),
                _csv_safe(row['department']),
                row['shift'] or '',
                row['status'],
                row['overtime_minutes'],
                row['short_leave_minutes'],
                (
                    row['net_minutes']
                    if row['status'] == 'Present'
                    else ''
                )
            ])

    else:
        writer.writerow([
            'Department', 'Employee-days',
            'Present', 'Absent', 'Unrecorded',
            'Attendance rate (%)',
            'Overtime (minutes)',
            'Short Leave (minutes)',
            'Net Time (minutes)'
        ])

        for row in result['departments']:
            writer.writerow([
                _csv_safe(row['department']),
                row['total'],
                row['present'],
                row['absent'],
                row['unrecorded'],
                row['rate'],
                row['overtime'],
                row['shortleave'],
                row['net']
            ])

    filters = result['filters']
    filename = (
        'attendance_' + view + '_' +
        filters['from_date'] + '_to_' +
        filters['to_date'] + '.csv'
    )

    response = Response(
        '\ufeff' + out.getvalue(),
        content_type='text/csv; charset=utf-8'
    )

    response.headers['Content-Disposition'] = (
        'attachment; filename="' + filename + '"'
    )
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'

    return response


# NMTG_ATTENDANCE_DASHBOARD_SCREEN_V1
@bp.get('/attendance-dashboard')
def attendance_dashboard_screen():
    from flask import make_response, redirect, render_template, url_for

    if not _actor()[0]:
        return redirect(url_for('auth.login'))

    conn = cur = None

    try:
        conn = get_connection()
        cur = conn.cursor(dictionary=True)

        if not _authorized(cur):
            return 'Attendance Dashboard access denied', 403

        response = make_response(render_template(
            'attendance_dashboard.html',
            active_page='attendance_dashboard'
        ))
        response.headers['Cache-Control'] = 'no-store'
        return response

    except Exception:
        current_app.logger.exception('Attendance Dashboard page failed')
        return 'Unable to load Attendance Dashboard', 500

    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()
