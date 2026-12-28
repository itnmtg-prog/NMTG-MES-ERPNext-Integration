import json
import math
from datetime import date, datetime, timedelta
from decimal import Decimal

from flask import Blueprint, Response, request, session, render_template

from db import get_connection


oee_dashboard_bp = Blueprint(
    "oee_dashboard",
    __name__,
)

DEFAULT_SHIFT_MINUTES = 660.0
HIRING_RELIEF_FACTOR = 0.15


# ============================================================
# JSON / BASIC HELPERS
# ============================================================

def _jsonify(data, status=200):
    return Response(
        json.dumps(
            data,
            ensure_ascii=False,
            default=str,
        ),
        status=status,
        content_type="application/json; charset=utf-8",
    )


def _json_safe(value):
    if isinstance(value, Decimal):
        return float(value)

    if isinstance(value, dict):
        return {
            key: _json_safe(item)
            for key, item in value.items()
        }

    if isinstance(value, (list, tuple)):
        return [
            _json_safe(item)
            for item in value
        ]

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    return value


def _f(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _ratio(
    numerator,
    denominator,
):
    denominator = _f(
        denominator
    )

    if not denominator:
        return 0.0

    return (
        _f(numerator)
        / denominator
    )


def _process_key(value):
    return " ".join(
        str(value or "")
        .strip()
        .lower()
        .split()
    )


def _iso_date(
    value,
    label,
):
    value = str(
        value or ""
    ).strip()

    if not value:
        return None

    try:
        return datetime.strptime(
            value,
            "%Y-%m-%d",
        ).date()

    except ValueError as exc:
        raise ValueError(
            f"{label} must be YYYY-MM-DD."
        ) from exc


# ============================================================
# ACCESS
#
# ADMIN:
#   All CNC/VMC OEE
#
# SUPERVISOR:
#   Only assigned CNC/VMC processes
#
# OPERATOR:
#   Dashboard denied
# ============================================================

def _access_scope(cursor):

    role = (
        session.get("role")
        or ""
    ).strip().lower()

    user_id = session.get(
        "user_id"
    )

    if role not in (
        "admin",
        "supervisor",
        "plant_head",
    ):
        raise PermissionError(
            "OEE Dashboard access is available "
            "only to Admin, Plant Head and CNC/VMC supervisors."
        )

    if not user_id:
        raise PermissionError(
            "Logged-in user session is "
            "missing the user ID."
        )


    where = []
    params = []

    access = {
        "role": role,
        "user_id": user_id,
        "scope": "all_cnc_vmc",
        "processes": [],
    }


    # --------------------------------------------------------
    # SUPERVISOR PROCESS RESTRICTION
    # --------------------------------------------------------

    if role == "supervisor":

        cursor.execute(
            """
            SELECT process_name
            FROM supervisor_process_access
            WHERE user_id = %s
            ORDER BY process_name
            """,
            (user_id,),
        )


        processes = []


        for row in cursor.fetchall():

            key = _process_key(
                row.get(
                    "process_name"
                )
            )


            if (
                (key == "finish operation" or key.startswith(
                    "cnc machining"
                ))
                or
                key.startswith(
                    "vmc machining"
                )
            ):
                processes.append(
                    key
                )


        processes = sorted(
            set(processes)
        )


        if not processes:

            raise PermissionError(
                "OEE Dashboard access is available "
                "only to supervisors assigned to "
                "CNC/VMC machining processes."
            )


        placeholders = ", ".join(
            ["%s"] * len(
                processes
            )
        )


        where.append(
            "LOWER(TRIM(oe.process_name)) "
            f"IN ({placeholders})"
        )


        params.extend(
            processes
        )


        access[
            "scope"
        ] = (
            "assigned_cnc_vmc_processes"
        )

        access[
            "processes"
        ] = processes


    return (
        role,
        where,
        params,
        access,
    )


# ============================================================
# COMMON DASHBOARD FILTERS
# ============================================================

def _base_filters(cursor):

    (
        role,
        access_where,
        access_params,
        access,
    ) = _access_scope(
        cursor
    )


    where = [
        "oe.record_status = 'active'",
        "oe.machine_category IN ('CNC', 'VMC')",
    ]

    where.extend(
        access_where
    )

    params = list(
        access_params
    )


    # --------------------------------------------------------
    # TEST DATA PROTECTION
    #
    # Excel-validation records created during OEE testing
    # must not pollute the management dashboard.
    #
    # Admin can temporarily call:
    #
    # ?include_test=1
    #
    # during dashboard development if required.
    # --------------------------------------------------------

    include_test = (
        request.args.get(
            "include_test",
            "",
        ).strip()
        == "1"
    )


    if not (
        role == "admin"
        and include_test
    ):

        where.append(
            "COALESCE(oe.remarks, '') "
            "NOT LIKE 'EXCEL_TEST_%'"
        )


    # --------------------------------------------------------
    # MACHINE FILTER
    # --------------------------------------------------------

    machine_id = (
        request.args.get(
            "machine_id",
            "",
        ).strip()
    )


    if machine_id:

        try:
            machine_id = int(
                machine_id
            )

        except ValueError as exc:
            raise ValueError(
                "Invalid machine_id."
            ) from exc


        where.append(
            "oe.machine_id = %s"
        )

        params.append(
            machine_id
        )


    # --------------------------------------------------------
    # SHIFT FILTER
    # --------------------------------------------------------

    shift_name = (
        request.args.get(
            "shift_name",
            "",
        ).strip()
    )


    if shift_name:

        if shift_name not in (
            "1",
            "2",
        ):
            raise ValueError(
                "shift_name must be 1 or 2."
            )


        where.append(
            "TRIM(oe.shift_name) = %s"
        )

        params.append(
            shift_name
        )


    return (
        where,
        params,
        access,
        include_test,
    )


# ============================================================
# REPORT PERIOD
#
# Excel behaviour:
# Latest month based on MAX Date.
#
# API can later also receive:
#
# ?from_date=2026-08-01&to_date=2026-08-20
#
# Existing sidebar date filter can later map to both.
# ============================================================

def _report_period(
    cursor,
    base_where,
    base_params,
):

    from_date = _iso_date(
        request.args.get(
            "from_date"
        ),
        "From Date",
    )


    to_date = _iso_date(
        request.args.get(
            "to_date"
        ),
        "To Date",
    )


    # Single-date request
    if (
        from_date
        and not to_date
    ):
        to_date = from_date


    if (
        to_date
        and not from_date
    ):
        from_date = to_date


    if (
        from_date
        and to_date
    ):

        if from_date > to_date:

            raise ValueError(
                "From Date cannot be after To Date."
            )


        return (
            from_date,
            to_date,
            "requested",
        )


    # --------------------------------------------------------
    # Excel default:
    # Start = first day of latest month
    # End   = maximum available entry date
    # --------------------------------------------------------

    cursor.execute(
        f"""
        SELECT
            MAX(
                oe.entry_date
            ) AS max_date

        FROM oee_entries oe

        WHERE {
            " AND ".join(
                base_where
            )
        }
        """,
        tuple(
            base_params
        ),
    )


    max_date = (
        cursor.fetchone()
        or {}
    ).get(
        "max_date"
    )


    if not max_date:

        return (
            None,
            None,
            "latest_month",
        )


    if isinstance(
        max_date,
        datetime,
    ):
        max_date = (
            max_date.date()
        )


    return (
        max_date.replace(
            day=1
        ),
        max_date,
        "latest_month",
    )


# ============================================================
# LOSS AGGREGATION
#
# IMPORTANT:
# Total Dashboard Loss must sum A1-A27 ONCE.
#
# We do NOT use:
# oee_entries.total_loss_minutes
#
# because certain Excel machine profiles contain AR/PR
# overlap. The detailed loss table is the clean source.
# ============================================================

def _loss_cte():

    return """
        WITH loss_by_entry AS (

            SELECT
                oel.oee_entry_id,

                SUM(
                    COALESCE(
                        oel.loss_minutes,
                        0
                    )
                ) AS detailed_loss_minutes,

                SUM(
                    CASE
                        WHEN UPPER(
                            TRIM(
                                oel.loss_code_snapshot
                            )
                        ) = 'A1'

                        THEN COALESCE(
                            oel.loss_minutes,
                            0
                        )

                        ELSE 0
                    END
                ) AS explicit_no_operator_minutes

            FROM oee_entry_losses oel

            GROUP BY
                oel.oee_entry_id
        )
    """


# ============================================================
# ADJUSTED NO-OPERATOR LOSS
#
# Excel methodology:
#
# Explicit A1
# OR
# Planned - Run when operator = NO OPERATOR
#
# capped at Planned Minutes.
# ============================================================

def _adjusted_no_operator_sql():

    return """
        LEAST(

            COALESCE(
                oe.planned_minutes,
                0
            ),

            GREATEST(

                COALESCE(
                    loss_by_entry.explicit_no_operator_minutes,
                    0
                ),

                CASE

                    WHEN LOWER(
                        REPLACE(
                            TRIM(
                                COALESCE(
                                    oe.operator_name,
                                    ''
                                )
                            ),
                            '-',
                            ' '
                        )
                    )
                    IN (
                        'no operator',
                        'operator absent'
                    )

                    THEN GREATEST(

                        COALESCE(
                            oe.planned_minutes,
                            0
                        )
                        -
                        COALESCE(
                            oe.run_minutes,
                            0
                        ),

                        0
                    )

                    ELSE 0

                END
            )
        )
    """


# ============================================================
# EXCEL OVERVIEW FORMULAS
#
# Availability:
#   Run Minutes / Planned Minutes
#
# Plan Achievement:
#   Actual Qty / Target Qty
#
# Performance Used:
#   MIN(MAX(Plan Achievement,0),1)
#
# Quality:
#   Good Qty / Actual Qty
#
# OEE:
#   Availability x Performance Used x Quality
# ============================================================

def _metric_block(
    planned_minutes=0,
    run_minutes=0,
    target_qty=0,
    actual_qty=0,
    good_qty=0,
    rejected_qty=0,
    rework_qty=0,
    detailed_loss_minutes=0,
    no_operator_minutes=0,
):

    planned_minutes = _f(
        planned_minutes
    )

    run_minutes = _f(
        run_minutes
    )

    target_qty = _f(
        target_qty
    )

    actual_qty = _f(
        actual_qty
    )

    good_qty = _f(
        good_qty
    )

    rejected_qty = _f(
        rejected_qty
    )

    rework_qty = _f(
        rework_qty
    )

    detailed_loss_minutes = _f(
        detailed_loss_minutes
    )

    no_operator_minutes = _f(
        no_operator_minutes
    )


    availability = _ratio(
        run_minutes,
        planned_minutes,
    )


    plan_achievement = _ratio(
        actual_qty,
        target_qty,
    )


    performance_used = min(
        max(
            plan_achievement,
            0.0,
        ),
        1.0,
    )


    quality = _ratio(
        good_qty,
        actual_qty,
    )


    oee = (
        availability
        *
        performance_used
        *
        quality
    )


    return {

        "planned_minutes":
            planned_minutes,

        "run_minutes":
            run_minutes,

        "target_qty":
            target_qty,

        "actual_qty":
            actual_qty,

        "good_qty":
            good_qty,

        "rejected_qty":
            rejected_qty,

        "rework_qty":
            rework_qty,

        "detailed_loss_minutes":
            detailed_loss_minutes,

        "total_loss_hours":
            detailed_loss_minutes
            / 60.0,

        "no_operator_minutes":
            no_operator_minutes,

        "no_operator_hours":
            no_operator_minutes
            / 60.0,

        "availability":
            availability,

        "plan_achievement":
            plan_achievement,

        "performance_used":
            performance_used,

        "quality":
            quality,

        "oee":
            oee,

        "production_gap":
            actual_qty
            -
            target_qty,
    }


# ============================================================
# OVERALL KPI CARDS
# ============================================================

def _overall(
    cursor,
    where_sql,
    params,
):

    no_operator_sql = (
        _adjusted_no_operator_sql()
    )


    cursor.execute(

        _loss_cte()

        +

        f"""
        SELECT

            COUNT(*) AS entry_count,

            COALESCE(
                SUM(
                    oe.planned_minutes
                ),
                0
            ) AS planned_minutes,

            COALESCE(
                SUM(
                    oe.run_minutes
                ),
                0
            ) AS run_minutes,

            COALESCE(
                SUM(
                    oe.target_qty
                ),
                0
            ) AS target_qty,

            COALESCE(
                SUM(
                    oe.total_qty
                ),
                0
            ) AS actual_qty,

            COALESCE(
                SUM(
                    oe.ok_qty
                ),
                0
            ) AS good_qty,

            COALESCE(
                SUM(
                    oe.rejected_qty
                ),
                0
            ) AS rejected_qty,

            COALESCE(
                SUM(
                    oe.hold_qty
                ),
                0
            ) AS rework_qty,

            COALESCE(
                SUM(
                    COALESCE(
                        loss_by_entry.detailed_loss_minutes,
                        0
                    )
                ),
                0
            ) AS detailed_loss_minutes,

            COALESCE(
                SUM(
                    {no_operator_sql}
                ),
                0
            ) AS no_operator_minutes

        FROM oee_entries oe

        LEFT JOIN loss_by_entry
          ON loss_by_entry.oee_entry_id
             =
             oe.id

        WHERE {where_sql}
        """,

        tuple(
            params
        ),
    )


    row = (
        cursor.fetchone()
        or {}
    )


    result = _metric_block(

        planned_minutes=
            row.get(
                "planned_minutes"
            ),

        run_minutes=
            row.get(
                "run_minutes"
            ),

        target_qty=
            row.get(
                "target_qty"
            ),

        actual_qty=
            row.get(
                "actual_qty"
            ),

        good_qty=
            row.get(
                "good_qty"
            ),

        rejected_qty=
            row.get(
                "rejected_qty"
            ),

        rework_qty=
            row.get(
                "rework_qty"
            ),

        detailed_loss_minutes=
            row.get(
                "detailed_loss_minutes"
            ),

        no_operator_minutes=
            row.get(
                "no_operator_minutes"
            ),
    )


    result[
        "entry_count"
    ] = int(
        row.get(
            "entry_count"
        )
        or 0
    )


    return result


# ============================================================
# MACHINE + DATE + SHIFT AGGREGATION
#
# Used for:
#
# - Day/Night shift summary
# - active days
# - active machines
# - full no-operator offs
# - manpower
# - daily trend
# ============================================================

def _machine_shift_rows(
    cursor,
    where_sql,
    params,
):

    no_operator_sql = (
        _adjusted_no_operator_sql()
    )


    cursor.execute(

        _loss_cte()

        +

        f"""
        SELECT

            oe.entry_date,

            TRIM(
                COALESCE(
                    oe.shift_name,
                    ''
                )
            ) AS shift_name,

            oe.machine_id,

            MAX(
                oe.machine_no
            ) AS machine_no,

            MAX(
                oe.machine_name
            ) AS machine_name,

            COALESCE(
                SUM(
                    oe.planned_minutes
                ),
                0
            ) AS planned_minutes,

            COALESCE(
                SUM(
                    oe.run_minutes
                ),
                0
            ) AS run_minutes,

            COALESCE(
                SUM(
                    oe.target_qty
                ),
                0
            ) AS target_qty,

            COALESCE(
                SUM(
                    oe.total_qty
                ),
                0
            ) AS actual_qty,

            COALESCE(
                SUM(
                    oe.ok_qty
                ),
                0
            ) AS good_qty,

            COALESCE(
                SUM(
                    oe.rejected_qty
                ),
                0
            ) AS rejected_qty,

            COALESCE(
                SUM(
                    oe.hold_qty
                ),
                0
            ) AS rework_qty,

            COALESCE(
                SUM(
                    {no_operator_sql}
                ),
                0
            ) AS no_operator_minutes

        FROM oee_entries oe

        LEFT JOIN loss_by_entry
          ON loss_by_entry.oee_entry_id
             =
             oe.id

        WHERE {where_sql}

        GROUP BY

            oe.entry_date,

            TRIM(
                COALESCE(
                    oe.shift_name,
                    ''
                )
            ),

            oe.machine_id

        ORDER BY

            oe.entry_date,

            shift_name,

            oe.machine_id
        """,

        tuple(
            params
        ),
    )


    return cursor.fetchall()


# ============================================================
# PERIOD DATE LIST
# ============================================================

def _dates(
    from_date,
    to_date,
):

    if (
        not from_date
        or not to_date
    ):
        return []


    days = (
        to_date
        -
        from_date
    ).days + 1


    return [

        from_date
        +
        timedelta(
            days=index
        )

        for index
        in range(
            days
        )
    ]


# ============================================================
# DAY / NIGHT SHIFT SUMMARY
# ============================================================

def _shift_summary(
    rows,
    from_date,
    to_date,
):

    report_dates = _dates(
        from_date,
        to_date,
    )


    output = []


    for shift in (
        "1",
        "2",
    ):


        items = [

            row

            for row
            in rows

            if str(
                row.get(
                    "shift_name"
                )
                or ""
            ).strip()
            ==
            shift
        ]


        planned = sum(
            _f(
                row.get(
                    "planned_minutes"
                )
            )
            for row in items
        )


        run = sum(
            _f(
                row.get(
                    "run_minutes"
                )
            )
            for row in items
        )


        target = sum(
            _f(
                row.get(
                    "target_qty"
                )
            )
            for row in items
        )


        actual = sum(
            _f(
                row.get(
                    "actual_qty"
                )
            )
            for row in items
        )


        good = sum(
            _f(
                row.get(
                    "good_qty"
                )
            )
            for row in items
        )


        no_operator = sum(
            _f(
                row.get(
                    "no_operator_minutes"
                )
            )
            for row in items
        )


        planned_dates = {

            row[
                "entry_date"
            ]

            for row
            in items

            if _f(
                row.get(
                    "planned_minutes"
                )
            ) > 0
        }


        active_dates = {

            row[
                "entry_date"
            ]

            for row
            in items

            if _f(
                row.get(
                    "run_minutes"
                )
            ) > 0
        }


        active_machines = {

            row[
                "machine_id"
            ]

            for row
            in items

            if _f(
                row.get(
                    "run_minutes"
                )
            ) > 0
        }


        # ----------------------------------------------------
        # Excel:
        #
        # Full No-Operator Off =
        #
        # Machine/date/shift Run = 0
        # and No-Operator >=95% Planned
        # ----------------------------------------------------

        full_no_operator_offs = sum(

            1

            for row
            in items

            if (

                _f(
                    row.get(
                        "planned_minutes"
                    )
                ) > 0

                and

                _f(
                    row.get(
                        "run_minutes"
                    )
                ) == 0

                and

                _f(
                    row.get(
                        "no_operator_minutes"
                    )
                )
                >=
                (
                    0.95

                    *

                    _f(
                        row.get(
                            "planned_minutes"
                        )
                    )
                )
            )
        )


        availability = _ratio(
            run,
            planned,
        )


        plan_achievement = _ratio(
            actual,
            target,
        )


        performance_used = min(
            max(
                plan_achievement,
                0.0,
            ),
            1.0,
        )


        quality = _ratio(
            good,
            actual,
        )


        oee = (
            availability
            *
            performance_used
            *
            quality
        )


        # ====================================================
        # MANPOWER GAP
        #
        # Excel:
        # Operator Gap =
        # No-Operator Minutes / 660
        # ====================================================

        daily_gap = []


        for current_date in report_dates:

            no_operator_day = sum(

                _f(
                    row.get(
                        "no_operator_minutes"
                    )
                )

                for row
                in items

                if row.get(
                    "entry_date"
                )
                ==
                current_date
            )


            daily_gap.append(
                no_operator_day
                /
                DEFAULT_SHIFT_MINUTES
            )


        impacted = [

            value

            for value
            in daily_gap

            if value > 0
        ]


        average_gap = (

            sum(
                daily_gap
            )
            /
            len(
                report_dates
            )

            if report_dates

            else 0.0
        )


        baseline_relief = math.ceil(

            average_gap

            *

            (
                1.0
                +
                HIRING_RELIEF_FACTOR
            )
        )


        sorted_gap = sorted(
            daily_gap,
            reverse=True,
        )


        # ----------------------------------------------------
        # Exact CURRENT workbook formula:
        #
        # 0 impacted days -> 0
        # 1 impacted day  -> MAX
        # >1 impacted     -> second largest
        #
        # H277/H278 then ROUNDUP this value.
        # ----------------------------------------------------

        if not impacted:

            percentile_gap = 0.0


        elif len(
            impacted
        ) == 1:

            percentile_gap = (

                sorted_gap[0]

                if sorted_gap

                else 0.0
            )


        else:

            percentile_gap = (

                sorted_gap[1]

                if len(
                    sorted_gap
                ) > 1

                else 0.0
            )


        output.append({

            "shift_name":
                shift,

            "shift_label":
                (
                    "DAY SHIFT (1)"
                    if shift == "1"
                    else
                    "NIGHT SHIFT (2)"
                ),

            "planned_days":
                len(
                    planned_dates
                ),

            "active_days":
                len(
                    active_dates
                ),

            "active_machines":
                len(
                    active_machines
                ),

            "planned_hours":
                planned
                / 60.0,

            "running_hours":
                run
                / 60.0,

            "no_operator_hours":
                no_operator
                / 60.0,

            "full_no_operator_offs":
                full_no_operator_offs,

            "target_qty":
                target,

            "actual_qty":
                actual,

            "availability":
                availability,

            "plan_achievement":
                plan_achievement,

            "quality":
                quality,

            "oee":
                oee,

            "manpower": {

                "analysed_days":
                    len(
                        report_dates
                    ),

                "impacted_days":
                    len(
                        impacted
                    ),

                "average_daily_gap":
                    average_gap,

                "baseline_plus_15pct_relief":
                    baseline_relief,

                "percentile_gap":
                    percentile_gap,

                "recommended_hires":
                    math.ceil(
                        percentile_gap
                    ),

                "peak_daily_gap":
                    math.ceil(
                        max(
                            daily_gap,
                            default=0.0,
                        )
                    ),
            },
        })


    return output


# ============================================================
# DAILY OEE vs PLAN ACHIEVEMENT CHART DATA
# ============================================================

def _daily_trend(
    rows,
    from_date,
    to_date,
):

    result = []


    for current_date in _dates(
        from_date,
        to_date,
    ):


        items = [

            row

            for row
            in rows

            if row.get(
                "entry_date"
            )
            ==
            current_date
        ]


        planned = sum(
            _f(
                row.get(
                    "planned_minutes"
                )
            )
            for row in items
        )


        run = sum(
            _f(
                row.get(
                    "run_minutes"
                )
            )
            for row in items
        )


        target = sum(
            _f(
                row.get(
                    "target_qty"
                )
            )
            for row in items
        )


        actual = sum(
            _f(
                row.get(
                    "actual_qty"
                )
            )
            for row in items
        )


        good = sum(
            _f(
                row.get(
                    "good_qty"
                )
            )
            for row in items
        )


        availability = _ratio(
            run,
            planned,
        )


        plan_achievement = _ratio(
            actual,
            target,
        )


        performance_used = min(
            max(
                plan_achievement,
                0.0,
            ),
            1.0,
        )


        quality = _ratio(
            good,
            actual,
        )


        result.append({

            "date":
                current_date,

            "target_qty":
                target,

            "actual_qty":
                actual,

            "production_gap":
                actual
                -
                target,

            "availability":
                availability,

            "plan_achievement":
                plan_achievement,

            "quality":
                quality,

            "oee":
                availability
                *
                performance_used
                *
                quality,
        })


    return result


# ============================================================
# API
#
# GET /api/oee-dashboard/overview
#
# Optional:
#
# ?from_date=2026-08-01
# &to_date=2026-08-20
# &machine_id=17
# &shift_name=1
#
# Admin testing only:
#
# &include_test=1
# ============================================================

@oee_dashboard_bp.route(
    "/api/oee-dashboard/overview",
    methods=["GET"],
)
def oee_dashboard_overview():

    conn = None
    cursor = None


    try:

        conn = get_connection()


        conn.set_charset_collation(
            charset="utf8mb4",
            collation="utf8mb4_unicode_ci",
        )


        cursor = conn.cursor(
            dictionary=True
        )


        (
            base_where,
            base_params,
            access,
            include_test,
        ) = _base_filters(
            cursor
        )


        (
            from_date,
            to_date,
            period_mode,
        ) = _report_period(
            cursor,
            base_where,
            base_params,
        )


        # ----------------------------------------------------
        # NO DATA
        # ----------------------------------------------------

        if (
            not from_date
            or not to_date
        ):

            return _jsonify(
                _json_safe({

                    "success": True,

                    "access":
                        access,

                    "report_period": {

                        "from_date":
                            None,

                        "to_date":
                            None,

                        "mode":
                            period_mode,
                    },

                    "overview": {

                        **_metric_block(),

                        "entry_count":
                            0,

                        "recommended_hiring":
                            0,
                    },

                    "shift_summary":
                        [],

                    "daily_trend":
                        [],

                    "filters": {

                        "include_test":
                            include_test,
                    },
                })
            )


        # ----------------------------------------------------
        # APPLY PERIOD
        # ----------------------------------------------------

        where = list(
            base_where
        )


        params = list(
            base_params
        )


        where.extend([
            "oe.entry_date >= %s",
            "oe.entry_date <= %s",
        ])


        params.extend([
            from_date,
            to_date,
        ])


        where_sql = " AND ".join(
            where
        )


        # ----------------------------------------------------
        # OVERVIEW KPI CARDS
        # ----------------------------------------------------

        overview = _overall(
            cursor,
            where_sql,
            params,
        )


        # ----------------------------------------------------
        # DAY / NIGHT + DAILY DATA
        # ----------------------------------------------------

        machine_shift_rows = (
            _machine_shift_rows(
                cursor,
                where_sql,
                params,
            )
        )


        shift_summary = (
            _shift_summary(
                machine_shift_rows,
                from_date,
                to_date,
            )
        )


        daily_trend = (
            _daily_trend(
                machine_shift_rows,
                from_date,
                to_date,
            )
        )


        # ----------------------------------------------------
        # OVERALL RECOMMENDED HIRING
        # Excel B24 = Day Hires + Night Hires
        # ----------------------------------------------------

        overview[
            "recommended_hiring"
        ] = sum(

            int(
                shift.get(
                    "manpower",
                    {}
                ).get(
                    "recommended_hires",
                    0
                )
                or 0
            )

            for shift
            in shift_summary
        )


        # ----------------------------------------------------
        # PERIOD LABEL
        # ----------------------------------------------------

        if (
            from_date.year
            ==
            to_date.year

            and

            from_date.month
            ==
            to_date.month
        ):

            period_label = (
                from_date.strftime(
                    "%B %Y"
                )
            )

        else:

            period_label = (
                f"{from_date.isoformat()} "
                f"to "
                f"{to_date.isoformat()}"
            )


        # ----------------------------------------------------
        # RESPONSE
        # ----------------------------------------------------

        return _jsonify(
            _json_safe({

                "success": True,

                "access":
                    access,

                "report_period": {

                    "from_date":
                        from_date,

                    "to_date":
                        to_date,

                    "mode":
                        period_mode,

                    "label":
                        period_label,
                },

                "overview":
                    overview,

                "shift_summary":
                    shift_summary,

                "daily_trend":
                    daily_trend,

                "filters": {

                    "machine_id":
                        request.args.get(
                            "machine_id",
                            "",
                        ).strip()
                        or None,

                    "shift_name":
                        request.args.get(
                            "shift_name",
                            "",
                        ).strip()
                        or None,

                    "include_test":
                        include_test,
                },

                "excel_reference": {

                    "sheet":
                        "OEE Dashboard",

                    "availability":
                        (
                            "Run Minutes / "
                            "Planned Minutes"
                        ),

                    "plan_achievement":
                        (
                            "Actual Qty / "
                            "Target Qty"
                        ),

                    "performance_used":
                        (
                            "Plan Achievement "
                            "capped at 100%"
                        ),

                    "quality":
                        (
                            "Good Qty / "
                            "Actual Qty"
                        ),

                    "oee":
                        (
                            "Availability x "
                            "Performance Used x "
                            "Quality"
                        ),

                    "full_no_operator_off":
                        (
                            "Machine/date/shift "
                            "Run = 0 and adjusted "
                            "No-Operator >= 95% "
                            "of Planned"
                        ),
                },

                "notes": [

                    (
                        "Dashboard is read-only. "
                        "It does not call or modify "
                        "OEE calculation or "
                        "persistence code."
                    ),

                    (
                        "EXCEL_TEST_ validation "
                        "records are excluded from "
                        "management results by default."
                    ),

                    (
                        "The current Excel H277/H278 "
                        "Recommended Hires formula uses "
                        "the percentile-gap result. "
                        "The workbook methodology sheet "
                        "also mentions baseline +15% "
                        "relief; both values are returned "
                        "per shift without silently "
                        "changing the Excel logic."
                    ),
                ],
            })
        )


    except PermissionError as exc:

        return _jsonify(
            {
                "success": False,
                "error": str(exc),
            },
            403,
        )


    except ValueError as exc:

        return _jsonify(
            {
                "success": False,
                "error": str(exc),
            },
            400,
        )


    except Exception as exc:

        return _jsonify(
            {
                "success": False,
                "error": str(exc),
            },
            500,
        )


    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()



# ============================================================
# OEE_DASHBOARD_PAGE_V1
# Standalone dashboard page.
# Does not depend on base.html or existing JMS UI files.
# ============================================================

@oee_dashboard_bp.route(
    "/oee-dashboard",
    methods=["GET"],
)
def oee_dashboard_page():

    role = (
        session.get("role")
        or ""
    ).strip().lower()

    user_id = session.get(
        "user_id"
    )


    if (
        role not in (
            "admin",
            "supervisor",
        "plant_head",
        )
        or not user_id
    ):
        return Response(
            "OEE Dashboard access denied.",
            status=403,
            content_type="text/plain; charset=utf-8",
        )


    # Supervisor must have at least one
    # CNC/VMC machining process assignment.
    if role == "supervisor":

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
                        (LOWER(TRIM(process_name))
                            LIKE 'cnc machining%%' OR LOWER(TRIM(process_name)) = 'finish operation')

                        OR

                        LOWER(TRIM(process_name))
                            LIKE 'vmc machining%%'
                  )

                LIMIT 1
                """,
                (user_id,),
            )


            if cursor.fetchone() is None:

                return Response(
                    (
                        "OEE Dashboard access is "
                        "available only to CNC/VMC "
                        "supervisors."
                    ),
                    status=403,
                    content_type=(
                        "text/plain; charset=utf-8"
                    ),
                )

        finally:

            if cursor:
                cursor.close()

            if conn:
                conn.close()


    return render_template(
        "oee_dashboard.html",
    )



# ============================================================
# OEE_DASHBOARD_REMAINING_CHARTS_V1
# ============================================================


def _dashboard_period_where(cursor):

    (
        base_where,
        base_params,
        access,
        include_test,
    ) = _base_filters(cursor)


    (
        from_date,
        to_date,
        period_mode,
    ) = _report_period(
        cursor,
        base_where,
        base_params,
    )


    if (
        not from_date
        or not to_date
    ):
        return (
            None,
            None,
            None,
            [],
            access,
            period_mode,
        )


    where = list(
        base_where
    )

    params = list(
        base_params
    )


    where.extend([
        "oe.entry_date >= %s",
        "oe.entry_date <= %s",
    ])


    params.extend([
        from_date,
        to_date,
    ])


    return (
        from_date,
        to_date,
        " AND ".join(where),
        params,
        access,
        period_mode,
    )



# ============================================================
# COMPLETE LOSS ANALYSIS
# ============================================================

@oee_dashboard_bp.route(
    "/api/oee-dashboard/losses",
    methods=["GET"],
)
def oee_dashboard_losses():

    conn = None
    cursor = None


    try:

        conn = get_connection()

        conn.set_charset_collation(
            charset="utf8mb4",
            collation="utf8mb4_unicode_ci",
        )

        cursor = conn.cursor(
            dictionary=True
        )


        (
            from_date,
            to_date,
            where_sql,
            params,
            access,
            period_mode,
        ) = _dashboard_period_where(
            cursor
        )


        # ----------------------------------------------------
        # LOSS MASTER
        # Always return A1-A27 even when a loss is zero.
        # ----------------------------------------------------

        cursor.execute(
            """
            SELECT
                loss_code,
                loss_name,
                loss_category,
                display_order

            FROM oee_loss_types

            WHERE is_active = 1

            ORDER BY display_order
            """
        )


        master_rows = (
            cursor.fetchall()
        )


        losses = {}


        for row in master_rows:

            code = str(
                row.get(
                    "loss_code"
                )
                or ""
            ).strip().upper()


            losses[code] = {

                "loss_code":
                    code,

                "loss_name":
                    row.get(
                        "loss_name"
                    )
                    or code,

                "classification":
                    row.get(
                        "loss_category"
                    )
                    or "",

                "display_order":
                    int(
                        row.get(
                            "display_order"
                        )
                        or 0
                    ),

                "loss_minutes":
                    0.0,

                "events":
                    0,

                "machine_totals":
                    {},

                "shift_totals":
                    {},

                "categories":
                    set(),

            }


        if (
            not from_date
            or not to_date
        ):

            output = []


            for item in losses.values():

                output.append({

                    "loss_code":
                        item["loss_code"],

                    "loss_name":
                        item["loss_name"],

                    "classification":
                        item["classification"],

                    "display_order":
                        item["display_order"],

                    "loss_minutes":
                        0,

                    "loss_hours":
                        0,

                    "events":
                        0,

                    "machines_affected":
                        0,

                    "top_machine":
                        None,

                    "top_shift":
                        None,

                    "share_of_total":
                        0,

                })


            return _jsonify(
                _json_safe({

                    "success": True,

                    "access":
                        access,

                    "report_period": {
                        "from_date": None,
                        "to_date": None,
                        "mode": period_mode,
                    },

                    "summary": {
                        "total_loss_minutes": 0,
                        "total_loss_hours": 0,
                        "top_loss": None,
                    },

                    "data":
                        output,
                })
            )


        # ----------------------------------------------------
        # Loss details by Code + Machine + Shift
        # ----------------------------------------------------

        cursor.execute(
            f"""
            SELECT

                UPPER(
                    TRIM(
                        oel.loss_code_snapshot
                    )
                ) AS loss_code,

                MAX(
                    oel.loss_name_snapshot
                ) AS loss_name,

                MAX(
                    oel.loss_category_snapshot
                ) AS loss_category,

                oe.machine_id,

                MAX(
                    oe.machine_no
                ) AS machine_no,

                MAX(
                    oe.machine_name
                ) AS machine_name,

                TRIM(
                    COALESCE(
                        oe.shift_name,
                        ''
                    )
                ) AS shift_name,

                COALESCE(
                    SUM(
                        oel.loss_minutes
                    ),
                    0
                ) AS loss_minutes,

                SUM(
                    CASE
                        WHEN COALESCE(
                            oel.loss_minutes,
                            0
                        ) > 0
                        THEN 1
                        ELSE 0
                    END
                ) AS event_count

            FROM oee_entries oe

            JOIN oee_entry_losses oel
              ON oel.oee_entry_id = oe.id

            WHERE {where_sql}

            GROUP BY

                UPPER(
                    TRIM(
                        oel.loss_code_snapshot
                    )
                ),

                oe.machine_id,

                TRIM(
                    COALESCE(
                        oe.shift_name,
                        ''
                    )
                )

            ORDER BY
                loss_code,
                oe.machine_id,
                shift_name
            """,

            tuple(
                params
            ),
        )


        detail_rows = (
            cursor.fetchall()
        )


        for row in detail_rows:

            code = str(
                row.get(
                    "loss_code"
                )
                or ""
            ).strip().upper()


            if code not in losses:

                losses[code] = {

                    "loss_code":
                        code,

                    "loss_name":
                        row.get(
                            "loss_name"
                        )
                        or code,

                    "classification":
                        "",

                    "display_order":
                        999,

                    "loss_minutes":
                        0.0,

                    "events":
                        0,

                    "machine_totals":
                        {},

                    "shift_totals":
                        {},

                    "categories":
                        set(),

                }


            item = losses[
                code
            ]


            minutes = _f(
                row.get(
                    "loss_minutes"
                )
            )


            item[
                "loss_minutes"
            ] += minutes


            item[
                "events"
            ] += int(
                row.get(
                    "event_count"
                )
                or 0
            )


            category = str(
                row.get(
                    "loss_category"
                )
                or ""
            ).strip().upper()


            if category:

                item[
                    "categories"
                ].add(
                    category
                )


            if minutes > 0:

                machine_no = str(
                    row.get(
                        "machine_no"
                    )
                    or ""
                ).strip()


                machine_name = str(
                    row.get(
                        "machine_name"
                    )
                    or ""
                ).strip()


                machine_label = (
                    machine_no
                    +
                    (
                        f" - {machine_name}"
                        if machine_name
                        else ""
                    )
                )


                item[
                    "machine_totals"
                ][machine_label] = (

                    item[
                        "machine_totals"
                    ].get(
                        machine_label,
                        0.0
                    )

                    +

                    minutes
                )


                shift = str(
                    row.get(
                        "shift_name"
                    )
                    or ""
                ).strip()


                if shift:

                    item[
                        "shift_totals"
                    ][shift] = (

                        item[
                            "shift_totals"
                        ].get(
                            shift,
                            0.0
                        )

                        +

                        minutes
                    )


        total_loss_minutes = sum(

            item[
                "loss_minutes"
            ]

            for item
            in losses.values()
        )


        output = []


        for item in sorted(
            losses.values(),
            key=lambda x: (
                x[
                    "display_order"
                ],
                x[
                    "loss_code"
                ],
            ),
        ):


            categories = (
                item[
                    "categories"
                ]
            )


            if len(categories) == 1:

                classification = (
                    next(
                        iter(
                            categories
                        )
                    )
                )


            elif len(categories) > 1:

                classification = (
                    "AR / PR"
                )


            else:

                classification = (
                    item[
                        "classification"
                    ]
                )


            top_machine = None


            if item[
                "machine_totals"
            ]:

                top_machine = max(

                    item[
                        "machine_totals"
                    ].items(),

                    key=lambda pair:
                        pair[1],

                )[0]


            top_shift = None


            if item[
                "shift_totals"
            ]:

                top_shift = max(

                    item[
                        "shift_totals"
                    ].items(),

                    key=lambda pair:
                        pair[1],

                )[0]


            output.append({

                "loss_code":
                    item[
                        "loss_code"
                    ],

                "loss_name":
                    item[
                        "loss_name"
                    ],

                "classification":
                    classification,

                "display_order":
                    item[
                        "display_order"
                    ],

                "loss_minutes":
                    item[
                        "loss_minutes"
                    ],

                "loss_hours":
                    item[
                        "loss_minutes"
                    ]
                    / 60.0,

                "events":
                    item[
                        "events"
                    ],

                "machines_affected":
                    len(
                        item[
                            "machine_totals"
                        ]
                    ),

                "top_machine":
                    top_machine,

                "top_shift":
                    top_shift,

                "share_of_total":
                    (
                        item[
                            "loss_minutes"
                        ]
                        /
                        total_loss_minutes

                        if total_loss_minutes
                        else 0.0
                    ),

            })


        top_loss = None


        if output:

            top_item = max(

                output,

                key=lambda item:
                    item[
                        "loss_minutes"
                    ],
            )


            if (
                top_item[
                    "loss_minutes"
                ]
                > 0
            ):

                top_loss = {

                    "loss_code":
                        top_item[
                            "loss_code"
                        ],

                    "loss_name":
                        top_item[
                            "loss_name"
                        ],

                    "loss_hours":
                        top_item[
                            "loss_hours"
                        ],

                }


        return _jsonify(
            _json_safe({

                "success": True,

                "access":
                    access,

                "report_period": {
                    "from_date":
                        from_date,
                    "to_date":
                        to_date,
                    "mode":
                        period_mode,
                },

                "summary": {

                    "total_loss_minutes":
                        total_loss_minutes,

                    "total_loss_hours":
                        total_loss_minutes
                        / 60.0,

                    "top_loss":
                        top_loss,

                },

                "data":
                    output,

            })
        )


    except PermissionError as exc:

        return _jsonify(
            {
                "success": False,
                "error": str(exc),
            },
            403,
        )


    except ValueError as exc:

        return _jsonify(
            {
                "success": False,
                "error": str(exc),
            },
            400,
        )


    except Exception as exc:

        return _jsonify(
            {
                "success": False,
                "error": str(exc),
            },
            500,
        )


    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()



# ============================================================
# MACHINE OEE SCORECARD
# ============================================================

@oee_dashboard_bp.route(
    "/api/oee-dashboard/machines",
    methods=["GET"],
)
def oee_dashboard_machines():

    conn = None
    cursor = None


    try:

        conn = get_connection()

        conn.set_charset_collation(
            charset="utf8mb4",
            collation="utf8mb4_unicode_ci",
        )

        cursor = conn.cursor(
            dictionary=True
        )


        (
            from_date,
            to_date,
            where_sql,
            params,
            access,
            period_mode,
        ) = _dashboard_period_where(
            cursor
        )


        if (
            not from_date
            or not to_date
        ):

            return _jsonify({

                "success": True,

                "access":
                    access,

                "report_period": {
                    "from_date": None,
                    "to_date": None,
                    "mode": period_mode,
                },

                "data": [],
                "top_oee": [],
                "top_loss": [],
            })


        no_operator_sql = (
            _adjusted_no_operator_sql()
        )


        cursor.execute(

            _loss_cte()

            +

            f"""
            SELECT

                oe.machine_id,

                MAX(
                    oe.machine_no
                ) AS machine_no,

                MAX(
                    oe.machine_name
                ) AS machine_name,

                MAX(
                    oe.machine_category
                ) AS machine_category,

                MAX(
                    oe.zone
                ) AS zone,

                COUNT(
                    DISTINCT oe.entry_date
                ) AS active_days,

                COUNT(
                    DISTINCT CONCAT(
                        oe.entry_date,
                        '|',
                        TRIM(
                            COALESCE(
                                oe.shift_name,
                                ''
                            )
                        )
                    )
                ) AS active_shifts,

                COALESCE(
                    SUM(
                        oe.planned_minutes
                    ),
                    0
                ) AS planned_minutes,

                COALESCE(
                    SUM(
                        oe.run_minutes
                    ),
                    0
                ) AS run_minutes,

                COALESCE(
                    SUM(
                        oe.target_qty
                    ),
                    0
                ) AS target_qty,

                COALESCE(
                    SUM(
                        oe.total_qty
                    ),
                    0
                ) AS actual_qty,

                COALESCE(
                    SUM(
                        oe.ok_qty
                    ),
                    0
                ) AS good_qty,

                COALESCE(
                    SUM(
                        oe.rejected_qty
                    ),
                    0
                ) AS rejected_qty,

                COALESCE(
                    SUM(
                        oe.hold_qty
                    ),
                    0
                ) AS rework_qty,

                COALESCE(
                    SUM(
                        COALESCE(
                            loss_by_entry.detailed_loss_minutes,
                            0
                        )
                    ),
                    0
                ) AS detailed_loss_minutes,

                COALESCE(
                    SUM(
                        {no_operator_sql}
                    ),
                    0
                ) AS no_operator_minutes

            FROM oee_entries oe

            LEFT JOIN loss_by_entry
              ON loss_by_entry.oee_entry_id
                 =
                 oe.id

            WHERE {where_sql}

            GROUP BY
                oe.machine_id

            ORDER BY
                MAX(oe.machine_no)
            """,

            tuple(
                params
            ),
        )


        rows = (
            cursor.fetchall()
        )


        machines = []


        for row in rows:

            metrics = _metric_block(

                planned_minutes=
                    row.get(
                        "planned_minutes"
                    ),

                run_minutes=
                    row.get(
                        "run_minutes"
                    ),

                target_qty=
                    row.get(
                        "target_qty"
                    ),

                actual_qty=
                    row.get(
                        "actual_qty"
                    ),

                good_qty=
                    row.get(
                        "good_qty"
                    ),

                rejected_qty=
                    row.get(
                        "rejected_qty"
                    ),

                rework_qty=
                    row.get(
                        "rework_qty"
                    ),

                detailed_loss_minutes=
                    row.get(
                        "detailed_loss_minutes"
                    ),

                no_operator_minutes=
                    row.get(
                        "no_operator_minutes"
                    ),
            )


            machines.append({

                "machine_id":
                    row.get(
                        "machine_id"
                    ),

                "machine_no":
                    row.get(
                        "machine_no"
                    ),

                "machine_name":
                    row.get(
                        "machine_name"
                    ),

                "machine_category":
                    row.get(
                        "machine_category"
                    ),

                "zone":
                    row.get(
                        "zone"
                    ),

                "active_days":
                    int(
                        row.get(
                            "active_days"
                        )
                        or 0
                    ),

                "active_shifts":
                    int(
                        row.get(
                            "active_shifts"
                        )
                        or 0
                    ),

                **metrics,

            })


        top_oee = sorted(

            machines,

            key=lambda machine:
                machine[
                    "oee"
                ],

            reverse=True,

        )[:10]


        top_loss = sorted(

            machines,

            key=lambda machine:
                machine[
                    "total_loss_hours"
                ],

            reverse=True,

        )[:10]


        return _jsonify(
            _json_safe({

                "success": True,

                "access":
                    access,

                "report_period": {
                    "from_date":
                        from_date,
                    "to_date":
                        to_date,
                    "mode":
                        period_mode,
                },

                "data":
                    machines,

                "top_oee":
                    top_oee,

                "top_loss":
                    top_loss,

            })
        )


    except PermissionError as exc:

        return _jsonify(
            {
                "success": False,
                "error": str(exc),
            },
            403,
        )


    except ValueError as exc:

        return _jsonify(
            {
                "success": False,
                "error": str(exc),
            },
            400,
        )


    except Exception as exc:

        return _jsonify(
            {
                "success": False,
                "error": str(exc),
            },
            500,
        )


    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()


# ============================================================
# OEE Dashboard - Production tab endpoint (added by patch)
# ============================================================
@oee_dashboard_bp.route("/api/oee-dashboard/production", methods=["GET"])
def api_oee_dashboard_production_v1():
    from flask import request, jsonify
    from collections import defaultdict
    try:
        from_date = request.args.get("from_date") or ""
        to_date   = request.args.get("to_date") or ""
        f_zone    = (request.args.get("zone") or "").strip()
        f_mach    = (request.args.get("machine") or "").strip()
        f_op      = (request.args.get("operator") or "").strip()
        if not from_date or not to_date:
            return jsonify({"success": False, "error": "from_date and to_date required"}), 400

        conn = get_connection()
        cur = conn.cursor(dictionary=True)

        where = ["entry_date BETWEEN %s AND %s", "activity_type IS NULL",
                 "COALESCE(record_status,'active') = 'active'"]
        params = [from_date, to_date]
        if f_zone:
            where.append("zone = %s"); params.append(f_zone)
        if f_mach:
            where.append("machine_name = %s"); params.append(f_mach)
        if f_op:
            where.append("operator_name = %s"); params.append(f_op)
        # OEE_MACHINE_PERF_V1 shift filter
        f_shift = (request.args.get("shift") or "").strip()
        if f_shift:
            where.append("TRIM(shift_name) = %s"); params.append(f_shift)
        w = " AND ".join(where)

        cur.execute(
            "SELECT id, entry_date, shift_name, machine_name, operator_name, job_card_no, "
            "start_time, end_time, "
            "COALESCE(zone,'') AS zone, "
            "COALESCE(planned_minutes,0)      AS planned_min, "
            "COALESCE(utilization_minutes,0)  AS util_min, "
            "COALESCE(run_minutes,0)          AS run_min, "
            "COALESCE(ok_qty,0)               AS ok_qty, "
            "COALESCE(rejected_qty,0)         AS reject_qty, "
            "COALESCE(hold_qty,0)             AS hold_qty, "
            "machine_id, COALESCE(machine_no,'') AS machine_no, "
            "COALESCE(ar_loss_minutes,0)      AS ar_min, "
            "COALESCE(pr_loss_minutes,0)      AS pr_min, "
            "COALESCE(detailed_ar_ratio,0)    AS a_ratio, "
            "COALESCE(detailed_pr_ratio,0)    AS p_ratio, "
            "COALESCE(detailed_qr_ratio,0)    AS q_ratio, "
            "COALESCE(detailed_oee_ratio,0)   AS oee_ratio "
            "FROM oee_entries WHERE " + w, tuple(params)
        )
        entries = cur.fetchall() or []
        # OEE_SETTLEMENT_DASHBOARD_V1
        # Loss Settlement counts against OEE: settled minutes per date/shift/
        # machine are added to planned time and AR/PR loss of that machine-
        # shift's entries, split by their planned minutes. A machine-shift
        # with no entries gets one "Settled loss" record.
        def _settle_key(r):
            return (str(r["entry_date"]),
                    str(r.get("shift_name") or "").strip().lower(),
                    int(r.get("machine_id") or 0))
        _settle_rows = []
        try:
            _sw = ["s.entry_date BETWEEN %s AND %s"]
            _sp = [from_date, to_date]
            if f_zone:
                _sw.append("COALESCE(m.zone,'') = %s"); _sp.append(f_zone)
            if f_mach:
                _sw.append("m.machine_name = %s"); _sp.append(f_mach)
            if f_shift:
                _sw.append("TRIM(s.shift_name) = %s"); _sp.append(f_shift)
            cur.execute(
                "SELECT s.entry_date, TRIM(s.shift_name) AS shift_name, s.machine_id, "
                "COALESCE(m.machine_no, s.machine_no, '') AS machine_no, "
                "COALESCE(m.machine_name, '') AS machine_name, COALESCE(m.zone, '') AS zone, "
                "UPPER(TRIM(s.loss_code)) AS code, COALESCE(s.loss_name, '') AS name, "
                "UPPER(COALESCE(NULLIF(TRIM(s.loss_category), ''), 'AR')) AS category, "
                "COALESCE(s.loss_minutes, 0) AS mins "
                "FROM oee_loss_settlements s LEFT JOIN oee_machines m ON m.id = s.machine_id "
                "WHERE " + " AND ".join(_sw), tuple(_sp)
            )
            _settle_rows = [r for r in (cur.fetchall() or []) if float(r["mins"] or 0) > 0]
        except Exception:
            _settle_rows = []
        _settle_groups = {}
        for _r in _settle_rows:
            _g = _settle_groups.setdefault(_settle_key(_r), {"total": 0.0, "ar": 0.0, "pr": 0.0, "row": _r})
            _m = float(_r["mins"])
            _g["total"] += _m
            if _r["category"] == "PR":
                _g["pr"] += _m
            else:
                _g["ar"] += _m
        _settle_applied = set()
        for _gk, _g in _settle_groups.items():
            _match = [e for e in entries if _settle_key(e) == _gk]
            if _match:
                _base = sum(float(e["planned_min"]) for e in _match)
                for e in _match:
                    _w = (float(e["planned_min"]) / _base) if _base > 0 else 1.0 / len(_match)
                    e["planned_min"] = float(e["planned_min"]) + _g["total"] * _w
                    e["ar_min"] = float(e["ar_min"]) + _g["ar"] * _w
                    e["pr_min"] = float(e["pr_min"]) + _g["pr"] * _w
                _settle_applied.add(_gk)
            elif not f_op:
                _r = _g["row"]
                entries.append({
                    "id": None, "entry_date": _gk[0],
                    "shift_name": str(_r["shift_name"] or "").strip(),
                    "machine_name": _r["machine_name"], "operator_name": "Settled loss",
                    "job_card_no": "", "start_time": None, "end_time": None,
                    "zone": _r["zone"], "planned_min": _g["total"], "util_min": 0.0,
                    "run_min": 0.0, "ok_qty": 0, "reject_qty": 0, "hold_qty": 0,
                    "machine_id": _gk[2], "machine_no": _r["machine_no"],
                    "ar_min": _g["ar"], "pr_min": _g["pr"],
                    "a_ratio": 0, "p_ratio": 0, "q_ratio": 0, "oee_ratio": 0,
                })
                _settle_applied.add(_gk)

        cur.execute(
            "SELECT DISTINCT COALESCE(zone,'') AS zone, machine_name, operator_name "
            "FROM oee_entries WHERE entry_date BETWEEN %s AND %s AND activity_type IS NULL "
            "AND COALESCE(record_status,'active') = 'active'",
            (from_date, to_date)
        )
        opt = cur.fetchall() or []
        zones     = sorted({r["zone"] for r in opt if r["zone"]})
        machines  = sorted({r["machine_name"] for r in opt if r["machine_name"]})
        operators = sorted({r["operator_name"] for r in opt if r["operator_name"]})

        # Session-level aggregation: one (date, shift, machine, jc) = one session
        sess_map = defaultdict(lambda: {"planned":0.0,"util":0.0,"run":0.0,"ok":0,"rej":0,
                                        "ar_min":0.0,"pr_min":0.0,"operator":""})
        for e in entries:
            k = (str(e["entry_date"]), e["shift_name"], e["machine_name"], e["job_card_no"] or "")
            s = sess_map[k]
            s["planned"] += float(e["planned_min"])
            s["util"]    += float(e["util_min"])
            s["run"]     += float(e["run_min"])
            s["ok"]      += int(e["ok_qty"])
            s["rej"]     += int(e["reject_qty"])
            s["ar_min"]  += float(e["ar_min"])
            s["pr_min"]  += float(e["pr_min"])
            if not s["operator"]:
                s["operator"] = e["operator_name"] or ""

        def _oee(p, u, r, ok, rj):
            a = (u / p * 100.0) if p > 0 else 0.0
            pf = (r / u * 100.0) if u > 0 else 0.0
            q = (ok / (ok + rj) * 100.0) if (ok + rj) > 0 else 0.0
            return a, pf, q, a * pf * q / 10000.0

        sessions = []
        for (dt, sh, mc, jc), s in sess_map.items():
            a, pf, q, o = _oee(s["planned"], s["util"], s["run"], s["ok"], s["rej"])
            sessions.append({"date": dt, "shift": sh, "machine": mc, "jc": jc,
                             "operator": s["operator"],
                             "planned": s["planned"], "util": s["util"], "run": s["run"],
                             "ok": s["ok"], "rej": s["rej"],
                             "ar_min": s["ar_min"], "pr_min": s["pr_min"],
                             "a": a, "p": pf, "q": q, "oee": o})

        n = len(sessions)
        avg = lambda k: (sum(x[k] for x in sessions) / n) if n else 0.0
        total_ok  = sum(int(x["ok"])  for x in sessions)
        total_rej = sum(int(x["rej"]) for x in sessions)
        kpis = {
            "sessions": n,
            "avg_oee": round(avg("oee"), 1),
            "avg_a":   round(avg("a"),   1),
            "avg_p":   round(avg("p"),   1),
            "avg_q":   round(avg("q"),   1),
            "total_ok":     total_ok,
            "total_reject": total_rej,
        }

        # Daily trend
        by_date = defaultdict(list)
        for x in sessions: by_date[x["date"]].append(x)
        trend = []
        for dt in sorted(by_date.keys()):
            arr = by_date[dt]; k = len(arr)
            trend.append({"date": dt,
                          "a":   round(sum(r["a"]   for r in arr)/k, 1),
                          "p":   round(sum(r["p"]   for r in arr)/k, 1),
                          "q":   round(sum(r["q"]   for r in arr)/k, 1),
                          "oee": round(sum(r["oee"] for r in arr)/k, 1)})

        # Machine ranking
        by_mc = defaultdict(list)
        for x in sessions: by_mc[x["machine"]].append(x)
        mrank = sorted([{"machine": mc, "sessions": len(arr),
                         "avg_oee": round(sum(r["oee"] for r in arr)/len(arr), 1)}
                        for mc, arr in by_mc.items()], key=lambda r: -r["avg_oee"])[:10]

        # Shift comparison
        by_sh = defaultdict(list)
        for x in sessions: by_sh[x["shift"] or "-"].append(x)
        srank = []
        for sh in sorted(by_sh.keys()):
            arr = by_sh[sh]; k = len(arr)
            srank.append({"shift": sh,
                          "a":   round(sum(r["a"]   for r in arr)/k, 1),
                          "p":   round(sum(r["p"]   for r in arr)/k, 1),
                          "q":   round(sum(r["q"]   for r in arr)/k, 1),
                          "oee": round(sum(r["oee"] for r in arr)/k, 1)})

        # Operator ranking
        by_op = defaultdict(list)
        for x in sessions:
            if x["operator"]:
                by_op[x["operator"]].append(x)
        orank = sorted([{"operator": op, "sessions": len(arr),
                         "avg_oee": round(sum(r["oee"] for r in arr)/len(arr), 1)}
                        for op, arr in by_op.items()], key=lambda r: -r["avg_oee"])[:10]

        # Zone comparison
        by_zn = defaultdict(list)
        for x in sessions:
            # find zone via any matching entry
            zn = ""
            for e in entries:
                if (str(e["entry_date"]) == x["date"] and e["shift_name"] == x["shift"]
                    and e["machine_name"] == x["machine"] and (e["job_card_no"] or "") == x["jc"]):
                    zn = e["zone"] or "-"
                    break
            by_zn[zn or "-"].append(x)
        zrank = []
        for zn, arr in by_zn.items():
            k = len(arr)
            zrank.append({"zone": zn, "sessions": k,
                          "avg_oee": round(sum(r["oee"] for r in arr)/k, 1) if k else 0.0,
                          "loss_min": round(sum(r["ar_min"] + r["pr_min"] for r in arr), 1)})
        zrank.sort(key=lambda r: -r["avg_oee"])

        # OEE_SUPERVISOR_OK_V1
        # OK Qty by zone supervisor, grouped per machine (a zone can have
        # several supervisors). Uses the same filtered `entries` as the KPIs.
        cur.execute("SELECT id, zone_supervisor_name FROM oee_machines")
        _sup_by_mid = {
            r["id"]: (r["zone_supervisor_name"] or "").strip()
            for r in (cur.fetchall() or [])
        }
        _sup_map = defaultdict(lambda: {"ok_qty": 0, "entries": 0})
        for e in entries:
            _sn = _sup_by_mid.get(e["machine_id"]) or "(Unassigned)"
            _sup_map[_sn]["ok_qty"] += int(e["ok_qty"])
            _sup_map[_sn]["entries"] += 1
        supervisor_ok = sorted(
            [{"supervisor": k, "ok_qty": v["ok_qty"], "entries": v["entries"]}
             for k, v in _sup_map.items()],
            key=lambda r: (-r["ok_qty"], r["supervisor"]),
        )

        # --------------------------------------------------------
        # OEE_OP_PERFORMANCE_V1
        # Operator Performance - entries, time used, jobs detail
        # --------------------------------------------------------
        op_perf_map = defaultdict(lambda: {"entries": 0, "time_used": 0.0,
                                           "ok": 0, "rej": 0, "jobs": []})
        total_planned = sum(float(e["planned_min"]) for e in entries)
        total_used = sum(float(e["util_min"]) for e in entries)

        def _tmin(v):
            if v is None:
                return None
            if hasattr(v, "total_seconds"):
                return int(v.total_seconds()) // 60
            s = str(v).strip()
            if not s:
                return None
            try:
                p = s.split(":")
                return int(p[0]) * 60 + int(p[1])
            except Exception:
                return None

        def _hhmm(m):
            if m is None:
                return ""
            return "%02d:%02d" % ((m // 60) % 24, m % 60)

        for e in entries:
            op = e["operator_name"] or "Unknown"
            d = op_perf_map[op]
            d["entries"] += 1
            d["time_used"] += float(e["util_min"])
            d["ok"] += int(e["ok_qty"])
            d["rej"] += int(e["reject_qty"])
            _sm = _tmin(e.get("start_time"))
            _em = _tmin(e.get("end_time"))
            if _sm is not None and _em is not None and _em < _sm:
                _em += 1440
            _ja, _jp, _jq, _jo = _oee(float(e["planned_min"]),
                                      float(e["util_min"]),
                                      float(e["run_min"]),
                                      int(e["ok_qty"]),
                                      int(e["reject_qty"]))
            d["jobs"].append({
                "jc": e["job_card_no"] or "",
                "machine": e["machine_name"] or "",
                "shift": e["shift_name"] or "",
                "date": str(e["entry_date"]),
                "time_min": round(float(e["util_min"]), 1),
                "run_min": round(float(e["run_min"]), 1),
                "ok_qty": int(e["ok_qty"]),
                "rej_qty": int(e["reject_qty"]),
                "oee": round(_jo, 1),
                "start": _hhmm(_sm),
                "end": _hhmm(_em),
                "start_min": _sm,
                "end_min": _em,
            })
        op_perf_list = sorted([
            {
                "operator": op,
                "entries": d["entries"],
                "time_used_min": round(d["time_used"], 1),
                "pct_of_planned": round(
                    (d["time_used"] / total_planned * 100)
                    if total_planned > 0 else 0, 1),
                "ok_qty": d["ok"],
                "reject_qty": d["rej"],
                "jobs": sorted(d["jobs"],
                               key=lambda j: j["date"], reverse=True),
            }
            for op, d in op_perf_map.items()
        ], key=lambda r: -r["time_used_min"])
        op_performance = {
            "planned_minutes": round(total_planned, 1),
            "used_minutes": round(total_used, 1),
            "remaining_minutes": round(max(total_planned - total_used, 0), 1),
            "operators": op_perf_list,
        }

        # Loss category totals from ar_loss_minutes and pr_loss_minutes columns
        loss_cat = {"AR": round(sum(x["ar_min"] for x in sessions), 1),
                    "PR": round(sum(x["pr_min"] for x in sessions), 1),
                    "QR": 0.0}  # QR not stored per-row; kept 0 for now

        # Loss Pareto from oee_entry_losses
        entry_ids = [str(e["id"]) for e in entries if e.get("id") is not None]
        pareto_map = defaultdict(lambda: {"total_min": 0.0, "category": ""})
        if entry_ids:
            in_clause = ",".join(["%s"] * len(entry_ids))
            cur.execute(
                "SELECT COALESCE(loss_code_snapshot,'')     AS code, "
                "       COALESCE(loss_name_snapshot,'')     AS name, "
                "       COALESCE(loss_category_snapshot,'') AS category, "
                "       COALESCE(loss_minutes,0)            AS duration_min "
                "FROM oee_entry_losses WHERE oee_entry_id IN (" + in_clause + ")",
                tuple(entry_ids)
            )
            for l in (cur.fetchall() or []):
                key = (l["code"], l["name"])
                pareto_map[key]["total_min"] += float(l["duration_min"])
                pareto_map[key]["category"]   = (l["category"] or "").upper()

        # OEE_SETTLEMENT_DASHBOARD_V1: settled losses in the pareto
        for _r in _settle_rows:
            if _settle_key(_r) not in _settle_applied:
                continue
            _pk = (_r["code"], _r["name"])
            pareto_map[_pk]["total_min"] += float(_r["mins"])
            pareto_map[_pk]["category"] = _r["category"]
        pareto = sorted([{"code": k[0], "name": k[1], "category": v["category"],
                          "total_min": round(v["total_min"], 1)}
                         for k, v in pareto_map.items()], key=lambda r: -r["total_min"])[:10]

        # OEE_SUPERVISOR_STATS_V1
        # Adds avg_oee and loss_min to each supervisor_ok row.
        # avg_oee: mean of per-entry OEE using the same _oee() helper as
        # kpis.avg_oee. loss_min: SUM(oee_entry_losses.loss_minutes) for the
        # same filtered entries. Sort order of supervisor_ok is unchanged.
        _sup_of_entry = {
            e["id"]: (_sup_by_mid.get(e["machine_id"]) or "(Unassigned)")
            for e in entries
        }
        _sup_oee = defaultdict(list)
        for e in entries:
            _o = _oee(float(e["planned_min"]), float(e["util_min"]),
                      float(e["run_min"]), int(e["ok_qty"]), int(e["reject_qty"]))[3]
            _sup_oee[_sup_of_entry[e["id"]]].append(_o)
        _sup_loss = defaultdict(float)
        if entry_ids:
            cur.execute(
                "SELECT oee_entry_id, COALESCE(loss_minutes,0) AS mins "
                "FROM oee_entry_losses WHERE oee_entry_id IN ("
                + ",".join(["%s"] * len(entry_ids)) + ")",
                tuple(entry_ids)
            )
            for l in (cur.fetchall() or []):
                _sn = _sup_of_entry.get(l["oee_entry_id"])
                if _sn:
                    _sup_loss[_sn] += float(l["mins"])
        # OEE_SETTLEMENT_DASHBOARD_V1: settled minutes in supervisor loss
        for _gk, _g in _settle_groups.items():
            if _gk in _settle_applied:
                _sup_loss[_sup_by_mid.get(_gk[2]) or "(Unassigned)"] += _g["total"]
        for _row in supervisor_ok:
            _vals = _sup_oee.get(_row["supervisor"]) or []
            _row["avg_oee"] = round(sum(_vals) / len(_vals), 1) if _vals else 0.0
            _row["loss_min"] = int(round(_sup_loss.get(_row["supervisor"], 0.0)))

        # ------------------------------------------------------
        # OEE_MACHINE_PERF_BUILD_V1
        #
        # Machine-first operator performance.
        #
        # Ratios come from summed minutes and quantities, never
        # from averaging per-entry ratios, so a two-minute entry
        # cannot weigh as much as a six-hour one.
        # ------------------------------------------------------
        cur.execute(
            "SELECT machine_no, machine_name, machine_category, zone "
            "FROM oee_machines WHERE COALESCE(is_active,1) = 1 "
            "ORDER BY machine_no"
        )
        all_machines = cur.fetchall() or []

        def _mkey(row):
            return (
                row.get("machine_no")
                or row.get("machine_name")
                or "-"
            )

        loss_by_machine = defaultdict(lambda: defaultdict(float))
        entry_machine = {}

        for e in entries:
            entry_machine[e["id"]] = _mkey(e)

        if entry_ids:
            cur.execute(
                "SELECT oee_entry_id, "
                "COALESCE(loss_code_snapshot,'') AS code, "
                "COALESCE(loss_name_snapshot,'') AS name, "
                "COALESCE(loss_minutes,0) AS mins "
                "FROM oee_entry_losses "
                "WHERE oee_entry_id IN (" + in_clause + ")",
                tuple(entry_ids)
            )
            for l in (cur.fetchall() or []):
                mk = entry_machine.get(l["oee_entry_id"])
                if not mk:
                    continue
                if float(l["mins"] or 0) <= 0:
                    continue
                label = (
                    str(l["code"] or "").strip()
                    + " "
                    + str(l["name"] or "").strip()
                ).strip()
                loss_by_machine[mk][label] += float(l["mins"])

        # OEE_SETTLEMENT_DASHBOARD_V1: settled losses in machine top losses
        for _r in _settle_rows:
            if _settle_key(_r) not in _settle_applied:
                continue
            _mk = _r["machine_no"] or _r["machine_name"] or "-"
            _lbl = (str(_r["code"] or "").strip() + " " + str(_r["name"] or "").strip()).strip()
            loss_by_machine[_mk][_lbl] += float(_r["mins"])
        mp_map = defaultdict(lambda: defaultdict(
            lambda: {"jobs": set(), "entries": 0, "planned": 0.0,
                     "util": 0.0, "run": 0.0,
                     "ok": 0, "rej": 0, "hold": 0}
        ))

        # OEE_MACHINE_PERF_STINTS_V1
        # operator x shift on each machine, for the stacked bar
        mp_stint = defaultdict(lambda: defaultdict(
            lambda: {"jobs": set(), "entries": 0, "planned": 0.0,
                     "util": 0.0, "run": 0.0,
                     "ok": 0, "rej": 0}
        ))

        for e in entries:
            mk = _mkey(e)
            op = e.get("operator_name") or "Unknown"
            d = mp_map[mk][op]
            d["entries"] += 1
            if e.get("job_card_no"):
                d["jobs"].add(e["job_card_no"])
            d["planned"] += float(e["planned_min"])
            d["util"] += float(e["util_min"])
            d["run"] += float(e["run_min"])
            d["ok"] += int(e["ok_qty"])
            d["rej"] += int(e["reject_qty"])
            d["hold"] += int(e.get("hold_qty") or 0)

            # OEE_MACHINE_PERF_STINTS_V1
            sk = (op, str(e.get("shift_name") or "").strip() or "-")
            s = mp_stint[mk][sk]
            s["entries"] += 1
            if e.get("job_card_no"):
                s["jobs"].add(e["job_card_no"])
            s["planned"] += float(e["planned_min"])
            s["util"] += float(e["util_min"])
            s["run"] += float(e["run_min"])
            s["ok"] += int(e["ok_qty"])
            s["rej"] += int(e["reject_qty"])

            # OEE_SHIFT_STINT_LOSSES_V1
            # Read-only reporting values. No formula changes.
            s["ar_loss_min"] = s.get("ar_loss_min", 0.0) + float(e["ar_min"])
            s["pr_loss_min"] = s.get("pr_loss_min", 0.0) + float(e["pr_min"])

        # OEE_HEAT_ACTIVITY_TIME_V1
        # Development / Tool Room time for the Machine Performance Heatmap only
        # (returned as activity_stints; KPIs, OEE and the other charts are not
        # touched). Same date / zone / machine / operator / shift filters as the
        # production entries. Saved minutes are used as recorded, never changed.
        # No double counting: entries on one machine and shift that share the same
        # start and end are one run (its largest recorded utilization, with that
        # entry's losses), and a machine-shift's activity minutes never exceed the
        # activity wall-clock time not already covered by production entries.
        act_where = [c for c in where if c != "activity_type IS NULL"]
        act_where.append("UPPER(TRIM(activity_type)) IN ('DEVELOPMENT','TOOL_ROOM')")
        cur.execute(
            "SELECT id, entry_date, shift_name, operator_name, machine_no, machine_name, "
            "UPPER(TRIM(activity_type)) AS activity_type, start_time, end_time, "
            "COALESCE(utilization_minutes,0) AS util_min, "
            "COALESCE(ar_loss_minutes,0) AS ar_min, "
            "COALESCE(pr_loss_minutes,0) AS pr_min "
            "FROM oee_entries WHERE " + " AND ".join(act_where), tuple(params)
        )
        act_entries = cur.fetchall() or []

        def _act_win(row):
            sm, em = _tmin(row.get("start_time")), _tmin(row.get("end_time"))
            if sm is None or em is None or em == sm:
                return None
            return (sm, em + 1440 if em < sm else em)

        def _act_merge(wins):
            merged = []
            for ws, we in sorted(wins):
                if merged and ws <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], we)
                else:
                    merged.append([ws, we])
            return merged

        prod_wins = defaultdict(list)
        for e in entries:
            pw = _act_win(e)
            if pw:
                prod_wins[(_mkey(e), str(e["entry_date"]),
                           str(e.get("shift_name") or "").strip() or "-")].append(pw)

        act_groups = defaultdict(dict)
        for e in act_entries:
            gk = (_mkey(e), str(e["entry_date"]), str(e.get("shift_name") or "").strip() or "-")
            aw = _act_win(e)
            rk = aw if aw else ("entry", e["id"])
            run = act_groups[gk].get(rk)
            if run is None:
                act_groups[gk][rk] = {"best": e, "win": aw, "entries": 1}
            else:
                run["entries"] += 1
                b0 = run["best"]
                if (float(e["util_min"]), float(e["ar_min"]) + float(e["pr_min"])) > \
                        (float(b0["util_min"]), float(b0["ar_min"]) + float(b0["pr_min"])):
                    run["best"] = e

        act_stint = defaultdict(lambda: defaultdict(
            lambda: {"entries": 0, "runs": 0, "util": 0.0, "ar": 0.0, "pr": 0.0, "types": set()}
        ))
        for gk, runs in act_groups.items():
            runs = list(runs.values())
            t_util = sum(max(0.0, float(r["best"]["util_min"])) for r in runs)
            t_loss = sum(max(0.0, float(r["best"]["ar_min"])) + max(0.0, float(r["best"]["pr_min"]))
                         for r in runs)
            avail = None
            if all(r["win"] for r in runs):
                avail = 0
                cover = _act_merge(prod_wins.get(gk, []))
                for ws, we in _act_merge([r["win"] for r in runs]):
                    covered = sum(max(0, min(we, ce) - max(ws, cs)) for cs, ce in cover)
                    avail += (we - ws) - covered
            uf = min(1.0, avail / t_util) if avail is not None and t_util > 0 else 1.0
            left = (avail - t_util * uf) if avail is not None else None
            lf = min(1.0, max(0.0, left) / t_loss) if left is not None and t_loss > 0 else 1.0
            for r in runs:
                e = r["best"]
                sk = (e.get("operator_name") or "Unknown", gk[2])
                st = act_stint[gk[0]][sk]
                st["entries"] += r["entries"]
                st["runs"] += 1
                st["util"] += max(0.0, float(e["util_min"])) * uf
                st["ar"] += max(0.0, float(e["ar_min"])) * lf
                st["pr"] += max(0.0, float(e["pr_min"])) * lf
                st["types"].add(e["activity_type"])

        def _rates(p, u, r, ok, rj):
            a = (u / p * 100.0) if p > 0 else 0.0
            pf = (r / u * 100.0) if u > 0 else 0.0
            q = (ok / (ok + rj) * 100.0) if (ok + rj) > 0 else 0.0
            a = min(a, 100.0)
            pf = min(pf, 100.0)
            return a, pf, q, a * pf * q / 10000.0

        def _machine_row(key, meta):
            ops = mp_map.get(key, {})
            op_rows = []
            tp = tu = tr = 0.0
            tok = trj = thold = 0
            tjobs = set()

            for op, d in ops.items():
                a, pf, q, o = _rates(
                    d["planned"], d["util"], d["run"],
                    d["ok"], d["rej"]
                )
                op_rows.append({
                    "operator": op,
                    "entries": d["entries"],
                    "jobs": len(d["jobs"]),
                    "planned_min": round(d["planned"], 1),
                    "time_min": round(d["util"], 1),
                    "run_min": round(d["run"], 1),
                    "ok_qty": d["ok"],
                    "reject_qty": d["rej"],
                    "rework_qty": d["hold"],
                    "a": round(a, 1),
                    "p": round(pf, 1),
                    "q": round(q, 1),
                    "oee": round(o, 1),
                })
                tp += d["planned"]
                tu += d["util"]
                tr += d["run"]
                tok += d["ok"]
                trj += d["rej"]
                thold += d["hold"]
                tjobs |= d["jobs"]

            op_rows.sort(key=lambda r: -r["time_min"])

            # OEE_MACHINE_PERF_STINTS_V1
            stint_rows = []

            for (sop, ssh), sd in mp_stint.get(key, {}).items():
                sa, sp, sq, so = _rates(
                    sd["planned"], sd["util"], sd["run"],
                    sd["ok"], sd["rej"]
                )
                stint_rows.append({
                    "operator": sop,
                    "shift": ssh,
                    "entries": sd["entries"],
                    "jobs": len(sd["jobs"]),
                    "time_min": round(sd["util"], 1),
                    "run_min": round(sd["run"], 1),
                    # OEE_SHIFT_STINT_LOSS_PAYLOAD_V1
                    "ar_loss_min": round(sd.get("ar_loss_min", 0.0), 1),
                    "pr_loss_min": round(sd.get("pr_loss_min", 0.0), 1),
                    "ok_qty": sd["ok"],
                    "reject_qty": sd["rej"],
                    "oee": round(so, 1),
                })

            stint_rows.sort(
                key=lambda r: (r["shift"], -r["time_min"])
            )

            # OEE_HEAT_ACTIVITY_TIME_V1
            act_rows = sorted([
                {
                    "operator": aop,
                    "shift": ash,
                    "activity": ", ".join(sorted(ad["types"])),
                    "entries": ad["entries"],
                    "runs": ad["runs"],
                    "time_min": round(ad["util"], 1),
                    "ar_loss_min": round(ad["ar"], 1),
                    "pr_loss_min": round(ad["pr"], 1),
                }
                for (aop, ash), ad in act_stint.get(key, {}).items()
            ], key=lambda r: (r["shift"], -r["time_min"]))

            a, pf, q, o = _rates(tp, tu, tr, tok, trj)

            losses = sorted(
                [
                    {"label": k, "minutes": round(v, 1)}
                    for k, v in loss_by_machine.get(key, {}).items()
                ],
                key=lambda r: -r["minutes"]
            )[:5]

            return {
                "machine_no": meta.get("machine_no") or key,
                "machine_name": meta.get("machine_name") or "",
                "machine_category": meta.get("machine_category") or "",
                "zone": meta.get("zone") or "",
                "operators": op_rows,
                "stints": stint_rows,
                "activity_stints": act_rows,
                "operator_count": len(op_rows),
                "jobs": len(tjobs),
                "entries": sum(r["entries"] for r in op_rows),
                "planned_min": round(tp, 1),
                "time_min": round(tu, 1),
                "run_min": round(tr, 1),
                "ok_qty": tok,
                "reject_qty": trj,
                "rework_qty": thold,
                "a": round(a, 1),
                "p": round(pf, 1),
                "q": round(q, 1),
                "oee": round(o, 1),
                "top_losses": losses,
                "idle": (len(op_rows) == 0),
            }

        # OEE_HEATMAP_ZONE_MASTER_FILTER_V1
        # Zone membership comes from the active machine master.
        # Preserve idle machines that belong to the selected zone.
        machine_rows = []
        seen_keys = set()

        for m in all_machines:
            if f_zone and str(m.get("zone") or "").strip() != f_zone:
                continue

            key = _mkey(m)
            seen_keys.add(key)
            machine_rows.append(_machine_row(key, m))

        # Unmapped entry machines are included only for All Zones.
        # A zone-specific view must use verified master membership.
        if not f_zone:
            # OEE_HEAT_ACTIVITY_TIME_V1: activity-only machines too
            for key in list(mp_map.keys()) + [k for k in act_stint if k not in mp_map]:
                if key in seen_keys:
                    continue
                machine_rows.append(_machine_row(key, {"machine_no": key}))

        _tp = sum(r["planned_min"] for r in machine_rows)
        _tu = sum(r["time_min"] for r in machine_rows)
        _tr = sum(r["run_min"] for r in machine_rows)
        _tok = sum(r["ok_qty"] for r in machine_rows)
        _trj = sum(r["reject_qty"] for r in machine_rows)

        _ta, _tpf, _tq, _toee = _rates(_tp, _tu, _tr, _tok, _trj)

        machine_performance = {
            "machines": machine_rows,
            "totals": {
                "machines": len(machine_rows),
                "active_machines": sum(
                    1 for r in machine_rows if not r["idle"]
                ),
                "operators": len({
                    o["operator"]
                    for r in machine_rows
                    for o in r["operators"]
                }),
                "jobs": sum(r["jobs"] for r in machine_rows),
                "entries": sum(r["entries"] for r in machine_rows),
                "planned_min": round(_tp, 1),
                "time_min": round(_tu, 1),
                "run_min": round(_tr, 1),
                "ok_qty": _tok,
                "reject_qty": _trj,
                "rework_qty": sum(
                    r["rework_qty"] for r in machine_rows
                ),
                "a": round(_ta, 1),
                "p": round(_tpf, 1),
                "q": round(_tq, 1),
                "oee": round(_toee, 1),
            },
        }

        # ------------------------------------------------------
        # OEE_PERF_CHARTS_V1
        # Operator, machine and day series for the chart tab.
        # Ratios are computed from summed minutes and quantities.
        # ------------------------------------------------------
        SETUP_CODES = ("A7",)

        op_agg = defaultdict(lambda: {
            "planned": 0.0, "util": 0.0, "run": 0.0,
            "ok": 0, "rej": 0, "jobs": set(), "entries": 0
        })

        day_agg = defaultdict(lambda: {
            "planned": 0.0, "util": 0.0, "run": 0.0,
            "ok": 0, "rej": 0
        })

        entry_op = {}

        for e in entries:
            op = e.get("operator_name") or "Unknown"
            entry_op[e["id"]] = op

            d = op_agg[op]
            d["entries"] += 1
            if e.get("job_card_no"):
                d["jobs"].add(e["job_card_no"])
            d["planned"] += float(e["planned_min"])
            d["util"] += float(e["util_min"])
            d["run"] += float(e["run_min"])
            d["ok"] += int(e["ok_qty"])
            d["rej"] += int(e["reject_qty"])

            dk = str(e["entry_date"])
            dd = day_agg[dk]
            dd["planned"] += float(e["planned_min"])
            dd["util"] += float(e["util_min"])
            dd["run"] += float(e["run_min"])
            dd["ok"] += int(e["ok_qty"])
            dd["rej"] += int(e["reject_qty"])

        setup_by_op = defaultdict(lambda: {"count": 0, "mins": 0.0})

        if entry_ids:
            cur.execute(
                "SELECT oee_entry_id, "
                "UPPER(TRIM(COALESCE(loss_code_snapshot,''))) AS code, "
                "COALESCE(loss_minutes,0) AS mins "
                "FROM oee_entry_losses "
                "WHERE oee_entry_id IN (" + in_clause + ")",
                tuple(entry_ids)
            )
            for l in (cur.fetchall() or []):
                if l["code"] not in SETUP_CODES:
                    continue
                if float(l["mins"] or 0) <= 0:
                    continue
                op = entry_op.get(l["oee_entry_id"])
                if not op:
                    continue
                setup_by_op[op]["count"] += 1
                setup_by_op[op]["mins"] += float(l["mins"])

        op_chart = []

        for op, d in op_agg.items():
            a_, p_, q_, o_ = _rates(
                d["planned"], d["util"], d["run"], d["ok"], d["rej"]
            )
            su = setup_by_op.get(op, {"count": 0, "mins": 0.0})
            op_chart.append({
                "operator": op,
                "entries": d["entries"],
                "jobs": len(d["jobs"]),
                "time_min": round(d["util"], 1),
                "run_min": round(d["run"], 1),
                "ok_qty": d["ok"],
                "reject_qty": d["rej"],
                "a": round(a_, 1), "p": round(p_, 1),
                "q": round(q_, 1), "oee": round(o_, 1),
                "setup_count": su["count"],
                "setup_min": round(su["mins"], 1),
                "setup_avg_min": (
                    round(su["mins"] / su["count"], 1)
                    if su["count"] else 0.0
                ),
            })

        op_chart.sort(key=lambda r: -r["oee"])

        day_chart = []

        for dk in sorted(day_agg.keys()):
            d = day_agg[dk]
            a_, p_, q_, o_ = _rates(
                d["planned"], d["util"], d["run"], d["ok"], d["rej"]
            )
            day_chart.append({
                "date": dk,
                "a": round(a_, 1), "p": round(p_, 1),
                "q": round(q_, 1), "oee": round(o_, 1),
                "ok_qty": d["ok"],
                "time_min": round(d["util"], 1),
            })

        perf_charts = {
            "setup_codes": list(SETUP_CODES),
            "machines": [
                {
                    "machine": r["machine_no"],
                    "oee": r["oee"], "a": r["a"],
                    "p": r["p"], "q": r["q"],
                    "time_min": r["time_min"],
                    "ok_qty": r["ok_qty"],
                }
                for r in machine_rows if not r["idle"]
            ],
            "operators": op_chart,
            "days": day_chart,
        }

        cur.close(); conn.close()

        return jsonify({
            "success": True,
            "period": {"from_date": from_date, "to_date": to_date},
            "filter_options": {"zones": zones, "machines": machines, "operators": operators},
            "kpis": kpis,
            "oee_trend": trend,
            "loss_category": loss_cat,
            "machine_ranking": mrank,
            "shift_comparison": srank,
            "loss_pareto": pareto,
            "operator_ranking": orank,
            "zone_comparison": zrank,
            "supervisor_ok": supervisor_ok,
            "operator_performance": op_performance,
            "machine_performance": machine_performance,
            "perf_charts": perf_charts,
        })
    except Exception as ex:
        return jsonify({"success": False, "error": str(ex)}), 500
