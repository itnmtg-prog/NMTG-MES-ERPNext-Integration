import csv
import re
import time
from io import BytesIO, StringIO
from datetime import date
from decimal import Decimal, InvalidOperation

from flask import Blueprint, render_template, session, redirect, url_for, send_file, request

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

import xlrd

from db import get_connection
from permission_utils import (
    is_gaurang_special_user,
    has_page_access,
    PAGE_RAW_MATERIAL_PLANNING,
)


raw_material_shortage_bp = Blueprint(
    "raw_material_shortage",
    __name__,
)


# RAW_MATERIAL_SHORTAGE_BULK_V2


def _clean(value):
    return str(value or "").strip()


def _material_key(value):
    return re.sub(
        r"\s+",
        "",
        _clean(value).lower(),
    )


# RAW_MATERIAL_ERP_STOCK_NET_SHORTAGE_V1
def _stock_uom_key(value):
    value = _clean(value).lower().replace(".", "")

    if value in ("no", "nos", "number", "numbers"):
        return "no"

    if value in ("mm", "millimeter", "millimeters"):
        return "mm"

    return value

def _is_forging_ring(material):
    material = _clean(material).lower()

    return (
        "forged" in material
        and "ring" in material
    ) or (
        "forging" in material
        and "ring" in material
    )


def _number_from_cut_size(value):
    match = re.search(
        r"[0-9]+(?:\.[0-9]+)?",
        _clean(value),
    )

    if not match:
        return None

    try:
        return Decimal(match.group(0))
    except InvalidOperation:
        return None


def _decimal_qty(value):
    try:
        return Decimal(str(value or 0))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


def _format_shortage_qty(value):
    try:
        value = Decimal(str(value or 0))
    except Exception:
        return str(value or "0")

    if value == value.to_integral():
        return f"{int(value):,}"

    formatted = f"{value:,.4f}"
    return formatted.rstrip("0").rstrip(".")




# ============================================================
# RM_PURCHASE_WEIGHT_KG_V1
#
# Purchase Weight is calculated from FINAL Purchase Shortage.
#
# Density:
#     7850 kg/m3
#
# Forged/Forging Ring:
#     excluded because Purchase Shortage is in Nos.
#
# Unsupported/ambiguous dimensions:
#     show "-"
# ============================================================

_STEEL_DENSITY = Decimal("7850")
_PI_DECIMAL = Decimal("3.141592653589793")
_SQRT3_OVER_2 = Decimal("0.8660254037844386")


def _purchase_weight_dimension_pair(material):
    text = _clean(material).upper()

    match = re.search(
        r"(?<![A-Z0-9])"
        r"([0-9]+(?:\.[0-9]+)?)"
        r"\s*[X?]\s*"
        r"([0-9]+(?:\.[0-9]+)?)",
        text,
    )

    if not match:
        return None

    try:
        return (
            Decimal(match.group(1)),
            Decimal(match.group(2)),
        )
    except InvalidOperation:
        return None


def _purchase_weight_mm_value(material):
    """
    Finds the last numeric dimension directly followed by MM.

    Example:
        ROUND BAR EN19 95 MM
                        ^^
    Does not accidentally use EN19.
    """
    text = _clean(material).upper()

    values = re.findall(
        r"(?<![A-Z0-9])"
        r"([0-9]+(?:\.[0-9]+)?)"
        r"\s*MM\b",
        text,
    )

    # RM_PARSER_NOSPACE_FALLBACK_V1
    # Handle concatenated names like "RoundBarEN940MM"
    # where grade runs into dimension with no spaces.
    # Try last 3 then last 2 digits before MM, accept if 20-300mm.
    if not values:
        mm_match = re.search(
            r"(\d{3,})\s*MM\b",
            text,
        )

        if mm_match:
            digits = mm_match.group(1)

            for dim_len in (3, 2):
                if len(digits) > dim_len:
                    candidate = digits[-dim_len:]
                    dim_val = int(candidate)

                    if 20 <= dim_val <= 300:
                        values = [candidate]
                        break

    if not values:
        return None

    try:
        return Decimal(
            values[-1]
        )
    except InvalidOperation:
        return None


def _purchase_weight_named_value(
    material,
    names,
):
    text = _clean(material).upper()

    name_pattern = "|".join(
        re.escape(name)
        for name in names
    )

    match = re.search(
        rf"(?:{name_pattern})"
        r"\s*[:=\-]?\s*"
        r"([0-9]+(?:\.[0-9]+)?)",
        text,
    )

    if not match:
        return None

    try:
        return Decimal(
            match.group(1)
        )
    except InvalidOperation:
        return None


def _calculate_purchase_weight_kg(
    material,
    uom,
    purchase_shortage,
):
    """
    Returns:
        weight_kg, calculation_type

    purchase_shortage is the FINAL Purchase Shortage,
    after ERP stock deduction.
    """

    material_text = _clean(
        material
    )

    shortage = _decimal_qty(
        purchase_shortage
    )

    # No material needs purchasing.
    if shortage <= 0:
        return Decimal("0"), "zero"

    # Explicitly excluded.
    if _is_forging_ring(
        material_text
    ):
        return None, "forging_ring"

    # All formulas below require purchase length in MM.
    if _stock_uom_key(uom) != "mm":
        return None, "unsupported_uom"

    text = material_text.upper()

    area_mm2 = None
    calculation_type = ""


    # --------------------------------------------------------
    # PIPE / TUBE / HOLLOW
    # Requires explicit OD and wall thickness.
    # --------------------------------------------------------

    if (
        "PIPE" in text
        or "TUBE" in text
        or "HOLLOW" in text
    ):

        od = _purchase_weight_named_value(
            material_text,
            (
                "OD",
                "O.D.",
                "OUTER DIA",
                "OUTER DIAMETER",
            ),
        )

        thickness = _purchase_weight_named_value(
            material_text,
            (
                "THK",
                "THICK",
                "THICKNESS",
                "WALL",
            ),
        )

        if (
            od is not None
            and thickness is not None
            and od > 0
            and thickness > 0
        ):

            inner_dia = (
                od
                - Decimal("2")
                * thickness
            )

            if inner_dia > 0:

                area_mm2 = (
                    _PI_DECIMAL
                    / Decimal("4")
                    * (
                        od * od
                        - inner_dia * inner_dia
                    )
                )

                calculation_type = "pipe"


    # --------------------------------------------------------
    # HEX BAR
    # Dimension = across flats
    # --------------------------------------------------------

    elif "HEX" in text:

        size = _purchase_weight_named_value(
            material_text,
            (
                "AF",
                "A/F",
                "HEX",
            ),
        )

        if size is None:
            size = _purchase_weight_mm_value(
                material_text
            )

        if (
            size is not None
            and size > 0
        ):

            area_mm2 = (
                _SQRT3_OVER_2
                * size
                * size
            )

            calculation_type = "hex"


    # --------------------------------------------------------
    # SQUARE BAR
    # --------------------------------------------------------

    elif (
        "SQUARE" in text
        or re.search(
            r"\bSQ\b",
            text,
        )
    ):

        pair = _purchase_weight_dimension_pair(
            material_text
        )

        if pair:

            side_a, side_b = pair

            if (
                side_a > 0
                and side_b > 0
            ):
                area_mm2 = (
                    side_a
                    * side_b
                )

        else:

            side = _purchase_weight_named_value(
                material_text,
                (
                    "SQUARE",
                    "SQ",
                ),
            )

            if side is None:
                side = _purchase_weight_mm_value(
                    material_text
                )

            if (
                side is not None
                and side > 0
            ):
                area_mm2 = (
                    side
                    * side
                )

        if area_mm2:
            calculation_type = "square"


    # --------------------------------------------------------
    # FLAT / PLATE / RECTANGULAR
    # Area = width x thickness
    # --------------------------------------------------------

    elif (
        "FLAT" in text
        or "PLATE" in text
        or "RECTANGULAR" in text
        or "RECT BAR" in text
    ):

        pair = _purchase_weight_dimension_pair(
            material_text
        )

        if pair:

            width, thickness = pair

            if (
                width > 0
                and thickness > 0
            ):

                area_mm2 = (
                    width
                    * thickness
                )

                calculation_type = "flat"


    # --------------------------------------------------------
    # ROUND BAR / ROUND / ROD
    #
    # Exact user formula:
    #
    # PI() * (D/1000/2)^2
    #      * (Purchase Shortage/1000)
    #      * 7850
    # --------------------------------------------------------

    elif (
        "ROUND" in text
        or "ROD" in text
    ):

        diameter = _purchase_weight_named_value(
            material_text,
            (
                "DIA",
                "DIAMETER",
                "?",
            ),
        )

        if diameter is None:

            pair = _purchase_weight_dimension_pair(
                material_text
            )

            if pair:
                diameter = pair[0]

        if diameter is None:

            diameter = _purchase_weight_mm_value(
                material_text
            )

        if (
            diameter is not None
            and diameter > 0
        ):

            radius = (
                diameter
                / Decimal("2")
            )

            area_mm2 = (
                _PI_DECIMAL
                * radius
                * radius
            )

            calculation_type = "round"


    # Unknown profile or unreliable dimensions.
    if (
        area_mm2 is None
        or area_mm2 <= 0
    ):
        return None, "unsupported"


    # area mm2 x length mm = volume mm3
    # 1 m3 = 1,000,000,000 mm3

    weight_kg = (
        area_mm2
        * shortage
        * _STEEL_DENSITY
        / Decimal("1000000000")
    )

    return (
        weight_kg,
        calculation_type,
    )


def _format_purchase_weight_kg(
    value,
):
    if value is None:
        return "-"

    value = _decimal_qty(
        value
    )

    return f"{value:,.2f}"



# RAW_MATERIAL_STOCK_UPLOAD_V1
# ============================================================
# ERP_QRS_FINAL_STRUCTURE_V2
#
# FINAL ERP IMPORT CONTRACT
#
# Q = Material / Item Details
# R = UOM
# S = Current Stock
#
# All other columns are ignored.
#
# Repeated rows are valid.
# Stock is grouped/summed by normalized Material + UOM.
# ============================================================

def _parse_erp_stock_xls(file_bytes):

    if not file_bytes:
        raise ValueError(
            "Uploaded ERP stock file is empty."
        )

    try:
        workbook = xlrd.open_workbook(
            file_contents=file_bytes
        )

    except Exception as exc:
        raise ValueError(
            "Unable to read ERP .xls file."
        ) from exc

    if workbook.nsheets <= 0:
        raise ValueError(
            "ERP stock file contains no worksheet."
        )

    sheet = workbook.sheet_by_index(0)

    # --------------------------------------------------------
    # Excel columns - zero based index
    #
    # Q = 16 = Material
    # R = 17 = UOM
    # S = 18 = Current Stock
    # --------------------------------------------------------

    MATERIAL_COL = 16
    UOM_COL = 17
    STOCK_COL = 18

    grouped = {}

    # ERP_QRS_DUPLICATE_ROW_FIX_V1
    #
    # Exact duplicate definition:
    #
    # normalized Material
    # + normalized UOM
    # + same Current Stock
    #
    # Example:
    #
    # EN19 ... | mm | 174.46
    # EN19 ... | mm | 174.46
    #
    # contributes only ONCE.
    #
    # Same Material + UOM with a DIFFERENT stock value is
    # still treated as a separate valid contribution.
    seen_source_rows = set()

    source_row_count = 0
    accepted_row_count = 0
    skipped_row_count = 0
    duplicate_row_count = 0

    for row_index in range(
        sheet.nrows
    ):

        values = sheet.row_values(
            row_index
        )

        # File row must at least contain column S.
        if len(values) <= STOCK_COL:
            skipped_row_count += 1
            continue

        material = _clean(
            values[MATERIAL_COL]
        )

        uom = _clean(
            values[UOM_COL]
        )

        stock_raw = values[
            STOCK_COL
        ]

        source_row_count += 1

        # ----------------------------------------------------
        # Ignore blank/non-data rows.
        # ----------------------------------------------------

        if not material or not uom:
            skipped_row_count += 1
            continue

        material_lower = (
            material
            .strip()
            .lower()
        )

        uom_lower = (
            uom
            .strip()
            .lower()
            .replace(".", "")
        )

        # ----------------------------------------------------
        # Ignore ERP header rows.
        # ----------------------------------------------------

        if (
            material_lower in (
                "item details",
                "item detail",
                "material",
                "material description",
            )
            and uom_lower in (
                "uom",
                "unit",
                "unit of measure",
            )
        ):
            skipped_row_count += 1
            continue

        # ----------------------------------------------------
        # Current Stock from Column S.
        # ----------------------------------------------------

        try:
            current_stock = Decimal(
                str(
                    stock_raw
                    if stock_raw not in (
                        None,
                        "",
                    )
                    else 0
                )
            )

        except (
            InvalidOperation,
            TypeError,
            ValueError,
        ):
            skipped_row_count += 1
            continue

        material_key = (
            _material_key(
                material
            )
        )

        uom_key = (
            _stock_uom_key(
                uom
            )
        )

        if (
            not material_key
            or not uom_key
        ):
            skipped_row_count += 1
            continue

        stock_key = (
            material_key,
            uom_key,
        )

        # ----------------------------------------------------
        # ERP_QRS_DUPLICATE_ROW_FIX_V1
        #
        # Ignore exact duplicate ERP source rows.
        #
        # Decimal equality also treats:
        #
        #     174.46
        #     174.460
        #
        # as the same numeric stock value.
        # ----------------------------------------------------

        source_duplicate_key = (
            material_key,
            uom_key,
            current_stock,
        )

        if source_duplicate_key in seen_source_rows:

            duplicate_row_count += 1

            continue

        seen_source_rows.add(
            source_duplicate_key
        )

        # ----------------------------------------------------
        # FIRST row for Material + UOM.
        # ----------------------------------------------------

        if stock_key not in grouped:

            display_uom = uom

            if uom_key == "mm":
                display_uom = "mm"

            elif uom_key == "no":
                display_uom = "No"

            grouped[
                stock_key
            ] = {
                # Item Code intentionally unused.
                "item_code": None,

                # Q
                "item_details": material,

                # R
                "uom": display_uom,

                # S - accumulated below
                "current_stock": Decimal("0"),

                # Not part of final ERP import.
                "rate": None,
                "stock_value": None,

                # Internal compatibility fields only.
                "item_category": "Raw Materials",
                "item_group": "ERP QRS Import",
            }

        # ----------------------------------------------------
        # ERP_QRS_DUPLICATE_ROW_FIX_V1
        #
        # Every UNIQUE Material + UOM + Stock source row
        # contributes.
        #
        # Exact repeated source rows are skipped above.
        #
        # Same Material + UOM with DIFFERENT stock values:
        #
        #     current stock += S
        # ----------------------------------------------------

        grouped[
            stock_key
        ]["current_stock"] += (
            current_stock
        )

        accepted_row_count += 1


    parsed_rows = list(
        grouped.values()
    )

    if not parsed_rows:
        raise ValueError(
            "No valid ERP stock data found in columns Q, R and S."
        )

    print(
        "[ERP QRS IMPORT] "
        f"RowsRead={source_row_count} "
        f"RowsAccepted={accepted_row_count} "
        f"RowsSkipped={skipped_row_count} "
        f"DuplicatesIgnored={duplicate_row_count} "
        f"MaterialUOMGroups={len(parsed_rows)}"
    )

    return parsed_rows


# ERP_STOCK_CSV_UPLOAD_V1
def _parse_erp_stock_csv(file_bytes):

    if not file_bytes:
        raise ValueError(
            "Uploaded ERP stock CSV file is empty."
        )

    text = None

    # Support common ERP / Excel CSV encodings.
    for encoding in (
        "utf-8-sig",
        "utf-16",
        "cp1252",
    ):
        try:
            text = file_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue

    if text is None:
        raise ValueError(
            "Unable to decode ERP CSV file."
        )

    # Detect comma, semicolon or tab delimited CSV.
    try:
        dialect = csv.Sniffer().sniff(
            text[:8192],
            delimiters=",;\t",
        )
    except csv.Error:
        dialect = csv.excel

    reader = csv.reader(
        StringIO(text),
        dialect,
    )

    # Same ERP contract as XLS:
    # Q = Material
    # R = UOM
    # S = Current Stock
    MATERIAL_COL = 16
    UOM_COL = 17
    STOCK_COL = 18

    grouped = {}
    seen_source_rows = set()

    source_row_count = 0
    accepted_row_count = 0
    skipped_row_count = 0
    duplicate_row_count = 0

    for values in reader:

        if len(values) <= STOCK_COL:
            skipped_row_count += 1
            continue

        material = _clean(
            values[MATERIAL_COL]
        )

        uom = _clean(
            values[UOM_COL]
        )

        stock_raw = values[
            STOCK_COL
        ]

        source_row_count += 1

        if not material or not uom:
            skipped_row_count += 1
            continue

        material_lower = (
            material
            .strip()
            .lower()
        )

        uom_lower = (
            uom
            .strip()
            .lower()
            .replace(".", "")
        )

        # Ignore ERP header rows.
        if (
            material_lower in (
                "item details",
                "item detail",
                "material",
                "material description",
            )
            and uom_lower in (
                "uom",
                "unit",
                "unit of measure",
            )
        ):
            skipped_row_count += 1
            continue

        try:
            stock_text = (
                str(stock_raw).strip()
                if stock_raw not in (None, "")
                else "0"
            )

            # Allow values such as 1,250.50.
            stock_text = stock_text.replace(",", "")

            current_stock = Decimal(
                stock_text
            )

        except (
            InvalidOperation,
            TypeError,
            ValueError,
        ):
            skipped_row_count += 1
            continue

        material_key = _material_key(
            material
        )

        uom_key = _stock_uom_key(
            uom
        )

        if (
            not material_key
            or not uom_key
        ):
            skipped_row_count += 1
            continue

        stock_key = (
            material_key,
            uom_key,
        )

        source_duplicate_key = (
            material_key,
            uom_key,
            current_stock,
        )

        # Same duplicate rule as XLS:
        # identical Material + UOM + Stock is counted once.
        if source_duplicate_key in seen_source_rows:
            duplicate_row_count += 1
            continue

        seen_source_rows.add(
            source_duplicate_key
        )

        if stock_key not in grouped:

            display_uom = uom

            if uom_key == "mm":
                display_uom = "mm"

            elif uom_key == "no":
                display_uom = "No"

            grouped[stock_key] = {
                "item_code": None,
                "item_details": material,
                "uom": display_uom,
                "current_stock": Decimal("0"),
                "rate": None,
                "stock_value": None,
                "item_category": "Raw Materials",
                "item_group": "ERP QRS Import",
            }

        grouped[
            stock_key
        ]["current_stock"] += (
            current_stock
        )

        accepted_row_count += 1

    parsed_rows = list(
        grouped.values()
    )

    if not parsed_rows:
        raise ValueError(
            "No valid ERP stock data found in CSV columns Q, R and S."
        )

    print(
        "[ERP QRS CSV IMPORT] "
        f"RowsRead={source_row_count} "
        f"RowsAccepted={accepted_row_count} "
        f"RowsSkipped={skipped_row_count} "
        f"DuplicatesIgnored={duplicate_row_count} "
        f"MaterialUOMGroups={len(parsed_rows)}"
    )

    return parsed_rows

def _load_active_stock_upload():
    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT
                id,
                original_filename,
                uploaded_by_user_id,
                uploaded_by_name,
                uploaded_at,
                row_count
            FROM raw_material_stock_uploads
            WHERE is_active = 1
            ORDER BY id DESC
            LIMIT 1
        """)

        return cursor.fetchone()

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()


# ============================================================
# RM_STAGE_TABS_ERP_STOCK_V1
#
# Read-only ERP Stock display for stage planning tabs.
#
# Raw Material Planning already receives ERP stock through
# _load_raw_material_shortage().
#
# This helper enriches Cutting Pending rows only.
# It does NOT deduct stock from Cutting Required.
# ============================================================

def _attach_active_erp_stock_display(rows):

    if not rows:
        return

    conn = None
    cursor = None

    try:

        conn = get_connection()

        cursor = conn.cursor(
            dictionary=True
        )

        cursor.execute("""
            SELECT
                s.item_details,
                s.uom,
                s.current_stock

            FROM raw_material_stock_items s

            WHERE s.upload_id = (
                SELECT id
                FROM raw_material_stock_uploads
                WHERE is_active = 1
                ORDER BY id DESC
                LIMIT 1
            )
        """)

        stock_rows = (
            cursor.fetchall()
            or []
        )


        # RM_STAGE_STOCK_SYNC_V1
        # Calculate consumption after active ERP upload.
        consumed_requirement = (
            _get_consumed_material_requirement(cursor)
        )

        stock_by_material = {}

        for stock_row in stock_rows:

            stock_key = (
                _material_key(
                    stock_row.get(
                        "item_details"
                    )
                ),
                _stock_uom_key(
                    stock_row.get(
                        "uom"
                    )
                ),
            )

            if not stock_key[0]:
                continue

            stock_by_material.setdefault(
                stock_key,
                Decimal("0"),
            )

            stock_by_material[
                stock_key
            ] += _decimal_qty(
                stock_row.get(
                    "current_stock"
                )
            )


        for row in rows:

            if row.get("is_total"):

                row["erp_stock"] = None
                row["erp_stock_display"] = ""

                continue


            stock_key = (
                _material_key(
                    row.get(
                        "material"
                    )
                ),
                _stock_uom_key(
                    row.get(
                        "uom"
                    )
                ),
            )


            if stock_key in stock_by_material:

                stock = (
                    stock_by_material[
                        stock_key
                    ]
                )

                consumed_qty = consumed_requirement.get(
                    stock_key,
                    Decimal("0")
                )

                stock = stock - consumed_qty

                if stock < Decimal("0"):
                    stock = Decimal("0")

                row["erp_stock"] = stock_by_material[stock_key]

                row["erp_stock_display"] = (
                    _format_shortage_qty(
                        stock_by_material[stock_key]
                    )
                )

                row["stock_matched"] = True

            else:

                row["erp_stock"] = None

                row["erp_stock_display"] = (
                    "Not Matched"
                )

                row["stock_matched"] = False


    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()




def _get_consumed_material_requirement(cursor):
    """
    Virtual raw-material consumption since the ACTIVE ERP snapshot.

    Normal material:
        Cutting -> next process = (Cut Size + 2) x Qty consumed
        next process -> Cutting = 0 consumed (automatically restored)

    Forged/Forging Ring:
        Raw Material -> first process = Qty consumed (UOM No.)
        first process -> Raw Material = 0 consumed (automatically restored)

    RM_ERP_STOCK_CONSUMPTION_WINDOW_V1
    Only movements that happened AFTER the active ERP snapshot was
    uploaded are counted. The snapshot already accounts for every
    quantity consumed before it was taken.

    This function ONLY calculates a virtual adjustment. It never
    updates the ERP stock snapshot.
    """

    cursor.execute("""
        SELECT uploaded_at
        FROM raw_material_stock_uploads
        WHERE is_active = 1
        ORDER BY id DESC
        LIMIT 1
    """)

    active_snapshot = cursor.fetchone()

    snapshot_at = (
        active_snapshot.get("uploaded_at")
        if active_snapshot
        else None
    )

    # No active snapshot means there is nothing to adjust against.
    if not snapshot_at:
        return {}

    # ------------------------------------------------------------
    # Stage history for every JC, read ONCE.
    # ------------------------------------------------------------

    cursor.execute("""
        SELECT
            job_card_no,
            LOWER(TRIM(process_name)) AS process_name,
            is_completed,
            out_time
        FROM job_card_process_days
        WHERE LOWER(TRIM(process_name))
              IN ('cutting', 'raw material')
    """)

    stage_history = {}

    for stage_row in (cursor.fetchall() or []):

        stage_history.setdefault(
            _clean(stage_row.get("job_card_no")),
            [],
        ).append(stage_row)

    cursor.execute("""
        SELECT
            ji.job_card_no,
            ji.material,
            ji.cutting_size,
            ji.so_qty,
            ji.wip_status
        FROM job_card_items ji
        WHERE COALESCE(ji.is_deleted, 0) = 0
    """)

    rows = cursor.fetchall() or []
    consumed = {}

    for row in rows:
        material = _clean(row.get("material"))
        current_wip = _clean(row.get("wip_status")).lower()

        if not material or not current_wip:
            continue

        processes = stage_history.get(
            _clean(row.get("job_card_no")),
            [],
        )

        forging = _is_forging_ring(material)

        # --------------------------------------------------------
        # IMPORTANT REVERSAL RULE
        # --------------------------------------------------------
        # Consumption is derived from the CURRENT stage, so a JC
        # sent back to Cutting / Raw Material stops being counted
        # on the next page load and the stock restores itself.
        # --------------------------------------------------------
        if forging:
            consume = current_wip != "raw material"
            boundary = "raw material"

        else:
            cutting_done = any(
                _clean(p.get("process_name")) == "cutting"
                and str(p.get("is_completed") or "").strip().lower()
                    in ("1", "true", "yes")
                for p in processes
            )

            consume = (
                cutting_done
                and current_wip not in (
                    "raw material",
                    "cutting",
                )
            )

            boundary = "cutting"

        if not consume:
            continue

        # --------------------------------------------------------
        # RM_ERP_STOCK_CONSUMPTION_WINDOW_V1
        # Count the movement only when the JC left the boundary
        # stage AFTER the active ERP snapshot was uploaded.
        # --------------------------------------------------------
        crossing_times = [
            p.get("out_time")
            for p in processes
            if _clean(p.get("process_name")) == boundary
            and p.get("out_time") is not None
        ]

        if not crossing_times:
            continue

        if max(crossing_times) <= snapshot_at:
            continue

        key = (
            _material_key(material),
            "no" if forging else "mm",
        )

        qty = _decimal_qty(row.get("so_qty"))

        consumed.setdefault(
            key,
            Decimal("0"),
        )

        if forging:
            # Forged/Forging Ring: Qty only. No Cut Size and no +2.
            consumed[key] += qty
            continue

        cut = _number_from_cut_size(
            row.get("cutting_size")
        )

        if cut is not None:
            consumed[key] += (
                cut + Decimal("2")
            ) * qty

    return consumed

# ============================================================
# RM_ERP_STOCK_EDIT_LATEST_UI_V1
# Latest manual ERP Stock edit for Purchase Planning.
# ============================================================

def _load_latest_erp_stock_edits():

    conn = None
    cursor = None
    result = {}

    try:

        conn = get_connection()

        cursor = conn.cursor(
            dictionary=True
        )

        cursor.execute("""
            SELECT
                l.material,
                l.uom,
                l.old_stock,
                l.new_stock,
                l.change_qty,
                l.edited_by_name,
                l.edited_at
            FROM raw_material_stock_edit_log l

            INNER JOIN (
                SELECT
                    LOWER(
                        REGEXP_REPLACE(
                            TRIM(material),
                            '[[:space:]]+',
                            ''
                        )
                    ) AS material_key,

                    LOWER(
                        REPLACE(
                            REPLACE(
                                TRIM(uom),
                                '.',
                                ''
                            ),
                            ' ',
                            ''
                        )
                    ) AS uom_key,

                    MAX(id) AS latest_id

                FROM raw_material_stock_edit_log

                WHERE upload_id = (
                    SELECT id
                    FROM raw_material_stock_uploads
                    WHERE is_active = 1
                    ORDER BY id DESC
                    LIMIT 1
                )

                GROUP BY
                    LOWER(
                        REGEXP_REPLACE(
                            TRIM(material),
                            '[[:space:]]+',
                            ''
                        )
                    ),

                    LOWER(
                        REPLACE(
                            REPLACE(
                                TRIM(uom),
                                '.',
                                ''
                            ),
                            ' ',
                            ''
                        )
                    )
            ) latest
              ON latest.latest_id = l.id
        """)

        for edit in (
            cursor.fetchall()
            or []
        ):

            key = (
                _material_key(
                    edit.get("material")
                ),
                _stock_uom_key(
                    edit.get("uom")
                ),
            )

            edited_at = edit.get(
                "edited_at"
            )

            result[key] = {
                "old_stock": edit.get(
                    "old_stock"
                ),

                "new_stock": edit.get(
                    "new_stock"
                ),

                "change_qty": edit.get(
                    "change_qty"
                ),

                "edited_by_name": _clean(
                    edit.get(
                        "edited_by_name"
                    )
                ),

                "edited_at": edited_at,

                "edited_at_display": (
                    edited_at.strftime(
                        "%d-%m-%y %I:%M %p"
                    )
                    if edited_at
                    else ""
                ),
            }

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()

    return result


def _load_raw_material_shortage(cutting_rows=None):
    started = time.perf_counter()

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        # ------------------------------------------------------------
        # 1. Fetch current Raw Material-pending JCs ONCE
        # ------------------------------------------------------------

        cursor.execute("""
            SELECT
                ji.job_card_no,
                # RAW_MATERIAL_SHORTAGE_ITEM_COUNT_V1
                ji.item_name AS item_name,
                jc.child_code,
                # RAW_MATERIAL_SHORTAGE_JC_PLAN_TOTAL_V1
                NULLIF(TRIM(jc.so_no), '') AS so_no,
                ji.so_qty AS qty,
                NULLIF(TRIM(ji.material), '') AS jc_material,
                NULLIF(TRIM(ji.cutting_size), '') AS jc_cut_size,

                MAX(jpd.in_time) AS rm_in_time,

                GREATEST(
                    DATEDIFF(
                        CURDATE(),
                        DATE(MAX(jpd.in_time))
                    ),
                    0
                ) AS days_in_stage

            FROM job_card_items ji

            JOIN job_cards jc
                ON BINARY jc.job_card_no
                 = BINARY ji.job_card_no

            JOIN job_card_process_days jpd
                ON BINARY jpd.job_card_no
                 = BINARY ji.job_card_no
               AND LOWER(TRIM(jpd.process_name))
                   = 'raw material'
               AND jpd.in_time IS NOT NULL
               AND jpd.out_time IS NULL
               AND COALESCE(jpd.is_completed, 0) = 0

            WHERE COALESCE(ji.is_deleted, 0) = 0
              AND LOWER(TRIM(ji.wip_status))
                  = 'raw material'

              AND ji.job_card_no <> '0000112671'

            GROUP BY
                ji.id,
                ji.job_card_no,
                ji.item_name,
                jc.child_code,
                jc.so_no,
                ji.so_qty,
                ji.material,
                ji.cutting_size
        """)

        pending_rows = cursor.fetchall() or []

        # RM_CUTTING_COMBINED_REQUIREMENT_V1
        # Do not return when RM Pending is empty.
        # Cutting-only materials must also appear in the
        # combined Material Planning requirement.

        # ============================================================
        # RAW_MATERIAL_ERP_STOCK_NET_SHORTAGE_V1
        # Latest successful ERP stock snapshot
        # ============================================================

        cursor.execute("""
            SELECT
                s.id AS stock_item_id,
                s.item_code,
                s.item_details,
                s.uom,
                s.current_stock,
                s.planning_remark
            FROM raw_material_stock_items s
            WHERE s.upload_id = (
                SELECT id
                FROM raw_material_stock_uploads
                WHERE is_active = 1
                ORDER BY id DESC
                LIMIT 1
            )
        """)

        active_stock_rows = cursor.fetchall() or []

        consumed_requirement = (
            _get_consumed_material_requirement(
                cursor
            )
        )

        # RM_RECEIPT_STATUS_V1 - status is independent of ERP stock.
        cursor.execute("""
            SELECT material_key, uom_key, is_received
            FROM raw_material_receipt_status
        """)
        receipt_status_by_key = {
            (r["material_key"], r["uom_key"]): bool(r["is_received"])
            for r in (cursor.fetchall() or [])
        }

        # RM_PLANNING_INLINE_EDIT_V1
        stock_by_material = {}

        for stock_row in active_stock_rows:

            stock_material_key = _material_key(
                stock_row.get("item_details")
            )

            stock_uom_key = _stock_uom_key(
                stock_row.get("uom")
            )

            if not stock_material_key:
                continue

            stock_key = (
                stock_material_key,
                stock_uom_key,
            )

            bucket = stock_by_material.setdefault(
                stock_key,
                {
                    "stock": Decimal("0"),
                    "rows": [],
                    "remarks": [],
                },
            )

            bucket["stock"] += _decimal_qty(
                stock_row.get("current_stock")
            )

            bucket["rows"].append(
                stock_row
            )

            remark = _clean(
                stock_row.get("planning_remark")
            )

            if (
                remark
                and remark not in bucket["remarks"]
            ):
                bucket["remarks"].append(
                    remark
                )

        # ------------------------------------------------------------
        # 2. Collect only child codes that need historical BOM fallback
        # ------------------------------------------------------------

        fallback_codes = []

        for row in pending_rows:
            if (
                not _clean(row.get("jc_material"))
                or not _clean(row.get("jc_cut_size"))
            ):
                child_code = _clean(
                    row.get("child_code")
                )

                if child_code:
                    fallback_codes.append(
                        child_code
                    )

        fallback_codes = list(
            dict.fromkeys(fallback_codes)
        )

        bom_by_parent = {}

        # ------------------------------------------------------------
        # 3. Fetch all relevant BOM candidates together
        # ------------------------------------------------------------

        if fallback_codes:
            placeholders = ",".join(
                ["%s"] * len(fallback_codes)
            )

            cursor.execute(
                f"""
                SELECT
                    bl.id,
                    bl.parent_code,
                    bl.child_code,
                    NULLIF(
                        TRIM(bl.cutting_size),
                        ''
                    ) AS cutting_size,
                    NULLIF(
                        TRIM(i.item_description),
                        ''
                    ) AS material

                FROM bom_links bl

                LEFT JOIN items i
                    ON BINARY i.item_code
                     = BINARY bl.child_code

                WHERE bl.make_buy = 'I'
                  AND COALESCE(
                        bl.is_alternate,
                        0
                      ) = 0

                  AND BINARY bl.parent_code IN (
                      {placeholders}
                  )

                ORDER BY
                    bl.parent_code,
                    bl.id
                """,
                tuple(fallback_codes),
            )

            for bom in cursor.fetchall() or []:
                parent_code = _clean(
                    bom.get("parent_code")
                )

                bom_by_parent.setdefault(
                    parent_code,
                    [],
                ).append(bom)

        # ------------------------------------------------------------
        # 4. Resolve effective source + calculate in Python
        # ------------------------------------------------------------

        grouped = {}

        for row in pending_rows:

            child_code = _clean(
                row.get("child_code")
            )

            candidates = bom_by_parent.get(
                child_code,
                [],
            )

            jc_material = _clean(
                row.get("jc_material")
            )

            jc_cut_size = _clean(
                row.get("jc_cut_size")
            )

            # Material priority:
            # JC/PDF first -> old BOM fallback
            effective_material = jc_material

            if not effective_material:
                for candidate in candidates:
                    material = _clean(
                        candidate.get("material")
                    )

                    if material:
                        effective_material = material
                        break

            if not effective_material:
                continue

            # Cut Size priority:
            # JC/PDF first -> matching BOM -> first usable BOM
            effective_cut_size = jc_cut_size

            if (
                not effective_cut_size
                and not _is_forging_ring(
                    effective_material
                )
            ):
                material_match_key = _material_key(
                    effective_material
                )

                for candidate in candidates:
                    candidate_material = _clean(
                        candidate.get("material")
                    )

                    candidate_cut = _clean(
                        candidate.get("cutting_size")
                    )

                    if (
                        candidate_cut
                        and _material_key(
                            candidate_material
                        ) == material_match_key
                    ):
                        effective_cut_size = (
                            candidate_cut
                        )
                        break

                if not effective_cut_size:
                    for candidate in candidates:
                        candidate_cut = _clean(
                            candidate.get(
                                "cutting_size"
                            )
                        )

                        if candidate_cut:
                            effective_cut_size = (
                                candidate_cut
                            )
                            break

            qty = _decimal_qty(
                row.get("qty")
            )

            if _is_forging_ring(
                effective_material
            ):
                required_qty = qty
                uom = "No"

            else:
                cut_size = _number_from_cut_size(
                    effective_cut_size
                )

                if cut_size is None:
                    continue

                required_qty = (
                    cut_size + Decimal("2")
                ) * qty

                uom = "mm"

            key = _material_key(
                effective_material
            )

            days = int(
                row.get("days_in_stage")
                or 0
            )

            if key not in grouped:
                grouped[key] = {
                    "material": effective_material,
                    "uom": uom,
                    "shortage_qty": Decimal("0"),
                    # RAW_MATERIAL_SHORTAGE_QTY_COLUMN_V1
                    "input_qty": Decimal("0"),
                    # RAW_MATERIAL_SHORTAGE_JC_PLAN_TOTAL_V1
                    "so_job_cards": set(),
                    "advance_job_cards": set(),
                    # RAW_MATERIAL_SHORTAGE_ITEM_COUNT_V1
                    "item_names": set(),
                    "days_in_stage": days,
                    # PP_SO_ADVANCE_SPLIT_ROW_V1
                    "so_item_count": 0,
                    "advance_item_count": 0,
                    "so_input_qty": Decimal("0"),
                    "advance_input_qty": Decimal("0"),
                }

            grouped[key]["shortage_qty"] += (
                required_qty
            )

            # RAW_MATERIAL_SHORTAGE_QTY_COLUMN_V1
            # Same Qty used in (Cut Size + 2) x Qty
            grouped[key]["input_qty"] += qty

            # RAW_MATERIAL_SHORTAGE_JC_PLAN_TOTAL_V1
            job_card_no = _clean(
                row.get("job_card_no")
            )

            if job_card_no:
                if _clean(row.get("so_no")):
                    grouped[key]["so_job_cards"].add(
                        job_card_no
                    )
                    # PP_SO_ADVANCE_SPLIT_ROW_V1
                    grouped[key]["so_item_count"] += 1
                    grouped[key]["so_input_qty"] += qty
                else:
                    grouped[key]["advance_job_cards"].add(
                        job_card_no
                    )
                    # PP_SO_ADVANCE_SPLIT_ROW_V1
                    grouped[key]["advance_item_count"] += 1
                    grouped[key]["advance_input_qty"] += qty

            # RAW_MATERIAL_SHORTAGE_ITEM_COUNT_V1
            item_name = _clean(row.get("item_name"))
            if item_name:
                grouped[key]["item_names"].add(item_name)

            grouped[key]["days_in_stage"] = max(
                grouped[key]["days_in_stage"],
                days,
            )

        # ========================================================
        # RM_PURCHASE_CONSUMPTION_BOUNDARY_V2
        #
        # Purchase Planning includes CURRENT:
        #
        #   1. Raw Material-stage requirement
        #   2. Cutting-stage requirement
        #
        # Raw Material -> Cutting:
        #       NO material consumption.
        #
        # Cutting -> Next Process:
        #       material is consumed.
        #
        # Current Cutting-stage RM Requirement:
        #
        #       Cutting Required + (2 mm x Qty)
        #
        # where:
        #
        #       Cutting Required = Cut Size x Qty
        #
        # Therefore:
        #
        #       RM Requirement = (Cut Size + 2) x Qty
        #
        # Once JC moves beyond Cutting, it is no longer present
        # in cutting_rows, so this requirement automatically
        # reduces by the consumed quantity.
        # ========================================================

        for rm_row in grouped.values():

            rm_row["rm_required_qty"] = (
                rm_row.get(
                    "shortage_qty",
                    Decimal("0"),
                )
                or Decimal("0")
            )

            rm_row["cutting_required_qty"] = Decimal("0")
            rm_row["cutting_item_count"] = 0


        # --------------------------------------------------------
        # Merge current Cutting-stage JCs into RM requirement.
        # --------------------------------------------------------

        for cutting_row in (cutting_rows or []):

            # _load_cutting_pending() contains a TOTAL row.
            # Never treat TOTAL as a material.
            if cutting_row.get("is_total"):
                continue

            material = _clean(
                cutting_row.get("material")
            )

            if not material:
                continue

            uom_key = _stock_uom_key(
                cutting_row.get("uom")
            )

            # Normal Cutting material is dimensional material.
            if (
                uom_key != "mm"
                or _is_forging_ring(material)
            ):
                continue

            cutting_required = _decimal_qty(
                cutting_row.get(
                    "cutting_required"
                )
            )

            cutting_qty = _decimal_qty(
                cutting_row.get(
                    "input_qty"
                )
            )

            # Cutting Required = Cut Size x Qty
            #
            # RM Requirement:
            #     (Cut Size + 2) x Qty
            #
            # therefore:
            #     Cutting Required + (2 x Qty)
            cutting_rm_requirement = (
                cutting_required
                + (
                    Decimal("2")
                    * cutting_qty
                )
            )

            key = _material_key(material)

            if key not in grouped:

                grouped[key] = {
                    "material": material,
                    "uom": "mm",
                    "shortage_qty": Decimal("0"),
                    "input_qty": Decimal("0"),
                    "so_job_cards": set(),
                    "advance_job_cards": set(),
                    "item_names": set(),
                    "days_in_stage": int(
                        cutting_row.get(
                            "days_in_stage"
                        )
                        or 0
                    ),
                    "rm_required_qty": Decimal("0"),
                    "cutting_required_qty": Decimal("0"),
                    "cutting_item_count": 0,
                    # PP_SO_ADVANCE_SPLIT_ROW_V1
                    "so_item_count": 0,
                    "advance_item_count": 0,
                    "so_input_qty": Decimal("0"),
                    "advance_input_qty": Decimal("0"),
                }

            # Main Purchase Planning RM Requirement
            grouped[key]["shortage_qty"] += (
                cutting_rm_requirement
            )

            grouped[key]["rm_required_qty"] += (
                cutting_rm_requirement
            )

            grouped[key]["cutting_required_qty"] += (
                cutting_required
            )

            grouped[key]["input_qty"] += (
                cutting_qty
            )

            grouped[key]["cutting_item_count"] += int(
                cutting_row.get(
                    "item_count",
                    0,
                )
                or 0
            )

            # PP_SO_ADVANCE_SPLIT_ROW_V1
            grouped[key]["so_item_count"] += int(
                cutting_row.get("so_item_count", 0) or 0
            )
            grouped[key]["advance_item_count"] += int(
                cutting_row.get("advance_item_count", 0) or 0
            )
            grouped[key]["so_input_qty"] += (
                cutting_row.get("so_input_qty", Decimal("0")) or Decimal("0")
            )
            grouped[key]["advance_input_qty"] += (
                cutting_row.get("advance_input_qty", Decimal("0")) or Decimal("0")
            )

            grouped[key]["so_job_cards"].update(
                cutting_row.get(
                    "so_job_cards",
                    set(),
                )
                or set()
            )

            grouped[key]["advance_job_cards"].update(
                cutting_row.get(
                    "advance_job_cards",
                    set(),
                )
                or set()
            )

            grouped[key]["days_in_stage"] = max(
                int(
                    grouped[key].get(
                        "days_in_stage",
                        0,
                    )
                    or 0
                ),
                int(
                    cutting_row.get(
                        "days_in_stage",
                        0,
                    )
                    or 0
                ),
            )


        rows = list(grouped.values())

        rows.sort(
            key=lambda row: (
                -row["days_in_stage"],
                row["material"].lower(),
            )
        )

        for row in rows:

            # ========================================================
            # RAW_MATERIAL_ERP_STOCK_NET_SHORTAGE_V1
            #
            # Existing shortage_qty at this point is the original
            # JMS gross requirement. Preserve it as required_qty.
            # Only now apply the latest ERP stock.
            # ========================================================

            required_qty = (
                row.get("shortage_qty")
                or Decimal("0")
            )

            row["required_qty"] = required_qty
            row["required_display"] = (
                _format_shortage_qty(
                    required_qty
                )
            )

            # RM_CUTTING_COMBINED_REQUIREMENT_V1
            row["rm_required_display"] = (
                _format_shortage_qty(
                    row.get(
                        "rm_required_qty",
                        0,
                    )
                )
            )

            row["cutting_required_display"] = (
                _format_shortage_qty(
                    row.get(
                        "cutting_required_qty",
                        0,
                    )
                )
            )

            stock_key = (
                _material_key(
                    row.get("material")
                ),
                _stock_uom_key(
                    row.get("uom")
                ),
            )

            row["material_received"] = receipt_status_by_key.get(
                stock_key, False
            )

            stock_bucket = stock_by_material.get(
                stock_key
            )

            if stock_bucket:

                # ----------------------------------------------------
                # ERP SNAPSHOT vs VIRTUAL ERP STOCK
                # ----------------------------------------------------
                # base_erp_stock is the uploaded/manual ERP snapshot.
                # adjusted_erp_stock is display/planning stock only.
                # The database snapshot is NEVER changed by this logic.
                # ----------------------------------------------------
                base_erp_stock = (
                    stock_bucket.get("stock")
                    or Decimal("0")
                )

                consumed_qty = (
                    consumed_requirement.get(
                        stock_key,
                        Decimal("0"),
                    )
                    or Decimal("0")
                )

                adjusted_erp_stock = (
                    base_erp_stock - consumed_qty
                )

                if adjusted_erp_stock < Decimal("0"):
                    adjusted_erp_stock = Decimal("0")

                matched_rows = (
                    stock_bucket.get("rows")
                    or []
                )

                remarks = (
                    stock_bucket.get("remarks")
                    or []
                )

                row["stock_matched"] = True

                # RM_ERP_STOCK_VIRTUAL_CONSUMPTION_V1
                #
                # ERP Stock shows the active snapshot LESS material
                # consumed since that snapshot was uploaded.
                #
                # JC leaves Cutting        -> stock reduces
                # JC returns to Cutting    -> stock restores
                #
                # Consumption is recalculated from the CURRENT stage
                # on every page load, so the restore is automatic.
                #
                # Clamped at 0. Stock never displays negative.
                #
                # erp_stock_base stays the true snapshot value because
                # the inline editor and the edit audit log write
                # against the snapshot, not against this adjusted view.
                row["erp_stock_base"] = base_erp_stock
                row["erp_stock"] = base_erp_stock

                row["erp_stock_display"] = (
                    _format_shortage_qty(
                        base_erp_stock
                    )
                )

                row["erp_stock_consumed_qty"] = (
                    consumed_qty
                )

                row["stock_match_count"] = len(
                    matched_rows
                )

                row["stock_editable"] = (
                    len(matched_rows) == 1
                )

                row["stock_item_id"] = (
                    matched_rows[0].get(
                        "stock_item_id"
                    )
                    if len(matched_rows) == 1
                    else None
                )

                row["planning_remark"] = (
                    remarks[0]
                    if remarks
                    else ""
                )

                # RM_ERP_STOCK_VIRTUAL_CONSUMPTION_V1
                #
                # RM Requirement falls when a JC leaves Cutting.
                # ERP Stock falls by the same quantity.
                # Purchase Shortage therefore stays unchanged.
                final_shortage = (
                    required_qty - adjusted_erp_stock
                )

                if final_shortage < Decimal("0"):
                    final_shortage = Decimal("0")

                row["shortage_qty"] = (
                    final_shortage
                )

            else:
                # No ERP match yet.
                # User may create a manual active-snapshot row
                # directly from Material Planning.
                row["stock_matched"] = False
                row["erp_stock"] = None
                row["erp_stock_base"] = None
                row["erp_stock_display"] = (
                    "Not Matched"
                )

                row["erp_stock_consumed_qty"] = Decimal("0")
                row["stock_match_count"] = 0
                row["stock_editable"] = True
                row["stock_item_id"] = None
                row["planning_remark"] = ""

                row["shortage_qty"] = (
                    required_qty
                )

            # PURCHASE_SHORTAGE_DISPLAY_FIX_V1
            row["shortage_display"] = (
                _format_shortage_qty(
                    row.get(
                        "shortage_qty",
                        Decimal("0"),
                    )
                )
            )

            # RM_PURCHASE_WEIGHT_KG_V1
            (
                row["purchase_weight_kg"],
                row["purchase_weight_type"],
            ) = _calculate_purchase_weight_kg(
                row.get("material"),
                row.get("uom"),
                row.get("shortage_qty"),
            )

            row["purchase_weight_display"] = (
                _format_purchase_weight_kg(
                    row.get(
                        "purchase_weight_kg"
                    )
                )
            )

            # RAW_MATERIAL_SHORTAGE_QTY_COLUMN_V1
            row["input_qty_display"] = (
                _format_shortage_qty(
                    row.get("input_qty", 0)
                )
            )

            # RAW_MATERIAL_SHORTAGE_JC_PLAN_TOTAL_V1
            so_count = len(
                row.get("so_job_cards", set())
            )

            advance_count = len(
                row.get("advance_job_cards", set())
            )

            # RAW_MATERIAL_SHORTAGE_JC_PLAN_DISPLAY_V2
            if so_count > 0 and advance_count > 0:
                row["jc_plan_display"] = (
                    f"{so_count} SO / Advance Plan"
                )
            elif so_count > 0:
                row["jc_plan_display"] = f"{so_count} SO"
            elif advance_count > 0:
                row["jc_plan_display"] = "Advance Plan"
            else:
                row["jc_plan_display"] = ""

            # RAW_MATERIAL_SHORTAGE_ITEM_COUNT_V1
            # RM_CUTTING_COMBINED_REQUIREMENT_V1
            row["item_count"] = (
                len(
                    row.get(
                        "item_names",
                        set(),
                    )
                )
                + int(
                    row.get(
                        "cutting_item_count",
                        0,
                    )
                    or 0
                )
            )
            row["item_count_display"] = str(
                row["item_count"]
            )


        # ========================================================
        # RAW_MATERIAL_SHORTAGE_JC_PLAN_TOTAL_V1
        # TOTAL FIRST ROW
        # ========================================================

        total_input_qty = sum(
            (
                row.get("input_qty")
                or Decimal("0")
            )
            for row in rows
        )

        total_shortage_by_uom = {}
        total_so_job_cards = set()
        total_advance_job_cards = set()

        for row in rows:
            row_uom = row.get("uom") or ""
            total_shortage_by_uom.setdefault(
                row_uom,
                Decimal("0"),
            )

            total_shortage_by_uom[row_uom] += (
                row.get("shortage_qty")
                or Decimal("0")
            )

            total_so_job_cards.update(
                row.get("so_job_cards", set())
            )

            total_advance_job_cards.update(
                row.get("advance_job_cards", set())
            )

        if len(total_shortage_by_uom) == 1:
            total_uom, total_shortage_qty = next(
                iter(total_shortage_by_uom.items())
            )

            total_shortage_display = (
                _format_shortage_qty(
                    total_shortage_qty
                )
            )

        else:
            total_uom = ""
            total_shortage_qty = None
            total_shortage_display = ""

        # RAW_MATERIAL_SHORTAGE_JC_PLAN_DISPLAY_V2
        total_so_count = len(total_so_job_cards)
        total_advance_count = len(total_advance_job_cards)

        if total_so_count > 0 and total_advance_count > 0:
            total_jc_plan_display = (
                f"{total_so_count} SO / Advance Plan"
            )
        elif total_so_count > 0:
            total_jc_plan_display = f"{total_so_count} SO"
        elif total_advance_count > 0:
            total_jc_plan_display = "Advance Plan"
        else:
            total_jc_plan_display = ""

        # RAW_MATERIAL_SHORTAGE_ITEM_TOTAL_V1
        total_item_count = sum(
            int(row.get("item_count") or 0)
            for row in rows
        )

        # PP_SO_ADVANCE_SPLIT_ROW_V1
        pp_total_so_items = sum(
            int(row.get("so_item_count") or 0)
            for row in rows
        )
        pp_total_adv_items = sum(
            int(row.get("advance_item_count") or 0)
            for row in rows
        )
        pp_total_so_qty = sum(
            (row.get("so_input_qty") or Decimal("0"))
            for row in rows
        )
        pp_total_adv_qty = sum(
            (row.get("advance_input_qty") or Decimal("0"))
            for row in rows
        )

        # RM_PURCHASE_WEIGHT_KG_V1
        total_purchase_weight_kg = sum(
            (
                row.get("purchase_weight_kg")
                or Decimal("0")
            )
            for row in rows
            if row.get(
                "purchase_weight_kg"
            ) is not None
        )

        # If a normal MM-based material needs purchasing
        # but cannot be calculated safely, do not display
        # a misleading partial total.
        purchase_weight_incomplete = any(
            (
                not _is_forging_ring(
                    row.get("material")
                )
                and _stock_uom_key(
                    row.get("uom")
                ) == "mm"
                and (
                    row.get("shortage_qty")
                    or Decimal("0")
                ) > 0
                and row.get(
                    "purchase_weight_kg"
                ) is None
            )
            for row in rows
        )

        total_purchase_weight_display = (
            "-"
            if purchase_weight_incomplete
            else _format_purchase_weight_kg(
                total_purchase_weight_kg
            )
        )

        total_row = {
            "material": "TOTAL",
            "uom": total_uom,
            "required_qty": None,
            "required_display": "",
            "erp_stock": None,
            "erp_stock_base": None,
            "erp_stock_display": "",
            "erp_stock_consumed_qty": Decimal("0"),
            "stock_matched": False,
            "stock_match_count": 0,
            "stock_editable": False,
            "stock_item_id": None,
            "planning_remark": "",
            "shortage_qty": total_shortage_qty,
            "shortage_display": total_shortage_display,

            # RM_PURCHASE_WEIGHT_KG_V1
            "purchase_weight_kg": (
                None
                if purchase_weight_incomplete
                else total_purchase_weight_kg
            ),
            "purchase_weight_display": (
                total_purchase_weight_display
            ),
            "purchase_weight_type": "total",

            "input_qty": total_input_qty,
            "input_qty_display": _format_shortage_qty(
                total_input_qty
            ),
            "jc_plan_display": total_jc_plan_display,
            "item_count": total_item_count,
            "item_count_display": str(total_item_count),
            "days_in_stage": "",
            "is_total": True,
        }

        rows.insert(0, total_row)

        # PP_SO_ADVANCE_SPLIT_ROW_V1
        if pp_total_so_items > 0 or pp_total_adv_items > 0:

            _pp_so_lbl = (
                str(pp_total_so_items) + " SO"
                if pp_total_so_items > 0
                else ""
            )

            _pp_adv_lbl = (
                str(pp_total_adv_items) + " Adv"
                if pp_total_adv_items > 0
                else ""
            )

            _pp_split_items = (
                _pp_so_lbl + " / " + _pp_adv_lbl
                if _pp_so_lbl and _pp_adv_lbl
                else _pp_so_lbl or _pp_adv_lbl
            )

            _pp_so_qty_lbl = (
                _format_shortage_qty(pp_total_so_qty) + " SO"
                if pp_total_so_items > 0
                else ""
            )

            _pp_adv_qty_lbl = (
                _format_shortage_qty(pp_total_adv_qty) + " Adv"
                if pp_total_adv_items > 0
                else ""
            )

            _pp_split_qty = (
                _pp_so_qty_lbl + " / " + _pp_adv_qty_lbl
                if _pp_so_qty_lbl and _pp_adv_qty_lbl
                else _pp_so_qty_lbl or _pp_adv_qty_lbl
            )

            rows.insert(1, {
                "material": "",
                "uom": "",
                "required_qty": None,
                "required_display": "",
                "erp_stock": None,
                "erp_stock_base": None,
                "erp_stock_display": "",
                "erp_stock_consumed_qty": Decimal("0"),
                "stock_matched": False,
                "stock_match_count": 0,
                "stock_editable": False,
                "stock_item_id": None,
                "planning_remark": "",
                "shortage_qty": None,
                "shortage_display": "",
                "purchase_weight_kg": None,
                "purchase_weight_display": "",
                "purchase_weight_type": "",
                "input_qty": None,
                "input_qty_display": _pp_split_qty,
                "item_count": None,
                "item_count_display": _pp_split_items,
                "jc_plan_display": "",
                "days_in_stage": "",
                "is_total": True,
                "is_split_row": True,
                "erp_stock_edit": None,
            })

        elapsed = time.perf_counter() - started

        print(
            "[Raw Material Shortage] "
            f"Pending={len(pending_rows)} "
            f"BOMCodes={len(fallback_codes)} "
            f"Materials={len(rows)} "
            f"Time={elapsed:.3f}s"
        )

        # ====================================================
        # RM_ERP_STOCK_EDIT_ATTACH_UI_V1
        #
        # Attach latest manual ERP Stock edit to each
        # Purchase Planning material row.
        # ====================================================

        latest_stock_edits = (
            _load_latest_erp_stock_edits()
        )

        for planning_row in rows:

            if planning_row.get("is_total"):

                planning_row[
                    "erp_stock_edit"
                ] = None

                continue

            edit_key = (
                _material_key(
                    planning_row.get(
                        "material"
                    )
                ),
                _stock_uom_key(
                    planning_row.get(
                        "uom"
                    )
                ),
            )

            planning_row[
                "erp_stock_edit"
            ] = latest_stock_edits.get(
                edit_key
            )

        return rows

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()



# ============================================================
# CUTTING_PENDING_LOCAL_MERGE_V1
# Selectively merged from SERVER.
# Does not modify Raw Material / ERP stock calculation.
# ============================================================

# CUTTING_PENDING_LOADER_V1
def _load_cutting_pending():
    started = time.perf_counter()

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT
                ji.job_card_no,
                ji.item_name AS item_name,
                NULLIF(TRIM(jc.so_no), '') AS so_no,
                jc.child_code,

                COALESCE(
                    ji.job_card_qty,
                    ji.so_qty,
                    0
                ) AS qty,

                NULLIF(
                    TRIM(ji.material),
                    ''
                ) AS jc_material,

                NULLIF(
                    TRIM(ji.cutting_size),
                    ''
                ) AS jc_cut_size,

                MAX(jpd.in_time) AS cutting_in_time,

                GREATEST(
                    DATEDIFF(
                        CURDATE(),
                        DATE(MAX(jpd.in_time))
                    ),
                    0
                ) AS days_in_stage

            FROM job_card_items ji

            JOIN job_cards jc
              ON BINARY jc.job_card_no
               = BINARY ji.job_card_no

            JOIN job_card_process_days jpd
              ON BINARY jpd.job_card_no
               = BINARY ji.job_card_no

             AND LOWER(
                    TRIM(jpd.process_name)
                 ) = 'cutting'

             AND jpd.in_time IS NOT NULL
             AND jpd.out_time IS NULL
             AND COALESCE(
                    jpd.is_completed,
                    0
                 ) = 0

            WHERE COALESCE(
                    ji.is_deleted,
                    0
                  ) = 0

              AND LOWER(
                    TRIM(ji.wip_status)
                  ) = 'cutting'

            GROUP BY
                ji.id,
                ji.job_card_no,
                ji.item_name,
                jc.so_no,
                jc.child_code,
                ji.job_card_qty,
                ji.so_qty,
                ji.material,
                ji.cutting_size
        """)

        pending_rows = cursor.fetchall() or []

        if not pending_rows:
            return []

        fallback_codes = []

        for row in pending_rows:
            if (
                not _clean(row.get("jc_material"))
                or not _clean(row.get("jc_cut_size"))
            ):
                child_code = _clean(
                    row.get("child_code")
                )

                if child_code:
                    fallback_codes.append(
                        child_code
                    )

        fallback_codes = list(
            dict.fromkeys(fallback_codes)
        )

        bom_by_parent = {}

        if fallback_codes:
            placeholders = ",".join(
                ["%s"] * len(fallback_codes)
            )

            cursor.execute(
                f"""
                SELECT
                    bl.id,
                    bl.parent_code,
                    bl.child_code,

                    NULLIF(
                        TRIM(bl.cutting_size),
                        ''
                    ) AS cutting_size,

                    NULLIF(
                        TRIM(i.item_description),
                        ''
                    ) AS material

                FROM bom_links bl

                LEFT JOIN items i
                  ON BINARY i.item_code
                   = BINARY bl.child_code

                WHERE bl.make_buy = 'I'

                  AND COALESCE(
                        bl.is_alternate,
                        0
                      ) = 0

                  AND BINARY bl.parent_code IN (
                      {placeholders}
                  )

                ORDER BY
                    bl.parent_code,
                    bl.id
                """,
                tuple(fallback_codes),
            )

            for bom in cursor.fetchall() or []:
                parent_code = _clean(
                    bom.get("parent_code")
                )

                bom_by_parent.setdefault(
                    parent_code,
                    [],
                ).append(bom)

        grouped = {}

        for row in pending_rows:

            child_code = _clean(
                row.get("child_code")
            )

            candidates = bom_by_parent.get(
                child_code,
                [],
            )

            jc_material = _clean(
                row.get("jc_material")
            )

            jc_cut_size = _clean(
                row.get("jc_cut_size")
            )

            effective_material = jc_material

            if not effective_material:
                for candidate in candidates:
                    material = _clean(
                        candidate.get("material")
                    )

                    if material:
                        effective_material = material
                        break

            if not effective_material:
                continue

            effective_cut_size = jc_cut_size

            if not effective_cut_size:

                material_match_key = _material_key(
                    effective_material
                )

                for candidate in candidates:

                    candidate_material = _clean(
                        candidate.get("material")
                    )

                    candidate_cut = _clean(
                        candidate.get("cutting_size")
                    )

                    if (
                        candidate_cut
                        and _material_key(
                            candidate_material
                        ) == material_match_key
                    ):
                        effective_cut_size = (
                            candidate_cut
                        )
                        break

                if not effective_cut_size:
                    for candidate in candidates:

                        candidate_cut = _clean(
                            candidate.get(
                                "cutting_size"
                            )
                        )

                        if candidate_cut:
                            effective_cut_size = (
                                candidate_cut
                            )
                            break

            qty = _decimal_qty(
                row.get("qty")
            )

            cut_size = _number_from_cut_size(
                effective_cut_size
            )

            # Cutting Pending:
            # Cut Size x JC Qty
            # NO +2 mm allowance.
            if cut_size is None:
                cutting_required = Decimal("0")
            else:
                cutting_required = (
                    cut_size * qty
                )

            key = _material_key(
                effective_material
            )

            days = int(
                row.get("days_in_stage")
                or 0
            )

            if key not in grouped:
                grouped[key] = {
                    "material": effective_material,
                    "uom": "MM",
                    "cutting_required": Decimal("0"),
                    "input_qty": Decimal("0"),
                    "so_job_cards": set(),
                    "advance_job_cards": set(),
                    "item_count": 0,
                    # CP_SO_ADVANCE_SPLIT_ROW_V1
                    "so_item_count": 0,
                    "advance_item_count": 0,
                    "so_input_qty": Decimal("0"),
                    "advance_input_qty": Decimal("0"),
                    "days_in_stage": days,
                }

            grouped[key][
                "cutting_required"
            ] += cutting_required

            grouped[key][
                "input_qty"
            ] += qty

            job_card_no = _clean(
                row.get("job_card_no")
            )

            so_no = _clean(
                row.get("so_no")
            )

            # CP_SO_ADVANCE_SPLIT_ROW_V1
            if job_card_no:
                if so_no:
                    grouped[key][
                        "so_job_cards"
                    ].add(job_card_no)
                    grouped[key]["so_item_count"] += 1
                    grouped[key]["so_input_qty"] += qty
                else:
                    grouped[key][
                        "advance_job_cards"
                    ].add(job_card_no)
                    grouped[key]["advance_item_count"] += 1
                    grouped[key]["advance_input_qty"] += qty

            grouped[key]["item_count"] += 1

            grouped[key][
                "days_in_stage"
            ] = max(
                grouped[key][
                    "days_in_stage"
                ],
                days,
            )

        rows = list(
            grouped.values()
        )

        rows.sort(
            key=lambda row: (
                -row["days_in_stage"],
                row["material"].lower(),
            )
        )

        total_so_job_cards = set()
        total_advance_job_cards = set()

        for row in rows:

            row["cutting_required_display"] = (
                _format_shortage_qty(
                    row.get(
                        "cutting_required",
                        0,
                    )
                )
            )

            row["input_qty_display"] = (
                _format_shortage_qty(
                    row.get(
                        "input_qty",
                        0,
                    )
                )
            )

            row["item_count"] = int(
                row.get(
                    "item_count",
                    0,
                )
                or 0
            )

            row["item_count_display"] = str(
                row["item_count"]
            )

            so_count = len(
                row.get(
                    "so_job_cards",
                    set(),
                )
            )

            advance_count = len(
                row.get(
                    "advance_job_cards",
                    set(),
                )
            )

            if (
                so_count > 0
                and advance_count > 0
            ):
                row["jc_plan_display"] = (
                    f"{so_count} SO / Advance Plan"
                )

            elif so_count > 0:
                row["jc_plan_display"] = (
                    f"{so_count} SO"
                )

            elif advance_count > 0:
                row["jc_plan_display"] = (
                    "Advance Plan"
                )

            else:
                row["jc_plan_display"] = ""

            total_so_job_cards.update(
                row.get(
                    "so_job_cards",
                    set(),
                )
            )

            total_advance_job_cards.update(
                row.get(
                    "advance_job_cards",
                    set(),
                )
            )

        if rows:

            total_required = sum(
                (
                    row.get(
                        "cutting_required",
                        Decimal("0"),
                    )
                    or Decimal("0")
                )
                for row in rows
            )

            total_qty = sum(
                (
                    row.get(
                        "input_qty",
                        Decimal("0"),
                    )
                    or Decimal("0")
                )
                for row in rows
            )

            total_items = sum(
                int(
                    row.get(
                        "item_count",
                        0,
                    )
                    or 0
                )
                for row in rows
            )

            total_days = max(
                int(
                    row.get(
                        "days_in_stage",
                        0,
                    )
                    or 0
                )
                for row in rows
            )

            # CP_SO_ADVANCE_SPLIT_ROW_V1
            cp_total_so_items = sum(
                int(row.get("so_item_count") or 0)
                for row in rows
            )

            cp_total_adv_items = sum(
                int(row.get("advance_item_count") or 0)
                for row in rows
            )

            cp_total_so_qty = sum(
                (row.get("so_input_qty") or Decimal("0"))
                for row in rows
            )

            cp_total_adv_qty = sum(
                (row.get("advance_input_qty") or Decimal("0"))
                for row in rows
            )

            total_so_count = len(
                total_so_job_cards
            )

            total_advance_count = len(
                total_advance_job_cards
            )

            if (
                total_so_count > 0
                and total_advance_count > 0
            ):
                total_jc_plan_display = (
                    f"{total_so_count} SO / Advance Plan"
                )

            elif total_so_count > 0:
                total_jc_plan_display = (
                    f"{total_so_count} SO"
                )

            elif total_advance_count > 0:
                total_jc_plan_display = (
                    "Advance Plan"
                )

            else:
                total_jc_plan_display = ""

            total_row = {
                "material": "TOTAL",
                "uom": "MM",
                "cutting_required": total_required,
                "cutting_required_display": (
                    _format_shortage_qty(
                        total_required
                    )
                ),
                "input_qty": total_qty,
                "input_qty_display": (
                    _format_shortage_qty(
                        total_qty
                    )
                ),
                "item_count": total_items,
                "item_count_display": str(
                    total_items
                ),
                "jc_plan_display": (
                    total_jc_plan_display
                ),
                "days_in_stage": total_days,
                "is_total": True,
            }

            rows.insert(
                0,
                total_row,
            )

            # CP_SO_ADVANCE_SPLIT_ROW_V1
            if cp_total_so_items > 0 or cp_total_adv_items > 0:

                _cp_so_lbl = (
                    str(cp_total_so_items) + " SO"
                    if cp_total_so_items > 0
                    else ""
                )

                _cp_adv_lbl = (
                    str(cp_total_adv_items) + " Adv"
                    if cp_total_adv_items > 0
                    else ""
                )

                _cp_split_items = (
                    _cp_so_lbl + " / " + _cp_adv_lbl
                    if _cp_so_lbl and _cp_adv_lbl
                    else _cp_so_lbl or _cp_adv_lbl
                )

                _cp_so_qty_lbl = (
                    _format_shortage_qty(cp_total_so_qty) + " SO"
                    if cp_total_so_items > 0
                    else ""
                )

                _cp_adv_qty_lbl = (
                    _format_shortage_qty(cp_total_adv_qty) + " Adv"
                    if cp_total_adv_items > 0
                    else ""
                )

                _cp_split_qty = (
                    _cp_so_qty_lbl + " / " + _cp_adv_qty_lbl
                    if _cp_so_qty_lbl and _cp_adv_qty_lbl
                    else _cp_so_qty_lbl or _cp_adv_qty_lbl
                )

                rows.insert(1, {
                    "material": "",
                    "uom": "",
                    "cutting_required": None,
                    "cutting_required_display": "",
                    "input_qty": None,
                    "input_qty_display": _cp_split_qty,
                    "item_count": None,
                    "item_count_display": _cp_split_items,
                    "jc_plan_display": "",
                    "days_in_stage": "",
                    "is_total": True,
                    "is_split_row": True,
                })

        elapsed = (
            time.perf_counter()
            - started
        )

        print(
            "[Cutting Pending] "
            f"Pending={len(pending_rows)} "
            f"BOMCodes={len(fallback_codes)} "
            f"Materials={len(rows)} "
            f"Time={elapsed:.3f}s"
        )

        return rows

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()


# ============================================================
# RM_STAGE_PENDING_LOADER_V1
#
# Raw Material Planning tab.
#
# Raw Material stage ONLY. Cutting-stage material is not
# merged here; that merge belongs to Purchase Planning.
#
# Items counts job card item ROWS, matching Data View and
# Analytics, instead of distinct item names.
# ============================================================

def _load_rm_stage_pending():
    started = time.perf_counter()

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT
                ji.job_card_no,
                ji.item_name AS item_name,
                NULLIF(TRIM(jc.so_no), '') AS so_no,
                jc.child_code,
                ji.so_qty AS qty,
                NULLIF(TRIM(ji.material), '') AS jc_material,
                NULLIF(TRIM(ji.cutting_size), '') AS jc_cut_size,

                GREATEST(
                    DATEDIFF(
                        CURDATE(),
                        DATE(MAX(jpd.in_time))
                    ),
                    0
                ) AS days_in_stage

            FROM job_card_items ji

            JOIN job_cards jc
                ON BINARY jc.job_card_no
                 = BINARY ji.job_card_no

            JOIN job_card_process_days jpd
                ON BINARY jpd.job_card_no
                 = BINARY ji.job_card_no
               AND LOWER(TRIM(jpd.process_name))
                   = 'raw material'
               AND jpd.in_time IS NOT NULL
               AND jpd.out_time IS NULL
               AND COALESCE(jpd.is_completed, 0) = 0

            WHERE COALESCE(ji.is_deleted, 0) = 0
              AND LOWER(TRIM(ji.wip_status))
                  = 'raw material'
              AND ji.job_card_no <> '0000112671'

            GROUP BY
                ji.id,
                ji.job_card_no,
                ji.item_name,
                jc.child_code,
                jc.so_no,
                ji.so_qty,
                ji.material,
                ji.cutting_size
        """)

        pending_rows = cursor.fetchall() or []

        if not pending_rows:
            return []

        fallback_codes = []

        for row in pending_rows:
            if (
                not _clean(row.get("jc_material"))
                or not _clean(row.get("jc_cut_size"))
            ):
                child_code = _clean(
                    row.get("child_code")
                )

                if child_code:
                    fallback_codes.append(child_code)

        fallback_codes = list(
            dict.fromkeys(fallback_codes)
        )

        bom_by_parent = {}

        if fallback_codes:
            placeholders = ",".join(
                ["%s"] * len(fallback_codes)
            )

            cursor.execute(
                f"""
                SELECT
                    bl.id,
                    bl.parent_code,
                    bl.child_code,
                    NULLIF(
                        TRIM(bl.cutting_size),
                        ''
                    ) AS cutting_size,
                    NULLIF(
                        TRIM(i.item_description),
                        ''
                    ) AS material

                FROM bom_links bl

                LEFT JOIN items i
                    ON BINARY i.item_code
                     = BINARY bl.child_code

                WHERE bl.make_buy = 'I'
                  AND COALESCE(bl.is_alternate, 0) = 0
                  AND BINARY bl.parent_code IN (
                      {placeholders}
                  )

                ORDER BY
                    bl.parent_code,
                    bl.id
                """,
                tuple(fallback_codes),
            )

            for bom in cursor.fetchall() or []:
                bom_by_parent.setdefault(
                    _clean(bom.get("parent_code")),
                    [],
                ).append(bom)

        grouped = {}
        skipped_rows = 0

        for row in pending_rows:

            candidates = bom_by_parent.get(
                _clean(row.get("child_code")),
                [],
            )

            effective_material = _clean(
                row.get("jc_material")
            )

            if not effective_material:
                for candidate in candidates:
                    material = _clean(
                        candidate.get("material")
                    )

                    if material:
                        effective_material = material
                        break

            if not effective_material:
                skipped_rows += 1
                continue

            effective_cut_size = _clean(
                row.get("jc_cut_size")
            )

            if (
                not effective_cut_size
                and not _is_forging_ring(
                    effective_material
                )
            ):
                material_match_key = _material_key(
                    effective_material
                )

                for candidate in candidates:
                    candidate_cut = _clean(
                        candidate.get("cutting_size")
                    )

                    if (
                        candidate_cut
                        and _material_key(
                            _clean(
                                candidate.get("material")
                            )
                        ) == material_match_key
                    ):
                        effective_cut_size = candidate_cut
                        break

                if not effective_cut_size:
                    for candidate in candidates:
                        candidate_cut = _clean(
                            candidate.get("cutting_size")
                        )

                        if candidate_cut:
                            effective_cut_size = candidate_cut
                            break

            qty = _decimal_qty(row.get("qty"))

            if _is_forging_ring(effective_material):
                required_qty = qty
                uom = "No"

            else:
                cut_size = _number_from_cut_size(
                    effective_cut_size
                )

                if cut_size is None:
                    skipped_rows += 1
                    continue

                required_qty = (
                    cut_size + Decimal("2")
                ) * qty

                uom = "mm"

            key = _material_key(effective_material)

            days = int(
                row.get("days_in_stage") or 0
            )

            if key not in grouped:
                grouped[key] = {
                    "material": effective_material,
                    "uom": uom,
                    "required_qty": Decimal("0"),
                    "input_qty": Decimal("0"),
                    "so_job_cards": set(),
                    "advance_job_cards": set(),
                    "item_count": 0,
                    # RM_STAGE_SO_ADVANCE_SPLIT_V1
                    "so_item_count": 0,
                    "advance_item_count": 0,
                    "so_input_qty": Decimal("0"),
                    "advance_input_qty": Decimal("0"),
                    "days_in_stage": days,
                }

            grouped[key]["required_qty"] += required_qty
            grouped[key]["input_qty"] += qty

            # RM_STAGE_PENDING_LOADER_V1
            # One job card item row = one item.
            grouped[key]["item_count"] += 1

            job_card_no = _clean(
                row.get("job_card_no")
            )

            # RM_STAGE_SO_ADVANCE_SPLIT_V1
            if job_card_no:
                if _clean(row.get("so_no")):
                    grouped[key]["so_job_cards"].add(
                        job_card_no
                    )
                    grouped[key]["so_item_count"] += 1
                    grouped[key]["so_input_qty"] += qty
                else:
                    grouped[key]["advance_job_cards"].add(
                        job_card_no
                    )
                    grouped[key]["advance_item_count"] += 1
                    grouped[key]["advance_input_qty"] += qty

            grouped[key]["days_in_stage"] = max(
                grouped[key]["days_in_stage"],
                days,
            )

        rows = list(grouped.values())

        rows.sort(
            key=lambda row: (
                -row["days_in_stage"],
                row["material"].lower(),
            )
        )

        total_so_job_cards = set()
        total_advance_job_cards = set()

        for row in rows:

            row["required_display"] = (
                _format_shortage_qty(
                    row.get("required_qty", 0)
                )
            )

            row["input_qty_display"] = (
                _format_shortage_qty(
                    row.get("input_qty", 0)
                )
            )

            row["item_count_display"] = str(
                int(row.get("item_count", 0) or 0)
            )

            so_count = len(
                row.get("so_job_cards", set())
            )

            advance_count = len(
                row.get("advance_job_cards", set())
            )

            if so_count > 0 and advance_count > 0:
                row["jc_plan_display"] = (
                    f"{so_count} SO / Advance Plan"
                )
            elif so_count > 0:
                row["jc_plan_display"] = f"{so_count} SO"
            elif advance_count > 0:
                row["jc_plan_display"] = "Advance Plan"
            else:
                row["jc_plan_display"] = ""

            total_so_job_cards.update(
                row.get("so_job_cards", set())
            )

            total_advance_job_cards.update(
                row.get("advance_job_cards", set())
            )

        if rows:

            total_qty = sum(
                (row.get("input_qty") or Decimal("0"))
                for row in rows
            )

            total_items = sum(
                int(row.get("item_count") or 0)
                for row in rows
            )

            # RM_STAGE_SO_ADVANCE_SPLIT_V1
            total_so_items = sum(
                int(row.get("so_item_count") or 0)
                for row in rows
            )

            total_adv_items = sum(
                int(row.get("advance_item_count") or 0)
                for row in rows
            )

            total_so_qty = sum(
                (row.get("so_input_qty") or Decimal("0"))
                for row in rows
            )

            total_adv_qty = sum(
                (row.get("advance_input_qty") or Decimal("0"))
                for row in rows
            )

            total_days = max(
                int(row.get("days_in_stage") or 0)
                for row in rows
            )

            total_by_uom = {}

            for row in rows:
                row_uom = row.get("uom") or ""

                total_by_uom.setdefault(
                    row_uom,
                    Decimal("0"),
                )

                total_by_uom[row_uom] += (
                    row.get("required_qty")
                    or Decimal("0")
                )

            if len(total_by_uom) == 1:
                total_uom, total_required = next(
                    iter(total_by_uom.items())
                )

                total_required_display = (
                    _format_shortage_qty(
                        total_required
                    )
                )
            else:
                total_uom = ""
                total_required = None
                total_required_display = ""

            total_so_count = len(total_so_job_cards)
            total_advance_count = len(
                total_advance_job_cards
            )

            if (
                total_so_count > 0
                and total_advance_count > 0
            ):
                total_jc_plan_display = (
                    f"{total_so_count} SO / Advance Plan"
                )
            elif total_so_count > 0:
                total_jc_plan_display = (
                    f"{total_so_count} SO"
                )
            elif total_advance_count > 0:
                total_jc_plan_display = "Advance Plan"
            else:
                total_jc_plan_display = ""

            rows.insert(0, {
                "material": "TOTAL",
                "uom": total_uom,
                "required_qty": total_required,
                "required_display": total_required_display,
                "input_qty": total_qty,
                "input_qty_display": (
                    _format_shortage_qty(total_qty)
                ),
                "item_count": total_items,
                "item_count_display": str(total_items),
                "jc_plan_display": total_jc_plan_display,
                "days_in_stage": total_days,
                "is_total": True,
            })

            # RM_STAGE_SO_ADVANCE_SPLIT_ROW_V1
            # Summary row showing SO vs Advance breakdown.
            if total_so_items > 0 or total_adv_items > 0:

                so_label = (
                    str(total_so_items) + " SO"
                    if total_so_items > 0
                    else ""
                )

                adv_label = (
                    str(total_adv_items) + " Adv"
                    if total_adv_items > 0
                    else ""
                )

                split_items_display = (
                    so_label + " / " + adv_label
                    if so_label and adv_label
                    else so_label or adv_label
                )

                so_qty_label = (
                    _format_shortage_qty(total_so_qty) + " SO"
                    if total_so_items > 0
                    else ""
                )

                adv_qty_label = (
                    _format_shortage_qty(total_adv_qty) + " Adv"
                    if total_adv_items > 0
                    else ""
                )

                split_qty_display = (
                    so_qty_label + " / " + adv_qty_label
                    if so_qty_label and adv_qty_label
                    else so_qty_label or adv_qty_label
                )

                rows.insert(1, {
                    "material": "",
                    "uom": "",
                    "required_qty": None,
                    "required_display": "",
                    "input_qty": None,
                    "input_qty_display": split_qty_display,
                    "item_count": None,
                    "item_count_display": split_items_display,
                    "jc_plan_display": "",
                    "days_in_stage": "",
                    "is_total": True,
                    "is_split_row": True,
                })


        elapsed = time.perf_counter() - started

        print(
            "[RM Stage Pending] "
            f"Pending={len(pending_rows)} "
            f"Skipped={skipped_rows} "
            f"BOMCodes={len(fallback_codes)} "
            f"Materials={len(rows)} "
            f"Time={elapsed:.3f}s"
        )

        return rows

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()


# ============================================================
# RM_CLEAR_ACTIVE_ERP_STOCK_V1
# ============================================================

@raw_material_shortage_bp.route(
    "/raw-material-shortage/clear-stock",
    methods=["POST"],
)
def clear_stock():

    role = _clean(
        session.get("role")
    ).lower()

    is_gaurang_special = (
        is_gaurang_special_user()
    )

    if (
        role not in ("admin", "plant_head")
        and not is_gaurang_special
    ):
        return redirect(
            url_for("pages.index")
        )

    conn = None
    cursor = None

    try:

        conn = get_connection()

        cursor = conn.cursor(
            dictionary=True
        )

        cursor.execute("""
            SELECT
                id,
                original_filename
            FROM raw_material_stock_uploads
            WHERE is_active = 1
            ORDER BY id DESC
            LIMIT 1
            FOR UPDATE
        """)

        active_upload = (
            cursor.fetchone()
        )

        if not active_upload:

            return redirect(
                url_for(
                    "raw_material_shortage.index",
                    stock_clear="success",
                    stock_clear_message=(
                        "ERP Stock is already clear."
                    ),
                )
            )


        # RM_CLEAR_ERP_STOCK_REPEATABLE_V1
        # An already-cleared snapshot can be cleared again.
        # Re-clearing writes a fresh active snapshot, which detaches
        # every earlier ERP Stock edit-log row from the active upload,
        # so the ERP Stock Edit column resets to "-" on screen.
        # The edit-log rows themselves are kept as audit history.


        old_upload_id = (
            active_upload["id"]
        )


        # Keep material identity and Purchase Planning remarks.
        # Do NOT keep ERP quantity.
        cursor.execute("""
            SELECT
                item_code,
                item_details,
                uom,
                planning_remark

            FROM raw_material_stock_items

            WHERE upload_id = %s

            ORDER BY id
        """, (
            old_upload_id,
        ))

        old_rows = (
            cursor.fetchall()
            or []
        )


        # Create a new clean active snapshot.
        cursor.execute("""
            INSERT INTO raw_material_stock_uploads (
                original_filename,
                uploaded_by_user_id,
                uploaded_by_name,
                is_active,
                row_count
            )
            VALUES (
                %s,
                %s,
                %s,
                0,
                0
            )
        """, (
            "ERP Stock Cleared",
            session.get("user_id"),
            _clean(
                session.get("username")
                or session.get("full_name")
            ),
        ))

        clear_upload_id = (
            cursor.lastrowid
        )


        if old_rows:

            insert_rows = [
                (
                    clear_upload_id,
                    row.get("item_code"),
                    row.get("item_details"),
                    row.get("uom"),
                    Decimal("0"),
                    row.get("planning_remark"),
                )
                for row in old_rows
            ]

            cursor.executemany("""
                INSERT INTO raw_material_stock_items (
                    upload_id,
                    item_code,
                    item_details,
                    uom,
                    current_stock,
                    rate,
                    stock_value,
                    item_category,
                    item_group,
                    planning_remark
                )
                VALUES (
                    %s,
                    %s,
                    %s,
                    %s,
                    %s,
                    NULL,
                    NULL,
                    'Raw Materials',
                    'ERP Stock Cleared',
                    %s
                )
            """, insert_rows)


        # Keep all old snapshots in DB.
        # Only deactivate them.
        cursor.execute("""
            UPDATE raw_material_stock_uploads
            SET is_active = 0
            WHERE is_active = 1
        """)


        cursor.execute("""
            UPDATE raw_material_stock_uploads
            SET
                is_active = 1,
                row_count = %s
            WHERE id = %s
        """, (
            len(old_rows),
            clear_upload_id,
        ))


        if cursor.rowcount != 1:
            raise RuntimeError(
                "Unable to activate cleared ERP stock state."
            )


        conn.commit()


    except Exception as exc:

        if conn:
            conn.rollback()

        return redirect(
            url_for(
                "raw_material_shortage.index",
                stock_clear="error",
                stock_clear_message=str(exc)[:180],
            )
        )


    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()


    return redirect(
        url_for(
            "raw_material_shortage.index",
            stock_clear="success",
            stock_clear_message=(
                "ERP Stock cleared. "
                "Previous upload history and "
                "Purchase Planning remarks were retained."
            ),
        )
    )


# RAW_MATERIAL_STOCK_UPLOAD_ROUTE_V1
@raw_material_shortage_bp.route(
    "/raw-material-shortage/upload-stock",
    methods=["POST"],
)
def upload_stock():
    role = _clean(
        session.get("role")
    ).lower()

    is_gaurang_special = (
        is_gaurang_special_user()
    )

    if (
        role not in ("admin", "plant_head")
        and not is_gaurang_special
    ):
        return redirect(
            url_for("pages.index")
        )

    uploaded = request.files.get("stock_file")

    if (
        not uploaded
        or not _clean(uploaded.filename)
    ):
        return redirect(
            url_for(
                "raw_material_shortage.index",
                stock_upload="error",
                stock_message="Please select an ERP stock .xls or .csv file.",
            )
        )

    original_filename = _clean(
        uploaded.filename
    )[:255]

    filename_lower = original_filename.lower()

    if not (
        filename_lower.endswith(".xls")
        or filename_lower.endswith(".csv")
    ):
        return redirect(
            url_for(
                "raw_material_shortage.index",
                stock_upload="error",
                stock_message="Only ERP .xls and .csv stock files are supported.",
            )
        )

    try:
        file_bytes = uploaded.read()

        if filename_lower.endswith(".csv"):
            stock_rows = _parse_erp_stock_csv(
                file_bytes
            )
        else:
            stock_rows = _parse_erp_stock_xls(
                file_bytes
            )

    except Exception as exc:
        return redirect(
            url_for(
                "raw_material_shortage.index",
                stock_upload="error",
                stock_message=str(exc)[:180],
            )
        )

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor()

        # ========================================================
        # RM_PLANNING_REMARK_CARRY_FORWARD_V1
        #
        # Preserve planning remarks from the currently-active
        # snapshot before creating the replacement snapshot.
        # Manual stock itself is NOT carried forward.
        # ========================================================

        # ========================================================
        # ERP_QRS_REMARK_MATCH_V2
        #
        # ItemCode is not part of the ERP import contract.
        # Remarks are preserved strictly by:
        #
        #       Material + UOM
        # ========================================================

        cursor.execute("""
            SELECT
                s.item_details,
                s.uom,
                s.planning_remark
            FROM raw_material_stock_items s
            JOIN raw_material_stock_uploads u
              ON u.id = s.upload_id
            WHERE u.is_active = 1
              AND NULLIF(
                    TRIM(s.planning_remark),
                    ''
                  ) IS NOT NULL
        """)

        previous_remark_rows = (
            cursor.fetchall()
            or []
        )

        remark_by_key = {}

        for (
            previous_details,
            previous_uom,
            previous_remark,
        ) in previous_remark_rows:

            previous_remark = _clean(
                previous_remark
            )[:1000]

            previous_key = (
                _material_key(
                    previous_details
                ),
                _stock_uom_key(
                    previous_uom
                ),
            )

            if (
                previous_key[0]
                and previous_key[1]
                and previous_remark
            ):
                remark_by_key[
                    previous_key
                ] = previous_remark


        # New snapshot starts inactive.
        # The old snapshot stays active until every new row is saved.
        cursor.execute("""
            INSERT INTO raw_material_stock_uploads (
                original_filename,
                uploaded_by_user_id,
                uploaded_by_name,
                is_active,
                row_count
            )
            VALUES (%s, %s, %s, 0, 0)
        """, (
            original_filename,
            session.get("user_id"),
            _clean(
                session.get("username")
                or session.get("full_name")
            ),
        ))

        upload_id = cursor.lastrowid

        insert_sql = """
            INSERT INTO raw_material_stock_items (
                upload_id,
                item_code,
                item_details,
                uom,
                current_stock,
                rate,
                stock_value,
                item_category,
                item_group,
                planning_remark
            )
            VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s
            )
        """

        # ========================================================
        # ERP_QRS_INSERT_V2
        #
        # One stored row per Material + UOM.
        #
        # item_code = NULL
        #
        # current_stock already contains the SUM of every valid
        # source S value for that Material + UOM.
        # ========================================================

        insert_rows = []
        new_keys = set()

        for row in stock_rows:

            stock_key = (
                _material_key(
                    row["item_details"]
                ),
                _stock_uom_key(
                    row["uom"]
                ),
            )

            planning_remark = (
                remark_by_key.get(
                    stock_key
                )
            )

            insert_rows.append(
                (
                    upload_id,

                    # ItemCode intentionally unused.
                    None,

                    row["item_details"],
                    row["uom"],
                    row["current_stock"],

                    # Rate / Stock Value not imported.
                    None,
                    None,

                    "Raw Materials",
                    "ERP QRS Import",

                    planning_remark,
                )
            )

            new_keys.add(
                stock_key
            )

        cursor.executemany(
            insert_sql,
            insert_rows,
        )

        if cursor.rowcount != len(stock_rows):
            raise RuntimeError(
                "ERP stock row count mismatch while saving."
            )


        # Preserve unmatched remarks with a zero-stock
        # planning placeholder.
        #
        # Manual edited stock is intentionally NOT copied
        # into a fresh ERP snapshot.
        carry_rows = []
        carried_keys = set()

        for (
            previous_details,
            previous_uom,
            previous_remark,
        ) in previous_remark_rows:

            previous_details = _clean(
                previous_details
            )

            previous_uom = _clean(
                previous_uom
            )

            previous_remark = _clean(
                previous_remark
            )[:1000]

            previous_key = (
                _material_key(
                    previous_details
                ),
                _stock_uom_key(
                    previous_uom
                ),
            )

            # ERP_QRS_MATCH_BY_KEY_V2
            matched_new_snapshot = (
                previous_key in new_keys
            )

            if (
                matched_new_snapshot
                or not previous_key[0]
                or not previous_remark
                or previous_key in carried_keys
            ):
                continue

            carry_rows.append(
                (
                    upload_id,
                    None,
                    previous_details,
                    previous_uom,
                    Decimal("0"),
                    None,
                    None,
                    "Raw Materials",
                    "Manual Planning",
                    previous_remark,
                )
            )

            carried_keys.add(
                previous_key
            )

        if carry_rows:
            cursor.executemany(
                insert_sql,
                carry_rows,
            )

        # Only after the complete new snapshot exists:
        # deactivate previous snapshots.
        cursor.execute("""
            UPDATE raw_material_stock_uploads
            SET is_active = 0
            WHERE is_active = 1
              AND id <> %s
        """, (upload_id,))

        cursor.execute("""
            UPDATE raw_material_stock_uploads
            SET
                is_active = 1,
                row_count = %s
            WHERE id = %s
        """, (
            len(stock_rows),
            upload_id,
        ))

        if cursor.rowcount != 1:
            raise RuntimeError(
                "Unable to activate the new ERP stock snapshot."
            )

        conn.commit()

    except Exception as exc:
        if conn:
            conn.rollback()

        return redirect(
            url_for(
                "raw_material_shortage.index",
                stock_upload="error",
                stock_message=str(exc)[:180],
            )
        )

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()

    return redirect(
        url_for(
            "raw_material_shortage.index",
            stock_upload="success",
            stock_rows=len(stock_rows),
        )
    )


# RM_RECEIPT_STATUS_V1
# Status is NOT ERP inventory receipt. No stock/shortage updates.
@raw_material_shortage_bp.route(
    "/raw-material-shortage/receipt-status", methods=["POST"]
)
def update_material_receipt_status():
    from flask import jsonify
    from permission_utils import has_page_access

    if not session.get("user_id"):
        return jsonify(success=False, error="Login required"), 401

    role = _clean(session.get("role")).lower()
    if role not in ("admin", "purchase") and not is_gaurang_special_user():
        return jsonify(success=False, error="Permission denied"), 403

    payload = request.get_json(silent=True) or {}
    material = _clean(payload.get("material"))
    uom = _clean(payload.get("uom"))
    received = payload.get("received")
    token = _clean(payload.get("csrf_token"))
    if token != session.get("rm_receipt_csrf") or not token:
        return jsonify(success=False, error="Invalid session token"), 403
    if not material or not uom or len(material) > 2000 or len(uom) > 64 or type(received) is not bool:
        return jsonify(success=False, error="Invalid material, UOM or status"), 400

    key = _material_key(material)
    uom_key = _stock_uom_key(uom)
    if not key or not uom_key or len(key) > 512:
        return jsonify(success=False, error="Invalid material identity"), 400

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        if not has_page_access(cursor, session.get("role"), session.get("user_id"), PAGE_RAW_MATERIAL_PLANNING):
            return jsonify(success=False, error="Page access denied"), 403
        cursor.execute("""
            INSERT INTO raw_material_receipt_status
                (material_key, uom_key, material_display, uom_display,
                 is_received, updated_by_user_id, updated_by_name, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            ON DUPLICATE KEY UPDATE
                material_display = VALUES(material_display),
                uom_display = VALUES(uom_display),
                is_received = VALUES(is_received),
                updated_by_user_id = VALUES(updated_by_user_id),
                updated_by_name = VALUES(updated_by_name),
                updated_at = NOW()
        """, (key, uom_key, material, uom, 1 if received else 0,
              session.get("user_id"), _clean(session.get("username") or session.get("full_name"))))
        conn.commit()
        return jsonify(success=True, received=received)
    except Exception:
        if conn:
            conn.rollback()
        return jsonify(success=False, error="Unable to save receipt status"), 500
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


# ============================================================
# RM_PLANNING_INLINE_EDIT_V1
# Editable ERP Stock + persistent Material Planning Remark
# ============================================================

@raw_material_shortage_bp.route(
    "/raw-material-shortage/update-planning-row",
    methods=["POST"],
)
def update_planning_row():

    # RM_PURCHASE_PLANNING_DYNAMIC_EDIT_ACCESS_V1
    # Purchase Planning inline edit follows System Page Access.
    conn_access = None
    cursor_access = None

    try:
        conn_access = get_connection()
        cursor_access = conn_access.cursor()

        if not has_page_access(
            cursor_access,
            session.get("role"),
            session.get("user_id"),
            PAGE_RAW_MATERIAL_PLANNING,
        ):
            return redirect(
                url_for("pages.index")
            )

    finally:
        if cursor_access:
            cursor_access.close()

        if conn_access:
            conn_access.close()

    material = _clean(
        request.form.get("material")
    )

    uom = _clean(
        request.form.get("uom")
    )

    stock_text = _clean(
        request.form.get("erp_stock")
    ).replace(",", "")

    planning_remark = _clean(
        request.form.get(
            "planning_remark"
        )
    )[:1000]

    if not material or not uom:
        return redirect(
            url_for(
                "raw_material_shortage.index",
                planning_update="error",
                planning_message=(
                    "Material or UOM is missing."
                ),
            )
        )

    try:
        new_stock = Decimal(
            stock_text
        )
    except Exception:
        return redirect(
            url_for(
                "raw_material_shortage.index",
                planning_update="error",
                planning_message=(
                    "ERP Stock must be numeric."
                ),
            )
        )

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(
            dictionary=True
        )

        cursor.execute("""
            SELECT id
            FROM raw_material_stock_uploads
            WHERE is_active = 1
            ORDER BY id DESC
            LIMIT 1
            FOR UPDATE
        """)

        active_upload = (
            cursor.fetchone()
        )

        # RM_MANUAL_PLANNING_SNAPSHOT_V1
        #
        # ERP upload is NOT a prerequisite for planning edits.
        # If no active stock snapshot exists, create a manual
        # planning snapshot automatically on the first edit.
        if not active_upload:

            cursor.execute("""
                INSERT INTO raw_material_stock_uploads (
                    original_filename,
                    uploaded_by_user_id,
                    uploaded_by_name,
                    is_active,
                    row_count
                )
                VALUES (
                    %s,
                    %s,
                    %s,
                    1,
                    0
                )
            """, (
                "Manual Planning",
                session.get("user_id"),
                _clean(
                    session.get("username")
                    or session.get("full_name")
                ),
            ))

            upload_id = cursor.lastrowid

        else:
            upload_id = active_upload["id"]

        cursor.execute("""
            SELECT
                id,
                item_details,
                uom,
                current_stock
            FROM raw_material_stock_items
            WHERE upload_id = %s
        """, (upload_id,))

        active_items = (
            cursor.fetchall()
            or []
        )

        target_key = (
            _material_key(material),
            _stock_uom_key(uom),
        )

        matches = []

        for item in active_items:

            item_key = (
                _material_key(
                    item.get(
                        "item_details"
                    )
                ),
                _stock_uom_key(
                    item.get("uom")
                ),
            )

            if item_key == target_key:
                matches.append(
                    item
                )

        if len(matches) > 1:
            raise RuntimeError(
                "Multiple ERP rows match this material. "
                "Stock edit was not saved."
            )

        remark_value = (
            planning_remark
            if planning_remark
            else None
        )

        if len(matches) == 1:

            stock_item_id = (
                matches[0]["id"]
            )

            # RM_ERP_STOCK_EDIT_AUDIT_V1
            old_stock = _decimal_qty(
                matches[0].get("current_stock")
            )

            cursor.execute("""
                UPDATE raw_material_stock_items
                SET
                    current_stock = %s,
                    stock_value = CASE
                        WHEN rate IS NULL
                            THEN stock_value
                        ELSE rate * %s
                    END,
                    planning_remark = %s
                WHERE id = %s
                  AND upload_id = %s
            """, (
                new_stock,
                new_stock,
                remark_value,
                stock_item_id,
                upload_id,
            ))

            if cursor.rowcount != 1:
                raise RuntimeError(
                    "ERP stock row was not updated."
                )

            # ====================================================
            # RM_ERP_STOCK_EDIT_AUDIT_V1
            #
            # Log only genuine manual STOCK changes.
            # Remark-only saves or same-value saves are not logged.
            # ====================================================
            if new_stock != old_stock:

                edited_by_name = _clean(
                    session.get("username")
                    or session.get("full_name")
                    or "System"
                )

                cursor.execute("""
                    INSERT INTO raw_material_stock_edit_log (
                        upload_id,
                        stock_item_id,
                        material,
                        uom,
                        old_stock,
                        new_stock,
                        change_qty,
                        edited_by_user_id,
                        edited_by_name,
                        edited_at
                    )
                    VALUES (
                        %s,
                        %s,
                        %s,
                        %s,
                        %s,
                        %s,
                        %s,
                        %s,
                        %s,
                        NOW()
                    )
                """, (
                    upload_id,
                    stock_item_id,
                    material,
                    uom,
                    old_stock,
                    new_stock,
                    new_stock - old_stock,
                    session.get("user_id"),
                    edited_by_name,
                ))

        else:

            cursor.execute("""
                INSERT INTO raw_material_stock_items (
                    upload_id,
                    item_code,
                    item_details,
                    uom,
                    current_stock,
                    rate,
                    stock_value,
                    item_category,
                    item_group,
                    planning_remark
                )
                VALUES (
                    %s,
                    NULL,
                    %s,
                    %s,
                    %s,
                    NULL,
                    NULL,
                    'Raw Materials',
                    'Manual Planning',
                    %s
                )
            """, (
                upload_id,
                material,
                uom,
                new_stock,
                remark_value,
            ))

            stock_item_id = cursor.lastrowid

            # RM_ERP_STOCK_EDIT_AUDIT_NEW_ROW_V1
            if new_stock != Decimal("0"):

                edited_by_name = _clean(
                    session.get("username")
                    or session.get("full_name")
                    or "System"
                )

                cursor.execute("""
                    INSERT INTO raw_material_stock_edit_log (
                        upload_id,
                        stock_item_id,
                        material,
                        uom,
                        old_stock,
                        new_stock,
                        change_qty,
                        edited_by_user_id,
                        edited_by_name,
                        edited_at
                    )
                    VALUES (
                        %s,
                        %s,
                        %s,
                        %s,
                        %s,
                        %s,
                        %s,
                        %s,
                        %s,
                        NOW()
                    )
                """, (
                    upload_id,
                    stock_item_id,
                    material,
                    uom,
                    Decimal("0"),
                    new_stock,
                    new_stock,
                    session.get("user_id"),
                    edited_by_name,
                ))

            # Keep displayed snapshot row count accurate.
            cursor.execute("""
                UPDATE raw_material_stock_uploads
                SET row_count = (
                    SELECT COUNT(*)
                    FROM raw_material_stock_items
                    WHERE upload_id = %s
                )
                WHERE id = %s
            """, (
                upload_id,
                upload_id,
            ))

        conn.commit()

    except Exception as exc:

        if conn:
            conn.rollback()

        return redirect(
            url_for(
                "raw_material_shortage.index",
                planning_update="error",
                planning_message=str(exc)[:200],
            )
        )

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()

    return redirect(
        url_for(
            "raw_material_shortage.index",
            planning_update="success",
            planning_message=(
                f"Saved {material}"
            ),
        )
    )

# ============================================================
# PURCHASE_PLANNING_EXCEL_CURRENT_STRUCTURE_V2
# ============================================================
@raw_material_shortage_bp.route(
    "/raw-material-shortage/export-excel"
)
def export_excel():

    role = _clean(
        session.get("role")
    ).lower()

    is_gaurang_special = (
        is_gaurang_special_user()
    )

    if (
        role not in ("admin", "plant_head", "purchase")
        and not is_gaurang_special
    ):
        return redirect(
            url_for(
                "pages.index"
            )
        )


    # --------------------------------------------------------
    # IMPORTANT:
    #
    # The live Purchase Planning page first loads Cutting
    # Pending and then passes those live rows into
    # _load_raw_material_shortage().
    #
    # Excel must use EXACTLY the same calculation.
    # --------------------------------------------------------

    cutting_rows = (
        _load_cutting_pending()
    )

    shortage_rows = (
        _load_raw_material_shortage(
            cutting_rows=cutting_rows
        )
    )


    report_date = (
        date.today().strftime(
            "%d.%m.%y"
        )
    )


    wb = Workbook()

    ws = wb.active

    ws.title = (
        "Purchase Planning"
    )


    # --------------------------------------------------------
    # CURRENT PURCHASE PLANNING STRUCTURE
    # --------------------------------------------------------

    headers = [
        "Sr.",
        "Raw Material",
        "Days",
        "UOM",
        "RM Requirement",
        "ERP Stock",
        f"Purchase Shortage {report_date}",
        "Purchase Weight (Kg)",
        "Remark",
        "Material Received",
    ]

    ws.append(
        headers
    )


    # --------------------------------------------------------
    # Header formatting
    # --------------------------------------------------------

    for cell in ws[1]:

        cell.font = Font(
            bold=True
        )

        cell.alignment = Alignment(
            horizontal="center",
            vertical="center",
            wrap_text=True,
        )


    # --------------------------------------------------------
    # Excel numeric helper
    # --------------------------------------------------------

    def excel_number(value):

        if value is None:
            return ""

        try:

            number = Decimal(
                str(value)
            )

            if (
                number
                == number.to_integral()
            ):
                return int(
                    number
                )

            return float(
                number
            )

        except Exception:

            return value


    # --------------------------------------------------------
    # Data rows
    # --------------------------------------------------------

    serial_no = 0


    for row in shortage_rows:

        is_total = bool(
            row.get(
                "is_total"
            )
        )


        if is_total:

            sr_value = ""

            days_value = ""

        else:

            serial_no += 1

            sr_value = (
                serial_no
            )

            days_value = int(
                row.get(
                    "days_in_stage"
                )
                or 0
            )


        # ----------------------------------------------------
        # RM Requirement
        # Same field shown by Purchase Planning.
        # ----------------------------------------------------

        rm_requirement = (
            ""
            if is_total
            else excel_number(
                row.get(
                    "required_qty"
                )
            )
        )


        # ----------------------------------------------------
        # ERP Stock
        #
        # Export DISPLAY/CURRENT ERP stock, not base editable
        # ERP snapshot.
        #
        # This means shop-floor virtual consumption is visible
        # exactly like the current Purchase Planning screen.
        # ----------------------------------------------------

        if is_total:

            erp_stock = ""

        elif (
            row.get(
                "erp_stock"
            )
            is None
        ):

            erp_stock = (
                "Not Matched"
            )

        else:

            erp_stock = (
                excel_number(
                    row.get(
                        "erp_stock"
                    )
                )
            )


        # ----------------------------------------------------
        # Purchase Shortage
        # ----------------------------------------------------

        purchase_shortage = (
            excel_number(
                row.get(
                    "shortage_qty"
                )
            )
            if row.get(
                "shortage_qty"
            )
            is not None
            else ""
        )


        # ----------------------------------------------------
        # Purchase Weight
        # ----------------------------------------------------

        purchase_weight = (
            row.get(
                "purchase_weight_kg"
            )
        )

        if purchase_weight is None:

            purchase_weight_excel = (
                row.get(
                    "purchase_weight_display"
                )
                or "-"
            )

        else:

            purchase_weight_excel = (
                excel_number(
                    purchase_weight
                )
            )


        # ----------------------------------------------------
        # Remark
        # ----------------------------------------------------

        planning_remark = (
            ""
            if is_total
            else (
                row.get(
                    "planning_remark"
                )
                or ""
            )
        )


        ws.append([
            sr_value,
            row.get(
                "material"
            ) or "",
            days_value,
            row.get(
                "uom"
            ) or "",
            rm_requirement,
            erp_stock,
            purchase_shortage,
            purchase_weight_excel,
            planning_remark,
            "Received" if row.get("material_received") else "Pending" if not is_total else "",
        ])


    # --------------------------------------------------------
    # DATA FORMATTING
    # --------------------------------------------------------

    for excel_row in ws.iter_rows(
        min_row=2,
        max_col=9,
    ):

        # Sr.
        excel_row[0].alignment = Alignment(
            horizontal="center",
            vertical="center",
        )

        # Raw Material
        excel_row[1].alignment = Alignment(
            horizontal="left",
            vertical="center",
            wrap_text=True,
        )

        # Days
        excel_row[2].alignment = Alignment(
            horizontal="center",
            vertical="center",
        )

        # UOM
        excel_row[3].alignment = Alignment(
            horizontal="center",
            vertical="center",
        )

        # RM Requirement
        excel_row[4].alignment = Alignment(
            horizontal="right",
            vertical="center",
        )

        excel_row[4].number_format = (
            '#,##0.####'
        )

        # ERP Stock
        excel_row[5].alignment = Alignment(
            horizontal="right",
            vertical="center",
        )

        excel_row[5].number_format = (
            '#,##0.####'
        )

        # Purchase Shortage
        excel_row[6].alignment = Alignment(
            horizontal="right",
            vertical="center",
        )

        excel_row[6].number_format = (
            '#,##0.####'
        )

        # Purchase Weight
        excel_row[7].alignment = Alignment(
            horizontal="right",
            vertical="center",
        )

        excel_row[7].number_format = (
            '#,##0.00'
        )

        # Remark
        excel_row[8].alignment = Alignment(
            horizontal="left",
            vertical="center",
            wrap_text=True,
        )


    # --------------------------------------------------------
    # TOTAL row
    #
    # shortage_rows has TOTAL as first row.
    # --------------------------------------------------------

    if shortage_rows:

        for cell in ws[2]:

            cell.font = Font(
                bold=True
            )


    # --------------------------------------------------------
    # Excel usability
    # --------------------------------------------------------

    ws.freeze_panes = (
        "A3"
    )

    ws.auto_filter.ref = (
        ws.dimensions
    )


    # Current-screen style widths
    ws.column_dimensions["A"].width = 8
    ws.column_dimensions["B"].width = 45
    ws.column_dimensions["C"].width = 10
    ws.column_dimensions["D"].width = 10
    ws.column_dimensions["E"].width = 20
    ws.column_dimensions["F"].width = 18
    ws.column_dimensions["G"].width = 22
    ws.column_dimensions["H"].width = 22
    ws.column_dimensions["I"].width = 40


    output = BytesIO()

    wb.save(
        output
    )

    output.seek(
        0
    )


    filename = (
        "Purchase_Planning_"
        + date.today().strftime(
            "%Y-%m-%d"
        )
        + ".xlsx"
    )


    return send_file(
        output,
        as_attachment=True,
        download_name=filename,
        mimetype=(
            "application/vnd.openxmlformats-"
            "officedocument.spreadsheetml.sheet"
        ),
    )



# CUTTING_PENDING_EXCEL_EXPORT_V1
@raw_material_shortage_bp.route(
    "/raw-material-shortage/cutting-pending/export-excel"
)
def export_cutting_pending_excel():

    role = _clean(
        session.get("role")
    ).lower()

    is_gaurang_special = (
        is_gaurang_special_user()
    )

    if (
        role not in ("admin", "plant_head", "purchase")
        and not is_gaurang_special
    ):
        return redirect(
            url_for("pages.index")
        )

    cutting_rows = (
        _load_cutting_pending()
    )

    report_date = date.today().strftime(
        "%d.%m.%y"
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Cutting Pending"

    headers = [
        "Cutting-Pending",
        "UOM",
        f"Cutting Required {report_date}",
        "Items",
        "Qty (Nos.)",
        "JC Plan",
        "Days in Stage",
    ]

    ws.append(headers)

    for cell in ws[1]:
        cell.font = Font(
            bold=True
        )

        cell.alignment = Alignment(
            horizontal="center",
            vertical="center",
        )

    for row in cutting_rows:

        required = (
            row.get(
                "cutting_required"
            )
            or Decimal("0")
        )

        qty = (
            row.get(
                "input_qty"
            )
            or Decimal("0")
        )

        if required == required.to_integral():
            required_excel = int(
                required
            )
        else:
            required_excel = float(
                required
            )

        if qty == qty.to_integral():
            qty_excel = int(
                qty
            )
        else:
            qty_excel = float(
                qty
            )

        ws.append([
            row.get("material") or "",
            row.get("uom") or "",
            required_excel,
            int(
                row.get(
                    "item_count",
                    0,
                )
                or 0
            ),
            qty_excel,
            row.get(
                "jc_plan_display"
            ) or "",
            int(
                row.get(
                    "days_in_stage",
                    0,
                )
                or 0
            ),
        ])

    for row in ws.iter_rows(
        min_row=2,
        max_col=7,
    ):

        row[1].alignment = Alignment(
            horizontal="center"
        )

        row[2].alignment = Alignment(
            horizontal="right"
        )
        row[2].number_format = '#,##0.##'

        row[3].alignment = Alignment(
            horizontal="center"
        )

        row[4].alignment = Alignment(
            horizontal="right"
        )
        row[4].number_format = '#,##0.##'

        row[5].alignment = Alignment(
            horizontal="center"
        )

        row[6].alignment = Alignment(
            horizontal="center"
        )

    if (
        cutting_rows
        and cutting_rows[0].get(
            "is_total"
        )
    ):
        for cell in ws[2]:
            cell.font = Font(
                bold=True
            )

        ws.freeze_panes = "A3"

    else:
        ws.freeze_panes = "A2"

    ws.auto_filter.ref = ws.dimensions

    ws.column_dimensions["A"].width = 48
    ws.column_dimensions["B"].width = 12
    ws.column_dimensions["C"].width = 24
    ws.column_dimensions["D"].width = 12
    ws.column_dimensions["E"].width = 14
    ws.column_dimensions["F"].width = 28
    ws.column_dimensions["G"].width = 18

    output = BytesIO()
    wb.save(output)
    output.seek(0)

    filename = (
        "Cutting_Pending_"
        + date.today().strftime(
            "%Y-%m-%d"
        )
        + ".xlsx"
    )

    return send_file(
        output,
        as_attachment=True,
        download_name=filename,
        mimetype=(
            "application/vnd.openxmlformats-"
            "officedocument.spreadsheetml.sheet"
        ),
    )

@raw_material_shortage_bp.route(
    "/raw-material-shortage"
)
def index():

    # RM_MATERIAL_PLANNING_PAGE_ACCESS_V1
    # Page access is allocated from:
    # User Management -> Rights Allocation -> System Page Access.
    conn_access = None
    cursor_access = None

    try:
        conn_access = get_connection()
        cursor_access = conn_access.cursor()

        if not has_page_access(
            cursor_access,
            session.get("role"),
            session.get("user_id"),
            PAGE_RAW_MATERIAL_PLANNING,
        ):
            return redirect(
                url_for("pages.index")
            )

    finally:
        if cursor_access:
            cursor_access.close()

        if conn_access:
            conn_access.close()

    role = _clean(
        session.get("role")
    ).lower()

    is_gaurang_special = (
        is_gaurang_special_user()
    )


    # RM_MATERIAL_PLANNING_OLD_ROLE_GATE_REMOVED_V1
    # Page entry is controlled by has_page_access() above.
    # Existing action-level restrictions remain unchanged.

    # RM_CUTTING_COMBINED_REQUIREMENT_V1
    # Load Cutting once and use the same live rows for
    # both the Cutting tab and combined RM shortage.
    cutting_rows = (
        _load_cutting_pending()
    )

    # RM_STAGE_TABS_ERP_STOCK_V1
    # Display latest ERP stock beside Cutting Required.
    # No stock deduction is performed here.
    _attach_active_erp_stock_display(
        cutting_rows
    )

    shortage_rows = (
        _load_raw_material_shortage(
            cutting_rows=cutting_rows
        )
    )

    # RM_AVAILABLE_MATERIAL_TAB_V1
    # Split into purchase (shortage > 0) and available (shortage <= 0).
    _pp_data = [
        r for r in shortage_rows
        if not r.get("is_total")
        and not r.get("is_split_row")
        and (
            r.get("shortage_qty")
            or Decimal("0")
        ) > 0
    ]

    _av_data = [
        r for r in shortage_rows
        if not r.get("is_total")
        and not r.get("is_split_row")
        and (
            r.get("shortage_qty")
            or Decimal("0")
        ) <= 0
    ]

    def _build_tab_rows(data_rows):
        if not data_rows:
            return []

        t_input = sum(
            (r.get("input_qty") or Decimal("0"))
            for r in data_rows
        )
        t_items = sum(
            int(r.get("item_count") or 0)
            for r in data_rows
        )
        t_so_items = sum(
            int(r.get("so_item_count") or 0)
            for r in data_rows
        )
        t_adv_items = sum(
            int(r.get("advance_item_count") or 0)
            for r in data_rows
        )
        t_so_qty = sum(
            (r.get("so_input_qty") or Decimal("0"))
            for r in data_rows
        )
        t_adv_qty = sum(
            (r.get("advance_input_qty") or Decimal("0"))
            for r in data_rows
        )

        t_shortage_by_uom = {}
        t_so_jcs = set()
        t_adv_jcs = set()
        for r in data_rows:
            u = r.get("uom") or ""
            t_shortage_by_uom.setdefault(u, Decimal("0"))
            t_shortage_by_uom[u] += (
                r.get("shortage_qty") or Decimal("0")
            )
            t_so_jcs.update(r.get("so_job_cards", set()))
            t_adv_jcs.update(r.get("advance_job_cards", set()))

        if len(t_shortage_by_uom) == 1:
            t_uom, t_short = next(iter(t_shortage_by_uom.items()))
            t_short_disp = _format_shortage_qty(t_short)
        else:
            t_uom = ""
            t_short = None
            t_short_disp = ""

        t_so_c = len(t_so_jcs)
        t_adv_c = len(t_adv_jcs)
        if t_so_c > 0 and t_adv_c > 0:
            t_jc_plan = str(t_so_c) + " SO / Advance Plan"
        elif t_so_c > 0:
            t_jc_plan = str(t_so_c) + " SO"
        elif t_adv_c > 0:
            t_jc_plan = "Advance Plan"
        else:
            t_jc_plan = ""

        t_pw = sum(
            (r.get("purchase_weight_kg") or Decimal("0"))
            for r in data_rows
            if r.get("purchase_weight_kg") is not None
        )
        pw_incomplete = any(
            not _is_forging_ring(r.get("material"))
            and _stock_uom_key(r.get("uom")) == "mm"
            and (r.get("shortage_qty") or Decimal("0")) > 0
            and r.get("purchase_weight_kg") is None
            for r in data_rows
        )

        total_row = {
            "material": "TOTAL",
            "uom": t_uom,
            "required_qty": None,
            "required_display": "",
            "erp_stock": None,
            "erp_stock_base": None,
            "erp_stock_display": "",
            "erp_stock_consumed_qty": Decimal("0"),
            "stock_matched": False,
            "stock_match_count": 0,
            "stock_editable": False,
            "stock_item_id": None,
            "planning_remark": "",
            "shortage_qty": t_short,
            "shortage_display": t_short_disp,
            "purchase_weight_kg": None if pw_incomplete else t_pw,
            "purchase_weight_display": "-" if pw_incomplete else _format_purchase_weight_kg(t_pw),
            "purchase_weight_type": "total",
            "input_qty": t_input,
            "input_qty_display": _format_shortage_qty(t_input),
            "jc_plan_display": t_jc_plan,
            "item_count": t_items,
            "item_count_display": str(t_items),
            "days_in_stage": "",
            "is_total": True,
            "erp_stock_edit": None,
        }

        result = [total_row]

        if t_so_items > 0 or t_adv_items > 0:
            so_l = str(t_so_items) + " SO" if t_so_items > 0 else ""
            adv_l = str(t_adv_items) + " Adv" if t_adv_items > 0 else ""
            split_items = (so_l + " / " + adv_l) if so_l and adv_l else (so_l or adv_l)
            so_q = _format_shortage_qty(t_so_qty) + " SO" if t_so_items > 0 else ""
            adv_q = _format_shortage_qty(t_adv_qty) + " Adv" if t_adv_items > 0 else ""
            split_qty = (so_q + " / " + adv_q) if so_q and adv_q else (so_q or adv_q)
            result.append({
                "material": "", "uom": "",
                "required_qty": None, "required_display": "",
                "erp_stock": None, "erp_stock_base": None,
                "erp_stock_display": "",
                "erp_stock_consumed_qty": Decimal("0"),
                "stock_matched": False, "stock_match_count": 0,
                "stock_editable": False, "stock_item_id": None,
                "planning_remark": "",
                "shortage_qty": None, "shortage_display": "",
                "purchase_weight_kg": None,
                "purchase_weight_display": "",
                "purchase_weight_type": "",
                "input_qty": None,
                "input_qty_display": split_qty,
                "item_count": None,
                "item_count_display": split_items,
                "jc_plan_display": "",
                "days_in_stage": "",
                "is_total": True,
                "is_split_row": True,
                "erp_stock_edit": None,
            })

        result.extend(data_rows)
        return result

    purchase_rows = _build_tab_rows(_pp_data)
    available_rows = _build_tab_rows(_av_data)

    # RM_STAGE_PENDING_LOADER_V1
    # Raw Material Planning tab shows Raw Material stage only.
    # Purchase Planning keeps the combined RM + Cutting set.
    rm_stage_rows = (
        _load_rm_stage_pending()
    )

    _attach_active_erp_stock_display(
        rm_stage_rows
    )

    active_stock_upload = (
        _load_active_stock_upload()
    )

    # CSRF token for receipt status updates.
    import secrets
    if not session.get("rm_receipt_csrf"):
        session["rm_receipt_csrf"] = secrets.token_urlsafe(32)

    return render_template(
        "raw_material_shortage.html",
        active_page="raw_material_shortage",
        is_gaurang_special=is_gaurang_special,
        shortage_rows=shortage_rows,

        # RM_AVAILABLE_MATERIAL_TAB_V1
        purchase_rows=purchase_rows,
        available_rows=available_rows,

        # RM_STAGE_PENDING_LOADER_V1
        rm_stage_rows=rm_stage_rows,

        cutting_rows=cutting_rows,
        cutting_date=date.today().strftime(
            "%d.%m.%y"
        ),
        active_stock_upload=active_stock_upload,
        stock_upload_status=_clean(
            request.args.get("stock_upload")
        ),
        stock_upload_rows=_clean(
            request.args.get("stock_rows")
        ),
        stock_upload_message=_clean(
            request.args.get("stock_message")
        ),

        # RM_CLEAR_ACTIVE_ERP_STOCK_V1
        stock_clear_status=_clean(
            request.args.get("stock_clear")
        ),
        stock_clear_message=_clean(
            request.args.get(
                "stock_clear_message"
            )
        ),
        planning_update_status=_clean(
            request.args.get("planning_update")
        ),
        planning_update_message=_clean(
            request.args.get("planning_message")
        ),
        shortage_date=date.today().strftime(
            "%d.%m.%y"
        ),
    )

