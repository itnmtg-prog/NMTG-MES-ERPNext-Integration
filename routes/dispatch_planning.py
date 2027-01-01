# NMTG_DISPATCH_JC_MESSAGE_V1
"""Independent Dispatch Planning module. LOCAL draft V1."""
from datetime import date, timedelta
from time import perf_counter  # NMTG_DP_ROWS_TIMING_V4
from flask import Blueprint, jsonify, request, session, send_from_directory, render_template, url_for
from db import get_connection
from routes.dispatch_fg_gate import fg_dispatch_blocking_reasons
from routes.dispatch_workspace_access import workspace_access
# NMTG_WORKSPACE_POLICY_INTEGRATION_V2
# NMTG_FG_DISPATCH_GATE_INTEGRATION_V2
from permission_utils import is_gaurang_special_user
from pathlib import Path
from routes import dispatch_assigned_so, dispatch_native_so

bp = Blueprint('dispatch_planning', __name__)
bp.register_blueprint(dispatch_assigned_so.bp)
bp.register_blueprint(dispatch_native_so.bp)
DIST = Path(__file__).resolve().parents[1] / 'frontend' / 'dispatch-planning-vue' / 'dist'
TRACEABILITY_BUILD = DIST.parent / 'traceability-server'
LOCAL_TRACEABILITY_BUILD = (
    DIST.parents[2] / '.local-build' / 'dispatch-traceability' /
    'dispatch-planning-vue'
)


def _traceability_build():
    if (request.host.split(':', 1)[0] in ('127.0.0.1', 'localhost')
            and (LOCAL_TRACEABILITY_BUILD / 'index.html').is_file()):
        return LOCAL_TRACEABILITY_BUILD
    return TRACEABILITY_BUILD


def _signed_in():
    return bool(session.get('user_id'))


_FIELD_DEPARTMENTS = {
    'sales_status': 'Sales',
    'dispatch_note': 'Dispatch',
    'store_note': 'Store',
    'assembly_note': 'Assembly',
    'packaging_note': 'Packaging',
    'quality_note': 'Quality Check',
    'ppc_note': 'PPC',
}


def _dispatch_override():
    return str(session.get('user_id') or '') == '33'


def _edit_allowed(field):
    if not _signed_in():
        return False
    role = str(session.get('role') or '').strip().lower()
    if role == 'admin' or (field == 'dispatch_note' and _dispatch_override()):
        return True

    # NMTG_FG_PAGE_ACCESS_GRANT_V1
    # Page access is the single gate: a user who may open Dispatch
    # Traceability or Dispatch Planning edits every field, like admin.
    from routes.dispatch_fg_traceability import _fg_department_allowed
    if _fg_department_allowed('Assembly'):
        return True
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            try:
                cur.execute(
                    'SELECT 1 FROM user_field_permissions '
                    'WHERE user_id=%s AND page_name=%s AND field_name=%s AND can_edit=1 LIMIT 1',
                    (session['user_id'], 'dispatch_planning', field),
                )
                if cur.fetchone():
                    return True
            finally:
                cur.close()
        finally:
            conn.close()
    except Exception:
        from flask import current_app
        current_app.logger.exception('Unable to check Dispatch field permissions')

    from routes.dispatch_fg_traceability import _fg_department_allowed

    department = _FIELD_DEPARTMENTS.get(field)
    if department and _fg_department_allowed(department):
        return True
    # SERVER requires an explicit field grant or supervisor process access here.
    if field in ('sales_status', 'dispatch_note'):
        return False
    if is_gaurang_special_user():
        return True
    return bool(department and role == ('quality' if field == 'quality_note' else department.lower()))


@bp.get('/dispatch-planning')
# NMTG_DISPATCH_SEPARATE_PAGES_V1
@bp.get('/dispatch-planning/traceability')
@bp.get('/dispatch-planning/records')
def page():
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401
    if not (DIST / 'index.html').exists():
        return 'Dispatch Vue is not built. Run npm run build in frontend/dispatch-planning-vue.', 503
        # NMTG_DISPATCH_BASE_LAYOUT_V1
    import re
    from flask import current_app

    # NMTG_DISPATCH_RECORDS_LIVE_V1
    records_standard_preview = (
        request.path.rstrip('/') == '/dispatch-planning/records'
    )

    build_file = (
        DIST / 'records-standard.html'
        if records_standard_preview
        else DIST / 'index.html'
    )

    traceability_snapshot = request.path.rstrip('/') == '/dispatch-planning/traceability'
    if traceability_snapshot:
        build_file = _traceability_build() / 'index.html'
        if not build_file.is_file():
            return 'Dispatch Traceability snapshot is not installed.', 503

    build_html = build_file.read_text(encoding='utf-8')

    js_match = re.search(
        r'src="(/dispatch-planning/assets/[^"]+\.js)"',
        build_html
    )
    css_match = re.search(
        r'href="(/dispatch-planning/assets/[^"]+\.css)"',
        build_html
    )

    if not js_match or not css_match:
        return 'Dispatch Vue build assets not found.', 503

    vue_js, vue_css = js_match.group(1), css_match.group(1)
    if traceability_snapshot:
        vue_js = url_for('dispatch_planning.traceability_assets', filename=Path(vue_js).name)
        vue_css = url_for('dispatch_planning.traceability_assets', filename=Path(vue_css).name)

    return render_template(
        'dispatch_planning_vue.html',
        vue_js=vue_js,
        vue_css=vue_css,
        traceability_snapshot=traceability_snapshot and build_file.parent == TRACEABILITY_BUILD,
        records_standard_preview=records_standard_preview,
        source_pilot_enabled=current_app.config.get('DISPATCH_SOURCE_PILOT_ENABLED', False),
        active_page='dispatch_planning'
    )



def _sync_visible_automatic_approvals(connection, cursor, rows):
    """Synchronize only unresolved assembly groups in this rows response."""
    from flask import current_app
    from routes.dispatch_auto_approval import (
        GROUP_FIELDS,
        synchronize_automatic_approvals,
    )

    target_keys = {
        tuple(row.get(field) for field in GROUP_FIELDS)
        for row in rows
        if (
            str(row.get('ppc_status') or 'Pending').strip() == 'Pending'
            or str(row.get('quality_status') or 'Pending').strip() == 'Pending'
        )
    }
    if not target_keys:
        return 0

    updated = synchronize_automatic_approvals(
        connection,
        assembly_keys=target_keys,
    )
    if not updated:
        return 0

    row_map = {
        int(row['item_id']): row
        for row in rows
        if row.get('item_id') is not None
    }
    item_ids = sorted(row_map)

    for offset in range(0, len(item_ids), 300):
        batch = item_ids[offset:offset + 300]
        placeholders = ','.join(['%s'] * len(batch))
        cursor.execute("""
            SELECT
                job_card_item_id,
                COALESCE(ppc_status, 'Pending') AS ppc_status,
                COALESCE(quality_status, 'Pending') AS quality_status,
                ppc_updated_at,
                quality_updated_at,
                ppc_updated_by,
                quality_updated_by
            FROM dispatch_planning_approvals
            WHERE job_card_item_id IN (""" + placeholders + """)
        """, tuple(batch))

        for approval in cursor.fetchall() or []:
            row = row_map.get(int(approval['job_card_item_id']))
            if row is None:
                continue
            for field in (
                'ppc_status',
                'quality_status',
                'ppc_updated_at',
                'quality_updated_at',
                'ppc_updated_by',
                'quality_updated_by',
            ):
                row[field] = approval.get(field)

    current_app.logger.info(
        "Dispatch Planning targeted auto approval updated %s statuses",
        updated,
    )
    return updated


@bp.get('/dispatch-planning/traceability/assets/<path:filename>')
def traceability_assets(filename):
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401
    return send_from_directory(str(_traceability_build() / 'assets'), filename)


@bp.get('/dispatch-planning/assets/<path:filename>')
def assets(filename):
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401
    return send_from_directory(str(DIST / 'assets'), filename)



# NMTG_DISPATCH_FG_DIRECT_SFG_V1
# FG quantity = minimum planned quantity across linked SFG components.
# No BOM mapping or consumption ratios are used.
# NMTG_FG_STAGE_QTY_V1
def _dispatch_fg_stage_qty_batch(cur, assembly_rows):
    """
    FG level quantity that has ARRIVED at each department stage.

    Read only. Never writes and never invents a figure: a stage
    with no recorded source returns None, not zero.

    Child grouping and the minimum rule match _dispatch_fg_batch
    exactly, so numerator and denominator describe the same set
    of SFG Job Cards. Quality Check is located positionally in
    each Job Card's own saved route, never by Process Master.

    Must be called AFTER calculated_fg_qty is merged onto rows.
    """
    from collections import defaultdict

    rows = [
        r for r in assembly_rows
        if r.get('item_id') is not None
    ]
    if not rows:
        return {}

    # Level 1 SFG set, identical to the one the automatic PPC and
    # Quality approvals use, so the figure cannot contradict the
    # approval shown beside it.
    from routes.dispatch_auto_approval import (
        GROUP_FIELDS,
        _is_c_level_description,
        _fetch_target_records,
        _required_sfg_members,
    )
    from routes.dispatch_so_billing import billing_completion

    def _is_l1(member):
        return (
            int(member.get('has_direct_assembly_link') or 0) == 1
            and int(member.get('has_nested_assembly_link') or 0) == 0
            and bool(str(member.get('hierarchy_item_name') or '').strip())
            and not _is_c_level_description(
                member.get('hierarchy_item_name')
            )
        )

    def _norm(source):
        return tuple(
            str(source.get(field) or '').strip()
            for field in GROUP_FIELDS
        )

    keys = {}
    raw_keys = {}

    for r in rows:
        norm = _norm(r)
        # Customer name may legitimately be blank; the rest cannot.
        if not (norm[1] and norm[3]):  # NMTG_ADV_SO_ALLOC_V1
            continue
        keys.setdefault(norm, []).append(r)
        raw_keys.setdefault(
            norm, tuple(r.get(field) for field in GROUP_FIELDS)
        )

    if not keys:
        return {}

    jobs = defaultdict(lambda: defaultdict(list))
    cards = set()

    # NMTG_SFG_NO_BOM_FALLBACK_V1
    fallback_jobs = defaultdict(lambda: defaultdict(list))
    fallback_cards = defaultdict(set)
    for member in _fetch_target_records(cur, list(raw_keys.values())):
        norm = _norm(member)
        if norm not in keys:
            continue
        child = str(member.get("child_code") or "").strip()
        if not child or member.get("item_id") is None:
            continue
        card_no = str(member.get("job_card_no") or "").strip()
        fallback_jobs[norm][child].append(member)
        fallback_cards[norm].add(card_no)
        if _is_l1(member):
            jobs[norm][child].append(member)
            cards.add(card_no)
    for norm in list(keys):
        if not jobs.get(norm):
            jobs[norm] = fallback_jobs.get(norm, {})
            cards.update(fallback_cards.get(norm, set()))

    billing_members = {
        key: _required_sfg_members([r for entries in fallback_jobs[key].values() for r in entries])
        for key in keys
    }
    cards.update(str(r.get('job_card_no') or '').strip()
                 for required in billing_members.values() for r in required)
    cards.discard('')
    if not cards:
        return {}

    routes = defaultdict(list)
    card_list = sorted(cards)

    for offset in range(0, len(card_list), 300):
        batch = card_list[offset:offset + 300]
        placeholders = ','.join(['%s'] * len(batch))
        cur.execute("""
            SELECT job_card_no, id, process_name,
                   COALESCE(is_completed, 0) AS is_completed
            FROM job_card_process_days
            WHERE job_card_no IN (""" + placeholders + """)
            ORDER BY job_card_no, id
        """, tuple(batch))
        for r in cur.fetchall() or []:
            routes[str(r.get('job_card_no') or '').strip()].append(r)

    # Positional milestones: the process before Quality Check,
    # and Quality Check itself. Ambiguous routes fail closed.
    milestone = {}
    for card, route in routes.items():
        marks = [
            index for index, process in enumerate(route)
            if str(process.get('process_name') or '').strip().casefold()
            == 'quality check'
        ]
        if len(marks) != 1 or marks[0] < 1:
            continue
        milestone[card] = (
            (
                str(route[marks[0] - 1].get('process_name') or '').strip(),
                int(route[marks[0] - 1].get('is_completed') or 0) == 1,
            ),
            (
                str(route[marks[0]].get('process_name') or '').strip(),
                int(route[marks[0]].get('is_completed') or 0) == 1,
            ),
        )

    item_ids = sorted({
        int(entry['item_id'])
        for key in keys
        for child in jobs.get(key, {})
        for entry in jobs[key][child]
    } | {int(entry['item_id']) for required in billing_members.values() for entry in required})

    moved = defaultdict(dict)
    for offset in range(0, len(item_ids), 300):
        batch = item_ids[offset:offset + 300]
        placeholders = ','.join(['%s'] * len(batch))
        cur.execute("""
            SELECT job_card_item_id, process_name,
                   COALESCE(qty_moved_out, 0) AS qty_moved_out
            FROM job_card_stage_qty
            WHERE job_card_item_id IN (""" + placeholders + """)
        """, tuple(batch))
        for r in cur.fetchall() or []:
            item_id = int(r.get('job_card_item_id') or 0)
            name = str(r.get('process_name') or '').strip().casefold()
            qty = int(r.get('qty_moved_out') or 0)
            moved[item_id][name] = moved[item_id].get(name, 0) + qty

    # Split WIP is the exception, not the rule. When a Job Card
    # item carries no stage quantity rows at all, the whole
    # quantity moves with the process, so fall back to its
    # recorded actual quantity once that process is completed.
    has_stage_rows = set(moved.keys())
    item_actual = {}
    billing_quantities = {}

    for offset in range(0, len(item_ids), 300):
        batch = item_ids[offset:offset + 300]
        placeholders = ','.join(['%s'] * len(batch))
        cur.execute("""
            SELECT id, COALESCE(actual_qty, job_card_qty, so_qty, 0) AS qty,
                   COALESCE(NULLIF(so_qty,0),job_card_qty) AS planned, actual_qty
            FROM job_card_items
            WHERE id IN (""" + placeholders + """)
        """, tuple(batch))
        for r in cur.fetchall() or []:
            item_actual[int(r.get('id') or 0)] = int(r.get('qty') or 0)
            billing_quantities[r['id']] = (r['planned'], r['actual_qty'])

    # FG level stage quantities. Same source the Dispatch
    # Traceability screen shows as "Available at <department>",
    # so the two screens cannot disagree.
    fg_stage = defaultdict(dict)
    fg_ids = sorted({int(r['item_id']) for r in rows})
    for offset in range(0, len(fg_ids), 300):
        batch = fg_ids[offset:offset + 300]
        placeholders = ','.join(['%s'] * len(batch))
        cur.execute("""
            SELECT job_card_item_id, department,
                   COALESCE(qty_available, 0) AS qty_available,
                   COALESCE(qty_hold, 0) AS qty_hold,
                   COALESCE(qty_moved_out, 0) AS qty_moved_out
            FROM dispatch_fg_stage_qty
            WHERE job_card_item_id IN (""" + placeholders + """)
        """, tuple(batch))
        for r in cur.fetchall() or []:
            fg_stage[int(r.get('job_card_item_id') or 0)][
                str(r.get('department') or '').strip()
            ] = {
                'done': int(r.get('qty_moved_out') or 0),
                'left': int(r.get('qty_available') or 0)
                        + int(r.get('qty_hold') or 0),
            }

    # NMTG_TABLE_OPS_FALLBACK_V1
    fg_ops = defaultdict(dict)
    fg_ops_dt = defaultdict(dict)
    for offset in range(0, len(fg_ids), 300):
        batch = fg_ids[offset:offset + 300]
        placeholders = ",".join(["%s"] * len(batch))
        cur.execute(
            "SELECT job_card_item_id, department, operation_qty, "
            "completed_at "
            "FROM dispatch_fg_operations "
            "WHERE job_card_item_id IN (" + placeholders + ")",
            tuple(batch)
        )
        for r in cur.fetchall() or []:
            _iid = int(r.get("job_card_item_id") or 0)
            _dept = str(r.get("department") or "").strip()
            _done = r.get("completed_at")
            if _done is not None:
                fg_ops_dt[_iid][_dept] = _done.strftime("%Y-%m-%d")
            if r.get("operation_qty") is None:
                continue
            fg_ops[_iid][_dept] = int(r.get("operation_qty") or 0)

    # NMTG_STAGE_DATE_V1
    fg_appr_dt = {}
    for offset in range(0, len(fg_ids), 300):
        batch = fg_ids[offset:offset + 300]
        placeholders = ",".join(["%s"] * len(batch))
        cur.execute(
            "SELECT job_card_item_id, ppc_updated_at, "
            "quality_updated_at, store_updated_at "
            "FROM dispatch_planning_approvals "
            "WHERE job_card_item_id IN (" + placeholders + ")",
            tuple(batch)
        )
        for r in cur.fetchall() or []:
            fg_appr_dt[int(r.get("job_card_item_id") or 0)] = {
                k: (v.strftime("%Y-%m-%d") if v else None)
                for k, v in (
                    ("ppc", r.get("ppc_updated_at")),
                    ("quality", r.get("quality_updated_at")),
                    ("store", r.get("store_updated_at")),
                )
            }

    def _arrived(key, which):
        """Minimum across child codes. None if any SFG is unknown."""
        totals = []
        for child, entries in jobs.get(key, {}).items():
            child_total = 0
            counted = False
            for entry in entries:
                card = str(entry.get('job_card_no') or '').strip()
                names = milestone.get(card)
                if not names:
                    return None
                name, completed = names[which]
                item_id = int(entry['item_id'])

                if not completed:
                    value = 0
                else:
                    # A split WIP row at this exact process wins.
                    # Otherwise the whole quantity flowed through
                    # with the process and the item total applies.
                    value = moved.get(item_id, {}).get(
                        name.casefold()
                    )
                    if value is None:
                        value = item_actual.get(item_id)
                    if value is None:
                        return None

                child_total += int(value)
                counted = True
            if not counted:
                return None
            totals.append(child_total)
        return min(totals) if totals else None

    results = {}

    for key, key_rows in keys.items():
        # Completion of each stage's own work, not its intake.
        finished_production = _arrived(key, 0)
        finished_quality = _arrived(key, 1)
        billing = billing_completion(billing_members[key], routes, moved, billing_quantities)

        for row in key_rows:
            item_id = int(row['item_id'])
            total = row.get('calculated_fg_qty')
            stages = fg_stage.get(item_id, {})

            def _fg(department, _stages=stages, _total=total,
                    _ops=fg_ops.get(item_id, {}),
                    _dts=fg_ops_dt.get(item_id, {})):
                _dt = _dts.get(department)
                block = _stages.get(department)
                if block:
                    return {
                        "actual": block["done"],
                        "total": block["done"] + block["left"],
                        "date": _dt,
                    }
                op_qty = _ops.get(department)
                if op_qty is not None:
                    return {"actual": op_qty,
                            "total": _total or op_qty, "date": _dt}
                return {"actual": None, "total": _total, "date": _dt}

            results[item_id] = {
                'billing': billing,
                'ppc': {
                    'actual': finished_production, 'total': total,
                    'date': fg_appr_dt.get(item_id, {}).get('ppc')
                },
                'quality': {
                    'actual': finished_quality, 'total': total,
                    'date': fg_appr_dt.get(item_id, {}).get('quality')
                },
                'assembly': _fg('Assembly'),
                'packaging': _fg('Packaging'),
                'store': _fg('Store'),
            }

    return results

def _dispatch_fg_batch(cur, assembly_rows):
    from collections import defaultdict
    from decimal import Decimal, InvalidOperation

    keys = {
        (
            str(r.get('so_no') or '').strip(),
            str(r.get('work_order_no') or '').strip(),
            str(r.get('parent_code') or '').strip()
        )
        for r in assembly_rows
    }
    # NMTG_FG_QTY_NO_SO_V1
    keys = {k for k in keys if k[1] and k[2]}

    if not keys:
        return {}

    jobs = defaultdict(lambda: defaultdict(dict))
    key_list = sorted(keys)

    for offset in range(0, len(key_list), 150):
        batch = key_list[offset:offset + 150]
        clauses = ' OR '.join(
            ['(COALESCE(TRIM(jc.so_no), \'\') = %s AND jc.work_order_no <=> %s'
             ' AND jc.parent_code <=> %s)']
            * len(batch)
        )
        params = tuple(value for k in batch for value in k)

        cur.execute("""
            SELECT
                jc.so_no,
                jc.work_order_no,
                jc.parent_code,
                jc.child_code,
                jc.job_card_no,
                ji.id AS item_id,
                CASE
                    WHEN NULLIF(TRIM(jc.so_no), '') IS NULL
                    THEN COALESCE(NULLIF(ji.so_qty, 0), ji.job_card_qty)
                    ELSE ji.so_qty
                END AS so_qty
            FROM job_cards jc
            JOIN job_card_items ji
              ON ji.job_card_no = jc.job_card_no
            WHERE COALESCE(ji.is_deleted, 0) = 0
              AND (""" + clauses + """)
        """, params)

        for r in cur.fetchall() or []:
            key = (
                str(r.get('so_no') or '').strip(),
                str(r.get('work_order_no') or '').strip(),
                str(r.get('parent_code') or '').strip()
            )
            child = str(r.get('child_code') or '').strip()
            item_id = r.get('item_id')

            if key in keys and child and item_id is not None:
                jobs[key][child][item_id] = r

    results = {}

    for key in keys:
        components = []
        quantities = []
        errors = []

        for child, row_map in sorted(jobs.get(key, {}).items()):
            entries = list(row_map.values())
            planned_total = Decimal('0')
            valid = True

            for entry in entries:
                try:
                    raw = entry.get('so_qty')
                    if raw is None:
                        raise InvalidOperation

                    qty = Decimal(str(raw))

                    if not qty.is_finite() or qty < 0:
                        raise InvalidOperation

                    planned_total += qty

                except (InvalidOperation, ValueError, TypeError):
                    valid = False
                    break

            component = {
                'sfg_code': child,
                'job_card_nos': sorted({
                    str(e.get('job_card_no') or '')
                    for e in entries
                }),
                'bom_qty_per_fg': None,
                'planned_sfg_qty': str(planned_total) if valid else None,
                'possible_fg_qty': None,
                'remaining_sfg_qty': None,
                'status': 'OK' if valid else 'INVALID_SFG_QTY'
            }

            if valid:
                quantities.append(planned_total)
                component['possible_fg_qty'] = str(planned_total)
            else:
                errors.append('Invalid Job Card quantity: ' + child)

            components.append(component)

        if not components:
            errors.append('No linked active SFG Job Cards')

        minimum = min(quantities) if quantities and not errors else None

        if minimum is not None:
            for component in components:
                if component['status'] == 'OK':
                    component['remaining_sfg_qty'] = str(
                        Decimal(component['planned_sfg_qty']) - minimum
                    )

        if minimum is not None and minimum == minimum.to_integral_value():
            display_qty = int(minimum)
        elif minimum is not None:
            display_qty = float(minimum)
        else:
            display_qty = None

        results[key] = {
            'calculated_fg_qty': display_qty,
            'fg_qty_status': 'OK' if display_qty is not None else 'QTY_UNAVAILABLE',
            'fg_qty_warnings': errors,
            'fg_qty_components': components
        }

    return results


# NMTG_HISTORICAL_WO_DISPLAY_V1
# Display only. Does not modify dispatch, QC, stock, or SO allocations.
def _dispatch_historical_qty_batch(cur, rows):
    from decimal import Decimal
    from routes.dispatch_so_two_file_import import _wo_key as wo_key

    for row in rows:
        row["historical_dispatched_qty"] = None
        row["historical_pending_qty"] = None
        row["historical_dispatch_status"] = ""

    keys = sorted({
        wo_key(r.get("work_order_no"))
        for r in rows
        if wo_key(r.get("work_order_no"))
    })

    if not keys:
        return

    history = {}

    for offset in range(0, len(keys), 300):
        batch = keys[offset:offset + 300]
        marks = ",".join(["%s"] * len(batch))

        cur.execute("""
            SELECT normalized_wo, jms_qty,
                   dispatched_qty, pending_qty, dispatch_type
            FROM dispatch_wo_historical_qty
            WHERE normalized_wo IN (""" + marks + """)
        """, tuple(batch))

        for record in cur.fetchall() or []:
            history[str(record["normalized_wo"])] = record

    for row in rows:
        key = wo_key(row.get("work_order_no"))
        record = history.get(key)

        if not record:
            continue

        kind = str(record["dispatch_type"] or "")

        # Multiple FG groups are not attributed to an individual FG.
        if kind == "FULL_MULTI_GROUP":
            row["historical_dispatch_status"] = "Group review"
            continue

        if kind not in ("FULL", "PARTIAL"):
            row["historical_dispatch_status"] = "Review required"
            continue

        try:
            planned = Decimal(str(record["jms_qty"]))
            dispatched = Decimal(str(record["dispatched_qty"]))
            pending = Decimal(str(record["pending_qty"]))
            live = Decimal(str(row["calculated_fg_qty"]))

            valid = (
                all(v.is_finite() for v in (
                    planned, dispatched, pending, live
                ))
                and planned > 0
                and dispatched > 0
                and pending >= 0
                and dispatched + pending == planned
                and live == planned
                and (
                    (kind == "FULL" and pending == 0)
                    or (kind == "PARTIAL" and pending > 0)
                )
            )
        except (ValueError, TypeError, ArithmeticError):
            valid = False

        if not valid:
            row["historical_dispatch_status"] = "Qty review"
            continue

        row["historical_dispatched_qty"] = float(dispatched)
        row["historical_pending_qty"] = float(pending)
        row["historical_dispatch_status"] = (
            "Full" if kind == "FULL" else "Partial"
        )

# NMTG_ASSEMBLY_DISPATCH_V1
# NMTG_ACTUAL_DISPATCH_READ_V2
@bp.get('/api/dispatch-planning/traceability/rows')
def traceability_rows():
    return rows(read_only=True)


@bp.get('/api/dispatch-planning/rows')
def rows(*, read_only=False):
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401

    tab = request.args.get('tab', 'production')
    period = request.args.get('period', 'daily')
    date_text = request.args.get('date', date.today().isoformat())
    search = (request.args.get('search') or '').strip()

    if tab not in ('production', 'completed', 'dispatched'):
        return jsonify(success=False, error='Invalid tab'), 400

    # NMTG_ADVANCE_PERIOD_V6: Advance Plan is a separate, date-independent view.
    if period not in ('daily', 'weekly', 'monthly', 'overdue', 'advance'):
        return jsonify(success=False, error='Invalid period'), 400

    global_search = bool(search)
    if global_search and len(search) < 2:
        return jsonify(
            success=False,
            error='Enter at least 2 characters for Global Search'
        ), 400
    if len(search) > 100:
        return jsonify(
            success=False,
            error='Search cannot exceed 100 characters'
        ), 400

    try:
        anchor = date.fromisoformat(date_text)
    except ValueError:
        return jsonify(success=False, error='Invalid date'), 400

    if period == 'weekly':
        begin = anchor - timedelta(days=anchor.weekday())
        end = begin + timedelta(days=7)
    elif period == 'monthly':
        begin = anchor.replace(day=1)
        if begin.month == 12:
            end = begin.replace(year=begin.year + 1, month=1)
        else:
            end = begin.replace(month=begin.month + 1)
    else:
        begin = anchor
        end = anchor + timedelta(days=1)

    # NMTG_DISPATCH_CARRY_FORWARD_V2
    # Normal periods only show records due within their period.
    # Overdue shows incomplete dispatches due BEFORE the selected date.
    # NMTG_DISPATCH_COMBINED_CARRY_V3
    # NMTG_ADVANCE_PERIOD_V6: Normal views include dated SO reservations;
    # Advance view does not depend on a selected delivery date.
    if not global_search and period == 'advance':
        params = []
    elif not global_search and period == 'overdue':
        params = [anchor]
    elif not global_search:
        params = [begin, end, begin]
        if tab != 'dispatched':
            params.append(end)
    else:
        params = []

    # NMTG_DP_REQ_REUSE_V5: one cache per response, never across requests.
    # It is consumed only by the auto-approval and FG-stage hierarchy reader.
    from flask import g
    g._nmtg_dp_group_cache_v5 = {}

    # NMTG_DP_ROWS_TIMING_V4: server-only timing, no query or result changes.
    _perf_start = perf_counter()
    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        conn.start_transaction(readonly=global_search or read_only)
        from routes.dispatch_fg_search import identifier_source_matches

        source_matches = identifier_source_matches(cursor, search) if global_search else None
        search_group_join = ''
        search_match_type = None
        result_limit = 250 if global_search else 10000

        if global_search:
            pattern = search if source_matches else (
                '%' + search.replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
            )
            eligibility_sql = """
                COALESCE(search_ji.is_deleted, 0) = 0
                AND NULLIF(TRIM(search_jc.work_order_no), '') IS NOT NULL
                AND NULLIF(TRIM(search_jc.parent_code), '') IS NOT NULL
                AND NULLIF(TRIM(search_jc.assembly_name), '') IS NOT NULL
                AND TRIM(search_jc.assembly_name) NOT REGEXP '^[Bb][Oo][Mm][[:space:]]+[Nn][Oo][.][[:space:]]*:'
                AND TRIM(search_jc.assembly_name) <> 'WItem Desc'
            """

            # Identifier matches take precedence so an SO/WO/JC lookup cannot
            # pull unrelated groups through an incidental text/code match.
            identifier_match = source_matches is not None
            if not identifier_match:
                cursor.execute("""
                    SELECT 1
                    FROM job_cards search_jc
                    JOIN job_card_items search_ji
                      ON search_ji.job_card_no = search_jc.job_card_no
                    WHERE """ + eligibility_sql + """
                      AND (
                        search_jc.so_no LIKE %s ESCAPE '!'
                        OR search_jc.work_order_no LIKE %s ESCAPE '!'
                        OR search_jc.job_card_no LIKE %s ESCAPE '!'
                        OR EXISTS (
                            SELECT 1 FROM dispatch_wo_so_allocations aso
                            WHERE aso.fg_item_id = search_ji.id
                              AND aso.so_no LIKE %s ESCAPE '!'
                        )
                      )
                    LIMIT 1
                """, (pattern, pattern, pattern, pattern))

                identifier_match = bool(cursor.fetchone())
            if identifier_match:
                search_match_type = 'identifier'
                match_sql = """
                    search_jc.so_no LIKE %s ESCAPE '!'
                    OR search_jc.work_order_no LIKE %s ESCAPE '!'
                    OR search_jc.job_card_no LIKE %s ESCAPE '!'
                    OR EXISTS (
                        SELECT 1 FROM dispatch_wo_so_allocations aso
                        WHERE aso.fg_item_id = search_ji.id
                          AND aso.so_no LIKE %s ESCAPE '!'
                    )
                """
                params = [pattern, pattern, pattern, pattern]
                linked_ids = sorted(source_matches['linked']) if source_matches else []
                if linked_ids:
                    match_sql += ' OR search_ji.id IN (' + ','.join(['%s'] * len(linked_ids)) + ')'
                    params.extend(linked_ids)
            else:
                search_match_type = 'description'
                match_sql = """
                    search_jc.parent_code LIKE %s ESCAPE '!'
                    OR search_jc.customer_name LIKE %s ESCAPE '!'
                    OR search_jc.assembly_name LIKE %s ESCAPE '!'
                    OR EXISTS (
                        SELECT 1 FROM dispatch_wo_so_allocations aso
                        WHERE aso.fg_item_id = search_ji.id
                          AND aso.customer_name LIKE %s ESCAPE '!'
                    )
                """
                params = [pattern, pattern, pattern, pattern]

            search_group_join = """
                INNER JOIN (
                    SELECT DISTINCT
                        search_jc.so_no,
                        search_jc.work_order_no,
                        search_jc.customer_name,
                        search_jc.parent_code,
                        search_jc.assembly_name
                    FROM job_cards search_jc
                    JOIN job_card_items search_ji
                      ON search_ji.job_card_no = search_jc.job_card_no
                    WHERE """ + eligibility_sql + """
                      AND (""" + match_sql + """)
                    ORDER BY
                        search_jc.so_no,
                        search_jc.work_order_no,
                        search_jc.parent_code,
                        search_jc.assembly_name
                    LIMIT 251
                ) search_groups
                  ON search_groups.so_no <=> jc.so_no
                 AND search_groups.work_order_no <=> jc.work_order_no
                 AND search_groups.customer_name <=> jc.customer_name
                 AND search_groups.parent_code <=> jc.parent_code
                 AND search_groups.assembly_name <=> jc.assembly_name
            """

            planning_where = '1 = 1'
        else:
            # NMTG_DISPATCHED_TAB_V1
            if tab == 'dispatched':
                status_filter = (
                    "(g.dispatched_items > 0 OR EXISTS ("
                    "SELECT 1 FROM dispatch_wo_historical_qty h "
                    "WHERE h.work_order_no = g.work_order_no "
                    "AND h.dispatch_type = 'PARTIAL'))"
                )
            else:
                status_filter = (
                    '(g.dispatched_items = 0 AND g.completed_items = g.total_items)'
                    if tab == 'completed'
                    else '(g.dispatched_items = 0 AND g.completed_items < g.total_items)'
                )
            # NMTG_ADVANCE_PERIOD_V6: Keep unsold WOs out of dated plans;
            # return them in Advance Plan even when production is complete.
            if period == 'advance':
                date_filter = "NULLIF(TRIM(g.so_no), '') IS NULL"
                if dispatch_native_so.installed(cursor):
                    date_filter = ("(" + date_filter + " OR EXISTS (SELECT 1 FROM dispatch_native_so_releases nr"
                                   " WHERE nr.fg_item_id=g.item_id))")
                if tab != 'dispatched':
                    status_filter = 'g.dispatched_items < g.total_items'
            elif period == 'overdue':
                date_filter = (
                    'g.delivery_date < %s'
                    if tab == 'dispatched'
                    else """g.delivery_date < %s
                       AND g.dispatched_items < g.total_items"""
                )
            elif tab == 'dispatched':
                date_filter = """(
                    (g.delivery_date >= %s AND g.delivery_date < %s)
                    OR g.delivery_date < %s
                    OR (
                        g.delivery_date IS NULL
                        AND EXISTS (
                            SELECT 1 FROM dispatch_wo_historical_qty h
                            WHERE h.work_order_no = g.work_order_no
                        )
                    )
                )"""
            else:
                date_filter = """(
                    (g.delivery_date >= %s AND g.delivery_date < %s)
                    OR (
                        g.delivery_date < %s
                        AND g.dispatched_items < g.total_items
                    )
                )"""
            if period in ('daily', 'weekly', 'monthly') and tab != 'dispatched':
                # Assigned portions are visible through their SO due dates,
                # including overdue carry-forward portions. Advance balances
                # do not generate rows in the normal dated views.
                date_filter = (
                    '(' + date_filter +
                    " AND NULLIF(TRIM(g.so_no), '') IS NOT NULL"
                    " OR (NULLIF(TRIM(g.so_no), '') IS NULL"
                    " AND EXISTS (SELECT 1 FROM dispatch_wo_so_allocations aso"
                    " WHERE aso.fg_item_id = g.item_id"
                    " AND aso.delivery_date < %s)))"
                )
            planning_where = date_filter + ' AND ' + status_filter

        # NMTG_ADV_SO_ALLOC_V1: Preserve null/blank SO identities.
        so_required = ''

        sql = """
            SELECT
                g.item_id,

        /* NMTG_BULK_FG_SIZE_LOOKUP_V1 */
        NULL AS product_size,

                g.so_no,
                g.work_order_no,
                g.customer_name,
                g.assembly_name,
                g.parent_code,
                g.delivery_date, g.verified_so_date, g.so_delivery_date, g.so_date_conflict, g.so_dd_conflict,
                g.date_conflict,
                g.dispatched_items,
                CASE
                    WHEN g.completed_items = g.total_items
                    THEN 'Completed' ELSE 'In Production'
                END AS production_state,
                DATE_FORMAT(
                    COALESCE(dp.production_date, g.delivery_date),
                    '%Y-%m-%d'
                ) AS production_date,
                COALESCE(dp.ppc_note, '') AS ppc_note,
                COALESCE(dp.ppc_status, 'Pending') AS ppc_status,
                COALESCE(dp.quality_note, '') AS quality_note,
                COALESCE(dp.quality_status, 'Pending') AS quality_status,
                COALESCE(dp.assembly_note, '') AS assembly_note,
                COALESCE(dp.assembly_status, 'Pending') AS assembly_status,
                COALESCE(dp.packaging_note, '') AS packaging_note,
                COALESCE(dp.packaging_status, 'Pending') AS packaging_status,
                COALESCE(dp.store_note, '') AS store_note,
                COALESCE(dp.store_status, 'Pending') AS store_status,
                COALESCE(dp.sales_status, 'Not Done') AS sales_status,
                COALESCE(dp.production_date_remark, '')
                    AS production_date_remark,
                COALESCE(dp.delivery_date_remark, '')
                    AS delivery_date_remark,
                COALESCE(dp.delivery_date_updated_by, '')
                    AS delivery_date_updated_by,
                COALESCE(dp.dispatch_note, '') AS dispatch_note,
                COALESCE(dp.dispatch_status, 'Pending') AS dispatch_status,
                dp.ppc_updated_at,
                dp.quality_updated_at,
                dp.assembly_updated_at,
                dp.packaging_updated_at,
                dp.store_updated_at,
                dp.sales_updated_at,
                dp.dispatch_updated_at,

                /* NMTG_LAST_UPDATED_SEPARATE_V2 */
                COALESCE(dp.ppc_updated_by, '') AS ppc_updated_by,
                COALESCE(dp.quality_updated_by, '') AS quality_updated_by,
                COALESCE(dp.assembly_updated_by, '') AS assembly_updated_by,
                COALESCE(dp.packaging_updated_by, '') AS packaging_updated_by,
                COALESCE(dp.store_updated_by, '') AS store_updated_by,
                COALESCE(dp.sales_updated_by, '') AS sales_updated_by,
                COALESCE(dp.dispatch_updated_by, '') AS dispatch_updated_by,

                COALESCE(dp.is_dispatched, 0) AS is_dispatched,
                DATE_FORMAT(dp.actual_dispatch_date, '%Y-%m-%d') AS actual_dispatch_date,
                dp.dispatched_by,
                -- NMTG_ACTUAL_DISPATCH_LAST_UPDATED_V1
                CAST(dp.dispatched_at AS CHAR) AS dispatched_at
            FROM (
                SELECT
                    MIN(ji.id) AS item_id,
                    jc.so_no,
                    jc.work_order_no,
                    jc.customer_name,
                    jc.parent_code,
                    jc.assembly_name,
                    MIN(ji.delivery_date) AS delivery_date,
                    MIN(CASE WHEN jc.so_date_csv_verified=1 THEN jc.so_date END) AS verified_so_date,
                    MIN(jc.so_delivery_date) AS so_delivery_date,
                    COUNT(DISTINCT CASE WHEN jc.so_date_csv_verified=1 THEN jc.so_date END)>1 AS so_date_conflict,
                    COUNT(DISTINCT jc.so_delivery_date)>1 AS so_dd_conflict,
                    CASE
                        WHEN COUNT(DISTINCT ji.delivery_date) > 1
                        THEN 1 ELSE 0
                    END AS date_conflict,
                    COUNT(*) AS total_items,
                    SUM(
                        CASE
                            WHEN COALESCE(dp_items.is_dispatched, 0) = 1
                            THEN 1 ELSE 0
                        END
                    ) AS dispatched_items,
                    SUM(
                        CASE
                            WHEN jc.final_status = 'Completed'
                              OR LOWER(TRIM(COALESCE(ji.wip_status, ''))) = 'store'
                            THEN 1 ELSE 0
                        END
                    ) AS completed_items
                FROM job_cards jc
                JOIN job_card_items ji
                  ON ji.job_card_no = jc.job_card_no
                LEFT JOIN dispatch_planning_approvals dp_items
                  ON dp_items.job_card_item_id = ji.id
                """ + search_group_join + """
                WHERE COALESCE(ji.is_deleted, 0) = 0
                  """ + so_required + """
                  AND NULLIF(TRIM(jc.work_order_no), '') IS NOT NULL
                  AND (NULLIF(TRIM(jc.assembly_name), '') IS NOT NULL
                       OR EXISTS (SELECT 1 FROM dispatch_wo_historical_qty h
                                  WHERE h.work_order_no = jc.work_order_no))
                  AND COALESCE(TRIM(jc.assembly_name), '') NOT REGEXP '^[Bb][Oo][Mm][[:space:]]+[Nn][Oo][.][[:space:]]*:'
                  AND COALESCE(TRIM(jc.assembly_name), '') <> 'WItem Desc'
                GROUP BY
                    jc.so_no,
                    jc.work_order_no,
                    jc.customer_name,
                    jc.parent_code,
                    jc.assembly_name
            ) g
            LEFT JOIN dispatch_planning_approvals dp
              ON dp.job_card_item_id = g.item_id
            WHERE """ + planning_where + """
            ORDER BY
                g.delivery_date,
                g.so_no,
                g.work_order_no,
                g.assembly_name
            LIMIT """ + str(result_limit + (1 if global_search else 0)) + """
        """

        cursor.execute(sql, tuple(params))
        data = cursor.fetchall() or []
        _perf_query = perf_counter()
        truncated = (
            len(data) > result_limit
            if global_search
            else len(data) == result_limit
        )
        if global_search and truncated:
            data = data[:result_limit]

        # NMTG_AUTO_APPROVAL_V22
        # The rows query has already identified the relevant FG groups. Reuse
        # that bounded set instead of scanning every Job Card on each refresh.
        try:
            if not global_search and not read_only:
                _sync_visible_automatic_approvals(conn, cursor, data)
        except Exception:
            from flask import current_app
            current_app.logger.exception(
                "Dispatch Planning targeted approval synchronization failed"
            )
            # Approval synchronization must not break the existing rows API.

        _perf_approvals = perf_counter()
        fg_results = _dispatch_fg_batch(cursor, data)
        _perf_fg = perf_counter()

        # Fetch Product Size once per relevant FG code.
        # Exact parent-code mapping, no per-FG scalar subquery.
        _fg_codes = sorted({
            str(r.get('parent_code') or '').strip()
            for r in data
            if str(r.get('parent_code') or '').strip()
        })

        _fg_sizes = {}

        for _table, _code_column in (
            ('items', 'item_code'),
            ('so_mapping_master', 'parent_code')
        ):
            _source_sizes = {}

            for _offset in range(0, len(_fg_codes), 300):
                _chunk = _fg_codes[_offset:_offset + 300]
                _placeholders = ','.join(['%s'] * len(_chunk))

                cursor.execute(
                    'SELECT ' + _code_column + ' AS fg_code, size '
                    'FROM ' + _table + ' '
                    'WHERE ' + _code_column + ' IN (' +
                    _placeholders + ') '
                    'AND NULLIF(TRIM(size), %s) IS NOT NULL',
                    tuple(_chunk) + ('',)
                )

                for _record in cursor.fetchall():
                    _code = str(
                        _record.get('fg_code') or ''
                    ).strip().casefold()

                    _size = str(
                        _record.get('size') or ''
                    ).strip()

                    if _code and _size:
                        _source_sizes.setdefault(
                            _code, set()
                        ).add(_size)

            for _code, _values in _source_sizes.items():
                if len(_values) == 1 and _code not in _fg_sizes:
                    _fg_sizes[_code] = next(iter(_values))

        for _fg_row in data:
            _fg_code = str(
                _fg_row.get('parent_code') or ''
            ).strip().casefold()

            _fg_row['product_size'] = _fg_sizes.get(_fg_code)

        for row in data:
            fg_key = (
                str(row.get('so_no') or '').strip(),
                str(row.get('work_order_no') or '').strip(),
                str(row.get('parent_code') or '').strip()
            )
            row.update(fg_results.get(fg_key, {
                'calculated_fg_qty': None,
                'fg_qty_status': 'VERIFICATION_REQUIRED',
                'fg_qty_warnings': ['FG quantity not available'],
                'fg_qty_components': []
            }))

        # Historical WO quantities are read-only and WO-scoped.
        _dispatch_historical_qty_batch(cursor, data)

        # NMTG_FG_STAGE_QTY_V1
        try:
            _stage_qty = _dispatch_fg_stage_qty_batch(cursor, data)
        except Exception:
            from flask import current_app
            current_app.logger.exception(
                "FG stage quantity calculation failed"
            )
            _stage_qty = {}

        for row in data:
            row['stage_qty'] = _stage_qty.get(row.get('item_id')) or {}
        _perf_stage = perf_counter()

        # NMTG_ADV_SO_ALLOC_V1: Batch-read dispatch-only SO reservations.
        # Never write jc.so_no or split SFG job card quantities here.
        releases = dispatch_native_so.records_releases(cursor,data) if dispatch_native_so.installed(cursor) else {}
        for row in data:
            if row['item_id'] in releases:
                ledger, _ = releases[row['item_id']]
                row['native_release'] = dispatch_native_so.projection(row['item_id'],ledger)
        advance_rows = [
            r for r in data
            if not str(r.get('so_no') or '').strip() or r.get('native_release')
        ]
        allocation_map = {}
        advance_ids = [int(r['item_id']) for r in advance_rows]
        for offset in range(0, len(advance_ids), 300):
            ids = advance_ids[offset:offset + 300]
            marks = ','.join(['%s'] * len(ids))
            cursor.execute("""
                SELECT a.id, a.fg_item_id, a.so_no, a.customer_name, a.qty,
                       COALESCE(s.source_line_id, a.source_line_id) AS source_line_id,
                       a.delivery_date, a.unit_rate, a.assigned_by, a.assigned_at
                FROM dispatch_wo_so_allocations a
                LEFT JOIN dispatch_so_source_allocations s ON s.allocation_id=a.id
                WHERE a.fg_item_id IN (""" + marks + """)
                ORDER BY a.id
            """, tuple(ids))
            for alloc in cursor.fetchall() or []:
                alloc['qty'] = int(alloc['qty'])
                if alloc.get('assigned_at'):
                    alloc['assigned_at'] = str(alloc['assigned_at'])
                # NMTG_ADVANCE_PERIOD_V6: Return ISO date for Vue input/filter.
                if alloc.get('delivery_date'):
                    alloc['delivery_date'] = str(alloc['delivery_date'])[:10]
                allocation_map.setdefault(int(alloc['fg_item_id']), []).append(alloc)

        for row in data:
            original_so = str(row.get('so_no') or '').strip()
            row['allocation_kind'] = (
                'Existing SO' if original_so else 'Advance Plan'
            )
            row['so_allocations'] = allocation_map.get(int(row['item_id']), [])
            native = row.get('native_release')
            total = native['released_qty'] if native else row.get('calculated_fg_qty')
            allocated = sum(a['qty'] for a in row['so_allocations'])
            row['allocation_available'] = (
                max(0, int(total) - allocated)
                if total is not None else None
            )
            row['allocation_total'] = allocated
            row['allocation_error'] = (
                'WO FG quantity unavailable; verify before further allocation'
                if total is None and allocated else
                'Reservations exceed current WO FG quantity'
                if total is not None and allocated > int(total)
                else ''
            )

        # NMTG_DISPATCH_CARRY_FORWARD_V1
        # Classify against the START of the selected planning period.
        # Customer delivery dates and production dates are unchanged.
        for row in data:
            raw_delivery = row.get('delivery_date')
            delivery = (
                raw_delivery.date()
                if hasattr(raw_delivery, 'date')
                and not isinstance(raw_delivery, date)
                else raw_delivery
            )

            if isinstance(delivery, str):
                delivery = date.fromisoformat(delivery[:10])

            carried = (
                isinstance(delivery, date)
                and delivery < (anchor if period == 'overdue' else begin)
                and int(row.get('dispatched_items') or 0)
                    < int(row.get('total_items') or 0)
            )

            row['plan_type'] = (
                'Carry Forward' if carried else 'Current Plan'
            )
            row['overdue_days'] = (
                max(0, (anchor - delivery).days)
                if carried else 0
            )

        for row in data:
            for key in (
                'delivery_date',
                'ppc_updated_at',
                'quality_updated_at',
                'assembly_updated_at',
                'packaging_updated_at',
                'store_updated_at',
                'sales_updated_at',
                'dispatch_updated_at'
            ):
                val = row.get(key)
                if val and hasattr(val, 'isoformat'):
                    row[key] = (
                        val.isoformat()
                        if key == 'delivery_date'
                        else val.isoformat(sep=' ')
                    )
                elif val is None:
                    row[key] = None

        # DISPATCH_SO_RATE_ADMIN_ONLY_V1
        if str(session.get('role') or '').strip().lower() != 'admin':
            for _row in data:
                _row.pop('unit_rate', None)
                _row.pop('so_rate', None)
                for _allocation in (_row.get('so_allocations') or []):
                    _allocation.pop('unit_rate', None)
        # NMTG_RECORD_SOURCE_DATES_V1
        # Display-only authoritative dates from the latest uploaded SO batch.
        # Never overwrite Job Card dates or existing WO/SO allocations.
        cursor.execute("""
            SELECT l.id, l.so_no, l.so_date, l.delivery_date, l.batch_id, l.source_row,
                   l.source_values, b.original_name
            FROM dispatch_so_source_lines l JOIN dispatch_so_source_batches b ON b.id=l.batch_id
            WHERE l.batch_id = (SELECT MAX(id) FROM dispatch_so_source_batches WHERE LEFT(original_name, 13) <> '[Historical] ')
               OR l.id IN (
                   SELECT COALESCE(a.source_line_id, w.source_line_id)
                   FROM dispatch_wo_so_allocations w
                   LEFT JOIN dispatch_so_source_allocations a ON a.allocation_id=w.id
                   WHERE COALESCE(a.source_line_id, w.source_line_id) IS NOT NULL
               )
        """)

        source_lines = cursor.fetchall() or []
        cursor.execute("SELECT MAX(id) AS id FROM dispatch_so_source_batches WHERE LEFT(original_name, 13) <> %s", ("[Historical] ",))
        latest_batch = (cursor.fetchone() or {}).get('id')
        source_by_id = {}
        source_by_so = {}

        for line in source_lines:
            so_key = str(line.get('so_no') or '').strip().upper()
            if not so_key:
                continue

            source_by_id[int(line['id'])] = line

            if line['batch_id'] != latest_batch:
                continue
            group = source_by_so.setdefault(
                so_key,
                {'so_dates': set(), 'delivery_dates': set()}
            )

            for field, key in (
                ('so_date', 'so_dates'),
                ('delivery_date', 'delivery_dates')
            ):
                value = line.get(field)
                if value:
                    group[key].add(str(value)[:10])

        def imported_dates(so_number, source_line_id=None):
            so_key = str(so_number or '').strip().upper()
            group = source_by_so.get(so_key)

            if not group:
                return None, None, False

            so_dates = group['so_dates']
            delivery_dates = group['delivery_dates']

            so_date = (
                next(iter(so_dates))
                if len(so_dates) == 1 else None
            )

            exact_delivery = None

            if source_line_id:
                try:
                    line = source_by_id.get(int(source_line_id))
                except (TypeError, ValueError):
                    line = None

                if line and (
                    str(line.get('so_no') or '').strip().upper()
                    == so_key
                ):
                    value = line.get('delivery_date')
                    if value:
                        exact_delivery = str(value)[:10]

            delivery = exact_delivery

            if delivery is None and len(delivery_dates) == 1:
                delivery = next(iter(delivery_dates))

            ambiguous = (
                len(delivery_dates) > 1
                and exact_delivery is None
            )

            return so_date, delivery, ambiguous

        # NMTG_VERIFIED_CSV_SO_DATE_RECORDS_V1
        # Read SO Dates already verified against the uploaded WO CSV.
        # Never use unverified Job Card dates.
        cursor.execute("""
            SELECT so_no, work_order_no, so_date, so_report_qty
            FROM job_cards
            WHERE so_date_csv_verified = 1
              AND so_date IS NOT NULL
              AND NULLIF(TRIM(so_no), '') IS NOT NULL
              AND NULLIF(TRIM(work_order_no), '') IS NOT NULL
        """)

        # NMTG_VERIFIED_SO_REPORT_QTY_V1
        verified_qty_groups = {}

        for jc in cursor.fetchall() or []:
            so_key = str(jc['so_no']).strip().upper()
            wo_key = str(jc['work_order_no']).strip().upper()

            key = (so_key, wo_key)

            if jc.get('so_report_qty') is not None:
                verified_qty_groups.setdefault(key, set()).add(
                    int(jc['so_report_qty'])
                )

        verified_csv_quantities = {
            key: next(iter(values))
            for key, values in verified_qty_groups.items()
            if len(values) == 1
        }

        # NMTG_VERIFIED_WO_QTY_V1
        cursor.execute("""
            SELECT UPPER(TRIM(so_no)) AS so_key,
                   UPPER(TRIM(work_order_no)) AS wo_key,
                   wo_qty
            FROM dispatch_wo_so_source_lines
            WHERE wo_qty IS NOT NULL
              AND NULLIF(TRIM(work_order_no), '') IS NOT NULL
        """)

        wo_qty_groups = {}

        for line in cursor.fetchall() or []:
            value = line.get("wo_qty")
            try:
                number = int(value) if value == int(value) else float(value)
            except (TypeError, ValueError):
                continue
            key = (line.get("so_key") or "", line.get("wo_key") or "")
            wo_qty_groups.setdefault(key, set()).add(number)

        verified_wo_quantities = {
            key: next(iter(values))
            for key, values in wo_qty_groups.items()
            if len(values) == 1
        }

        # NMTG_SO_DATE_EXCEL_THEN_WO_REPORT_V1
        # SO Date: SO Excel (all batches, newest batch wins, item match preferred),
        # else WO report (SO+WO, else SO), else blank. Never job_cards.
        from collections import defaultdict
        from routes.dispatch_so_two_file_import import _wo_key
        so_keys = sorted({str(r.get('so_no') or '').strip().upper() for r in data} - {''})
        excel_so_lines = defaultdict(list)
        report_so_lines = defaultdict(list)
        for offset in range(0, len(so_keys), 500):
            subset = so_keys[offset:offset + 500]
            marks = ','.join(['%s'] * len(subset))
            cursor.execute(f"""
                SELECT UPPER(TRIM(so_no)) AS so, UPPER(TRIM(COALESCE(item_code, ''))) AS item,
                       batch_id, so_date
                FROM dispatch_so_source_lines
                WHERE so_date IS NOT NULL AND UPPER(TRIM(so_no)) IN ({marks})
            """, tuple(subset))
            for line in cursor.fetchall() or []:
                excel_so_lines[line['so']].append(line)
            cursor.execute(f"""
                SELECT UPPER(TRIM(so_no)) AS so, work_order_no, batch_id, so_date
                FROM dispatch_wo_so_source_lines
                WHERE so_date IS NOT NULL AND UPPER(TRIM(so_no)) IN ({marks})
            """, tuple(subset))
            for line in cursor.fetchall() or []:
                line['wo'] = _wo_key(line['work_order_no'])
                report_so_lines[line['so']].append(line)

        def newest_single_date(lines):
            if not lines:
                return None
            top = max(line['batch_id'] for line in lines)
            dates = {str(line['so_date'])[:10] for line in lines if line['batch_id'] == top}
            return next(iter(dates)) if len(dates) == 1 else None

        def resolve_so_date(record):
            so_key = str(record.get('so_no') or '').strip().upper()
            item = str(record.get('parent_code') or '').strip().upper()
            lines = excel_so_lines.get(so_key, [])
            matched = [line for line in lines if item and line['item'] == item]
            value = newest_single_date(matched or lines)
            if value:
                return value, 'SO Excel (SO + item)' if matched else 'SO Excel (SO only)'
            lines = report_so_lines.get(so_key, [])
            wo = _wo_key(record.get('work_order_no'))
            matched = [line for line in lines if wo and line['wo'] == wo]
            value = newest_single_date(matched or lines)
            if value:
                return value, 'WO report (SO + WO)' if matched else 'WO report (SO only)'
            return None, None

        for record in data:
            so_date, dd, ambiguous = imported_dates(
                record.get('so_no')
            )
            so_date, record['so_date_source'] = resolve_so_date(record)

            # job_cards dates never override the resolved SO Date.
            csv_key = (
                str(record.get('so_no') or '').strip().upper(),
                str(record.get('work_order_no') or '').strip().upper()
            )

            record['so_date'] = so_date
            record['so_report_qty'] = verified_csv_quantities.get(
                csv_key
            )
            record['wo_qty'] = verified_wo_quantities.get(csv_key)
            record['source_delivery_date'] = dd
            record['source_dd_ambiguous'] = ambiguous

            for allocation in record.get('so_allocations') or []:
                allocation_key = (
                    str(allocation.get('so_no') or '').strip().upper(),
                    str(record.get('work_order_no') or '').strip().upper()
                )
                allocation['so_report_qty'] = (
                    verified_csv_quantities.get(allocation_key)
                )
                so_date, dd, ambiguous = imported_dates(
                    allocation.get('so_no'),
                    allocation.get('source_line_id')
                )

                allocation['so_date'] = so_date
                allocation['source_delivery_date'] = dd
                allocation['source_dd_ambiguous'] = ambiguous
                line = source_by_id.get(allocation.get('source_line_id'))
                if line and str(line['so_no']).strip().casefold() == str(allocation['so_no']).strip().casefold():
                    from routes.dispatch_so_source_fields import _decode
                    evidence = _decode(line)
                    allocation['so_date'] = str(line['so_date']) if line['so_date'] else so_date
                    allocation['sales_source'] = {
                        'source_filename': line['original_name'], 'batch_id': line['batch_id'],
                        'source_rows': [{'row': line['source_row'], 'sheet': evidence.get('source_sheet')}],
                        'conflicts': evidence.get('ambiguous_fields', []),
                    }

        # NMTG_INLINE_BILLING_TERMS_V1
        # Read only; annotate records and allocation-specific customers.
        billing_exact, billing_aliases = _billing_term_maps(cursor)

        for record in data:
            customer = _find_billing_term(
                record.get('customer_name'),
                billing_exact,
                billing_aliases
            )

            record['billing_term'] = (
                customer['billing_term'] if customer else None
            )

            for allocation in record.get('so_allocations') or []:
                customer = _find_billing_term(
                    allocation.get('customer_name'),
                    billing_exact,
                    billing_aliases
                )
                allocation['billing_term'] = (
                    customer['billing_term'] if customer else None
                )


        # NMTG_PARTIAL_BILLING_ROWS_V1
        from routes.dispatch_so_billing import billing_key, billing_progress, billing_readiness, billing_warnings
        from routes.dispatch_so_source_fields import context_key, sales_contexts, verified_wo_evidence, with_verified_wo_date

        source_contexts = sales_contexts(cursor, data)
        keys = {billing_key(row.get('so_no'), row.get('parent_code')) for row in data}
        wo_quantities, wo_dates = verified_wo_evidence(cursor, {key for key in keys if all(key)})
        progress = billing_progress(cursor, keys, sources=source_contexts, wo_quantities=wo_quantities)
        admin_source = str(session.get('role') or '').strip().lower() == 'admin'
        for record in data:
            key = billing_key(record.get('so_no'), record.get('parent_code'))
            billing = progress.get(key)
            source = source_contexts.get(context_key(record), {})
            completion = record['stage_qty'].get('billing', {})
            blocker = billing_readiness(completion)
            status, label = _billing_presentation(billing or {}, blocker)
            source = with_verified_wo_date(source, record, wo_dates, record.get('verified_so_date'),
                                           record.get('so_date_conflict'))
            date_conflicts = set(source.get('conflicts', ()))
            for field, saved_field, flag, output in (
                ('so_date','verified_so_date','so_date_conflict','so_date'),
                ('delivery_date','so_delivery_date','so_dd_conflict','source_delivery_date'),
            ):
                saved_date = record.get(saved_field)
                saved = str(saved_date) if saved_date else None
                uploaded = source.get(field)
                if record[flag] or (saved and uploaded and saved != uploaded):
                    date_conflicts.add(field)
                if field == 'so_date':
                    # Keep the SO Date resolved above (SO Excel, else WO report).
                    # No job_cards fallback, no blanking on conflict.
                    continue
                record[output] = None if field in date_conflicts else uploaded or saved
            record.update(
                source_dd_ambiguous=('delivery_date' in date_conflicts or (not source.get('batch_id') and record['source_dd_ambiguous'])),
                so_report_qty=None if (billing or {}).get('so_qty_shared_across_wos') else (billing or {}).get('so_qty'),
                so_qty_shared_across_wos=bool((billing or {}).get('so_qty_shared_across_wos')),
                partial_billing_status=status, partial_billing_status_label=label,
                billing_review_reason=blocker[1] if blocker and status != 'YES' else None,
                billing_can_bill=blocker is None,
                billing_completion=completion,
                billing_warnings=billing_warnings(billing or {}, source | {'delivery_date':record['source_delivery_date']}),
                verified_sale_qty=(billing or {}).get('so_qty'),
                verified_sale_qty_source=(billing or {}).get('so_qty_source'),
                partial_billed_qty=(billing or {}).get('billed_qty'),
                partial_billing_remaining=(billing or {}).get('remaining_qty'),
                partial_billed_amount=(billing or {}).get('billed_amount') if _billing_terms_allowed() else None,
                sales_source={
                    field:value for field,value in source.items()
                    if field != 'billable_rate' and (admin_source or field not in ('rate','original_amount','unclassified_amount','pending_line_value'))
                } | {'conflicts': sorted(date_conflicts)},
            )

        if admin_source:
            for record in data:
                source = record['sales_source']
                record['unit_rate'] = source.get('rate')
                if not record['so_qty_shared_across_wos']:
                    record['so_source_amount'] = source.get('pending_line_value')
                else:
                    record['so_source_amount'] = None
                    source['pending_line_value'] = None
        show_search_rates = global_search and admin_source
        if source_matches and not show_search_rates:
            for record in source_matches['unlinked']:
                for field in ('unit_rate', 'original_amount', 'unclassified_amount', 'pending_line_value'):
                    record.pop(field, None)
        if source_matches:
            for record in data:
                record['uploaded_identifiers'] = sorted(
                    source_matches['linked'].get(record['item_id'], set())
                )
        assignment_view, assignment_edit = dispatch_assigned_so.permissions(cursor)
        dispatch_assigned_so.annotate_actions(cursor,data,assignment_edit)
        response = jsonify(
            success=True,
            assigned_so_access={'view':assignment_view,'edit':assignment_edit},
            uploaded_unlinked=source_matches['unlinked'] if source_matches else [],
            uploaded_truncated=bool(source_matches and source_matches['truncated']),
            show_search_rates=show_search_rates,
            show_record_rates=admin_source,
            billing_terms_editable=_billing_terms_allowed(),
            data=data,
            from_date=begin.isoformat(),
            to_date=(end - timedelta(days=1)).isoformat(),
            editable={
                k: _edit_allowed(k)
                for k in (
                    'ppc_note',
                    'quality_note',
                    'assembly_note',
                    'packaging_note',
                    'store_note',
                    'sales_status',
                    'dispatch_note'
                )
            },
            production_date_editable=_edit_allowed('ppc_note'),
            so_allocation_editable=_edit_allowed('ppc_note'),
            # NMTG_SO_IMPORT_SALES_KPI_V2
            so_import_editable=str(session.get('role') or '').strip().lower() in ('admin', 'sales'),
            truncated=truncated,
            result_limit=result_limit,
            global_search=global_search,
            search_query=search if global_search else '',
            search_match_type=search_match_type
        )
        _perf_end = perf_counter()
        # Read in Chrome/Edge: Network > rows > Headers > Server-Timing.
        response.headers['Server-Timing'] = (
            f'grouped_sql;dur={(_perf_query - _perf_start) * 1000:.0f}, '
            f'auto_approvals;dur={(_perf_approvals - _perf_query) * 1000:.0f}, '
            f'fg_qty;dur={(_perf_fg - _perf_approvals) * 1000:.0f}, '
            f'stage_qty;dur={(_perf_stage - _perf_fg) * 1000:.0f}, '
            f'other_json;dur={(_perf_end - _perf_stage) * 1000:.0f}, '
            f'total;dur={(_perf_end - _perf_start) * 1000:.0f}'
        )
        return response
    finally:
        cursor.close()
        conn.close()



# NMTG_ADV_SO_ALLOC_V1
# Planning-only reservation ledger. This does NOT mutate Job Cards or
# create a new FG group. Quantity-specific dispatch/billing comes later.


# NMTG_ADV_SO_CUSTOMER_V2: Search customer names used by existing Job Cards.
@bp.get('/api/dispatch-planning/so-allocation-customers')
def advance_so_customers():
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401
    if not _edit_allowed('ppc_note'):
        return jsonify(success=False, error='PPC/Admin permission required'), 403
    query = str(request.args.get('q') or '').strip()
    if len(query) > 100:
        return jsonify(success=False, error='Search is too long'), 400

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT DISTINCT TRIM(customer_name) AS customer_name
            FROM job_cards
            WHERE NULLIF(TRIM(customer_name), '') IS NOT NULL
              AND (%s = '' OR LOCATE(%s, customer_name) > 0)
            ORDER BY customer_name
            LIMIT 101
        """, (query, query))
        names = [r['customer_name'] for r in (cur.fetchall() or [])]
        return jsonify(success=True, data=names[:100], has_more=len(names) > 100)
    finally:
        cur.close()
        conn.close()


def _advance_has_so_reservations(cur, item_id):
    cur.execute(
        'SELECT 1 FROM dispatch_wo_so_allocations '
        'WHERE fg_item_id=%s LIMIT 1', (item_id,)
    )
    if cur.fetchone():
        return True
    if not dispatch_native_so.installed(cur):
        return False
    cur.execute('SELECT 1 FROM dispatch_native_so_releases WHERE fg_item_id=%s LIMIT 1',(item_id,))
    return cur.fetchone() is not None


def _advance_whole_fg_qty(cur, group):
    """Conservative min across active SFG child quantities of one FG."""
    from decimal import Decimal, InvalidOperation

    cur.execute("""
        SELECT jc.child_code,
               SUM(COALESCE(NULLIF(ji.so_qty,0), ji.job_card_qty)) AS child_qty,
               SUM(CASE
                   WHEN COALESCE(NULLIF(ji.so_qty,0), ji.job_card_qty) IS NULL
                     OR COALESCE(NULLIF(ji.so_qty,0), ji.job_card_qty) < 0
                   THEN 1 ELSE 0 END) AS bad_qty
        FROM job_cards jc
        JOIN job_card_items ji ON ji.job_card_no=jc.job_card_no
        WHERE jc.so_no <=> %s AND jc.work_order_no <=> %s
          AND jc.customer_name <=> %s AND jc.parent_code <=> %s
          AND jc.assembly_name <=> %s
          AND COALESCE(ji.is_deleted, 0)=0
        GROUP BY jc.child_code
    """, (
        group['so_no'], group['work_order_no'], group['customer_name'],
        group['parent_code'], group['assembly_name']
    ))
    children = cur.fetchall() or []
    if not children:
        raise ValueError('No active WO components to allocate')
    totals = []
    for child in children:
        if not str(child.get('child_code') or '').strip() or int(child.get('bad_qty') or 0):
            raise ValueError('WO has incomplete/invalid component quantities')
        try:
            qty = Decimal(str(child['child_qty']))
        except (TypeError, ValueError, InvalidOperation):
            raise ValueError('WO quantity cannot be verified')
        if not qty.is_finite() or qty <= 0:
            raise ValueError('WO must have a positive planned FG quantity')
        totals.append(qty)
    capacity = min(totals)
    if capacity != capacity.to_integral_value():
        raise ValueError('First draft supports whole-number FG quantities only')
    return int(capacity)


@bp.post('/api/dispatch-planning/so-allocations')
def assign_advance_so():
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401
    if not _edit_allowed('ppc_note'):
        return jsonify(success=False, error='PPC/Admin permission required'), 403

    payload = request.get_json(silent=True) or {}
    try:
        item_id = int(payload.get('item_id'))
        qty_text = str(payload.get('qty') or '').strip()
        if not qty_text.isascii() or not qty_text.isdecimal():
            raise ValueError
        qty = int(qty_text)
    except (TypeError, ValueError):
        return jsonify(success=False, error='Enter a valid positive whole-number quantity'), 400
    so = str(payload.get('so_no') or '').strip()
    customer_name = str(payload.get('customer_name') or '').strip()
    if item_id <= 0 or qty <= 0 or qty > 2147483647:
        return jsonify(success=False, error='Invalid FG or allocation quantity'), 400
    if not so or len(so) > 64:
        return jsonify(success=False, error='SO number must be 1-64 characters'), 400
    if not customer_name or len(customer_name) > 255:
        return jsonify(success=False, error='Select a customer name'), 400
    # NMTG_ADVANCE_PERIOD_V6: Each reservation needs a real SO delivery date.
    delivery_date_text = str(payload.get('delivery_date') or '').strip()
    try:
        delivery_date = date.fromisoformat(delivery_date_text)
        if delivery_date.isoformat() != delivery_date_text:
            raise ValueError
    except ValueError:
        return jsonify(success=False, error='Select a valid SO delivery date'), 400

    actor = str(session.get('full_name') or session.get('username')
                or session.get('user_id'))[:255]
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    source_lock = False
    try:
        from routes.dispatch_fg_traceability import _fg_identity, _write_event
        cur.execute('SELECT GET_LOCK(%s,8) AS acquired',(dispatch_assigned_so.UPLOAD_LOCK,))
        if not (cur.fetchone() or {}).get('acquired'):
            raise ValueError('SO planning is busy. Retry assignment.')
        source_lock = True
        group = _fg_identity(cur, item_id, lock=True)
        dispatch_assigned_so.require_unlinked_target(cur,so)
        # NMTG_ADV_SO_CUSTOMER_V2: Accept only a real known customer.
        cur.execute("""
            SELECT TRIM(customer_name) AS customer_name
            FROM job_cards
            WHERE TRIM(customer_name) = %s
            LIMIT 1
        """, (customer_name,))
        selected_customer = cur.fetchone()
        if not selected_customer:
            raise ValueError('Select an existing customer from the dropdown')
        customer_name = selected_customer['customer_name']
        cur.execute("""
            SELECT COALESCE(sales_status,'Not Done') AS billing
            FROM dispatch_planning_approvals
            WHERE job_card_item_id=%s
        """, (item_id,))
        if (cur.fetchone() or {}).get('billing') == 'Done':
            raise ValueError('WO is already billed; SO reservation is blocked')

        capacity = dispatch_native_so.advance_capacity(cur,item_id,group)
        cur.execute("""
            SELECT so_no, qty FROM dispatch_wo_so_allocations
            WHERE fg_item_id=%s FOR UPDATE
        """, (item_id,))
        existing = cur.fetchall() or []
        if any(str(r['so_no']).casefold() == so.casefold() for r in existing):
            raise ValueError('This SO is already assigned to the same WO')
        reserved = sum(int(r['qty']) for r in existing)
        remaining = capacity - reserved
        if qty > remaining or remaining <= 0:
            raise ValueError(
                'Only %s Nos. remain available on this WO' % max(0, remaining)
            )
        cur.execute("""
            INSERT INTO dispatch_wo_so_allocations
              (fg_item_id, so_no, customer_name, qty, delivery_date, assigned_by)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (item_id, so, customer_name, qty, delivery_date, actor))
        allocation_id = cur.lastrowid
        _write_event(
            cur, item_id, group, 'Advance SO Allocated', 'PPC',
            'Advance %s Nos.' % remaining,
            'SO %s / %s: %s Nos.; due %s; balance %s Nos.' % (
                so, customer_name, qty, delivery_date_text, remaining-qty
            ),
            actor
        )
        conn.commit()
        return jsonify(
            success=True, allocation_id=allocation_id,
            wo_no=group['work_order_no'], so_no=so,
            customer_name=customer_name, delivery_date=delivery_date_text,
            allocated_qty=qty, remaining_qty=remaining-qty
        )
    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        conn.rollback()
        from flask import current_app
        current_app.logger.exception('Advance SO allocation failed')
        return jsonify(success=False, error='SO allocation could not be saved'), 500
    finally:
        if source_lock:
            cur.execute('SELECT RELEASE_LOCK(%s)',(dispatch_assigned_so.UPLOAD_LOCK,))
            cur.fetchone()
        cur.close()
        conn.close()


# NMTG_ADV_SO_EDIT_V3: Update an existing reservation without deleting it.
# The canonical FG lock and FOR UPDATE ledger read prevent over-allocation.
@bp.put('/api/dispatch-planning/so-allocations/<int:allocation_id>')
def edit_advance_so(allocation_id):
    return dispatch_assigned_so.change(allocation_id,'transfer')


@bp.delete('/api/dispatch-planning/so-allocations/<int:allocation_id>')
def undo_advance_so(allocation_id):
    return dispatch_assigned_so.change(allocation_id,'cancel')


# NMTG_DYNAMIC_BOM_JC_FIELDS_V1
# Display actual Make/Nos. SFG rows for the selected FG; never synthesize component names.
@bp.get('/api/dispatch-planning/fg-sfg-bom/<int:item_id>')
def get_fg_sfg_bom_for_jcs(item_id):
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute('''
            SELECT jc.parent_code, jc.work_order_no
            FROM job_card_items ji
            JOIN job_cards jc ON jc.job_card_no = ji.job_card_no
            WHERE ji.id = %s AND COALESCE(ji.is_deleted,0) = 0
            LIMIT 1
        ''', (item_id,))
        fg = cur.fetchone()
        if not fg:
            return jsonify(success=False, error='FG record not found'), 404

        fg_code = str(fg.get('parent_code') or '').strip()
        if not fg_code:
            return jsonify(success=False, error='FG Item Code missing'), 422

        # Match the existing quantity-preview definition of production SFGs.
        cur.execute('''
            SELECT DISTINCT b.child_code,
                   COALESCE(NULLIF(TRIM(i.item_description), ''),
                            NULLIF(TRIM(i.part_name), ''), b.child_code) AS item_name
            FROM bom_links b
            LEFT JOIN items i ON i.item_code = b.child_code
            WHERE b.parent_code = %s
              AND b.make_buy = 'A'
              AND LOWER(TRIM(b.uom)) IN ('nos', 'nos.')
              AND COALESCE(b.is_alternate, 0) = 0
              AND TRIM(COALESCE(b.child_code,'')) <> ''
            ORDER BY b.child_code, item_name
        ''', (fg_code,))
        bom = cur.fetchall() or []

        cur.execute('''
            SELECT child_code, job_card_no
            FROM dispatch_fg_jc_links
            WHERE fg_item_id = %s
            ORDER BY child_code, job_card_no
        ''', (item_id,))
        linked = {}
        for row in cur.fetchall() or []:
            key = str(row.get('child_code') or '').strip().upper()
            if key:
                linked.setdefault(key, []).append(str(row['job_card_no']))

        components = [
            dict(
                child_code=str(row['child_code']).strip(),
                item_name=str(row['item_name'] or row['child_code']).strip(),
                linked_jcs=linked.get(str(row['child_code']).strip().upper(), []),
            )
            for row in bom
        ]
        return jsonify(success=True, fg_item_code=fg_code,
                       components=components)
    except Exception:
        from flask import current_app
        current_app.logger.exception('FG SFG BOM JC fields load failed')
        return jsonify(success=False, error='Unable to load FG SFG components'), 500
    finally:
        cur.close()
        conn.close()


# NMTG_PPC_JC_LINK_V1
@bp.post('/api/dispatch-planning/fg-jc-link/<int:item_id>')
def link_uploaded_ppc_jcs(item_id):
    import re
    from flask import current_app

    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401

    if not _edit_allowed('ppc_note'):
        return jsonify(
            success=False,
            error='PPC/Admin permission required'
        ), 403

    data = request.get_json(silent=True) or {}
    numbers = data.get('job_card_numbers')

    if not isinstance(numbers, list) or not 1 <= len(numbers) <= 20:
        return jsonify(
            success=False,
            error='Provide 1 to 20 Job Card numbers'
        ), 400

    normalized = []

    for raw in numbers:
        value = str(raw).strip()

        if not re.fullmatch(r'\d{1,12}', value):
            return jsonify(
                success=False,
                error='Only numeric JC numbers are accepted'
            ), 400

        key = value.lstrip('0') or '0'

        if key in normalized:
            return jsonify(
                success=False,
                error='Duplicate JC in batch: ' + value
            ), 400

        normalized.append(key)

    # NMTG_DYNAMIC_BOM_JC_FIELDS_V1: optional per-SFG binding, required
    # for the new labeled inputs. Legacy clients remain compatible.
    expected_sfg = data.get('sfg_by_jc')
    if expected_sfg is not None:
        if not isinstance(expected_sfg, dict) or len(expected_sfg) != len(normalized):
            return jsonify(success=False, error='SFG mapping is incomplete'), 400
        expected_sfg = {
            str(k).strip().lstrip('0') or '0': str(v).strip().upper()
            for k, v in expected_sfg.items()
        }
        if set(expected_sfg) != set(normalized) or not all(expected_sfg.values()):
            return jsonify(success=False, error='Each JC must specify one SFG'), 400

    def wo_key(value):
        match = re.fullmatch(
            r'(?:WO|W)?0*(\d+)',
            str(value or '').strip(),
            re.I
        )

        if not match:
            return None

        return match.group(1).lstrip('0') or '0'

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        cur.execute("""
            SELECT
                jc.so_no, jc.work_order_no,
                jc.customer_name, jc.parent_code,
                jc.assembly_name
            FROM job_card_items ji
            JOIN job_cards jc
              ON jc.job_card_no = ji.job_card_no
            WHERE ji.id = %s
              AND COALESCE(ji.is_deleted, 0) = 0
        """, (item_id,))

        fg = cur.fetchone()

        if not fg:
            raise ValueError('Selected FG not found')

        if not wo_key(fg.get('work_order_no')):
            raise ValueError('FG has no valid WO number')

        if not str(fg.get('parent_code') or '').strip():
            raise ValueError('FG parent code missing')

        # Validate canonical FG identity.
        cur.execute("""
            SELECT MIN(ji.id) AS id
            FROM job_card_items ji
            JOIN job_cards jc
              ON jc.job_card_no = ji.job_card_no
            WHERE jc.so_no <=> %s
              AND jc.work_order_no <=> %s
              AND jc.customer_name <=> %s
              AND jc.parent_code <=> %s
              AND jc.assembly_name <=> %s
              AND COALESCE(ji.is_deleted,0)=0
        """, (
            fg['so_no'],
            fg['work_order_no'],
            fg['customer_name'],
            fg['parent_code'],
            fg['assembly_name']
        ))

        canonical = cur.fetchone() or {}

        if int(canonical.get('id') or 0) != item_id:
            raise ValueError(
                'Use primary FG record; refresh Traceability'
            )

        cur.execute(
            'SELECT id FROM job_card_items '
            'WHERE id=%s FOR UPDATE',
            (item_id,)
        )

        if not cur.fetchone():
            raise ValueError('FG record unavailable')

        # Do not change links after dispatch.
        cur.execute("""
            SELECT COUNT(*) AS n
            FROM dispatch_planning_approvals dp
            JOIN job_card_items ji
              ON ji.id = dp.job_card_item_id
            JOIN job_cards jc
              ON jc.job_card_no = ji.job_card_no
            WHERE jc.so_no <=> %s
              AND jc.work_order_no <=> %s
              AND jc.customer_name <=> %s
              AND jc.parent_code <=> %s
              AND jc.assembly_name <=> %s
              AND COALESCE(ji.is_deleted,0)=0
              AND COALESCE(dp.is_dispatched,0)=1
        """, (
            fg['so_no'],
            fg['work_order_no'],
            fg['customer_name'],
            fg['parent_code'],
            fg['assembly_name']
        ))

        if int((cur.fetchone() or {}).get('n') or 0):
            raise ValueError(
                'FG already dispatched; linking is locked'
            )

        # NMTG_DYNAMIC_BOM_JC_FIELDS_V1
        if expected_sfg is not None:
            cur.execute('''
                SELECT DISTINCT UPPER(TRIM(child_code)) AS code
                FROM bom_links
                WHERE parent_code = %s
                  AND make_buy = 'A'
                  AND LOWER(TRIM(uom)) IN ('nos', 'nos.')
                  AND COALESCE(is_alternate, 0) = 0
            ''', (fg['parent_code'],))
            allowed_sfg = {str(r['code']) for r in (cur.fetchall() or []) if r.get('code')}
            if not allowed_sfg or not set(expected_sfg.values()).issubset(allowed_sfg):
                raise ValueError('SFG selection does not match the FG BOM')

        validated = []
        already = []

        for key in normalized:
            # JC must exist in JMS with an active uploaded item.
            cur.execute("""
                SELECT DISTINCT
                    jc.job_card_no,
                    jc.work_order_no,
                    jc.parent_code,
                    jc.child_code
                FROM job_cards jc
                JOIN job_card_items ji
                  ON ji.job_card_no = jc.job_card_no
                WHERE TRIM(
                    LEADING '0' FROM jc.job_card_no
                ) = %s
                  AND COALESCE(ji.is_deleted,0)=0
            """, (key,))

            found = cur.fetchall() or []

            if len(found) != 1:
                raise ValueError(
                    'JC ' + key +
                    ' not found uniquely in PPC Job Cards'
                )

            jc = found[0]
            number = str(jc['job_card_no']).strip()

            if wo_key(jc.get('work_order_no')) != wo_key(
                fg['work_order_no']
            ):
                raise ValueError(
                    'JC ' + number +
                    ' belongs to a different WO'
                )

            if (
                str(jc.get('parent_code') or '').strip().upper()
                != str(fg['parent_code']).strip().upper()
            ):
                raise ValueError(
                    'JC ' + number +
                    ' has a different FG parent code'
                )

            if not str(jc.get('child_code') or '').strip():
                raise ValueError(
                    'JC ' + number +
                    ' has no SFG child code'
                )

            # NMTG_DYNAMIC_BOM_JC_FIELDS_V1
            if expected_sfg is not None and (
                str(jc.get('child_code') or '').strip().upper()
                != expected_sfg[key]
            ):
                raise ValueError('JC ' + number + ' belongs to a different SFG item')

            cur.execute("""
                SELECT fg_item_id
                FROM dispatch_fg_jc_links
                WHERE job_card_no=%s
                FOR UPDATE
            """, (number,))

            prior = cur.fetchone()

            if prior:
                if int(prior['fg_item_id']) != item_id:
                    raise ValueError(
                        'JC ' + number +
                        ' is linked to another FG'
                    )

                already.append(number)
            else:
                validated.append(jc)

        actor = str(
            session.get('full_name')
            or session.get('username')
            or session.get('user_id')
        )[:100]

        for jc in validated:
            cur.execute("""
                INSERT INTO dispatch_fg_jc_links
                (
                    fg_item_id, job_card_no,
                    work_order_no, parent_code,
                    child_code, linked_by
                )
                VALUES (%s,%s,%s,%s,%s,%s)
            """, (
                item_id,
                jc['job_card_no'],
                fg['work_order_no'],
                fg['parent_code'],
                jc['child_code'],
                actor
            ))

        conn.commit()

        return jsonify(
            success=True,
            linked=[j['job_card_no'] for j in validated],
            already_linked=already,
            message='Linked %s JC(s); %s already linked' % (
                len(validated), len(already)
            )
        )

    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409

    except Exception:
        conn.rollback()
        current_app.logger.exception('PPC JC linking failed')
        return jsonify(
            success=False,
            error='Unable to save JC links'
        ), 500

    finally:
        cur.close()
        conn.close()

# NMTG_DISPATCH_DRAWER_V1
@bp.get('/api/dispatch-planning/assembly-details/<int:item_id>')
def assembly_details(item_id):
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        cur.execute("""
            SELECT
                jc.so_no,
                jc.work_order_no,
                jc.customer_name,
                jc.parent_code,
                jc.assembly_name
            FROM job_card_items ji
            JOIN job_cards jc
              ON jc.job_card_no = ji.job_card_no
            WHERE ji.id = %s
              AND COALESCE(ji.is_deleted, 0) = 0
            LIMIT 1
        """, (item_id,))

        assembly = cur.fetchone()

        if not assembly:
            return jsonify(
                success=False,
                error='Assembly reference not found'
            ), 404

        cur.execute("""
            SELECT
                jc.job_card_no,
                jc.child_code,
                ji.id AS component_item_id,
                ji.item_name,
                ji.so_qty AS component_qty,
                ji.job_card_qty AS jc_planned_qty,
                ji.actual_qty,
                ji.hold_qty AS jc_hold_qty,
                ji.rejected_qty AS jc_rejected_qty,
                ji.pending_qty AS jc_pending_qty,
                ji.wip_status,
                ji.delivery_date,
                jc.final_status
            FROM job_cards jc
            JOIN job_card_items ji
              ON ji.job_card_no = jc.job_card_no
            WHERE COALESCE(ji.is_deleted, 0) = 0
              AND (
                  (
                      jc.so_no <=> %s
                      AND jc.work_order_no <=> %s
                      AND jc.customer_name <=> %s
                      AND jc.parent_code <=> %s
                      AND jc.assembly_name <=> %s
                  )
                  OR EXISTS (
                      SELECT 1
                      FROM dispatch_fg_jc_links l
                      WHERE l.fg_item_id=%s
                        AND l.job_card_no COLLATE utf8mb4_unicode_ci = jc.job_card_no COLLATE utf8mb4_unicode_ci
                  )
              )
            ORDER BY jc.job_card_no, ji.id
        """, (
            assembly['so_no'],
            assembly['work_order_no'],
            assembly['customer_name'],
            assembly['parent_code'],
            assembly['assembly_name'],
            item_id
        ))

        components = cur.fetchall() or []

        for c in components:
            d = c.get('delivery_date')
            c['delivery_date'] = (
                d.isoformat() if d and hasattr(d, 'isoformat')
                else str(d or '')
            )
            c['is_completed'] = (
                str(c.get('final_status') or '').strip().lower()
                == 'completed'
                or str(c.get('wip_status') or '').strip().lower()
                == 'store'
            )

        jc_numbers = sorted(set(
            str(c['job_card_no'])
            for c in components
            if c.get('job_card_no')
        ))

        # NMTG_DISPATCH_JC_TIMELINE_V1
        # Use the Job Card's stored process sequence, not Process Master.
        timelines = {}

        for offset in range(0, len(jc_numbers), 250):
            batch = jc_numbers[offset:offset + 250]
            placeholders = ', '.join(['%s'] * len(batch))

            cur.execute("""
                SELECT
                    job_card_no,
                    process_name,
                    is_completed,
                    in_time,
                    out_time,
                    actual_days,
                    vendor_name,
                    is_subcontract
                FROM job_card_process_days
                WHERE job_card_no IN (""" + placeholders + """)
                ORDER BY job_card_no, id
            """, tuple(batch))

            for process in cur.fetchall() or []:
                jc_no = str(process.pop('job_card_no'))
                done = bool(process.get('is_completed'))
                in_time = process.get('in_time')
                out_time = process.get('out_time')

                if done:
                    status = 'completed'
                elif in_time is not None and out_time is None:
                    status = 'current'
                else:
                    status = 'pending'

                process['status'] = status

                for field in ('in_time', 'out_time'):
                    value = process.get(field)
                    process[field] = (
                        value.isoformat(sep=' ')
                        if value and hasattr(value, 'isoformat')
                        else ''
                    )

                timelines.setdefault(jc_no, []).append(process)

        # NMTG_DISPATCH_PPC_QTY_API_V1
        # Read-only quantity mapping. Keep zero distinct from missing.
        stage_qty_by_item = {}

        component_ids = sorted(set(
            int(c['component_item_id'])
            for c in components
            if c.get('component_item_id') is not None
        ))

        for offset in range(0, len(component_ids), 250):
            batch_ids = component_ids[offset:offset + 250]
            placeholders = ', '.join(['%s'] * len(batch_ids))

            cur.execute(
                '''
                SELECT
                    job_card_item_id,
                    process_name,
                    qty_available,
                    qty_hold,
                    qty_rejected,
                    qty_moved_out
                FROM job_card_stage_qty
                WHERE job_card_item_id IN (''' + placeholders + ''')
                ORDER BY job_card_item_id, id
                ''',
                tuple(batch_ids)
            )

            for row in cur.fetchall() or []:
                item_key = int(row['job_card_item_id'])
                stage_qty_by_item.setdefault(item_key, []).append({
                    'process_name': row.get('process_name'),
                    'qty_available': row.get('qty_available'),
                    'qty_hold': row.get('qty_hold'),
                    'qty_rejected': row.get('qty_rejected'),
                    'qty_moved_out': row.get('qty_moved_out')
                })

        def normalize_stage_name(value):
            return ' '.join(str(value or '').strip().lower().split())

        for component in components:
            jc_no = str(component.get('job_card_no') or '')
            item_key = int(component['component_item_id'])

            # Copy process dictionaries so each component is independent.
            component['process_timeline'] = [
                dict(p) for p in timelines.get(jc_no, [])
            ]

            stage_rows = stage_qty_by_item.get(item_key, [])

            component['stage_quantities'] = stage_rows
            component['has_stage_qty_records'] = bool(stage_rows)

            stage_map = {}

            for row in stage_rows:
                key = normalize_stage_name(row.get('process_name'))
                stage_map.setdefault(key, []).append(row)

            for process in component['process_timeline']:
                key = normalize_stage_name(
                    process.get('process_name')
                )
                matched_rows = stage_map.get(key, [])

                # Preserve all matching records. Never silently
                # discard data from an unexpected duplicate row.
                process['stage_quantity_rows'] = matched_rows
                process['quantity_recorded'] = bool(matched_rows)

                if len(matched_rows) == 1:
                    row = matched_rows[0]
                    process['stage_quantity'] = {
                        'qty_available': row['qty_available'],
                        'qty_hold': row['qty_hold'],
                        'qty_rejected': row['qty_rejected'],
                        'qty_moved_out': row['qty_moved_out']
                    }
                else:
                    # None means absent or ambiguous stage record.
                    process['stage_quantity'] = None

        cur.execute("""
            SELECT
                ppc_note, ppc_status, ppc_updated_by, ppc_updated_at,
                quality_note, quality_status, quality_updated_by, quality_updated_at,
                assembly_note, assembly_status,
                assembly_updated_by, assembly_updated_at,
                packaging_note, packaging_status,
                packaging_updated_by, packaging_updated_at,
                store_note, store_status, store_updated_by, store_updated_at,
                sales_status, sales_updated_by, sales_updated_at,
                dispatch_note, dispatch_status, dispatch_updated_by, dispatch_updated_at,
                COALESCE(is_dispatched, 0) AS is_dispatched,
                DATE_FORMAT(actual_dispatch_date, '%Y-%m-%d') AS actual_dispatch_date,
                dispatched_by
            FROM dispatch_planning_approvals
            WHERE job_card_item_id = %s
        """, (item_id,))

        approvals = cur.fetchone() or {}

        for field in (
            'ppc_updated_at',
            'quality_updated_at',
            'assembly_updated_at',
            'packaging_updated_at',
            'store_updated_at',
            'sales_updated_at',
            'dispatch_updated_at'
        ):
            value = approvals.get(field)
            approvals[field] = (
                value.isoformat(sep=' ')
                if value and hasattr(value, 'isoformat')
                else ''
            )

        # NMTG_DISPATCH_ELIGIBILITY_GET_V1
        # Read-only preview. POST API remains the final authority.
        cur.execute("""
            SELECT
                ji.id,
                ji.job_card_no,
                COALESCE(dp.is_dispatched, 0) AS is_dispatched,
                COALESCE(dp.ppc_status, 'Pending') AS ppc_status,
                COALESCE(dp.quality_status, 'Pending') AS quality_status,
                COALESCE(dp.dispatch_status, 'Pending') AS dispatch_status
            FROM job_card_items ji
            JOIN job_cards jc
              ON jc.job_card_no = ji.job_card_no
            LEFT JOIN dispatch_planning_approvals dp
              ON dp.job_card_item_id = ji.id
            WHERE jc.so_no <=> %s
              AND jc.work_order_no <=> %s
              AND jc.customer_name <=> %s
              AND jc.parent_code <=> %s
              AND jc.assembly_name <=> %s
              AND COALESCE(ji.is_deleted, 0) = 0
            ORDER BY ji.id
        """, (
            assembly['so_no'],
            assembly['work_order_no'],
            assembly['customer_name'],
            assembly['parent_code'],
            assembly['assembly_name']
        ))

        fg_items = cur.fetchall() or []
        blocking_reasons = []

        for fg_item in fg_items:
            for department, column in (
                ('Quality', 'quality_status'),
                ('Dispatch', 'dispatch_status')
            ):
                status = str(
                    fg_item.get(column) or 'Pending'
                ).strip()

                if status.lower() in ('on hold', 'rejected'):
                    blocking_reasons.append(
                        department + ' ' + status
                        + ' (JC ' + str(fg_item['job_card_no']) + ')'
                    )

        # Match the final dispatch endpoint's primary approval requirements.
        canonical_id = min(int(r['id']) for r in fg_items) if fg_items else None
        primary = next(
            (r for r in fg_items if int(r['id']) == canonical_id),
            None
        )
        if primary is not None:
            for department, column in (
                ('PPC', 'ppc_status'),
                ('Quality', 'quality_status')
            ):
                status = str(primary.get(column) or 'Pending').strip()
                if status != 'Approved':
                    reason = (
                        department + ' ' + status
                        + ' (JC ' + str(primary['job_card_no']) + ')'
                    )
                    if reason not in blocking_reasons:
                        blocking_reasons.append(reason)

        dispatched_items = sum(
            1 for fg_item in fg_items
            if int(fg_item['is_dispatched']) == 1
        )

        if dispatched_items:
            blocking_reasons.append(
                'Assembly already dispatched or partially marked'
            )

        if not fg_items:
            blocking_reasons.append('No active FG items found')


        # NMTG_FG_GATE_GET_V2
        # Preview only. Final POST revalidates independently.
        has_reservations = False
        if canonical_id is not None and not dispatched_items:
            has_reservations = _advance_has_so_reservations(cur, canonical_id)
            if has_reservations:
                blocking_reasons.append(
                    'SO allocations exist for this WO. Whole-WO dispatch is blocked.'
                )
            blocking_reasons.extend(
                fg_dispatch_blocking_reasons(cur, canonical_id)
            )

        override_available = bool(
            _dispatch_override() and canonical_id is not None and not dispatched_items and not has_reservations
        )
        dispatch_eligibility = {
            'eligible': not blocking_reasons or override_available,
            'override_available': override_available,
            'blocking_reasons': blocking_reasons,
            'total_items': len(fg_items),
            'dispatched_items': dispatched_items
        }

        return jsonify(
            success=True,
            assembly=assembly,
            components=components,
            approvals=approvals,
            dispatch_eligibility=dispatch_eligibility,
            actual_dispatch={
                'is_dispatched': bool(approvals.get('is_dispatched')),
                'actual_dispatch_date': approvals.get('actual_dispatch_date'),
                'dispatched_by': approvals.get('dispatched_by')
            }
        )
    finally:
        cur.close()
        conn.close()



# NMTG_DISPATCH_PRODUCTION_DATE_V1
# NMTG_DELIVERY_DATE_CHANGE_V1
# Delivery date change with a mandatory remark.
# Writes every active item in the FG group in one transaction so a
# change can never create the distinct-delivery-date conflict the
# rows API already flags.
@bp.post('/api/dispatch-planning/delivery-date')
def update_delivery_date():
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401

    if not _edit_allowed('dispatch_note'):
        return jsonify(
            success=False, error='Dispatch permission required'
        ), 403

    payload = request.get_json(silent=True) or {}

    try:
        item_id = int(payload.get('item_id'))
        new_date = date.fromisoformat(
            str(payload.get('delivery_date') or '')
        )
    except (ValueError, TypeError):
        return jsonify(
            success=False, error='Valid delivery date required'
        ), 400

    if item_id <= 0:
        return jsonify(success=False, error='Invalid item ID'), 400

    remark = str(payload.get('remark') or '').strip()

    if not remark:
        return jsonify(
            success=False,
            error='A remark is required to change the delivery date'
        ), 400

    if len(remark) > 1000:
        return jsonify(
            success=False, error='Maximum 1000 characters allowed'
        ), 400

    actor = str(
        session.get('full_name')
        or session.get('username')
        or session.get('user_id')
    )[:255]

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        from routes.dispatch_fg_traceability import (
            _fg_identity, _write_event
        )

        cur.execute("""
            SELECT jc.so_no, jc.work_order_no, jc.customer_name,
                   jc.parent_code, jc.assembly_name
            FROM job_card_items ji
            JOIN job_cards jc ON jc.job_card_no = ji.job_card_no
            WHERE ji.id = %s
              AND COALESCE(ji.is_deleted, 0) = 0
        """, (item_id,))

        group = cur.fetchone()

        if not group:
            conn.rollback()
            return jsonify(success=False, error='FG item not found'), 404

        identity = (
            group['so_no'], group['work_order_no'],
            group['customer_name'], group['parent_code'],
            group['assembly_name'],
        )

        cur.execute("""
            SELECT MIN(ji.id) AS canonical_id
            FROM job_card_items ji
            JOIN job_cards jc ON jc.job_card_no = ji.job_card_no
            WHERE jc.so_no         <=> %s
              AND jc.work_order_no <=> %s
              AND jc.customer_name <=> %s
              AND jc.parent_code   <=> %s
              AND jc.assembly_name <=> %s
              AND COALESCE(ji.is_deleted, 0) = 0
        """, identity)

        canonical = int((cur.fetchone() or {}).get('canonical_id') or 0)

        if canonical <= 0:
            conn.rollback()
            return jsonify(success=False, error='FG group not found'), 404

        # Serialize on the canonical FG and refuse a dispatched group,
        # exactly as the production date change does.
        try:
            _fg_identity(cur, canonical, lock=True)
        except ValueError as exc:
            conn.rollback()
            return jsonify(success=False, error=str(exc)), 409

        cur.execute("""
            SELECT MIN(ji.delivery_date) AS old_date,
                   COUNT(*) AS item_count
            FROM job_card_items ji
            JOIN job_cards jc ON jc.job_card_no = ji.job_card_no
            WHERE jc.so_no         <=> %s
              AND jc.work_order_no <=> %s
              AND jc.customer_name <=> %s
              AND jc.parent_code   <=> %s
              AND jc.assembly_name <=> %s
              AND COALESCE(ji.is_deleted, 0) = 0
        """, identity)

        before = cur.fetchone() or {}
        old_date = before.get('old_date')

        cur.execute("""
            UPDATE job_card_items ji
            JOIN job_cards jc ON jc.job_card_no = ji.job_card_no
            SET ji.delivery_date = %s
            WHERE jc.so_no         <=> %s
              AND jc.work_order_no <=> %s
              AND jc.customer_name <=> %s
              AND jc.parent_code   <=> %s
              AND jc.assembly_name <=> %s
              AND COALESCE(ji.is_deleted, 0) = 0
        """, (new_date,) + identity)

        changed = cur.rowcount

        cur.execute("""
            INSERT INTO dispatch_planning_approvals
                (job_card_item_id, delivery_date_remark,
                 delivery_date_updated_by, delivery_date_updated_at)
            VALUES (%s, %s, %s, NOW())
            ON DUPLICATE KEY UPDATE
                delivery_date_remark     = VALUES(delivery_date_remark),
                delivery_date_updated_by = VALUES(delivery_date_updated_by),
                delivery_date_updated_at = NOW()
        """, (canonical, remark, actor))

        _write_event(
            cur, canonical, group,
            'Delivery Date', 'Dispatch',
            str(old_date or ''), new_date.isoformat(),
            actor, remark
        )

        conn.commit()

        return jsonify(
            success=True,
            delivery_date=new_date.isoformat(),
            previous_delivery_date=str(old_date or ''),
            items_updated=int(changed or 0),
            delivery_date_remark=remark,
            updated_by=actor
        )

    except Exception:
        conn.rollback()
        raise

    finally:
        cur.close()
        conn.close()

@bp.post('/api/dispatch-planning/production-date')
def update_production_date():
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401

    if not _edit_allowed('ppc_note'):
        return jsonify(
            success=False, error='PPC permission required'
        ), 403

    payload = request.get_json(silent=True) or {}

    try:
        item_id = int(payload.get('item_id'))
        production_date = date.fromisoformat(
            str(payload.get('production_date') or '')
        )
    except (ValueError, TypeError):
        return jsonify(
            success=False, error='Valid production date required'
        ), 400

    if item_id <= 0:
        return jsonify(success=False, error='Invalid item ID'), 400

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        # NMTG_PRODUCTION_DATE_DISPATCH_LOCK_V2
        # Protect the entire active FG group after physical dispatch.
        # Lock its canonical item to coordinate with FG operations.
        cur.execute("""
            SELECT MIN(ji.id) AS canonical_id
            FROM job_card_items ji
            JOIN job_cards jc
              ON jc.job_card_no = ji.job_card_no
            WHERE ji.id = %s
              AND COALESCE(ji.is_deleted, 0) = 0
        """, (item_id,))

        identity = cur.fetchone() or {}

        if not identity.get("canonical_id"):
            conn.rollback()
            return jsonify(
                success=False,
                error="FG item not found"
            ), 404

        cur.execute("""
            SELECT jc.so_no, jc.work_order_no,
                   jc.customer_name, jc.parent_code,
                   jc.assembly_name
            FROM job_card_items ji
            JOIN job_cards jc
              ON jc.job_card_no = ji.job_card_no
            WHERE ji.id = %s
        """, (item_id,))

        group = cur.fetchone()

        if not group:
            conn.rollback()
            return jsonify(
                success=False,
                error="FG identity not found"
            ), 404

        cur.execute("""
            SELECT MIN(ji.id) AS canonical_id
            FROM job_card_items ji
            JOIN job_cards jc
              ON jc.job_card_no = ji.job_card_no
            WHERE jc.so_no <=> %s
              AND jc.work_order_no <=> %s
              AND jc.customer_name <=> %s
              AND jc.parent_code <=> %s
              AND jc.assembly_name <=> %s
              AND COALESCE(ji.is_deleted, 0) = 0
        """, (
            group["so_no"], group["work_order_no"],
            group["customer_name"], group["parent_code"],
            group["assembly_name"]
        ))

        canonical = cur.fetchone() or {}
        canonical_id = canonical.get("canonical_id")

        if not canonical_id:
            conn.rollback()
            return jsonify(
                success=False,
                error="Active FG group not found"
            ), 404

        cur.execute("""
            SELECT id
            FROM job_card_items
            WHERE id = %s
            FOR UPDATE
        """, (canonical_id,))

        if not cur.fetchone():
            conn.rollback()
            return jsonify(
                success=False,
                error="FG group unavailable"
            ), 409

        cur.execute("""
            SELECT COUNT(*) AS dispatched_count
            FROM job_card_items ji
            JOIN job_cards jc
              ON jc.job_card_no = ji.job_card_no
            JOIN dispatch_planning_approvals dp
              ON dp.job_card_item_id = ji.id
            WHERE jc.so_no <=> %s
              AND jc.work_order_no <=> %s
              AND jc.customer_name <=> %s
              AND jc.parent_code <=> %s
              AND jc.assembly_name <=> %s
              AND COALESCE(ji.is_deleted, 0) = 0
              AND COALESCE(dp.is_dispatched, 0) = 1
        """, (
            group["so_no"], group["work_order_no"],
            group["customer_name"], group["parent_code"],
            group["assembly_name"]
        ))

        result = cur.fetchone() or {}

        if int(result.get("dispatched_count") or 0) > 0:
            conn.rollback()
            return jsonify(
                success=False,
                error="Production Date locked: FG already dispatched"
            ), 409

        cur.execute("""
            SELECT
                jc.so_no,
                jc.work_order_no,
                jc.customer_name,
                jc.parent_code,
                jc.assembly_name
            FROM job_card_items ji
            JOIN job_cards jc
              ON jc.job_card_no = ji.job_card_no
            WHERE ji.id = %s
              AND COALESCE(ji.is_deleted, 0) = 0
            LIMIT 1
        """, (item_id,))

        group = cur.fetchone()

        if not group:
            return jsonify(
                success=False, error='Active FG item not found'
            ), 404

        cur.execute("""
            SELECT
                MIN(ji.id) AS canonical_id,
                MIN(ji.delivery_date) AS original_delivery_date
            FROM job_card_items ji
            JOIN job_cards jc
              ON jc.job_card_no = ji.job_card_no
            WHERE jc.so_no <=> %s
              AND jc.work_order_no <=> %s
              AND jc.customer_name <=> %s
              AND jc.parent_code <=> %s
              AND jc.assembly_name <=> %s
              AND COALESCE(ji.is_deleted, 0) = 0
        """, (
            group['so_no'],
            group['work_order_no'],
            group['customer_name'],
            group['parent_code'],
            group['assembly_name'],
        ))

        result = cur.fetchone() or {}

        if int(result.get('canonical_id') or 0) != item_id:
            return jsonify(
                success=False,
                error='Use the primary FG assembly record'
            ), 409

        # Compare with the saved production date, or the FG
        # delivery date when no production override exists.
        cur.execute(
            'SELECT production_date, production_date_remark '
            'FROM dispatch_planning_approvals '
            'WHERE job_card_item_id=%s',
            (item_id,)
        )
        previous = cur.fetchone() or {}

        previous_date = (
            previous.get('production_date')
            or result.get('original_delivery_date')
        )

        if hasattr(previous_date, 'date'):
            previous_date = previous_date.date()

        if previous_date and hasattr(previous_date, 'isoformat'):
            previous_text = previous_date.isoformat()
        else:
            previous_text = str(previous_date or '')[:10]

        changed = production_date.isoformat() != previous_text
        remark = str(payload.get('remark') or '').strip()

        if len(remark) > 1000:
            return jsonify(
                success=False,
                error='Remark cannot exceed 1000 characters'
            ), 400

        if changed and not remark:
            return jsonify(
                success=False,
                error='Remark is mandatory when Production Date changes'
            ), 400

        if not changed:
            return jsonify(
                success=True,
                item_id=item_id,
                production_date=production_date.isoformat(),
                production_date_remark=(
                    previous.get('production_date_remark') or ''
                ),
                unchanged=True
            )

        cur.execute("""
            INSERT INTO dispatch_planning_approvals
                (
                    job_card_item_id,
                    production_date,
                    production_date_remark
                )
            VALUES (%s, %s, %s)
            ON DUPLICATE KEY UPDATE
                production_date = VALUES(production_date),
                production_date_remark = VALUES(production_date_remark)
        """, (item_id, production_date, remark))

        # NMTG_PRODUCTION_DATE_AUDIT_V1
        # Record the change in the FG audit history so management can
        # see who moved a production date, from what, and why.
        try:
            from routes.dispatch_fg_traceability import _write_event
            _write_event(
                cur, item_id, group,
                'Production Date', 'PPC',
                str(previous.get('production_date') or ''),
                production_date.isoformat(),
                str(
                    session.get('full_name')
                    or session.get('username')
                    or session.get('user_id')
                )[:255],
                remark
            )
        except Exception:
            from flask import current_app
            current_app.logger.exception(
                "Production date audit write failed"
            )

        conn.commit()

        return jsonify(
            success=True,
            item_id=item_id,
            production_date=production_date.isoformat(),
            production_date_remark=remark
        )

    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()

# NMTG_DISPATCH_DEPT_ACTION_V1
@bp.post('/api/dispatch-planning/approval')
def update_approval():
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401

    data = request.get_json(silent=True) or {}
    field = data.get('field')

    allowed_fields = (
        'ppc_note',
        'quality_note',
        'assembly_note',
        'packaging_note',
        'store_note',
        'dispatch_note'
    )

    if field not in allowed_fields:
        return jsonify(success=False, error='Invalid department'), 400

    if field == 'store_note' and data.get('period') not in ('daily', 'weekly'):
        return jsonify(
            success=False,
            error='Store Approval is available only in Daily Plan'
        ), 400

    if not _edit_allowed(field):
        return jsonify(success=False, error='Permission denied'), 403

    try:
        item_id = int(data.get('item_id'))
    except (ValueError, TypeError):
        return jsonify(success=False, error='Invalid item ID'), 400

    if item_id <= 0:
        return jsonify(success=False, error='Invalid item ID'), 400

    note = str(data.get('value') or '').strip()

    if len(note) > 1000:
        return jsonify(
            success=False,
            error='Maximum 1000 characters allowed'
        ), 400

    department = field.replace('_note', '')
    status_col = department + '_status'
    author_col = department + '_updated_by'
    stamp_col = department + '_updated_at'

    allowed_statuses = (
        'Pending',
        'Approved',
        'On Hold',
        'Rejected'
    )

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        # NMTG_POST_DISPATCH_APPROVAL_LOCK_V1
        # Serialize edits on the canonical FG and reject
        # any dispatched or partially dispatched FG group.
        from routes.dispatch_fg_traceability import _fg_identity

        try:
            _fg_identity(cur, item_id, lock=True)
        except ValueError as exc:
            conn.rollback()
            return jsonify(
                success=False,
                error=str(exc)
            ), 409

        cur.execute(
            'SELECT id FROM job_card_items '
            'WHERE id=%s AND COALESCE(is_deleted,0)=0',
            (item_id,)
        )

        if not cur.fetchone():
            return jsonify(
                success=False,
                error='Item not found'
            ), 404

        cur.execute(
            f'SELECT {status_col} AS current_status '
            'FROM dispatch_planning_approvals '
            'WHERE job_card_item_id=%s',
            (item_id,)
        )

        existing = cur.fetchone() or {}
        current_status = existing.get('current_status') or 'Pending'

        # Old clients may send a note without an action.
        # Preserve existing action in that case.
        status = data.get('status', current_status)

        if status not in allowed_statuses:
            return jsonify(
                success=False,
                error='Invalid action status'
            ), 400

        if status in ('Pending', 'On Hold', 'Rejected') and not note:
            return jsonify(
                success=False,
                error='Please enter a reason for ' + status
            ), 400

        author = str(
            session.get('full_name')
            or session.get('username')
            or session.get('user_id')
        )[:255]

        cur.execute(f'''
            INSERT INTO dispatch_planning_approvals
                (
                    job_card_item_id,
                    {field},
                    {status_col},
                    {author_col},
                    {stamp_col}
                )
            VALUES (%s, %s, %s, %s, NOW())
            ON DUPLICATE KEY UPDATE
                {field}=VALUES({field}),
                {status_col}=VALUES({status_col}),
                {author_col}=VALUES({author_col}),
                {stamp_col}=NOW()
        ''', (item_id, note, status, author))

        if field == 'store_note':
            cur.execute(
                'SELECT 1 FROM dispatch_fg_stage_qty WHERE job_card_item_id=%s '
                'UNION ALL SELECT 1 FROM dispatch_fg_qty_movements WHERE job_card_item_id=%s LIMIT 1',
                (item_id, item_id),
            )
            if not cur.fetchone():
                try:
                    _sync_legacy_store_approval(cur, item_id, status, author)
                except ValueError as exc:
                    conn.rollback()
                    return jsonify(success=False, error=str(exc)), 409


        cur.execute(
            f'SELECT {stamp_col} AS updated_at '
            'FROM dispatch_planning_approvals '
            'WHERE job_card_item_id=%s',
            (item_id,)
        )
        saved = cur.fetchone() or {}
        updated_at = saved.get('updated_at')

        conn.commit()

        return jsonify(
            success=True,
            value=note,
            status=status,
            updated_by=author,
            updated_at=(
                updated_at.isoformat(sep=' ')
                if updated_at and hasattr(updated_at, 'isoformat')
                else ''
            )
        )

    except Exception:
        conn.rollback()
        raise

    finally:
        cur.close()
        conn.close()




def _sync_legacy_store_approval(cur, item_id, status, author):
    cur.execute(
        'SELECT movement_route, store_received_at '
        'FROM dispatch_fg_movement '
        'WHERE job_card_item_id=%s FOR UPDATE',
        (item_id,)
    )
    move = cur.fetchone() or {}
    route = str(move.get('movement_route') or 'Undecided').strip()
    if status == 'Approved':
        # NMTG_STORE_ROUTE_AUTOSET_V1
        if route in ('Wooden Packing', 'Direct Dispatch'):
            raise ValueError('Store approval conflicts with the current movement route: ' + route)
        if route != 'Store':
            cur.execute(
                'INSERT INTO dispatch_fg_movement '
                '(job_card_item_id, movement_route, '
                'route_selected_by, route_selected_at, '
                'so_no, work_order_no, parent_code, '
                'assembly_name) '
                "SELECT %s, 'Store', %s, NOW(), COALESCE(jc.so_no, ''), "
                'jc.work_order_no, jc.parent_code, '
                'jc.assembly_name '
                'FROM job_card_items ji '
                'JOIN job_cards jc '
                'ON jc.job_card_no = ji.job_card_no '
                'WHERE ji.id = %s '
                'ON DUPLICATE KEY UPDATE '
                'movement_route=VALUES(movement_route), '
                'route_selected_by=VALUES(route_selected_by), '
                'route_selected_at=NOW()',
                (item_id, author, item_id)
            )
        if not move.get('store_received_at'):
            cur.execute(
                'UPDATE dispatch_fg_movement '
                'SET store_received_by=%s, store_received_at=NOW() '
                'WHERE job_card_item_id=%s '
                "AND movement_route='Store' "
                'AND store_received_at IS NULL',
                (author, item_id)
            )
    elif move.get('store_received_at'):
        cur.execute(
            'UPDATE dispatch_fg_movement '
            'SET store_received_by=NULL, store_received_at=NULL '
            'WHERE job_card_item_id=%s',
            (item_id,)
        )




# NMTG_INLINE_BILLING_TERMS_V1
def _billing_customer_key(value):
    import re
    text = str(value or '').strip().strip('"').upper()
    return re.sub(r'\s+', ' ', text)


def _billing_customer_alias(value):
    import re
    text = _billing_customer_key(value)
    return re.sub(
        r'^[A-Z0-9]{4,8}\s*-\s*', '', text
    ).strip()


def _billing_term_maps(cur):
    cur.execute("""
        SELECT id, customer_name, billing_term
        FROM customer_billing_terms
    """)

    exact = {}
    aliases = {}

    for item in cur.fetchall() or []:
        name = _billing_customer_key(item['customer_name'])
        alias = _billing_customer_alias(name)
        exact.setdefault(name, []).append(item)
        aliases.setdefault(alias, []).append(item)

    return exact, aliases


def _find_billing_term(name, exact, aliases):
    key = _billing_customer_key(name)

    if not key:
        return None

    candidates = exact.get(key, [])

    if len(candidates) == 1:
        return candidates[0]

    if candidates:
        return None

    candidates = aliases.get(
        _billing_customer_alias(key), []
    )

    return candidates[0] if len(candidates) == 1 else None


@bp.post('/api/dispatch-planning/customer-billing-terms/by-customer')
def save_inline_customer_billing_term():
    if not _billing_terms_allowed():
        return jsonify(
            success=False, error='Sales/Admin access required'
        ), 403

    payload = request.get_json(silent=True) or {}
    name = str(payload.get('customer_name') or '').strip()
    term = payload.get('billing_term')

    if not name or len(name) > 255:
        return jsonify(
            success=False, error='Invalid customer'
        ), 400

    if term not in ('PI', 'CR', None):
        return jsonify(
            success=False, error='Select PI, CR or Not Set'
        ), 400

    actor = str(
        session.get('username')
        or session.get('user_id')
    )[:150]

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        conn.start_transaction()

        exact, aliases = _billing_term_maps(cur)
        matched = _find_billing_term(name, exact, aliases)

        if matched:
            customer_id = int(matched['id'])

            cur.execute("""
                UPDATE customer_billing_terms
                SET billing_term=%s, updated_by=%s
                WHERE id=%s
            """, (term, actor, customer_id))

        else:
            # Create an exact customer entry rather than changing
            # an ambiguous Excel customer match.
            cur.execute("""
                SELECT 1 FROM job_cards
                WHERE TRIM(customer_name)=%s
                LIMIT 1
            """, (name,))

            known = cur.fetchone()

            if not known:
                cur.execute("""
                    SELECT 1 FROM dispatch_wo_so_allocations
                    WHERE TRIM(customer_name)=%s
                    LIMIT 1
                """, (name,))
                known = cur.fetchone()

            if not known:
                conn.rollback()
                return jsonify(
                    success=False,
                    error='Customer not found in JMS'
                ), 404

            cur.execute("""
                INSERT INTO customer_billing_terms
                    (customer_name, billing_term, updated_by)
                VALUES (%s,%s,%s)
            """, (name, term, actor))

            customer_id = cur.lastrowid

        conn.commit()

        return jsonify(
            success=True,
            billing_term=term,
            customer_id=customer_id
        )

    except Exception:
        conn.rollback()
        from flask import current_app
        current_app.logger.exception(
            'Inline billing terms update failed'
        )
        return jsonify(
            success=False,
            error='Unable to save billing term'
        ), 500

    finally:
        cur.close()
        conn.close()


# NMTG_CUSTOMER_BILLING_TERMS_API_V1
def _billing_terms_allowed():
    return (
        bool(session.get('user_id'))
        and str(session.get('role') or '').strip().lower()
        in ('admin', 'sales')
    )


@bp.get('/api/dispatch-planning/customer-billing-terms')
def list_customer_billing_terms():
    if not _billing_terms_allowed():
        return jsonify(success=False, error='Sales/Admin access required'), 403

    try:
        page = max(1, int(request.args.get('page', 1)))
    except (ValueError, TypeError):
        return jsonify(success=False, error='Invalid page'), 400

    search = str(request.args.get('search') or '').strip()[:100]
    page_size = 100
    offset = (page - 1) * page_size

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        condition = (
            "WHERE INSTR(LOWER(customer_name), LOWER(%s)) > 0"
            if search else ""
        )
        params = (search,) if search else ()

        cur.execute(
            "SELECT COUNT(*) AS total "
            "FROM customer_billing_terms " + condition,
            params
        )
        total = int(cur.fetchone()['total'])

        cur.execute(
            "SELECT id, customer_name, billing_term, "
            "updated_by, updated_at "
            "FROM customer_billing_terms " + condition +
            " ORDER BY customer_name, id LIMIT %s OFFSET %s",
            params + (page_size, offset)
        )

        rows = cur.fetchall() or []

        for row in rows:
            if row.get('updated_at'):
                row['updated_at'] = str(row['updated_at'])

        return jsonify(
            success=True,
            data=rows,
            total=total,
            page=page,
            page_size=page_size
        )

    except Exception:
        from flask import current_app
        current_app.logger.exception('Billing terms list failed')
        return jsonify(
            success=False,
            error='Unable to load customer billing terms'
        ), 500

    finally:
        cur.close()
        conn.close()


@bp.post('/api/dispatch-planning/customer-billing-terms/<int:customer_id>')
def update_customer_billing_term(customer_id):
    if not _billing_terms_allowed():
        return jsonify(success=False, error='Sales/Admin access required'), 403

    payload = request.get_json(silent=True)

    if not isinstance(payload, dict) or 'billing_term' not in payload:
        return jsonify(success=False, error='Billing term required'), 400

    term = payload['billing_term']

    if term not in ('PI', 'CR', None):
        return jsonify(
            success=False,
            error='Select PI, CR or Not Set'
        ), 400

    actor = str(
        session.get('username')
        or session.get('user_id')
    )[:150]

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        conn.start_transaction()

        cur.execute(
            "SELECT id, billing_term FROM customer_billing_terms "
            "WHERE id=%s FOR UPDATE",
            (customer_id,)
        )
        existing = cur.fetchone()

        if not existing:
            conn.rollback()
            return jsonify(
                success=False,
                error='Customer not found'
            ), 404

        if existing['billing_term'] != term:
            cur.execute(
                "UPDATE customer_billing_terms "
                "SET billing_term=%s, updated_by=%s "
                "WHERE id=%s",
                (term, actor, customer_id)
            )

        cur.execute(
            "SELECT id, customer_name, billing_term, "
            "updated_by, updated_at "
            "FROM customer_billing_terms WHERE id=%s",
            (customer_id,)
        )
        result = cur.fetchone()

        if result.get('updated_at'):
            result['updated_at'] = str(result['updated_at'])

        conn.commit()

        return jsonify(success=True, customer=result)

    except Exception:
        conn.rollback()
        from flask import current_app
        current_app.logger.exception('Billing term update failed')
        return jsonify(
            success=False,
            error='Unable to save billing term'
        ), 500

    finally:
        cur.close()
        conn.close()



def _billing_assignment(cur, item_id, fg, allocation_id):
    """Resolve the active SO reservation while keeping its physical WO group."""
    if allocation_id is not None:
        cur.execute("""
            SELECT so_no, customer_name, qty
            FROM dispatch_wo_so_allocations WHERE id=%s AND fg_item_id=%s
        """, (allocation_id, item_id))
        row = cur.fetchone()
        if not row:
            raise ValueError('SO allocation changed. Reload Records and try again.')
        return fg | row
    return fg


def _billing_quantity_limit(cur, item_id, fg, assignment, progress, completion):
    from routes.dispatch_so_billing import billing_key

    so, code = billing_key(assignment.get('so_no'), fg.get('parent_code'))
    if not so or not code:
        return 0, 'An SO and FG are required to record a bill.', False
    required = completion.get('production_required') or 0
    if 'qty' in assignment:
        required = min(required, assignment['qty'])
    elif fg.get('so_no') and dispatch_native_so.installed(cur):
        entry = fg | {'item_id': item_id}
        ledger, _ = dispatch_native_so.records_releases(cur, [entry]).get(item_id, (None, False))
        if ledger:
            required = min(required, ledger['after_assigned'])

    if progress.get('legacy_done_count'):
        return 0, 'Historical Billing Done has no verified billed quantity. Reconcile it before recording additional units.', False
    cur.execute("""
        SELECT COALESCE(SUM(billed_qty),0) AS qty
        FROM dispatch_so_billing_entries
        WHERE UPPER(TRIM(so_no))=%s AND UPPER(TRIM(fg_item_code))=%s
          AND (fg_item_id=%s OR UPPER(TRIM(work_order_no))=%s)
    """, (so, code, item_id, str(fg['work_order_no']).strip().upper()))
    wo_billed = int(cur.fetchone()['qty'])
    remaining = required - wo_billed
    fully_billed = required > 0 and wo_billed >= required
    if progress.get('so_qty') is not None:
        so_remaining = progress['so_qty'] - (progress['billed_qty'] or 0)
        remaining = min(remaining, so_remaining)
        fully_billed = fully_billed or so_remaining <= 0
    if remaining <= 0:
        return 0, 'No eligible unbilled quantity remains on this WO/SO.', fully_billed
    return remaining, None, False


def _billing_presentation(progress, blocker):
    from routes.dispatch_so_billing import status_label

    # NMTG_BILLING_PRESENTATION_SAFE_V1
    status = blocker[0] if blocker else (progress.get('billing_status') or 'SO_IDENTITY_REQUIRED')
    return status, status_label(status)


def _partial_billing_details(cur, item_id, fg, allocation_id=None, include_dispatch=True):
    from routes.dispatch_so_billing import billing_for_fg, billing_key, billing_readiness, billing_warnings
    from routes.dispatch_so_source_fields import (context_key, sales_contexts, verified_wo_evidence,
                                                 with_verified_wo_date, decimal_value, decimal_text, pending_value)

    assignment = _billing_assignment(cur, item_id, fg, allocation_id)
    so, code = billing_key(assignment.get('so_no'), fg.get('parent_code'))
    wo = str(fg['work_order_no']).strip().upper()
    customer = str(assignment.get('customer_name') or '').strip()
    sources = sales_contexts(cur, [assignment])
    quantities, dates = verified_wo_evidence(cur, {(so, code)}) if so and code else ({}, {})
    progress = billing_for_fg(cur, assignment, sources=sources, wo_quantities=quantities)
    cur.execute("""
        SELECT MIN(CASE WHEN so_date_csv_verified=1 THEN so_date END) AS saved_date,
               COUNT(DISTINCT CASE WHEN so_date_csv_verified=1 THEN so_date END) > 1 AS date_conflict,
               MIN(so_delivery_date) AS saved_dd, COUNT(DISTINCT so_delivery_date) > 1 AS dd_conflict
        FROM job_cards
        WHERE UPPER(TRIM(so_no))=%s AND UPPER(TRIM(parent_code))=%s
          AND UPPER(TRIM(work_order_no))=%s
    """, (so, code, wo))
    saved = cur.fetchone() or {}
    source = with_verified_wo_date(sources.get(context_key(assignment), {}), assignment, dates,
                                   saved.get('saved_date'), saved.get('date_conflict'))
    dd = str(saved['saved_dd']) if saved.get('saved_dd') else None
    uploaded_dd = source.get('delivery_date')
    if saved.get('dd_conflict') or (dd and uploaded_dd and dd != uploaded_dd):
        source['conflicts'] = sorted(set(source['conflicts']) | {'delivery_date'})
    source['delivery_date'] = None if 'delivery_date' in source['conflicts'] else uploaded_dd or dd
    split = _advance_has_so_reservations(cur, item_id)
    completion = _dispatch_fg_stage_qty_batch(cur, [fg | {'item_id':item_id}]).get(item_id, {}).get('billing', {})
    blocker = billing_readiness(completion)
    remaining, quantity_reason, fully_billed = _billing_quantity_limit(cur, item_id, fg, assignment, progress, completion)
    warnings = billing_warnings(progress, source)
    exact, aliases = _billing_term_maps(cur)
    term = (_find_billing_term(customer, exact, aliases) or {}).get('billing_term')
    status, label = _billing_presentation(progress, blocker)
    dispatched_qty = None
    if include_dispatch and not split:
        cur.execute('''
            SELECT SUM(qty_moved) AS dispatched_qty FROM dispatch_fg_qty_movements
            WHERE job_card_item_id=%s AND source_type='FG_ACTUAL_DISPATCH' AND to_department='Dispatch'
        ''', (item_id,))
        dispatched_qty = (cur.fetchone() or {}).get('dispatched_qty')
        if dispatched_qty is not None:
            dispatched_qty = int(dispatched_qty)
        else:
            measured = dict(fg)
            scope = tuple(str(fg.get(k) or '').strip() for k in ('so_no','work_order_no','parent_code'))
            measured.update(_dispatch_fg_batch(cur, [fg]).get(scope, {}))
            _dispatch_historical_qty_batch(cur, [measured])
            dispatched_qty = measured['historical_dispatched_qty']

    rate = source.get('billable_rate')
    public_source = {key:value for key,value in source.items() if key != 'billable_rate'}
    return {
        **progress, 'billing_status': status, 'billing_status_label': label,
        'item_id': item_id, 'so_no': so, 'work_order_no': wo, 'fg_item_code': code,
        'customer_name': customer, 'billing_term': term,
        'unit_rate': str(rate) if rate is not None else None,
        'so_amount': source.get('original_amount'),
        'pending_line_value': source.get('pending_line_value'),
        'calculated_billed_value': decimal_text(pending_value(decimal_value(progress.get('billed_qty')), rate)),
        'sales_source': public_source,
        'dispatched_qty': dispatched_qty, 'completion': completion, 'warnings': warnings,
        'eligible_remaining_qty': remaining, 'quantity_reason': quantity_reason,
        'fully_billed': fully_billed, 'can_bill': blocker is None and remaining > 0,
        'blocked_reason': blocker[1] if blocker and not fully_billed else None,
    }


def _partial_billing_history(cur, details, limit, before=None):
    cur.execute("""
        SELECT id, work_order_no, bill_no, bill_date, billing_term, billed_qty,
               unit_rate, billed_amount, billed_by, created_at
        FROM dispatch_so_billing_entries
        WHERE UPPER(TRIM(so_no))=%s AND UPPER(TRIM(fg_item_code))=%s
          AND (%s IS NULL OR id<%s)
        ORDER BY id DESC LIMIT %s
    """, (details['so_no'], details['fg_item_code'], before, before, limit))
    history = cur.fetchall()
    for entry in history:
        for field in ('bill_date', 'created_at'):
            entry[field] = entry[field].isoformat() if entry[field] is not None else None
    return history


def _billing_request_reference(item_id, request_id):
    from hashlib import sha256
    from uuid import UUID

    token = UUID(str(request_id)).hex
    scope = f"{session.get('user_id')}:{item_id}:{token}"
    return 'JMS-AUTO-' + sha256(scope.encode()).hexdigest()[:24].upper()


# NMTG_PARTIAL_BILLING_PREVIEW_V1
@bp.get('/api/dispatch-planning/partial-billing/preview/<int:item_id>')
def partial_billing_preview(item_id):
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401

    from routes.dispatch_fg_traceability import _fg_identity

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        allocation_id = request.args.get('allocation_id', type=int)
        before = request.args.get('before', type=int)
        details = _partial_billing_details(cur, item_id, _fg_identity(cur, item_id), allocation_id)
        can_create_bills = _billing_terms_allowed()
        details['can_create_bills'] = can_create_bills
        details['can_bill'] = can_create_bills and details['can_bill']
        history = _partial_billing_history(cur, details, 51, before) if details['bill_count'] else []
        receipt = None
        if can_create_bills and request.args.get('request_id'):
            bill_no = _billing_request_reference(item_id, request.args['request_id'])
            cur.execute("""
                SELECT id FROM dispatch_so_billing_entries
                WHERE fg_item_id=%s AND bill_no=%s
                  AND UPPER(TRIM(so_no))=%s AND UPPER(TRIM(fg_item_code))=%s
            """, (item_id, bill_no, details['so_no'], details['fg_item_code']))
            receipt = cur.fetchone()
        return jsonify(success=True, **details, history=history[:50],
                       history_before=history[49]['id'] if len(history) > 50 else None,
                       request_receipt=receipt)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        from flask import current_app
        current_app.logger.exception('Partial billing preview failed')
        return jsonify(success=False, error='Unable to load billing details'), 500
    finally:
        conn.rollback()
        cur.close()
        conn.close()


# NMTG_PARTIAL_BILLING_SAVE_V1
@bp.post('/api/dispatch-planning/partial-billing/entries')
def save_partial_billing_entry():
    from decimal import Decimal
    from hashlib import sha256
    from secrets import token_hex
    from routes.dispatch_fg_traceability import _fg_identity
    from routes.dispatch_so_billing import billing_key, status_label

    if not _billing_terms_allowed():
        return jsonify(success=False, error='Sales/Admin access required'), 403

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(success=False, error='Invalid billing request'), 400

    def whole_number(field, minimum, maximum):
        value = str(data.get(field, '')).strip()
        if not value.isascii() or not value.isdecimal() or len(value) > 20:
            raise ValueError
        value = int(value)
        if not minimum <= value <= maximum:
            raise ValueError
        return value

    try:
        item_id = whole_number('item_id', 1, 2**64 - 1)
        billed_qty = whole_number('billed_qty', 1, 2147483647)
        expected = whole_number('expected_billed_qty', 0, 2147483647)
        allocation_id = (
            whole_number('allocation_id', 1, 2**64 - 1)
            if data.get('allocation_id') is not None else None
        )
        request_id = data.get('request_id')
        bill_no = (
            _billing_request_reference(item_id, request_id) if request_id
            else 'JMS-AUTO-' + token_hex(12).upper()
        )
    except ValueError:
        return jsonify(success=False, error='Enter a positive whole-number quantity from a current billing preview.'), 400

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    lock_name = None
    try:
        fg = _fg_identity(cur, item_id)
        assignment = _billing_assignment(cur, item_id, fg, allocation_id)
        key = billing_key(assignment.get('so_no'), fg.get('parent_code'))
        conn.rollback()

        # Serialize all writers for the same SO/FG, including on different WOs.
        # Start the ledger snapshot only after acquiring the shared lock.
        digest = sha256(repr(key).encode()).hexdigest()
        name = 'jms:billing:' + digest[:52]
        cur.execute('SELECT GET_LOCK(%s, 10) AS acquired', (name,))
        if (cur.fetchone() or {}).get('acquired') != 1:
            return jsonify(success=False, error='SO billing is busy. Reload and retry.'), 409
        lock_name = name
        conn.start_transaction(isolation_level='REPEATABLE READ')

        cur.execute('SELECT id FROM job_card_items WHERE id=%s FOR UPDATE', (item_id,))
        cur.fetchone()
        fg = _fg_identity(cur, item_id)
        assignment = _billing_assignment(cur, item_id, fg, allocation_id)
        if billing_key(assignment.get('so_no'), fg.get('parent_code')) != key:
            raise ValueError('SO identity changed. Reload Records and try again.')
        if request_id:
            cur.execute("""
                SELECT id FROM dispatch_so_billing_entries WHERE fg_item_id=%s AND bill_no=%s
            """, (item_id, bill_no))
            if cur.fetchone():
                raise ValueError('This bill was already recorded. Reload billing details.')
        details = _partial_billing_details(cur, item_id, fg, allocation_id, include_dispatch=False)
        if details['billed_qty'] is not None and expected != details['billed_qty']:
            raise ValueError('Billing changed since preview. Reload before recording another bill.')
        if not details['can_bill']:
            raise ValueError(details['blocked_reason'] or details['quantity_reason'])
        if ('expected_unit_rate' in data and data['expected_unit_rate'] != details['unit_rate']
                or 'expected_billing_term' in data and data['expected_billing_term'] != details['billing_term']):
            raise ValueError('The SO rate or billing term changed. Reload before recording another bill.')
        remaining = details['eligible_remaining_qty']
        if billed_qty > remaining:
            raise ValueError(details['quantity_reason'] or f'Bill exceeds eligible remaining quantity: {remaining} Nos.')
        if data.get('bill_remaining') is True and billed_qty != remaining:
            raise ValueError('Remaining quantity changed. Reload before confirming.')

        bill_date = date.today()
        term = details['billing_term'] or data.get('billing_term')
        if term not in ('PI', 'CR'):
            raise ValueError('Select PI or CR for this bill.')
        rate = Decimal(details['unit_rate']) if details['unit_rate'] is not None else None
        amount = rate * billed_qty if rate is not None else None
        if amount is not None and amount > Decimal('999999999999999999.9999'):
            raise ValueError('Calculated amount exceeds limit.')

        actor = str(session.get('full_name') or session.get('username') or session['user_id'])[:150]
        cur.execute("""
            INSERT INTO dispatch_so_billing_entries (
                so_no, work_order_no, fg_item_code, fg_item_id, customer_name, billing_term,
                bill_no, bill_date, so_qty, billed_qty, unit_rate, billed_amount, billed_by
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (
            key[0], details['work_order_no'], key[1], item_id,
            details['customer_name'], term, bill_no, bill_date,
            # The existing unsigned snapshot column uses zero for unknown SO Qty.
            # The quantity limit above is still based on saved WO evidence.
            details['so_qty'] or 0, billed_qty, rate, amount, actor,
        ))
        entry_id = cur.lastrowid
        total = expected + billed_qty
        history = _partial_billing_history(cur, details, 1)
        conn.commit()
        so_remaining = max(0, details['so_qty'] - total) if details['so_qty'] is not None else None
        eligible_remaining = remaining - billed_qty
        fully_billed = eligible_remaining == 0
        status = 'YES' if so_remaining == 0 else 'PARTIAL'

        return jsonify(
            success=True, billing_id=entry_id, so_no=key[0], fg_item_code=key[1],
            billing_term=term, bill_no=bill_no, bill_date=bill_date.isoformat(),
            billed_qty=billed_qty, so_qty=details['so_qty'], total_billed_qty=total,
            remaining_qty=so_remaining, eligible_remaining_qty=eligible_remaining,
            fully_billed=fully_billed, can_bill=not fully_billed,
            unit_rate=str(rate) if rate is not None else None,
            billed_amount=str(amount) if amount is not None else None,
            calculated_billed_value=str(rate * total) if rate is not None else None,
            total_billed_amount=str(Decimal(details['billed_amount']) + amount)
            if details['billed_amount'] is not None and amount is not None else None,
            billing_status=status, billing_status_label=status_label(status),
            entry=history[0],
        )
    except ValueError as exc:
        conn.rollback()
        return jsonify(success=False, error=str(exc)), 409
    except Exception:
        conn.rollback()
        from flask import current_app
        current_app.logger.exception('Partial billing entry failed')
        return jsonify(success=False, error='Unable to save partial bill.'), 500
    finally:
        try:
            if lock_name:
                cur.execute('SELECT RELEASE_LOCK(%s)', (lock_name,))
                cur.fetchone()
        finally:
            cur.close()
            conn.close()


@bp.post('/api/dispatch-planning/sales')
def update_sales_status():
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401

    if not _edit_allowed('sales_status'):
        return jsonify(success=False, error='Permission denied'), 403

    data = request.get_json(silent=True) or {}

    try:
        item_id = int(data.get('item_id'))
    except (ValueError, TypeError):
        return jsonify(success=False, error='Invalid item ID'), 400

    if item_id <= 0:
        return jsonify(success=False, error='Invalid item ID'), 400

    status = str(data.get('status') or '').strip()
    if status not in ('Done', 'Not Done'):
        return jsonify(success=False, error='Invalid Sales status'), 400

    author = str(
        session.get('full_name')
        or session.get('username')
        or session.get('user_id')
    )[:255]

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        # NMTG_FG_SALES_SEQUENTIAL_GATE_V1
        # Only a canonical active FG can update Sales.
        from routes.dispatch_fg_traceability import (
            _fg_identity, _write_event
        )

        try:
            fg_group = _fg_identity(cur, item_id, lock=True)
        except ValueError as exc:
            conn.rollback()
            return jsonify(
                success=False, error=str(exc)
            ), 409

        from routes.dispatch_so_billing import require_legacy_billing
        try:
            require_legacy_billing(cur, item_id, fg_group, clearing=status == 'Not Done')
        except ValueError as exc:
            conn.rollback()
            return jsonify(success=False, error=str(exc)), 409

        # NMTG_ADV_SO_ALLOC_V1: This API bills the whole original FG.
        # A planning-only SO reservation is not an SO-specific invoice.
        if status == 'Done' and _advance_has_so_reservations(cur, item_id):
            conn.rollback()
            return jsonify(success=False, error=(
                'SO allocation exists. Whole-WO billing is disabled until '
                'SO-wise billing is implemented.'
            )), 409

        # Sales completion requires all preceding FG stages.
        # Not Done may be saved before dispatch, for correction.
        if status == 'Done':
            from routes.dispatch_fg_product_flow import resolve_fg_product_flow
            from routes.dispatch_fg_gate import fg_clutch_billing_blocking_reasons

            family = resolve_fg_product_flow(
                fg_group.get('assembly_name')
            ).get('product_family')

            if family == 'Clutch':
                reasons = fg_clutch_billing_blocking_reasons(
                    cur, item_id, fg_group
                )
            else:
                reasons = fg_dispatch_blocking_reasons(
                    cur, item_id, require_sales=False
                )

            cur.execute("""
                SELECT
                    COALESCE(ppc_status, 'Pending') AS ppc_status,
                    COALESCE(quality_status, 'Pending') AS quality_status
                FROM dispatch_planning_approvals
                WHERE job_card_item_id=%s
            """, (item_id,))

            approval = cur.fetchone() or {}

            for department, field in (
                ('PPC', 'ppc_status'),
                ('Quality', 'quality_status')
            ):
                if str(
                    approval.get(field) or 'Pending'
                ).strip() != 'Approved':
                    reasons.append(
                        department + ' approval not Approved'
                    )

            if reasons:
                conn.rollback()
                return jsonify(
                    success=False,
                    error='Sales Billing blocked: '
                        + '; '.join(reasons[:5]),
                    blocking_reasons=reasons
                ), 409

        # DEV-09N: Protect downstream Clutch completion.
        if status == 'Not Done':
            from routes.dispatch_fg_product_flow import resolve_fg_product_flow

            family = resolve_fg_product_flow(
                fg_group.get('assembly_name')
            ).get('product_family')

            if family == 'Clutch':
                cur.execute("""
                    SELECT COALESCE(is_dispatched,0) AS dispatched
                    FROM dispatch_planning_approvals
                    WHERE job_card_item_id=%s FOR UPDATE
                """, (item_id,))

                if int((cur.fetchone() or {}).get('dispatched') or 0):
                    conn.rollback()
                    return jsonify(
                        success=False,
                        error='Cannot reverse billing after Actual Dispatch'
                    ), 409

                cur.execute("""
                    SELECT operation_status
                    FROM dispatch_fg_operations
                    WHERE job_card_item_id=%s
                      AND department='Wooden Packing'
                    FOR UPDATE
                """, (item_id,))

                wooden = cur.fetchone() or {}
                if wooden.get('operation_status') == 'Completed':
                    conn.rollback()
                    return jsonify(
                        success=False,
                        error='Revert Wooden Packing before reversing Billing'
                    ), 409

        # NMTG_FG_SALES_AUDIT_V1
        # Read previous status inside the same locked transaction.
        cur.execute("""
            SELECT COALESCE(sales_status, 'Not Done') AS old_status
            FROM dispatch_planning_approvals
            WHERE job_card_item_id=%s
        """, (item_id,))
        previous_sales = cur.fetchone() or {}
        old_sales_status = str(
            previous_sales.get("old_status") or "Not Done"
        ).strip()

        cur.execute('''
            INSERT INTO dispatch_planning_approvals
                (
                    job_card_item_id,
                    sales_status,
                    sales_updated_by,
                    sales_updated_at
                )
            VALUES (%s, %s, %s, NOW())
            ON DUPLICATE KEY UPDATE
                sales_status=VALUES(sales_status),
                sales_updated_by=VALUES(sales_updated_by),
                sales_updated_at=NOW()
        ''', (item_id, status, author))

        cur.execute(
            'SELECT sales_updated_at AS updated_at '
            'FROM dispatch_planning_approvals '
            'WHERE job_card_item_id=%s',
            (item_id,)
        )
        saved = cur.fetchone() or {}
        updated_at = saved.get('updated_at')

        if old_sales_status != status:
            _write_event(
                cur,
                item_id,
                fg_group,
                "Sales Billing",
                "Sales",
                old_sales_status,
                status,
                author,
                ""
            )

        conn.commit()

        return jsonify(
            success=True,
            status=status,
            updated_by=author,
            updated_at=(
                updated_at.isoformat(sep=' ')
                if updated_at and hasattr(updated_at, 'isoformat')
                else ''
            )
        )
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


# NMTG_DEPARTMENT_WORKSPACE_IDENTITY_V1
@bp.get("/api/dispatch-planning/workspace-identity")
def dispatch_workspace_identity():
    if not _signed_in():
        return jsonify(
            success=False,
            error="Login required"
        ), 401

    role = str(
        session.get("role") or ""
    ).strip().lower()

    policy = workspace_access(
        role,
        special_access=is_gaurang_special_user()
    )

    editable = {
        field: bool(_edit_allowed(field))
        for field in (
            "ppc_note",
            "quality_note",
            "assembly_note",
            "packaging_note",
            "store_note",
            "sales_status",
            "dispatch_note",
        )
    }

    return jsonify(
        success=True,
        role=role,
        is_admin=policy["is_admin"],
        default_workspace=policy["default_workspace"],
        workspaces=policy["workspaces"],
        can_view_overview=policy["can_view_overview"],
        editable=editable,
    )


# NMTG_ACTUAL_DISPATCH_API_V1
# One confirmation applies to every active Job Card Item in the FG group.
# Approval statuses are separate from physical dispatch confirmation.
@bp.post('/api/dispatch-planning/mark-dispatched')
def mark_actual_dispatched():
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401

    user33_override = _dispatch_override()
    if not _edit_allowed('dispatch_note'):
        return jsonify(success=False, error='Permission denied'), 403

    payload = request.get_json(silent=True) or {}

    try:
        item_id = int(payload.get('item_id'))
    except (TypeError, ValueError):
        return jsonify(success=False, error='Invalid item ID'), 400

    if item_id <= 0:
        return jsonify(success=False, error='Invalid item ID'), 400

    dispatch_text = str(payload.get('actual_dispatch_date') or '')

    try:
        actual_date = date.fromisoformat(dispatch_text)
    except ValueError:
        return jsonify(
            success=False,
            error='Valid actual dispatch date is required'
        ), 400

    if actual_date > date.today():
        return jsonify(
            success=False,
            error='Actual dispatch date cannot be in the future'
        ), 400

    author = str(
        session.get('full_name')
        or session.get('username')
        or session.get('user_id')
    )[:255]

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        conn.start_transaction(isolation_level='READ COMMITTED')
        cur.execute("""
            SELECT
                jc.so_no,
                jc.work_order_no,
                jc.customer_name,
                jc.parent_code,
                jc.assembly_name
            FROM job_card_items ji
            JOIN job_cards jc ON jc.job_card_no = ji.job_card_no
            WHERE ji.id = %s
              AND COALESCE(ji.is_deleted, 0) = 0
            LIMIT 1
        """, (item_id,))

        group = cur.fetchone()

        if not group:
            return jsonify(
                success=False,
                error='Active FG item not found'
            ), 404

        cur.execute("""
            SELECT
                ji.id,
                ji.job_card_no,
                COALESCE(dp.is_dispatched, 0) AS is_dispatched,
                COALESCE(dp.ppc_status, 'Pending') AS ppc_status,
                COALESCE(dp.quality_status, 'Pending') AS quality_status,
                COALESCE(dp.dispatch_status, 'Pending') AS dispatch_status
            FROM job_card_items ji
            JOIN job_cards jc ON jc.job_card_no = ji.job_card_no
            LEFT JOIN dispatch_planning_approvals dp
              ON dp.job_card_item_id = ji.id
            WHERE jc.so_no <=> %s
              AND jc.work_order_no <=> %s
              AND jc.customer_name <=> %s
              AND jc.parent_code <=> %s
              AND jc.assembly_name <=> %s
              AND COALESCE(ji.is_deleted, 0) = 0
            ORDER BY ji.id
            FOR UPDATE
        """, (
            group['so_no'],
            group['work_order_no'],
            group['customer_name'],
            group['parent_code'],
            group['assembly_name']
        ))

        items = cur.fetchall() or []

        if not items:
            conn.rollback()
            return jsonify(
                success=False,
                error='No active FG items found'
            ), 404

        canonical_id = min(int(row['id']) for row in items)

        # NMTG_ADV_SO_ALLOC_V1: Never dispatch entire WO from an SO split.
        if _advance_has_so_reservations(cur, canonical_id):
            conn.rollback()
            return jsonify(success=False, error=(
                'SO allocations exist for this WO. Whole-WO dispatch is '
                'blocked until quantity-wise SO dispatch is implemented.'
            )), 409

        if item_id != canonical_id:
            conn.rollback()
            return jsonify(
                success=False,
                error='Use the FG assembly primary item ID'
            ), 409

        # NMTG_STRICT_APPROVAL_GATE_V1
        primary = next(
            (r for r in items if int(r['id']) == canonical_id),
            None
        )
        if primary is None:
            conn.rollback()
            return jsonify(
                success=False,
                error='Primary FG approval record not found'
            ), 409

        primary_blocking = []
        # NMTG_FINAL_DISPATCH_GATE_FIX_V1
        # Dispatch is the final action, not a prerequisite approval.
        # Existing Dispatch Hold/Rejected protection remains below.
        for department, column in (
            ('PPC', 'ppc_status'),
            ('Quality', 'quality_status')
        ):
            status = str(primary.get(column) or 'Pending').strip()
            if status != 'Approved':
                primary_blocking.append(
                    department + ' ' + status
                    + ' (JC ' + str(primary['job_card_no']) + ')'
                )

        if primary_blocking and not user33_override:
            conn.rollback()
            return jsonify(
                success=False,
                error='Actual dispatch blocked. PPC and Quality '
                      'approvals must be Approved: '
                      + '; '.join(primary_blocking[:5]),
                blocking_reasons=primary_blocking
            ), 409

        # NMTG_ACTUAL_DISPATCH_SAFETY_V1
        # Block physical dispatch when Quality or Dispatch has
        # an active On Hold / Rejected approval status.
        blocking = []

        for item in items:
            for department, column in (
                ('Quality', 'quality_status'),
                ('Dispatch', 'dispatch_status')
            ):
                status = str(item.get(column) or 'Pending').strip()

                if status.lower() in ('on hold', 'rejected'):
                    blocking.append(
                        department + ' ' + status
                        + ' (JC ' + str(item['job_card_no']) + ')'
                    )

        if blocking and not user33_override:
            conn.rollback()
            return jsonify(
                success=False,
                error=(
                    'Actual dispatch blocked. Resolve approval: '
                    + '; '.join(blocking[:5])
                ),
                blocking_reasons=blocking
            ), 409

        if any(int(row['is_dispatched']) for row in items):
            conn.rollback()
            return jsonify(
                success=False,
                error='Assembly already dispatched or partially marked'
            ), 409


        # NMTG_DEV09M1_DYNAMIC_CLUTCH_DISPATCH_V1
        # Clutch readiness is verified by the mandatory
        # FG dispatch gate below, before any dispatch write.

        # NMTG_FG_GATE_POST_V2
        # Validate before any physical dispatch database write.
        fg_blocking = [] if user33_override else fg_dispatch_blocking_reasons(cur, canonical_id)

        if fg_blocking and not user33_override:
            conn.rollback()
            return jsonify(
                success=False,
                error=(
                    'Actual dispatch blocked by FG Traceability: '
                    + '; '.join(fg_blocking[:5])
                ),
                blocking_reasons=fg_blocking
            ), 409

        cur.executemany("""
            INSERT INTO dispatch_planning_approvals
                (
                    job_card_item_id,
                    is_dispatched,
                    actual_dispatch_date,
                    dispatched_by,
                    dispatched_at
                )
            VALUES (%s, 1, %s, %s, NOW())
            ON DUPLICATE KEY UPDATE
                is_dispatched = 1,
                actual_dispatch_date = VALUES(actual_dispatch_date),
                dispatched_by = VALUES(dispatched_by),
                dispatched_at = NOW()
        """, [
            (row['id'], actual_date, author)
            for row in items
        ])

        # Keep the stock ledger and the physical dispatch audit in one transaction.
        from routes.dispatch_fg_gate import FG_DISPATCH_STOCK_ROUTES

        cur.execute("""
            SELECT department, qty_available FROM dispatch_fg_stage_qty
            WHERE job_card_item_id=%s AND qty_available>0
            ORDER BY id FOR UPDATE
        """, (canonical_id,))
        for stock in cur.fetchall():
            department = stock['department']
            if department not in FG_DISPATCH_STOCK_ROUTES:
                continue
            quantity = stock['qty_available']
            cur.execute("""
                UPDATE dispatch_fg_stage_qty
                SET qty_available=0, qty_moved_out=qty_moved_out+%s
                WHERE job_card_item_id=%s AND department=%s
            """, (quantity, canonical_id, department))
            cur.execute("""
                INSERT INTO dispatch_fg_qty_movements
                    (job_card_item_id, from_department, to_department, qty_moved,
                     movement_route, source_type, changed_by_user_id, changed_by, remarks)
                VALUES (%s, %s, 'Dispatch', %s, %s,
                        'FG_ACTUAL_DISPATCH', %s, %s, %s)
            """, (canonical_id, department, quantity,
                  FG_DISPATCH_STOCK_ROUTES[department], session.get('user_id'), author, str(actual_date)))

        # NMTG_ACTUAL_DISPATCH_AUDIT_V1
        # Write the FG audit event in the same transaction
        # as the physical dispatch update.
        from routes.dispatch_fg_traceability import _write_event

        _write_event(
            cur,
            canonical_id,
            group,
            "Actual Dispatch",
            "Dispatch",
            "Pending",
            "Actually Dispatched",
            author,
            ("Actual dispatch date: " + actual_date.isoformat() + ("; User ID 33 manual override; readiness gates bypassed" if user33_override else ""))
        )

        conn.commit()

        return jsonify(
            success=True,
            item_id=canonical_id,
            is_dispatched=True,
            actual_dispatch_date=actual_date.isoformat(),
            dispatched_by=author,
            affected_items=len(items)
        )

    except Exception:
        conn.rollback()
        raise

    finally:
        cur.close()
        conn.close()

# NMTG_DD_LINK_RESOLVER_V1
# Resolve a stale notification link using the current FG group data.
# Read-only: no approval, notification, or dispatch state changes.
@bp.get('/api/dispatch-planning/resolve-fg/<int:item_id>')
def resolve_dispatch_fg_link(item_id):
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        cur.execute("""
            SELECT
                jc.so_no,
                jc.work_order_no,
                jc.customer_name,
                jc.parent_code,
                jc.assembly_name
            FROM job_card_items ji
            JOIN job_cards jc
              ON jc.job_card_no = ji.job_card_no
            WHERE ji.id = %s
              AND COALESCE(ji.is_deleted, 0) = 0
            LIMIT 1
        """, (item_id,))

        fg = cur.fetchone()

        if not fg:
            return jsonify(
                success=False,
                error='FG item not found or inactive'
            ), 404

        cur.execute("""
            SELECT
                MIN(ji.id) AS item_id,
                MIN(ji.delivery_date) AS delivery_date,
                COUNT(*) AS total_items,
                SUM(
                    CASE
                        WHEN jc.final_status = 'Completed'
                          OR LOWER(
                              TRIM(COALESCE(ji.wip_status, ''))
                          ) = 'store'
                        THEN 1 ELSE 0
                    END
                ) AS completed_items,
                COUNT(DISTINCT ji.delivery_date) AS distinct_dates
            FROM job_cards jc
            JOIN job_card_items ji
              ON ji.job_card_no = jc.job_card_no
            WHERE jc.so_no <=> %s
              AND jc.work_order_no <=> %s
              AND jc.customer_name <=> %s
              AND jc.parent_code <=> %s
              AND jc.assembly_name <=> %s
              AND COALESCE(ji.is_deleted, 0) = 0
              AND NULLIF(TRIM(jc.so_no), '') IS NOT NULL
              AND NULLIF(TRIM(jc.work_order_no), '') IS NOT NULL
              AND NULLIF(TRIM(jc.assembly_name), '') IS NOT NULL
              AND jc.assembly_name NOT LIKE 'BOM No.:%'
              AND TRIM(jc.assembly_name) <> 'WItem Desc'
        """, (
            fg['so_no'],
            fg['work_order_no'],
            fg['customer_name'],
            fg['parent_code'],
            fg['assembly_name']
        ))

        current = cur.fetchone()

        if not current or not current['item_id']:
            return jsonify(
                success=False,
                error='Active FG group not found'
            ), 404

        dd = current['delivery_date']

        if not dd:
            return jsonify(
                success=False,
                error='Current delivery date is missing'
            ), 409

        status = (
            'Completed'
            if current['completed_items'] == current['total_items']
            else 'In Production'
        )

        return jsonify(
            success=True,
            item_id=current['item_id'],
            delivery_date=dd.isoformat(),
            production_status=status,
            date_conflict=current['distinct_dates'] > 1
        )

    finally:
        cur.close()
        conn.close()

# NMTG_DISPATCH_FG_QTY_PREVIEW_V3
# Planned FG capacity from linked SO/WO SFG Job Cards only.
# Unmatched BOM components and unmapped linked Job Cards produce warnings.
# Only linked Job Cards with verified Make/Nos. BOM ratios affect capacity.
# This endpoint is read-only and is NOT dispatch-ready FG stock.
@bp.get('/api/dispatch-planning/fg-qty-preview')
def fg_qty_preview():
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401

    so_no = (request.args.get('so_no') or '').strip()
    work_order_no = (request.args.get('work_order_no') or '').strip()
    fg_code = (request.args.get('fg_code') or '').strip()
    if not all((so_no, work_order_no, fg_code)):
        return jsonify(success=False, error='so_no, work_order_no, and fg_code are required'), 400
    if any(len(value) > 100 for value in (so_no, work_order_no, fg_code)):
        return jsonify(success=False, error='Identifier too long'), 400

    from collections import defaultdict
    from decimal import Decimal, InvalidOperation, ROUND_FLOOR

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(''' 
            SELECT bom_no, child_code, quantity
            FROM bom_links
            WHERE parent_code = %s
              AND make_buy = 'A'
              AND LOWER(TRIM(uom)) IN ('nos.', 'nos')
              AND COALESCE(is_alternate, 0) = 0
            ORDER BY bom_no, child_code, id
        ''', (fg_code,))
        bom_rows = cur.fetchall() or []
        bom_by_child = defaultdict(list)
        for row in bom_rows:
            child = str(row.get('child_code') or '').strip()
            if child:
                bom_by_child[child].append(row)

        cur.execute('''
            SELECT jc.child_code, jc.job_card_no, ji.id AS item_id, ji.so_qty
            FROM job_cards jc
            JOIN job_card_items ji ON ji.job_card_no = jc.job_card_no
            WHERE jc.so_no = %s
              AND jc.work_order_no = %s
              AND jc.parent_code = %s
              AND COALESCE(ji.is_deleted, 0) = 0
            ORDER BY jc.child_code, jc.job_card_no, ji.id
        ''', (so_no, work_order_no, fg_code))
        job_rows = cur.fetchall() or []
        jobs_by_child = defaultdict(list)
        for row in job_rows:
            child = str(row.get('child_code') or '').strip()
            if child:
                jobs_by_child[child].append(row)

        issues = []
        coverage_warnings = []
        components = []
        fg_candidates = []
        if not job_rows:
            issues.append('No active SFG Job Cards found for the supplied SO/WO/FG')
        if not bom_rows:
            issues.append('No Make/Nos. BOM component definitions found')
        if any(not str(row.get('child_code') or '').strip() for row in bom_rows):
            coverage_warnings.append('BOM contains blank component codes')

        unlinked_bom_codes = sorted(set(bom_by_child) - set(jobs_by_child))
        if unlinked_bom_codes:
            coverage_warnings.append(
                'BOM components without linked SO/WO Job Cards: ' +
                ', '.join(unlinked_bom_codes)
            )
        unmatched_job_codes = sorted(set(jobs_by_child) - set(bom_by_child))
        if unmatched_job_codes:
            coverage_warnings.append(
                'Linked Job Cards without a matching Make/Nos. BOM ratio (excluded from calculation): ' +
                ', '.join(unmatched_job_codes)
            )

        # Do not assume that records from different BOM numbers are revisions
        # of the same BOM. Block calculation if multiple ratios exist for a
        # linked SFG; missing, unlinked BOM rows remain coverage warnings.
        for child in sorted(set(bom_by_child) | set(jobs_by_child)):
            records = bom_by_child.get(child, [])
            linked_jobs = jobs_by_child.get(child, [])
            item = {
                'sfg_code': child,
                'bom_qty_per_fg': None,
                'planned_sfg_qty': None,
                'possible_fg_qty': None,
                'remaining_sfg_qty': None,
                'job_card_nos': sorted({str(r['job_card_no']) for r in linked_jobs}),
                'status': 'BOM_ONLY_NOT_LINKED' if not linked_jobs else 'VERIFICATION_REQUIRED',
            }
            if not linked_jobs:
                if len(records) == 1 and records[0].get('quantity') is not None:
                    item['bom_qty_per_fg'] = str(records[0]['quantity'])
                components.append(item)
                continue
            if not records:
                item['status'] = 'UNMAPPED_LINKED_JOB_CARD'
                # Unmapped SO/WO Job Cards do not reduce planned FG capacity.
                # They are explicitly reported so no missing mapping is hidden.
                if len(linked_jobs) == 1 and linked_jobs[0].get('so_qty') is not None:
                    item['planned_sfg_qty'] = str(linked_jobs[0]['so_qty'])
                components.append(item)
                continue
            if len(records) != 1:
                issues.append('Ambiguous BOM quantity for linked SFG ' + child)
                components.append(item)
                continue
            try:
                ratio = Decimal(str(records[0]['quantity']))
                if not ratio.is_finite() or ratio <= 0:
                    raise InvalidOperation
            except (InvalidOperation, TypeError, ValueError):
                issues.append('Invalid BOM quantity for linked SFG ' + child)
                components.append(item)
                continue
            item['bom_qty_per_fg'] = str(ratio)

            # Multiple active items could represent a duplicate, split order,
            # or genuine partial order. Do not sum until verified.
            if len(linked_jobs) != 1:
                issues.append('Multiple active Job Card item records for linked SFG ' + child)
                components.append(item)
                continue
            try:
                planned = Decimal(str(linked_jobs[0]['so_qty']))
                if not planned.is_finite() or planned < 0:
                    raise InvalidOperation
            except (InvalidOperation, TypeError, ValueError):
                issues.append('Invalid planned SFG quantity for linked SFG ' + child)
                components.append(item)
                continue
            capacity = int((planned / ratio).to_integral_value(rounding=ROUND_FLOOR))
            item['planned_sfg_qty'] = str(planned)
            item['possible_fg_qty'] = capacity
            item['status'] = 'OK'
            components.append(item)
            fg_candidates.append(capacity)

        linked_count = len(jobs_by_child)
        matched_count = len(set(jobs_by_child) & set(bom_by_child))
        if not fg_candidates:
            issues.append('No linked SFG has a verified Make/Nos. BOM ratio')
        if not issues and matched_count and len(fg_candidates) == matched_count:
            fg_qty = min(fg_candidates)
            for item in components:
                if item['status'] != 'OK':
                    continue
                ratio = Decimal(item['bom_qty_per_fg'])
                planned = Decimal(item['planned_sfg_qty'])
                item['remaining_sfg_qty'] = str(planned - fg_qty * ratio)
            validation_status = (
                'PROVISIONAL_WITH_COVERAGE_WARNINGS' if coverage_warnings else 'OK'
            )
        else:
            fg_qty = None
            validation_status = 'VERIFICATION_REQUIRED'

        bom_numbers = sorted({str(r.get('bom_no') or '').strip() for r in bom_rows})
        return jsonify(
            success=True,
            so_no=so_no,
            work_order_no=work_order_no,
            fg_code=fg_code,
            bom_no=bom_numbers[0] if len(bom_numbers) == 1 else None,
            validation_status=validation_status,
            calculated_fg_qty=fg_qty,
            quantity_type='PLANNED_FG_CAPACITY_NOT_DISPATCH_READY',
            linked_sfg_count=linked_count,
            calculated_sfg_count=matched_count,
            bom_coverage_complete=not bool(coverage_warnings),
            unmapped_linked_job_card_codes=unmatched_job_codes,
            missing_bom_job_card_codes=unlinked_bom_codes,
            issues=issues,
            coverage_warnings=coverage_warnings,
            components=components,
        )
    finally:
        cur.close()
        conn.close()

# NMTG_DISPATCH_PENDING_REQUIRED_V2


# NMTG_UPCOMING_DD_API_V1
def _dd_notification_category(assembly_name):
    name = " ".join(str(assembly_name or "").upper().split())

    if "HOLDBACK" in name or "HOLD BACK" in name:
        return "Holdback Device", 3

    if (
        "FREEWHEEL" in name
        or "FREE WHEEL" in name
        or "ONE WAY" in name
        or "ONE-WAY" in name
    ):
        return "Freewheel / One Way Clutch", 5

    if "LOCKING ASSEMBLY" in name or "LCOKING ASSEMBLY" in name:
        return "Locking Assembly", 4

    if "TENSIONER" in name and "NUT" in name:
        return "Tensioner Nut Model", 3

    return "Other Products", 2


# NMTG_OVERDUE_REVIEW_API_V1
@bp.get('/api/dispatch-planning/upcoming-deliveries')
def upcoming_delivery_notifications():
    if not _signed_in():
        return jsonify(success=False, error='Login required'), 401

    today = date.today()
    end_date = today + timedelta(days=5)

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT
                g.item_id,
                g.so_no,
                g.work_order_no,
                g.customer_name,
                g.parent_code,
                g.assembly_name,
                g.delivery_date,
                g.date_conflict,
                g.total_items,
                g.completed_items,
                g.dispatched_items,
                COALESCE(dp.ppc_status, 'Pending') AS ppc_status,
                COALESCE(dp.quality_status, 'Pending') AS quality_status,
                COALESCE(dp.dispatch_status, 'Pending') AS dispatch_status
            FROM (
                SELECT
                    MIN(ji.id) AS item_id,
                    jc.so_no,
                    jc.work_order_no,
                    jc.customer_name,
                    jc.parent_code,
                    jc.assembly_name,
                    MIN(ji.delivery_date) AS delivery_date,
                    CASE
                        WHEN COUNT(DISTINCT ji.delivery_date) > 1
                        THEN 1 ELSE 0
                    END AS date_conflict,
                    COUNT(*) AS total_items,
                    SUM(CASE WHEN COALESCE(dp_items.is_dispatched, 0) = 1 THEN 1 ELSE 0 END) AS dispatched_items,
                    SUM(
                        CASE
                            WHEN jc.final_status = 'Completed'
                              OR LOWER(TRIM(COALESCE(ji.wip_status, ''))) = 'store'
                            THEN 1 ELSE 0
                        END
                    ) AS completed_items
                FROM job_cards jc
                JOIN job_card_items ji
                  ON ji.job_card_no = jc.job_card_no
                LEFT JOIN dispatch_planning_approvals dp_items
                  ON dp_items.job_card_item_id = ji.id
                WHERE COALESCE(ji.is_deleted, 0) = 0
                  AND NULLIF(TRIM(jc.so_no), '') IS NOT NULL
                  AND NULLIF(TRIM(jc.work_order_no), '') IS NOT NULL
                  AND NULLIF(TRIM(jc.assembly_name), '') IS NOT NULL
                  AND jc.assembly_name NOT LIKE 'BOM No.:%'
                  AND TRIM(jc.assembly_name) <> 'WItem Desc'
                GROUP BY
                    jc.so_no,
                    jc.work_order_no,
                    jc.customer_name,
                    jc.parent_code,
                    jc.assembly_name
            ) g
            LEFT JOIN dispatch_planning_approvals dp
              ON dp.job_card_item_id = g.item_id
            WHERE g.delivery_date >= %s
              AND g.delivery_date <= %s
            ORDER BY
                g.delivery_date,
                g.so_no,
                g.work_order_no,
                g.assembly_name
        """, (today - timedelta(days=30), end_date))

        records = []
        date_conflicts = []
        historical_review = []

        for row in cursor.fetchall() or []:
            category, alert_days = _dd_notification_category(
                row.get('assembly_name')
            )

            dd = row.get('delivery_date')
            if not dd:
                continue

            if hasattr(dd, 'date') and not isinstance(dd, date):
                dd = dd.date()

            days_remaining = (dd - today).days

            # Close alerts only if every active FG item is dispatched.
            if (row['total_items'] > 0 and
                    row['dispatched_items'] == row['total_items']):
                continue

            if days_remaining > alert_days:
                continue

            item = {
                'notification_key': 'upcoming-dd:' + str(row['item_id']),
                'item_id': row['item_id'],
                'so_no': row['so_no'],
                'work_order_no': row['work_order_no'],
                'customer_name': row['customer_name'],
                'parent_code': row['parent_code'],
                'assembly_name': row['assembly_name'],
                'delivery_date': dd.isoformat(),
                'days_remaining': days_remaining,
                'category': category,
                'alert_days': alert_days,
                'date_conflict': bool(row['date_conflict']),
                'production_status': (
                    'Completed'
                    if row['completed_items'] == row['total_items']
                    else 'In Production'
                ),
                'ppc_status': row['ppc_status'],
                'quality_status': row['quality_status'],
                'dispatch_status': row['dispatch_status']
            }

            if days_remaining < 0:
                item['notification_type'] = 'historical_review'
                item['overdue_days'] = -days_remaining
                item['review_required'] = True
                item['dispatch_state'] = (
                    'PARTIAL_REVIEW_REQUIRED'
                    if row['dispatched_items'] > 0
                    else 'UNVERIFIED'
                )
                historical_review.append(item)
            elif item['date_conflict']:
                date_conflicts.append(item)
            else:
                records.append(item)

        # NMTG_DD_READ_STATE_GET_V1
        # Read status belongs to the logged-in JMS user.
        current_user_id = session.get('user_id')
        all_notifications = records + date_conflicts

        read_dates = {}
        keys = list({
            item['notification_key']
            for item in all_notifications
        })

        for offset in range(0, len(keys), 200):
            batch = keys[offset:offset + 200]
            placeholders = ', '.join(['%s'] * len(batch))

            cursor.execute(
                """
                SELECT notification_key, delivery_date
                FROM dispatch_notification_reads
                WHERE user_id = %s
                  AND notification_key IN (""" + placeholders + """)
                """,
                tuple([current_user_id] + batch)
            )

            for read_row in cursor.fetchall() or []:
                stored_date = read_row['delivery_date']
                read_dates[read_row['notification_key']] = (
                    stored_date.isoformat()
                    if hasattr(stored_date, 'isoformat')
                    else str(stored_date)
                )

        unread_count = 0

        for item in all_notifications:
            item['is_read'] = (
                read_dates.get(item['notification_key'])
                == item['delivery_date']
            )

            if not item['is_read']:
                unread_count += 1

        return jsonify(
            success=True,
            as_of=today.isoformat(),
            unread_count=unread_count,
            rules={
                'freewheel_one_way': 5,
                'locking_assembly': 4,
                'holdback_device': 3,
                'tensioner_nut': 3,
                'other_products': 2
            },
            count=len(records),
            records=records,
            date_conflict_count=len(date_conflicts),
            date_conflicts=date_conflicts,
            historical_review_count=len(historical_review),
            historical_review=historical_review,
            historical_review_unread_excluded=True,
            note='Read-only delivery alerts; no notification records created.'
        )

    except Exception:
        return jsonify(
            success=False,
            error='Could not load upcoming delivery notifications'
        ), 500

    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


# NMTG_DD_MARK_READ_POST_V1
# All writes below affect only dispatch_notification_reads.

def _dd_current_notification_records():
    # Reuse the existing server-side eligibility and DD rules.
    response = upcoming_delivery_notifications()

    if isinstance(response, tuple):
        response = response[0]

    payload = response.get_json(silent=True)

    if not payload or not payload.get('success'):
        raise RuntimeError('Unable to verify current notifications')

    return (
        (payload.get('records') or [])
        + (payload.get('date_conflicts') or [])
    )


def _dd_save_read_states(items, user_id):
    if not items:
        return 0

    values = [
        (
            user_id,
            item['notification_key'],
            item['delivery_date']
        )
        for item in items
    ]

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor()

        cursor.executemany("""
            INSERT INTO dispatch_notification_reads
                (user_id, notification_key, delivery_date, read_at)
            VALUES (%s, %s, %s, NOW())
            ON DUPLICATE KEY UPDATE
                delivery_date = VALUES(delivery_date),
                read_at = NOW()
        """, values)

        conn.commit()
        return len(values)

    except Exception:
        if conn:
            conn.rollback()
        raise

    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


@bp.post('/api/dispatch-planning/notifications/mark-read')
def dd_notification_mark_read():
    if not _signed_in():
        return jsonify(
            success=False,
            error='Login required'
        ), 401

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify(
            success=False,
            error='JSON request required'
        ), 400

    key = data.get('notification_key')

    if not isinstance(key, str) or not key.strip():
        return jsonify(
            success=False,
            error='Valid notification_key required'
        ), 400

    try:
        current = _dd_current_notification_records()

        matched = [
            item for item in current
            if item['notification_key'] == key
        ]

        if len(matched) != 1:
            return jsonify(
                success=False,
                error='Notification not currently eligible'
            ), 404

        _dd_save_read_states(
            matched,
            session['user_id']
        )

        return jsonify(
            success=True,
            notification_key=key,
            delivery_date=matched[0]['delivery_date'],
            is_read=True
        )

    except Exception:
        return jsonify(
            success=False,
            error='Unable to mark notification as read'
        ), 500


@bp.post('/api/dispatch-planning/notifications/mark-all-read')
def dd_notification_mark_all_read():
    if not _signed_in():
        return jsonify(
            success=False,
            error='Login required'
        ), 401

    try:
        current = _dd_current_notification_records()

        changed = _dd_save_read_states(
            current,
            session['user_id']
        )

        return jsonify(
            success=True,
            processed_count=changed
        )

    except Exception:
        return jsonify(
            success=False,
            error='Unable to mark notifications as read'
        ), 500
