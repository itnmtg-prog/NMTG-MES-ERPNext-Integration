"""Read-only date-range XLSX export for the JMS Attendance module."""

from datetime import date, timedelta
from io import BytesIO
from flask import Blueprint, Response, jsonify, request, session, current_app
from db import get_connection
from routes.attendance import _authorized

bp = Blueprint('attendance_excel', __name__)

HEADERS = [
    'Date', 'Employee ID', 'Employee', 'Department', 'Status', 'Shift',
    'Actual IN', 'Actual OUT', 'Overtime (min)', 'Short Leave (min)',
    'Late Coming', 'Late (min)', 'Gate Pass', 'Gate OUT', 'Gate IN',
    'Net Work (min)', 'Absence Reason', 'HOD Notes', 'Remarks'
]


def _date_param(key):
    raw = request.args.get(key, '')
    if not isinstance(raw, str) or len(raw) != 10:
        raise ValueError(key + ' must be YYYY-MM-DD')
    try:
        result = date.fromisoformat(raw)
    except ValueError:
        raise ValueError('Invalid ' + key) from None
    if result.isoformat() != raw:
        raise ValueError(key + ' must be YYYY-MM-DD')
    return result


def _safe(value):
    if value is None:
        return ''
    if isinstance(value, str):
        if value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r', '\n')):
            return "'" + value
        return value
    return value


def _make_workbook(start, end, staff, saved):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    detail = wb.active
    detail.title = 'Daily Attendance'
    summary = wb.create_sheet('Employee Summary')
    matrix = wb.create_sheet('Date Matrix')

    active = {int(e['id']): e for e in staff if e['is_active']}
    roster = {int(e['id']): e for e in staff}
    entries = {}
    for row in saved:
        entries[(int(row['employee_id']), row['attendance_date'])] = row
    ids = sorted(set(active) | {int(r['employee_id']) for r in saved})
    days = [(start + timedelta(days=i)) for i in range((end-start).days + 1)]

    def layout(ws, headers, widths, freeze):
        ws.append(headers)
        ws.freeze_panes = freeze
        ws.sheet_view.showGridLines = False
        for i, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = width
        for cell in ws[1]:
            cell.font = Font(name='Aptos', size=10, bold=True, color='FFFFFF')
            cell.fill = PatternFill('solid', fgColor='174A72')
            cell.alignment = Alignment(vertical='center', wrap_text=True)
        ws.row_dimensions[1].height = 30

    layout(detail, HEADERS,
           [13, 13, 29, 22, 15, 13, 20, 20, 16, 18, 14, 13,
            14, 20, 20, 18, 29, 28, 35], 'E2')
    layout(summary,
           ['Employee ID', 'Employee', 'Department', 'Present', 'Absent',
            'Unrecorded', 'OT (min)', 'Short Leave (min)', 'Net (min)'],
           [13, 29, 22, 13, 13, 16, 15, 20, 16], 'D2')
    matrix_headers = ['Employee ID', 'Employee', 'Department'] + days
    matrix.append(matrix_headers)
    matrix.freeze_panes = 'D2'
    matrix.sheet_view.showGridLines = False
    for c in matrix[1]:
        c.font = Font(name='Aptos', bold=True, color='FFFFFF', size=10)
        c.fill = PatternFill('solid', fgColor='174A72')
        c.alignment = Alignment(horizontal='center', vertical='center')
        if c.column > 3:
            c.number_format = 'DD-MMM'
    matrix.column_dimensions['A'].width = 13
    matrix.column_dimensions['B'].width = 29
    matrix.column_dimensions['C'].width = 22
    for n in range(4, len(matrix_headers) + 1):
        matrix.column_dimensions[get_column_letter(n)].width = 11
    matrix.row_dimensions[1].height = 30

    # One employee-day per active employee; archived employees appear only
    # where a stored attendance record exists. Unrecorded never means Absent.
    totals = {}
    for eid in ids:
        emp = roster.get(eid, {})
        name = emp.get('employee_name') or ''
        dept = emp.get('department') or ''
        counts = dict(Present=0, Absent=0, Unrecorded=0, ot=0, sl=0, net=0)
        statuses = []
        for day in days:
            row = entries.get((eid, day))
            if row is None and eid not in active:
                statuses.append('')
                continue
            status = row['attendance_status'] if row else 'Unrecorded'
            counts[status] += 1
            statuses.append({'Present':'P','Absent':'A','Unrecorded':'U'}[status])
            if row:
                counts['ot'] += int(row['overtime_minutes'] or 0)
                counts['sl'] += int(row['short_leave_minutes'] or 0)
                counts['net'] += int(row['net_minutes'] or 0)
            detail.append([
                day, eid,
                _safe((row or {}).get('employee_name_snapshot') or name),
                _safe((row or {}).get('department_snapshot') or dept),
                status, row['shift_name'] if row else '',
                row['actual_in_at'] if row else None,
                row['actual_out_at'] if row else None,
                int(row['overtime_minutes'] or 0) if row else None,
                int(row['short_leave_minutes'] or 0) if row else None,
                ('Yes' if row['late_coming'] else 'No') if row else '',
                int(row['late_minutes'] or 0) if row else None,
                row['gate_pass_type'] if row else '',
                row['gate_out_at'] if row else None,
                row['gate_in_at'] if row else None,
                int(row['net_minutes'] or 0) if row else None,
                _safe(row['absence_reason']) if row else '',
                _safe(row['hod_notes']) if row else '',
                _safe(row['remarks']) if row else ''
            ])
        totals[eid] = counts
        summary.append([eid, _safe(name), _safe(dept), counts['Present'],
                        counts['Absent'], counts['Unrecorded'], counts['ot'],
                        counts['sl'], counts['net']])
        matrix.append([eid, _safe(name), _safe(dept)] + statuses)

    detail.auto_filter.ref = f'A1:S{max(detail.max_row, 2)}'
    summary.auto_filter.ref = f'A1:I{max(summary.max_row, 2)}'
    matrix.auto_filter.ref = f'A1:{get_column_letter(matrix.max_column)}{max(matrix.max_row,2)}'
    for cells in detail.iter_rows(min_row=2, min_col=1, max_col=1):
        cells[0].number_format = 'DD/MM/YYYY'
    for cells in detail.iter_rows(min_row=2, min_col=7, max_col=15):
        for c in cells:
            if c.column in (7, 8, 14, 15) and c.value:
                c.number_format = 'DD/MM/YYYY HH:MM'

    note = wb.create_sheet('Read Me')
    note['A1'] = 'Attendance Excel Export'
    note['A2'] = 'From'; note['B2'] = start
    note['A3'] = 'To'; note['B3'] = end
    note['A5'] = 'P = Present; A = Absent; U = Unrecorded (no saved attendance).'
    note['A6'] = 'Unrecorded does not mean Absent.'
    note['A7'] = 'Active employees are shown across the range; archived employees only on saved dates.'
    note['A8'] = 'Working hours come from stored net_minutes; missing entries have blank net time.'
    note['B2'].number_format = note['B3'].number_format = 'DD/MM/YYYY'
    note.column_dimensions['A'].width = 100
    note.column_dimensions['B'].width = 20
    for c in ('A1',):
        note[c].font = Font(name='Aptos', size=16, bold=True, color='174A72')

    memory = BytesIO()
    wb.save(memory)
    return memory.getvalue()


@bp.get('/api/attendance/export.xlsx')
def attendance_excel_export():
    if not session.get('user_id'):
        return jsonify(success=False, error='Login required'), 401
    try:
        start = _date_param('from')
        end = _date_param('to')
        n_days = (end - start).days + 1
        if n_days < 1 or n_days > 366:
            raise ValueError('Select a date range of 1 to 366 days')
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    conn = cur = None
    try:
        conn = get_connection()
        if conn.in_transaction:
            conn.rollback()
        conn.start_transaction(readonly=True)
        cur = conn.cursor(dictionary=True)
        if not _authorized(cur):
            return jsonify(success=False, error='Attendance access denied'), 403
        cur.execute('''
            SELECT id, employee_name, department, is_active
              FROM attendance_employee_master
             ORDER BY sort_order, id
        ''')
        staff = cur.fetchall() or []
        cur.execute('''
            SELECT employee_id, attendance_date, attendance_status,
                   employee_name_snapshot, department_snapshot, shift_name,
                   actual_in_at, actual_out_at, overtime_minutes,
                   short_leave_minutes, late_coming, late_minutes,
                   gate_pass_type, gate_out_at, gate_in_at, net_minutes,
                   absence_reason, hod_notes, remarks
              FROM employee_daily_attendance
             WHERE attendance_date BETWEEN %s AND %s
             ORDER BY attendance_date, employee_id
        ''', (start, end))
        saved = cur.fetchall() or []
        content = _make_workbook(start, end, staff, saved)
        response = Response(
            content,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response.headers['Content-Disposition'] = (
            f'attachment; filename="JMS_Attendance_{start:%Y%m%d}_to_{end:%Y%m%d}.xlsx"'
        )
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response
    except Exception:
        current_app.logger.exception('Attendance Excel export failed')
        return jsonify(success=False, error='Attendance Excel export failed'), 500
    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.rollback()
            conn.close()