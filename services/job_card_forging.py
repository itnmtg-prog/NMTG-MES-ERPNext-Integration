"""Shared dimensions and verified raw-material sources for the Main Data View."""

from decimal import Decimal, InvalidOperation
import re


class ForgingConflict(ValueError):
    pass


class ForgingBusy(RuntimeError):
    pass


DIMENSIONS = ("forging_od", "forging_id", "forging_tl")
MAX_VALUE = Decimal("999999999.999")
THREE_PLACES = Decimal("0.001")

# Item material designations explicitly name the bar type, grade and diameter.
# Cut Size is a single length in mm, optionally followed by the unit.
NUMBER = r"([0-9]{1,9}([.][0-9]{1,6})?|[.][0-9]{1,6})"
ROUND_BAR = r"^round[[:space:]]*bar([[:space:]]|$)"
DESIGNATION = (
    r"^round[[:space:]]*bar[[:space:]]+"
    r"((([a-z0-9-]*([a-z][a-z-]*[0-9]|[0-9][0-9-]*[a-z])[a-z0-9-]*)"
    r"|([0-9]{4})|((aisi|ss|en|ms)[[:space:]]+[a-z0-9-]*[0-9][a-z0-9-]*)|brass)"
    r"[[:space:]]+)?"
    + NUMBER + r"[[:space:]]*mm$"
)
CUT_SIZE = "^" + NUMBER + r"([[:space:]]*mm)?$"


def material_expressions(material, cut_size):
    """Build SQL expressions for trusted column references used by the view and triggers."""
    material = f"NULLIF(TRIM({material}), '')"
    cut_size = f"TRIM({cut_size})"
    is_round = f"REGEXP_LIKE({material}, '{ROUND_BAR}', 'i')"
    # Convert the regex result to character data before the decimal cast.
    # MySQL 8.0 otherwise drops the fractional part of REGEXP_SUBSTR here.
    diameter_token = f"""REGEXP_SUBSTR(
        REGEXP_SUBSTR({material}, '{NUMBER}[[:space:]]*mm$', 1, 1, 'i'),
        '{NUMBER}')"""
    cut_token = f"REGEXP_SUBSTR({cut_size}, '^{NUMBER}')"
    diameter = f"""CASE WHEN REGEXP_LIKE({material}, '{DESIGNATION}', 'i')
        THEN NULLIF(CAST(CAST({diameter_token} AS CHAR) AS DECIMAL(15,6)), 0) END"""
    cut = f"""CASE WHEN REGEXP_LIKE({cut_size}, '{CUT_SIZE}', 'i')
        THEN NULLIF(CAST(CAST({cut_token} AS CHAR) AS DECIMAL(15,6)), 0) END"""
    return is_round, diameter, cut


def weight_fields(row):
    is_round = row.pop("is_round_bar", None)
    diameter = row.get("raw_material_diameter_mm")
    cut = row.get("cut_size_mm")
    weight = row.get("calculated_forging_weight")
    if weight is not None:
        status = "eligible"
    elif is_round is None:
        status = "unknown_material"
    elif not is_round:
        status = "not_round_bar"
    elif diameter is None:
        status = "unknown_diameter"
    elif cut is None:
        status = "unknown_cut_size"
    else:
        status = "out_of_range"
    row.update(round_bar_eligible=status == "eligible", round_bar_status=status)
    for field in (*DIMENSIONS, "raw_material_diameter_mm", "cut_size_mm", "calculated_forging_weight"):
        value = row.get(field)
        if isinstance(value, Decimal):
            row[field] = format(value, "f")


def lock_forging_writes(cursor):
    # All callers retain the connection until their transaction ends.
    cursor.execute("SELECT GET_LOCK(CONCAT(DATABASE(), ':job-card-forging'), 10) AS acquired")
    if cursor.fetchone()["acquired"] != 1:
        raise ForgingBusy("Job Card forging details are busy. Try again.")


FORGING_AGGREGATES = ", ".join(f"MIN(ji.{field}) AS {field}" for field in DIMENSIONS)
FORGING_CONFLICT = " OR ".join(f"COUNT(DISTINCT ji.{field}) > 1" for field in DIMENSIONS)
HAS_DIMENSIONS = " OR ".join(f"ji.{field} IS NOT NULL" for field in DIMENSIONS)

FORGING_DIMENSION_FIELDS = {
    field: f"CASE WHEN NOT forging.conflict THEN forging.{field} END"
    for field in DIMENSIONS
}
DIMENSION_SELECT = ", ".join(f"{expr} AS {field}" for field, expr in FORGING_DIMENSION_FIELDS.items())

FORGING_JOIN = f"""
    LEFT JOIN (
        SELECT jc.child_code, {FORGING_AGGREGATES}, ({FORGING_CONFLICT}) AS conflict
        FROM job_cards jc
        JOIN job_card_items ji ON ji.job_card_no = jc.job_card_no
        WHERE jc.child_code <> '' AND ({HAS_DIMENSIONS})
        GROUP BY jc.child_code
    ) forging ON forging.child_code = jc.child_code
"""
_bar, _diameter, _cut = material_expressions("ji.material", "ji.cutting_size")
WEIGHT_SELECT = f"""
    CAST(CASE WHEN {_bar} AND ({_diameter}) IS NOT NULL AND ({_cut}) IS NOT NULL THEN ROUND(({_diameter}) * ({_diameter}) * 0.0019 * ({_cut}) / 304, 3) END AS CHAR) AS calculated_forging_weight,
    {_bar} AS is_round_bar,
    {_diameter} AS raw_material_diameter_mm,
    {_cut} AS cut_size_mm
"""

def child_forging_values(cursor, child_code):
    if not child_code:
        return (None,) * len(DIMENSIONS)
    cursor.execute(f"""
        SELECT {FORGING_AGGREGATES}, ({FORGING_CONFLICT}) AS conflict
        FROM job_cards jc
        JOIN job_card_items ji ON ji.job_card_no = jc.job_card_no
        WHERE jc.child_code = %s AND ({HAS_DIMENSIONS})
    """, (child_code,))
    values = cursor.fetchone()
    if values["conflict"]:
        raise ForgingConflict(
            f"Child Code {child_code} has conflicting saved forging dimensions. "
            "Review the stored dimensions before editing this Child Code."
        )
    return tuple(values[field] for field in DIMENSIONS)


def parse_dimension(value, field):
    if value is None or isinstance(value, str) and not value.strip():
        return None
    value = str(value).strip()
    if len(value) <= 20 and re.fullmatch(r"(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)", value):
        try:
            dimension = Decimal(value)
            if dimension <= MAX_VALUE and dimension == dimension.quantize(THREE_PLACES):
                return dimension.quantize(THREE_PLACES)
        except InvalidOperation:
            pass
    raise ValueError(f"{field} must be nonnegative with up to nine whole digits and three decimal places.")

