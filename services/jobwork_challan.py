"""Extract the text-based JMS Annexure II layout and validate challan drafts."""

import re
from collections import defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from services.job_card_forging import WEIGHT_SELECT, weight_fields

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 10
MAX_ROWS = 2500
HEADERS = (
    ("mtc_no", "NMTG MTC No.", 20),
    ("model_size", "Model Size", 24),
    ("part", "Part", 22),
    ("material", "Material", 28),
    ("rm_dia", "RM Dia (mm)", 12),
    ("cut_size_mm", "Cut Size (mm)", 12),
    ("forging_od", "OD (mm)", 10),
    ("forging_id", "ID (mm)", 10),
    ("forging_tl", "TL (mm)", 10),
    ("qty", "Qty", 12),
    ("weight_per_pc", "Weight / Pc (kg)", 19),
    ("total_weight", "Total Weight (kg)", 20),
    ("jobcard_no", "Jobcard No.", 20),
    ("hrc", "HRC", 10),
    ("challan_remark", "Remarks", 40),
)
REPORT_FIELDS = (
    ("party_name", "Party name", 200),
    ("party_address", "Address", 1000),
    ("challan_no", "Original challan number", 64),
    ("date", "Date", 10),
    ("processing_type", "Processing type", 200),
)
GSTIN = re.compile(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]")
JOBCARD = re.compile(r"(?:JC)?[0-9]{1,20}", re.I)
ITEM = re.compile(r"^[ \t]*([A-Z]{2,}[A-Z0-9/-]*\d[A-Z0-9/-]*)[ \t]{2,}(.+)$", re.I)
DECIMAL_WHOLE = r"(?:[0-9]{1,12}|[0-9]{1,3}(?:,[0-9]{3}){1,3})"
QUANTITY = rf"{DECIMAL_WHOLE}(?:\.[0-9]{{1,3}})?"
PIECE_WEIGHT = rf"{DECIMAL_WHOLE}(?:\.[0-9]{{1,6}})?"
PIECE_UNIT = r"(?:kg|kgs)\s*(?:/\s*|per\s+)(?:pc|pcs|pic|pieces?|nos?)\.?"
ROW_END = re.compile(
    rf"(?:^|\s{{2,}})(?P<qty>{QUANTITY})\s+(?:Nos?\.?|PCS\.?)(?:\s+(?P<card>(?:JC)?[0-9]{{1,20}}))?\s*$",
    re.I,
)
TABLE = re.compile(r"^\s*1\.\s*Item\s+Code[^\n]*\n", re.I | re.M)
END_TABLE = re.compile(r"^\s*2\.\s*Identification\b", re.I | re.M)
PART_II = re.compile(r"^\s*PART\s*-\s*II\s*$", re.I | re.M)


def text_value(value):
    return value.strip() if isinstance(value, str) else ""


def report_text(value):
    value = re.sub(r"[\x00-\x08\x0b-\x0c\x0e-\x1f]", "", text_value(value)).strip()
    return "" if value.casefold() in {"missing", "null", "undefined"} else value


def one_line(value):
    return " ".join(value.split())


def party_key(name):
    return one_line(name).casefold()


def quantity(value):
    return Decimal(value.replace(",", ""))


def label_text(text, label):
    match = re.search(rf"^[ \t]*{label}[ \t]*:[ \t]*([^\n]*)", text, re.I | re.M)
    return match[1].strip() if match else ""


def label_value(text, label):
    return one_line(label_text(text, label))


def party_fields(text):
    match = re.search(
        r"^[ \t]*8\.\s*Factory\s*/\s*Place of processing(?:\s+mfg)?"
        r"[ \t]+([^\n]*)\n(.*?)(?=^[ \t]*9\.|^\s*Place\s*:|\Z)",
        text, re.I | re.M | re.S,
    )
    if not match:
        return "", ""
    return one_line(match[1]), "\n".join(one_line(line) for line in match[2].splitlines() if line.strip())


def processing_type(text):
    match = re.search(
        r"^[ \t]*7\.\s*Nature of processing\s*/\s*mfg required to be done(.*?)"
        r"(?=^[ \t]*8\.|\Z)", text, re.I | re.M | re.S,
    )
    if not match:
        return ""
    return ", ".join(dict.fromkeys(
        canonical_process(one_line(value)) for value in match[1].split(",") if value.strip()
    ))


# CHALLAN_PROCESS_NAME_V1
# Some PDF text layers space out letters ("Fo r g i n g"). Known process
# names are restored; anything else is kept exactly as extracted.
KNOWN_PROCESSES = ("Forging", "Heat Treatment")


def canonical_process(value):
    squeezed = re.sub(r"\s+", "", value).casefold()
    for name in KNOWN_PROCESSES:
        if squeezed == name.replace(" ", "").casefold():
            return name
    return value


STOCK_FORM = re.compile(
    r"\b(?:(?:round|flat|square|hex(?:agonal)?)\s+(?:bars?|rods?)|"
    r"(?:sheets?|plates?|bars?|rods?|tubes?|pipes?|billets?))\b", re.I,
)
STOCK_DIMENSIONS = re.compile(
    r"(?:\s*[,;:-]?\s+(?:dia(?:meter)?\.?\s*|(?:OD|ID)\s*|[\u00d8\u2300]\s*)?"
    r"\d+(?:\.\d+)?(?:\s*[xX\u00d7]\s*\d+(?:\.\d+)?){0,3}"
    r"\s*(?:mm|cm|in(?:ch(?:es)?)?|[\"']))$", re.I,
)
GRADE_SUFFIX = r"(?:[./+\-][A-Z0-9]+)*(?:\s+[A-Z]|\s+\+[A-Z0-9]+)?"
GRADE = re.compile(
    rf"(?:EN\s*[A-Z]{{0,4}}\d[A-Z0-9]*|"
    rf"(?:AISI|SAE|ASTM|DIN|IS|JIS|BS|SUS|SS)\s*[- ]?[A-Z]*\d[A-Z0-9]*|"
    rf"[A-Z]{{0,4}}\d+[A-Z][A-Z0-9]*){GRADE_SUFFIX}", re.I,
)
DIMENSION = r"\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)*"
COMPONENT_SIZE = re.compile(
    rf"(?:\b(?:ID|OD)\s*)?{DIMENSION}(?:\s*[xX\u00d7]\s*(?:(?:ID|OD)\s*)?{DIMENSION}){{1,4}}"
    r"(?:\s*(?:mm|cm|in(?:ch(?:es)?)?|TL))?(?![\w./])", re.I,
)


def material_grade(value):
    """Strip recognizable stock notes only when the remainder is a grade."""
    source = report_text(value)
    candidate = STOCK_DIMENSIONS.sub("", source)
    candidate = one_line(STOCK_FORM.sub(" ", candidate)).strip(" ,;:-")
    if GRADE.fullmatch(candidate):
        # Normalize case only for known alloy symbols while retaining grade suffixes.
        return re.sub(
            r"(?<=\d)(?:mn|cr|mo|ni)+",
            lambda match: re.sub(r"mn|cr|mo|ni", lambda symbol: symbol[0].capitalize(), match[0], flags=re.I),
            candidate, flags=re.I,
        )
    return source


def display_material(source, process):
    processes = {name.strip().casefold() for name in process.split(",")}
    return source if "forging" in processes else material_grade(source)


def piece_weight(details, process):
    labels = {
        "forging": r"Forging\s+Weight",
        "heat treatment": r"Heat\s+Treatment\s+Weight",
    }
    process_label = labels.get(process.casefold())
    for label in filter(None, (process_label, r"Weight")):
        raw = label_value(details, label)
        match = re.fullmatch(rf"({PIECE_WEIGHT})\s*{PIECE_UNIT}", raw, re.I)
        if match:
            return format(quantity(match[1]).normalize(), "f")
    piece_label = r"Weight\s*(?:/|per)\s*(?:pc|piece)"
    raw = label_value(details, piece_label)
    match = re.fullmatch(rf"({PIECE_WEIGHT})(?:\s*kg|\s*{PIECE_UNIT})", raw, re.I)
    if not match:
        raw = label_value(details, piece_label + r"\s*\(kg\)")
        match = re.fullmatch(PIECE_WEIGHT, raw)
        return format(quantity(raw).normalize(), "f") if match else ""
    return format(quantity(match[1]).normalize(), "f")


def hardness_value(details):
    for label in ("HRC", r"Hardness\s*\(HRC\)"):
        value = label_text(details, label)
        if value:
            return report_text(value)
    # CHALLAN_HRC_DASH_V1: item blocks may print "HRC-25±3".
    dashed = re.search(r"^[ \t]*HRC[ \t]*[-–=][ \t]*(\S[^\n]*)", details, re.I | re.M)
    if dashed:
        return report_text(dashed[1])
    hardness = label_text(details, "Hardness")
    explicit_hrc = re.fullmatch(r"(.+?)\s*HRC", hardness, re.I)
    return report_text(explicit_hrc[1]) if explicit_hrc else ""


def size_value(value):
    value = report_text(value)
    match = COMPONENT_SIZE.fullmatch(value)
    if not match:
        return ""
    return re.sub(r"\s*[xX\u00d7]\s*", " \u00d7 ", match[0])


def model_and_size(model, size):
    return " \u2014 ".join(part for part in (model, size) if part)


def row_summary(description, details, process):
    wrapped = []
    for line in details.splitlines():
        if ":" in line or not line.strip():
            break
        wrapped.append(line)
    description = one_line(" ".join([description, *wrapped]))
    fields = re.split(r"\s+of\s+", description, maxsplit=1, flags=re.I)
    part = fields[0]
    model = ""
    inline_size = ""
    if len(fields) == 2:
        description_tail = fields[1]
        model, separator, tail = description_tail.partition(" - ")
        dimension = COMPONENT_SIZE.match(tail) if separator else None
        if dimension:
            inline_size = size_value(dimension[0])
        else:
            id_or_od = re.search(r"\b(?:ID|OD)\s*\d", model, re.I)
            if id_or_od:
                dimension = COMPONENT_SIZE.match(model, id_or_od.start())
                if dimension:
                    inline_size = size_value(dimension[0])
                    model = model[:dimension.start()].strip()
    else:
        sized = re.fullmatch(r"(.+?)\s+Size\s*:\s*(.+)", part, re.I)
        if sized:
            part = sized[1]
            dimension = COMPONENT_SIZE.search(sized[2])
            inline_size = size_value(dimension[0]) if dimension else ""

    labeled_model = label_value(details, r"Model\s+Size")
    labeled_size = size_value(label_value(details, r"(?:Component\s+)?Size"))
    if labeled_model:
        dimension = COMPONENT_SIZE.search(labeled_model)
        if dimension:
            labeled_size = labeled_size or size_value(dimension[0])
            model = labeled_model[:dimension.start()].rstrip(" -\u2014") or model
        else:
            model = labeled_model
    component_size = labeled_size or inline_size

    material_source = report_text(label_text(details, r"Material(?:\s+Grade)?"))
    return {
        "part": part,
        "model_name": model,
        "component_size": component_size,
        "model_size": model_and_size(model, component_size),
        "material_source": material_source,
        "material": display_material(material_source, process),
        "forging_size": label_value(details, r"Forging\s+Size"),
        "weight_per_pc": piece_weight(details, process),
    }


def extract_annexure(raw):
    if not raw.startswith(b"%PDF-"):
        raise ValueError("The file does not have a PDF signature.")
    try:
        reader = PdfReader(BytesIO(raw))
        if reader.is_encrypted:
            raise ValueError("Password-protected PDFs are unsupported.")
        if len(reader.pages) > 30:
            raise ValueError("A PDF can contain up to 30 pages.")
        text = "\n".join(page.extract_text(extraction_mode="layout").replace("\x00", "")
                         for page in reader.pages)
    except (PyPdfError, OSError, RecursionError, OverflowError) as exc:
        raise ValueError("The PDF could not be read.") from exc
    if not re.search(r"ANNEXURE\s+II\b", text, re.I):
        raise ValueError("No readable Annexure II form was found. Scanned PDFs need a text layer.")

    sections = PART_II.split(text, maxsplit=1)[0]
    table = TABLE.search(sections)
    if not table:
        raise ValueError("No Annexure II item table was found.")
    end = END_TABLE.search(sections, table.end())
    if not end:
        raise ValueError("The end of the Annexure II item table could not be found.")
    footer = sections[end.start():]
    party, address = party_fields(footer)
    process = processing_type(footer)
    challan = re.search(r"\b(?:Chn|Challan)\s*(?:No\.?|Number)\s*:\s*([A-Z0-9/-]+)", sections, re.I)
    issued = re.search(r"\bDate\s+and\s+time\s+of\s+issue\s+(\d{1,2}[/.-]\d{1,2}[/.-]\d{4})", footer, re.I)
    issue_date = ""
    if issued:
        try:
            issue_date = datetime.strptime(re.sub(r"[.-]", "/", issued[1]), "%d/%m/%Y").date().isoformat()
        except ValueError:
            pass

    rows = []
    warnings = []
    current = None
    continuations = []

    def finish_row():
        if current is None:
            return
        code, contents = current.groups()
        tail = ROW_END.search(contents)
        if tail:
            description = contents[:tail.start()]
            qty = format(quantity(tail["qty"]).normalize(), "f")
            card = tail["card"] or ""
        else:
            card_only = re.search(r"(?:^|\s{10,})((?:JC[0-9]{1,20}|[0-9]{6,20}))\s*$", contents, re.I)
            card = card_only[1] if card_only else ""
            description = contents[:card_only.start()] if card_only else contents
            description = re.split(r"\s{2,}", description.strip(), maxsplit=1)[0]
            qty = ""
        if not qty or not card:
            warnings.append(f"{code}: check the quantity and Job Card number against the PDF.")
        details = "\n".join(continuations)
        fields = row_summary(description, details, process)
        # CHALLAN_FORGING_ODIDTL_V1: OD, ID and TL come only from Data View
        # (filled in enrich_jobcards). Never from the PDF.
        fields["forging_size"] = ""
        fields.update(dict.fromkeys(FORGING_DIMENSION_KEYS, forging_size_blank(process)))
        rows.append(dict(fields, hrc=hardness_value(details), item_code=code, qty=qty, jobcard_no=card, mtc_no="", rm_dia="", cut_size_mm=""))

    for line in TABLE.sub("", sections[table.end():end.start()]).splitlines():
        if not line.strip():
            continue
        item = ITEM.match(line)
        if item:
            finish_row()
            current = item
            continuations = []
        elif current:
            continuations.append(line)
    finish_row()
    if not rows or len(rows) > MAX_ROWS:
        raise ValueError(f"The item table must contain 1 to {MAX_ROWS} rows.")

    total = re.search(rf"^\s*3\.\s*Quantity[ \t]+({QUANTITY})(?![\d.,])", footer, re.I | re.M)
    declared = format(quantity(total[1]).normalize(), "f") if total else ""
    if not declared:
        warnings.append("No printed total quantity was extracted. Check the rows against the PDF.")
    return {
        "fingerprint": sha256(raw).hexdigest(),
        "header": {
            "party_name": party,
            "party_address": address,
            "challan_no": challan[1] if challan else "",
            "date": issue_date,
            "processing_type": process,
        },
        "rows": rows,
        "declared_qty": declared,
        "warnings": warnings,
    }


def material_value(value):
    value = report_text(value)
    # Some imported cards contain a part description with a Size label in this field.
    return "" if re.search(r"\bsize\s*:", value, re.I) else value


def jobcard_details(record, process):
    card_notes = "\n".join(report_text(record[key]) for key in ("remarks", "card_size"))
    item_notes = "\n".join(report_text(record[key]) for key in ("item_description", "item_size"))
    card = row_summary(report_text(record["item_name"]), "\n" + card_notes, process)
    item = row_summary(report_text(record["item_description"]), "\n" + item_notes, process)
    return {
        "material_source": (material_value(record["card_material"]) or card["material_source"]
                            or material_value(record["item_material"]) or item["material_source"]),
        "forging_size": card["forging_size"] or item["forging_size"],
        "weight_per_pc": card["weight_per_pc"] or item["weight_per_pc"],
        "model_name": card["model_name"] or item["model_name"],
        "component_size": (
            size_value(label_value(card_notes, r"(?:Component\s+)?Size"))
            or size_value(record["card_size"]) or card["component_size"]
            or size_value(label_value(item_notes, r"(?:Component\s+)?Size"))
            or size_value(record["item_size"]) or item["component_size"]
        ),
    }


ROUND_BAR_KEYS = ("raw_material_diameter_mm", "cut_size_mm", "calculated_forging_weight", "is_round_bar")


def piece_weight_from_data_view(row):
    """Return the Data View weight for a verified Round Bar row, else blank."""
    weight = report_text(row.get("calculated_forging_weight"))
    if not (row.get("round_bar_eligible") and row.get("raw_material_diameter_mm")
            and row.get("cut_size_mm") and re.fullmatch(PIECE_WEIGHT, weight)):
        return ""
    value = quantity(weight)
    return format(value.normalize(), "f") if value > 0 else ""


def material_with_diameter(material, diameter):
    """CHALLAN_MATERIAL_DIAMETER_V1: append the bar diameter parsed from
    ji.material ("Round Bar EN19 210 mm" -> 210 mm). Never the PDF SIZE line."""
    material = report_text(material)
    if not diameter:
        return material
    dia = format(Decimal(str(diameter)).normalize(), "f")
    if re.search(rf"(?<![\d.]){re.escape(dia)}\s*mm\b", material, re.I):
        return material
    suffix = f"Ø{dia} mm"
    return f"{material} — {suffix}" if material else suffix


def rm_dia_value(row):
    """CHALLAN_RM_DIA_V1: bar diameter parsed from ji.material, trailing zeros
    trimmed (210.000 -> 210). Blank when unknown or not a Round Bar, never zero."""
    if row.get("round_bar_status") in ("not_round_bar", "unknown_material", "ambiguous_items"):
        return ""
    try:
        value = Decimal(report_text(row.get("raw_material_diameter_mm")))
    except ArithmeticError:
        return ""
    return format(value.normalize(), "f") if value > 0 else ""


def cut_size_value(row, texts):
    """CHALLAN_CUT_SIZE_V1: cut size from Data View, trailing zeros trimmed
    (113.000 -> 113). Falls back to the single ji.cutting_size text when the
    number is unknown. Blank when not a Round Bar or the items disagree."""
    if row.get("round_bar_status") in ("not_round_bar", "unknown_material", "ambiguous_items"):
        return ""
    try:
        value = Decimal(report_text(row.get("cut_size_mm")))
    except ArithmeticError:
        value = None
    if value is not None and value > 0:
        return format(value.normalize(), "f")
    return next(iter(texts)) if len(texts) == 1 else ""


FORGING_SIZE_BLANK = "—"
FORGING_DIMENSION_KEYS = ("forging_od", "forging_id", "forging_tl")
# CHALLAN_ROUGH_TURNING_V1: processes that show the Forging columns.
FORGING_COLUMN_PROCESSES = {"forging", "roughturning"}


def forging_size_blank(process):
    """Dash on Forging / Rough Turning challans so an unrecorded size reads as "not recorded"."""
    forging = any(re.sub(r"\s+", "", part).casefold() in FORGING_COLUMN_PROCESSES for part in process.split(","))
    return FORGING_SIZE_BLANK if forging else ""


def forging_dimension_values(row, found, process):
    """CHALLAN_FORGING_ODIDTL_V1: Data View OD, ID and TL, each on its own,
    trailing zeros trimmed (202.000 -> 202, 12.500 -> 12.5). A column is blank
    when that value is missing or matching items disagree on it. No fallback to
    the PDF, description or Model Size."""
    matching = [
        record for record in found
        if record["item_id"] is not None and (
            not record["child_code"] or not row["item_code"]
            or row["item_code"] == record["child_code"]
        )
    ]
    values = {}
    for key in FORGING_DIMENSION_KEYS:
        stored = {record[key] for record in matching}
        value = Decimal(str(stored.pop())) if len(stored) == 1 and None not in stored else None
        if value is None or value <= 0:
            values[key] = forging_size_blank(process)
        else:
            values[key] = format(value.normalize(), "f")
    return values


def data_view_text(row, found, column):
    """CHALLAN_HT_HRC_REMARK_V1: one stored Data View text from the matching
    active item(s). Blank when empty or when matching items disagree."""
    stored = {
        report_text(record[column])
        for record in found
        if record["item_id"] is not None and (
            not record["child_code"] or not row["item_code"]
            or row["item_code"] == record["child_code"]
        )
    }
    return stored.pop() if len(stored) == 1 else ""


def heat_treatment_challan(process):
    """CHALLAN_HT_WEIGHT_V1: Heat Treatment, with Forging / Rough Turning taking
    precedence exactly as in report_headers()."""
    processes = {re.sub(r"\s+", "", part).casefold() for part in process.split(",")}
    return "heattreatment" in processes and not processes & FORGING_COLUMN_PROCESSES


def ht_weight_value(row, found):
    """CHALLAN_HT_WEIGHT_V1: stored Heat Treatment Weight / Pc from Data View.
    Blank when none is stored or matching items disagree. Never Round Bar."""
    stored = {
        record["ht_weight_per_pc"]
        for record in found
        if record["item_id"] is not None and (
            not record["child_code"] or not row["item_code"]
            or row["item_code"] == record["child_code"]
        )
    }
    value = stored.pop() if len(stored) == 1 else None
    if value is None or Decimal(str(value)) <= 0:
        return ""
    return format(Decimal(str(value)).normalize(), "f")


THREE_PLACES = Decimal("0.001")
DIMENSION_LIMIT = Decimal("1000000000")      # DECIMAL(12,3)
QUANTITY_LIMIT = Decimal("100000000000")     # DECIMAL(14,3)
SAVED_TEXT = (("mtc_no", 50), ("model_size", 255), ("part", 100), ("material", 255),
              ("hrc", 30), ("challan_remark", 255))
SAVED_DECIMAL = ("rm_dia", "cut_size_mm", "forging_od", "forging_id", "forging_tl")


def stored_decimal(value, pattern, limit):
    """JOBWORK_CHALLAN_SAVE_V1: a posted number as DECIMAL(..,3), else None."""
    text = report_text(value)
    if not re.fullmatch(pattern, text):
        return None
    number = quantity(text).quantize(THREE_PLACES, rounding=ROUND_HALF_UP)
    return number if number < limit else None


def stored_date(value):
    for layout in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(value, layout).date()
        except ValueError:
            continue
    return None


def save_challan(connection, draft, user_id):
    """JOBWORK_CHALLAN_SAVE_V1: store the exported challan and write HT Weight / Pc
    and Remarks back to the matched Job Card items, all in one transaction.
    Only ht_weight_per_pc and challan_remark are ever written to job_card_items;
    blanks are skipped, never written as NULL."""
    header = {key: report_text(draft["header"].get(key)) for key, _, _ in REPORT_FIELDS}
    challan_no = one_line(header["challan_no"])
    if not challan_no or len(challan_no) > 30:
        raise ValueError("Challan number is missing or longer than 30 characters.")
    process = header["processing_type"]
    visible = {key for key, _, _ in report_headers(process)}
    heat_treatment = heat_treatment_challan(process)
    gstin = report_text(draft["header"].get("gstin")).upper()

    lines = []
    total_qty = total_weight = None
    for row in draft["rows"]:
        qty = stored_decimal(row.get("qty"), QUANTITY, QUANTITY_LIMIT)
        piece = stored_decimal(row.get("weight_per_pc"), PIECE_WEIGHT, DIMENSION_LIMIT)
        weight = None
        if qty is not None and piece is not None:
            weight = (qty * piece).quantize(THREE_PLACES, rounding=ROUND_HALF_UP)
            weight = weight if weight < QUANTITY_LIMIT else None
        if qty is not None:
            total_qty = (total_qty or 0) + qty
        if weight is not None:
            total_weight = (total_weight or 0) + weight
        line = {
            "job_card_no": report_text(row.get("jobcard_no"))[:30] or None,
            "child_code": report_text(row.get("item_code"))[:100] or None,
            "qty": qty, "weight_per_pc": piece, "total_weight": weight,
        }
        # The saved line mirrors the printed challan: hidden columns stay NULL.
        for key, size in SAVED_TEXT:
            text = report_text(row.get(key)) if key in visible else ""
            line[key] = text[:size] or None
        for key in SAVED_DECIMAL:
            line[key] = stored_decimal(row.get(key), PIECE_WEIGHT, DIMENSION_LIMIT) if key in visible else None
        lines.append(line)
    if total_qty is not None and total_qty >= QUANTITY_LIMIT:
        total_qty = None
    if total_weight is not None and total_weight >= QUANTITY_LIMIT:
        total_weight = None

    try:
        connection.start_transaction()
        with connection.cursor(dictionary=True) as cursor:
            challan = (
                stored_date(header["date"]), process[:100] or None,
                header["party_name"][:255] or None, header["party_address"][:500] or None,
                gstin if GSTIN.fullmatch(gstin) else None, total_qty, total_weight,
            )
            cursor.execute(
                """
                INSERT INTO jobwork_challan
                    (challan_no, challan_date, processing_type, party_name, party_address,
                     party_gstin, total_qty, total_weight, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE id = LAST_INSERT_ID(id),
                    challan_date = %s, processing_type = %s, party_name = %s, party_address = %s,
                    party_gstin = %s, total_qty = %s, total_weight = %s
                """,
                (challan_no, *challan, user_id, *challan),
            )
            challan_id = cursor.lastrowid

            cards = sorted({line["job_card_no"] for line in lines if line["job_card_no"]})
            items = defaultdict(list)
            for start in range(0, len(cards), 500):
                batch = cards[start:start + 500]
                cursor.execute(
                    f"""
                    SELECT ji.id, ji.job_card_no, jc.child_code
                    FROM job_card_items AS ji
                    JOIN job_cards AS jc ON jc.job_card_no = ji.job_card_no
                    WHERE ji.job_card_no IN ({", ".join(["%s"] * len(batch))})
                      AND COALESCE(ji.is_deleted, 0) = 0
                    """,
                    tuple(batch),
                )
                for record in cursor.fetchall():
                    items[record["job_card_no"]].append(record)

            matches = []
            for line in lines:
                matched = [
                    record for record in items.get(line["job_card_no"], ())
                    if not record["child_code"] or not line["child_code"]
                    or line["child_code"] == record["child_code"]
                ]
                children = {(record["child_code"] or "").strip() for record in matched}
                if not line["child_code"] and len(children) == 1 and "" not in children:
                    line["child_code"] = next(iter(children))[:100]
                matches.append((matched, children))

            cursor.execute("DELETE FROM jobwork_challan_item WHERE challan_id = %s", (challan_id,))
            if lines:
                cursor.executemany(
                    """
                    INSERT INTO jobwork_challan_item
                        (challan_id, line_no, job_card_no, child_code, mtc_no, model_size, part,
                         material, rm_dia, cut_size_mm, forging_od, forging_id, forging_tl, hrc,
                         qty, weight_per_pc, total_weight, challan_remark)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (challan_id, number, line["job_card_no"], line["child_code"], line["mtc_no"],
                         line["model_size"], line["part"], line["material"], line["rm_dia"],
                         line["cut_size_mm"], line["forging_od"], line["forging_id"], line["forging_tl"],
                         line["hrc"], line["qty"], line["weight_per_pc"], line["total_weight"],
                         line["challan_remark"])
                        for number, line in enumerate(lines, start=1)
                    ],
                )

            for line, (matched, children) in zip(lines, matches):
                # Heat Treatment Weight / Pc is shared by Child Code, like forging dimensions.
                if heat_treatment and line["weight_per_pc"] is not None and line["weight_per_pc"] > 0 and matched:
                    if len(children) == 1 and "" not in children:
                        cursor.execute(
                            """
                            UPDATE job_card_items AS ji
                            JOIN job_cards AS jc ON jc.job_card_no = ji.job_card_no
                            SET ji.ht_weight_per_pc = %s
                            WHERE jc.child_code = %s AND COALESCE(ji.is_deleted, 0) = 0
                            """,
                            (line["weight_per_pc"], next(iter(children))),
                        )
                    elif len(matched) == 1:
                        cursor.execute("UPDATE job_card_items SET ht_weight_per_pc = %s WHERE id = %s",
                                       (line["weight_per_pc"], matched[0]["id"]))
                # Remarks belong to the matched item only.
                if line["challan_remark"] and len(matched) == 1:
                    cursor.execute("UPDATE job_card_items SET challan_remark = %s WHERE id = %s",
                                   (line["challan_remark"], matched[0]["id"]))
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return challan_id


def enrich_jobcards(connection, drafts):
    """Fill only blanks using exact Job Card and linked child item records."""
    ids = sorted({
        row["jobcard_no"]
        for draft in drafts for row in draft["rows"]
        if JOBCARD.fullmatch(row["jobcard_no"])
    })
    if not ids:
        return

    records = defaultdict(list)
    connection.start_transaction(readonly=True)
    with connection.cursor(dictionary=True) as cursor:
        for start in range(0, len(ids), 500):
            batch = ids[start:start + 500]
            where = ", ".join(["%s"] * len(batch))
            cursor.execute(
                f"""
                SELECT j.job_card_no, j.child_code,
                       ji.item_name, ji.material AS card_material,
                       ji.size AS card_size, ji.remarks,
                       i.item_description, i.material AS item_material, i.size AS item_size,
                       ji.id AS item_id, ji.cutting_size AS cut_size, ji.dia,
                       ji.forging_od, ji.forging_id, ji.forging_tl,
                       ji.hrc AS dv_hrc, ji.challan_remark, ji.ht_weight_per_pc,
                       {WEIGHT_SELECT}
                FROM job_cards AS j
                LEFT JOIN job_card_items AS ji
                  ON ji.job_card_no = j.job_card_no AND COALESCE(ji.is_deleted, 0) = 0
                LEFT JOIN items AS i ON i.item_code = j.child_code
                WHERE j.job_card_no IN ({where})
                """,
                tuple(batch),
            )
            for record in cursor:
                records[record["job_card_no"]].append(record)

    for draft in drafts:
        matches = 0
        for row in draft["rows"]:
            found = records.get(row["jobcard_no"], ())
            # CHALLAN_HT_HRC_REMARK_V1: HRC and Remarks come only from Data View.
            row["hrc"] = data_view_text(row, found, "dv_hrc")
            row["challan_remark"] = data_view_text(row, found, "challan_remark")
            if not found:
                continue
            matches += 1
            candidates = [
                jobcard_details(record, draft["header"]["processing_type"])
                for record in found
                if not record["child_code"] or not row["item_code"] or row["item_code"] == record["child_code"]
            ]
            for field in ("material_source", "weight_per_pc", "model_name", "component_size"):
                if report_text(row[field]):
                    continue
                values = {report_text(detail[field]) for detail in candidates}
                values.discard("")
                if len(values) == 1:
                    row[field] = values.pop()
            row["model_size"] = model_and_size(row["model_name"], row["component_size"])
            row["material"] = display_material(row["material_source"], draft["header"]["processing_type"])
            row.update(forging_dimension_values(row, found, draft["header"]["processing_type"]))
            # CHALLAN_HT_WEIGHT_V1: Heat Treatment uses the stored HT weight (blank
            # the first time), never the Round Bar calculation. None = not HT.
            ht_weight = (ht_weight_value(row, found)
                         if heat_treatment_challan(draft["header"]["processing_type"]) else None)
            # CHALLAN_ROUND_BAR_WEIGHT_V1
            # Verified Data View weight inputs, one value set per active item.
            # Items that disagree leave every weight field blank.
            per_item = {
                record["item_id"]: tuple(record[key] for key in ROUND_BAR_KEYS)
                for record in found
                if record["item_id"] is not None and (
                    not record["child_code"] or not row["item_code"]
                    or row["item_code"] == record["child_code"]
                )
            }
            value_sets = set(per_item.values())
            if len(value_sets) > 1:
                row["jobcard_lookup_status"] = "ambiguous_items"
                row.update(dict.fromkeys(ROUND_BAR_KEYS[:3]))
                row.update(round_bar_eligible=False, round_bar_status="ambiguous_items")
                row["weight_per_pc"] = "" if ht_weight is None else ht_weight
                row["cut_size_mm"] = ""
                continue
            row.update(zip(ROUND_BAR_KEYS, value_sets.pop() if value_sets else (None,) * len(ROUND_BAR_KEYS)))
            weight_fields(row)
            # CHALLAN_WEIGHT_PER_PC_V1
            # Weight / Pc comes only from the verified Round Bar calculation.
            # Anything else is left blank, never zero.
            row["weight_per_pc"] = piece_weight_from_data_view(row) if ht_weight is None else ht_weight
            row["rm_dia"] = rm_dia_value(row)
            row["cut_size_mm"] = cut_size_value(row, {
                report_text(record["cut_size"]) for record in found
                if record["item_id"] is not None and (
                    not record["child_code"] or not row["item_code"]
                    or row["item_code"] == record["child_code"]
                )
            } - {""})
        draft["jobcard_matches"] = matches


def report_headers(process):
    # CHALLAN_ROUGH_TURNING_V1: whitespace-free match ("Ro u g h Tu r n i n g").
    processes = {re.sub(r"\s+", "", part).casefold() for part in process.split(",")}
    # CHALLAN_HRC_HIDDEN_V1 / CHALLAN_HT_HRC_REMARK_V1: HRC and Remarks show
    # on Heat Treatment only. Forging / Rough Turning take precedence.
    if processes & FORGING_COLUMN_PROCESSES:
        hidden = {"hrc", "challan_remark"}
    elif "heattreatment" in processes:
        hidden = {"forging_od", "forging_id", "forging_tl", "rm_dia", "cut_size_mm"}
    else:
        hidden = {"forging_od", "forging_id", "forging_tl", "rm_dia", "cut_size_mm", "hrc", "challan_remark"}
    return tuple(column for column in HEADERS if column[0] not in hidden)


def report_data(draft):
    """Prepare Excel data for a partial draft, retaining only the structural limits."""
    if not isinstance(draft, dict) or not isinstance(draft.get("header"), dict):
        raise ValueError("Send a challan header and item rows.")
    header = {key: report_text(draft["header"].get(key)) for key, _, _ in REPORT_FIELDS}
    rows = draft.get("rows")
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError(f"Provide up to {MAX_ROWS} item rows.")

    columns = report_headers(header["processing_type"])
    entries = []
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"Row {index} is invalid.")
        values = {key: report_text(row.get(key)) for key, _, _ in columns}
        # CHALLAN_FORGING_ODIDTL_V1: the on-screen dash is an empty Excel cell.
        for key in FORGING_DIMENSION_KEYS:
            if values.get(key) == FORGING_SIZE_BLANK:
                values[key] = ""
        for key, pattern in (("qty", QUANTITY), ("weight_per_pc", PIECE_WEIGHT)):
            if re.fullmatch(pattern, values[key]):
                values[key] = quantity(values[key])
        # Only workbook-generated formulas may populate this column.
        values["total_weight"] = None
        entries.append([values[key] for key, _, _ in columns])

    return header, entries
