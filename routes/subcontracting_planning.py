"""NMTG JMS subcontracting planning: read-only current-stage report."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from io import BytesIO

from flask import Blueprint, render_template, session, redirect, url_for, send_file
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from db import get_connection
from permission_utils import has_page_access, PAGE_SUBCONTRACTING_PLANNING

subcontracting_planning_bp = Blueprint("subcontracting_planning", __name__)

# Deliberately identical to the tested MySQL-CLI report; no +2mm allowance.
# A NULL weight is an unavailable calculation, never a zero-weight material.
SQL = r"""
SELECT
    x.process_name AS process,
    x.vendor AS vendor,
    x.material AS material,
    COUNT(*) AS item_count,
    SUM(x.qty) AS qty,
    CASE WHEN COUNT(*) = COUNT(x.weight_kg)
         THEN ROUND(SUM(x.weight_kg), 2)
         ELSE NULL END AS weight_kg
FROM (
    SELECT
        ji.id AS item_id,
        jpd.process_name,
        COALESCE(NULLIF(TRIM(jpd.vendor_name), ''), 'Not Assigned') AS vendor,
        COALESCE(NULLIF(TRIM(ji.material), ''), 'Material Not Available') AS material,
        COALESCE(ji.job_card_qty, ji.so_qty, 0) AS qty,
        CASE
            WHEN UPPER(ji.material) REGEXP 'ROUND|ROD'
             AND UPPER(ji.material) REGEXP '[0-9]+([.][0-9]+)?[[:space:]]*MM'
             AND TRIM(COALESCE(ji.cutting_size, '')) REGEXP
                 '^[0-9]+([.][0-9]+)?([[:space:]]*MM)?$'
            THEN PI() / 4
              * POW(CAST(REGEXP_SUBSTR(UPPER(ji.material),
                    '[0-9]+([.][0-9]+)?[[:space:]]*MM') AS DECIMAL(12,3)), 2)
              * CAST(ji.cutting_size AS DECIMAL(12,3))
              * COALESCE(ji.job_card_qty, ji.so_qty, 0)
              * 0.00000785
            ELSE NULL
        END AS weight_kg
    FROM job_card_items ji
    JOIN job_card_process_days jpd
      ON BINARY ji.job_card_no = BINARY jpd.job_card_no
    WHERE COALESCE(ji.is_deleted, 0) = 0
      AND jpd.in_time IS NOT NULL
      AND jpd.out_time IS NULL
      AND COALESCE(jpd.is_completed, 0) = 0
      AND LOWER(TRIM(ji.wip_status)) = LOWER(TRIM(jpd.process_name))
      AND (
          LOWER(TRIM(jpd.process_name)) LIKE 'forging%'
          OR LOWER(TRIM(jpd.process_name)) LIKE 'rough turning%'
          OR LOWER(TRIM(jpd.process_name)) LIKE 'heat treatment%'
      )
) x
GROUP BY x.process_name, x.vendor, x.material
ORDER BY
    FIELD(LOWER(TRIM(x.process_name)),
          'forging', 'rough turning', 'heat treatment'),
    x.process_name, x.vendor, x.material
"""

PROCESSES = ('Forging', 'Rough Turning', 'Heat Treatment')


def _num(value):
    return Decimal(str(value or 0))


def _summary(rows):
    rows = list(rows)
    missing = sum(1 for r in rows if r['weight_kg'] is None)
    return {
        'items': sum((r['item_count'] for r in rows), 0),
        'qty': sum((r['qty'] for r in rows), Decimal(0)),
        'weight': sum((r['weight_kg'] or Decimal(0) for r in rows), Decimal(0)),
        'missing': missing,
        'row_count': len(rows),
    }


def _fetch():
    conn = get_connection()
    cursor = None
    try:
        cursor = conn.cursor(dictionary=True)
        # All queries use SELECT only; no updates or writes.
        if not has_page_access(cursor, session.get('role'), session.get('user_id'),
                               PAGE_SUBCONTRACTING_PLANNING):
            return None
        cursor.execute(SQL)
        rows = cursor.fetchall() or []
        for row in rows:
            row['item_count'] = int(row['item_count'] or 0)
            row['qty'] = _num(row['qty'])
            row['weight_kg'] = None if row['weight_kg'] is None else _num(row['weight_kg'])
        return rows
    finally:
        if cursor:
            cursor.close()
        conn.close()


def _build(rows):
    by_process = []
    for process in PROCESSES:
        subset = [r for r in rows if r['process'].strip().lower().startswith(process.lower())]
        entry = dict(process=process, vendors=len(set(r['vendor'] for r in subset)))
        entry.update(_summary(subset))
        by_process.append(entry)

    by_vendor = defaultdict(list)
    by_vendor_process = defaultdict(list)
    for r in rows:
        by_vendor[r['vendor']].append(r)
        by_vendor_process[(r['vendor'], r['process'])].append(r)

    vendor_totals = [dict(vendor=v, **_summary(vrows))
                     for v, vrows in sorted(by_vendor.items(), key=lambda z: z[0].casefold())]
    vendor_process = [dict(vendor=v, process=p, **_summary(vrows))
                      for (v, p), vrows in sorted(by_vendor_process.items(),
                                                   key=lambda z: (z[0][0].casefold(), z[0][1].casefold()))]
    grand = dict(vendors=len(by_vendor), **_summary(rows))
    return by_process, vendor_totals, vendor_process, grand


@subcontracting_planning_bp.route('/subcontracting-planning')
def index():
    rows = _fetch()
    if rows is None:
        return redirect(url_for('pages.index'))
    by_process, vendor_totals, vendor_process, grand = _build(rows)
    return render_template('subcontracting_planning.html',
        active_page='subcontracting_planning', rows=rows,
        processes=by_process, vendor_totals=vendor_totals,
        vendor_process=vendor_process, grand=grand,
        updated_at=datetime.now().strftime('%d-%m-%Y %I:%M %p'))


def _write_sheet(wb, name, headers, data, weight_column=None):
    ws = wb.create_sheet(name)
    ws.append(headers)
    for row in data:
        ws.append(list(row))
    dark = PatternFill('solid', fgColor='173F6B')
    pale = PatternFill('solid', fgColor='EEF4FA')
    for cell in ws[1]:
        cell.fill = dark
        cell.font = Font(color='FFFFFF', bold=True)
        cell.alignment = Alignment(vertical='center')
    ws.row_dimensions[1].height = 28
    for idx, row in enumerate(ws.iter_rows(min_row=2), start=2):
        if idx % 2 == 0:
            for cell in row:
                cell.fill = pale
        for cell in row:
            if isinstance(cell.value, (int, float, Decimal)):
                cell.number_format = '#,##0.00' if (weight_column and cell.column == weight_column) else '#,##0.##'
    for index, header in enumerate(headers, start=1):
        letter = get_column_letter(index)
        ws.column_dimensions[letter].width = max(16, min(48, len(header) + 7))
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
    return ws


@subcontracting_planning_bp.route('/subcontracting-planning/export')
def export_excel():
    rows = _fetch()
    if rows is None:
        return redirect(url_for('pages.index'))
    process, vendor, vendor_process, grand = _build(rows)
    wb = Workbook()
    wb.remove(wb.active)
    _write_sheet(wb, 'Process Summary',
        ['Process', 'Vendors', 'Items', 'Qty (Nos.)', 'Recorded Weight (KG)', 'Missing Weight Rows'],
        [(r['process'], r['vendors'], r['items'], float(r['qty']), float(r['weight']), r['missing']) for r in process] +
        [('GRAND TOTAL', grand['vendors'], grand['items'], float(grand['qty']), float(grand['weight']), grand['missing'])], 5)
    _write_sheet(wb, 'Vendor Grand Total',
        ['Vendor / Subcontractor', 'Items', 'Qty (Nos.)', 'Recorded Weight (KG)', 'Missing Weight Rows'],
        [(r['vendor'], r['items'], float(r['qty']), float(r['weight']), r['missing']) for r in vendor] +
        [('GRAND TOTAL', grand['items'], float(grand['qty']), float(grand['weight']), grand['missing'])], 4)
    _write_sheet(wb, 'Vendor Summary',
        ['Vendor / Subcontractor', 'Process', 'Items', 'Qty (Nos.)', 'Recorded Weight (KG)', 'Missing Weight Rows'],
        [(r['vendor'], r['process'], r['items'], float(r['qty']), float(r['weight']), r['missing']) for r in vendor_process], 5)
    _write_sheet(wb, 'Subcontracting Planning',
        ['Process', 'Vendor / Subcontractor', 'Raw Material', 'No. of Items', 'Qty (Nos.)', 'Weight (KG)'],
        [(r['process'], r['vendor'], r['material'], r['item_count'], float(r['qty']),
          None if r['weight_kg'] is None else float(r['weight_kg'])) for r in rows], 6)
    notes = wb.create_sheet('Notes')
    notes.append(['Basis', 'Current saved WIP stage at Forging / Rough Turning / Heat Treatment'])
    notes.append(['Weight', 'Theoretical ROUND / ROD steel weight, 7850 kg/m3; actual cut size; no +2 mm'])
    notes.append(['Missing weight', 'Blank means not calculable, not zero. Recorded weight can be incomplete.'])
    notes.append(['Items/Qty', 'Sum of process workload; not necessarily distinct physical items across multiple stages.'])
    notes.column_dimensions['A'].width = 23
    notes.column_dimensions['B'].width = 105
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return send_file(output,
        as_attachment=True,
        download_name='NMTG_Subcontracting_Planning_%s.xlsx' % datetime.now().strftime('%Y%m%d_%H%M%S'),
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
