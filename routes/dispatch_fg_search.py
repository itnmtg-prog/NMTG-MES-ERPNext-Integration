# NMTG_FG_JOURNEY_SEARCH_V1
# Canonical FG search, read-only.

import re
from collections import defaultdict

from flask import Blueprint, jsonify, request, session
from db import get_connection

bp = Blueprint("dispatch_fg_search", __name__)


def is_assembly_placeholder(name):
    name = str(name or "").strip()
    return bool(re.match(r"BOM\s+No\.\s*:", name, re.IGNORECASE)
                or name.casefold() == "witem desc")


@bp.get("/api/dispatch-planning/fg-search")
def fg_search():
    if not session.get("user_id"):
        return jsonify(
            success=False, error="Login required"
        ), 401

    term = str(request.args.get("q") or "").strip()

    if len(term) < 2:
        return jsonify(
            success=True, data=[],
            message="Enter at least 2 characters"
        )

    if len(term) > 100:
        return jsonify(
            success=False, error="Search term too long"
        ), 400

    like = "%" + term.replace(
        "\\", "\\\\"
    ).replace(
        "%", "\\%"
    ).replace(
        "_", "\\_"
    ) + "%"

    # NMTG_SEARCH_SCOPE_V1
    scope = str(request.args.get("scope") or "all").strip().lower()
    if scope == "wo":
        match_sql = "jc.work_order_no LIKE %s"
        match_params = (like,)
    elif scope == "so":
        match_sql = "jc.so_no LIKE %s"
        match_params = (like,)
    else:
        match_sql = (
            "CAST(ji.id AS CHAR) = %s "
            "OR jc.so_no LIKE %s "
            "OR jc.work_order_no LIKE %s "
            "OR jc.customer_name LIKE %s "
            "OR jc.parent_code LIKE %s "
            "OR jc.assembly_name LIKE %s"
        )
        match_params = (term, like, like, like, like, like)

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        cur.execute("""
            SELECT
                MIN(ji.id) AS item_id,
                jc.so_no,
                jc.work_order_no,
                jc.customer_name,
                jc.parent_code,
                jc.assembly_name,
                MIN(ji.delivery_date) AS delivery_date,
                COUNT(*) AS item_count
            FROM job_cards jc
            JOIN job_card_items ji
              ON ji.job_card_no = jc.job_card_no
            WHERE COALESCE(ji.is_deleted, 0) = 0
              AND NULLIF(TRIM(jc.work_order_no), '') IS NOT NULL
              AND NULLIF(TRIM(jc.parent_code), '') IS NOT NULL
              -- NMTG_FG_TRACE_MISSING_ASSEMBLY_V1
              AND (
                  NULLIF(TRIM(jc.assembly_name), '') IS NULL
                  OR (
                      TRIM(jc.assembly_name) NOT REGEXP '^[Bb][Oo][Mm][[:space:]]+[Nn][Oo][.][[:space:]]*:'
                      AND TRIM(jc.assembly_name) <> 'WItem Desc'
                  )
              )
              AND (
                  """ + match_sql + """
              )
            GROUP BY
                jc.so_no,
                jc.work_order_no,
                jc.customer_name,
                jc.parent_code,
                jc.assembly_name
            ORDER BY MIN(ji.id) DESC
            LIMIT 30
        """, match_params)

        rows = cur.fetchall() or []

        for row in rows:
            value = row.get("delivery_date")
            row["delivery_date"] = (
                value.isoformat() if value else ""
            )

        return jsonify(
            success=True,
            data=rows,
            count=len(rows)
        )

    finally:
        cur.close()
        conn.close()


# NMTG_UPLOADED_WO_SO_SEARCH_V1
@bp.get("/api/dispatch-planning/traceability/uploaded-search")
def traceability_uploaded_search():
    return uploaded_source_search(server_import=True)


@bp.get("/api/dispatch-planning/uploaded-search")
def uploaded_source_search(*, server_import=False):
    """Search imported WO/SO and SO-with-Rate source data only."""

    if not session.get("user_id"):
        return jsonify(
            success=False, error="Login required"
        ), 401

    term = str(request.args.get("q") or "").strip()
    scope = str(
        request.args.get("scope") or "all"
    ).strip().lower()

    if scope not in ("all", "wo", "so"):
        return jsonify(
            success=False, error="Invalid search scope"
        ), 400

    if len(term) < 2:
        return jsonify(
            success=True,
            wo_records=[],
            so_records=[]
        )

    if len(term) > 100:
        return jsonify(
            success=False, error="Search term too long"
        ), 400

    # Escape LIKE special characters.
    pattern = "%" + (
        term.replace("!", "!!")
            .replace("%", "!%")
            .replace("_", "!_")
    ) + "%"

    def build_filter(columns):
        return " OR ".join(
            column + " LIKE %s ESCAPE '!'"
            for column in columns
        )

    def iso(value):
        return value.isoformat() if value else ""

    def value(value):
        return str(value) if value is not None else ""

    if scope == "wo":
        wo_columns = ["l.work_order_no"]

    elif scope == "so":
        wo_columns = ["l.so_no"]

    else:
        wo_columns = [
            "l.work_order_no",
            "l.so_no",
            "l.item_code",
            "l.item_description"
        ]

    wo_filter = build_filter(wo_columns)

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    try:
        if server_import:
            conn.start_transaction(readonly=True)
        # Only the latest uploaded WO/SO report.
        cur.execute("""
            SELECT
                l.id,
                l.source_row,
                l.work_order_no,
                l.so_no,
                l.so_date,
                l.item_code,
                l.item_description,
                l.so_qty,
                l.pending_so_qty,
                l.wo_date,
                l.wo_qty,
                l.pending_wo_qty
            FROM dispatch_wo_so_source_lines l
            WHERE l.batch_id = (
                SELECT MAX(id)
                FROM dispatch_wo_so_source_batches
            )
            AND (
        """ + wo_filter + """
            )
            ORDER BY l.id DESC
            LIMIT 40
        """, tuple([pattern] * len(wo_columns)))

        wo_rows = cur.fetchall() or []

        wo_records = []

        for r in wo_rows:
            wo_records.append({
                "source": "WO SO.csv",
                "source_id": r["id"],
                "source_row": r["source_row"],
                "work_order_no": r["work_order_no"] or "",
                "so_no": r["so_no"] or "",
                "so_date": iso(r["so_date"]),
                "item_code": r["item_code"] or "",
                "item_description":
                    r["item_description"] or "",
                "customer_name": "",
                "so_qty": value(r["so_qty"]),
                "pending_so_qty":
                    value(r["pending_so_qty"]),
                "wo_date": iso(r["wo_date"]),
                "wo_qty": value(r["wo_qty"]),
                "pending_wo_qty":
                    value(r["pending_wo_qty"])
            })


        # NMTG_UPLOADED_REAL_FG_LINK_V1
        # Resolve uploaded WO + FG Code to a real JMS FG ID.
        # Never invent an ID or select an ambiguous group.
        import re
        from collections import defaultdict

        def normalize_wo(value):
            text = str(value or "").strip().upper()
            match = re.fullmatch(
                r"(?:WO|W)?0*(\\d+)", text
            )
            return (
                str(int(match.group(1)))
                if match else text
            )

        def normalize_code(value):
            return str(value or "").strip().upper()

        fg_codes = sorted({
            normalize_code(r["item_code"])
            for r in wo_records
            if normalize_code(r["item_code"])
        })

        jms_groups = defaultdict(list)

        if fg_codes:
            marks = ",".join(["%s"] * len(fg_codes))

            cur.execute("""
                SELECT
                    jc.work_order_no,
                    jc.parent_code,
                    jc.so_no,
                    jc.assembly_name,
                    jc.customer_name,
                    MIN(ji.id) AS fg_item_id
                FROM job_cards jc
                JOIN job_card_items ji
                  ON ji.job_card_no COLLATE utf8mb4_unicode_ci
                   = jc.job_card_no COLLATE utf8mb4_unicode_ci
                WHERE COALESCE(ji.is_deleted, 0) = 0
                  AND jc.parent_code IN (
            """ + marks + """
                  )
                GROUP BY
                    jc.work_order_no,
                    jc.parent_code,
                    jc.so_no,
                    jc.assembly_name,
                    jc.customer_name
            """, tuple(fg_codes))

            for group in cur.fetchall() or []:
                if is_assembly_placeholder(group["assembly_name"]):
                    continue
                key = (
                    normalize_wo(group["work_order_no"]),
                    normalize_code(group["parent_code"])
                )
                jms_groups[key].append(int(group["fg_item_id"]))

        for record in wo_records:
            key = (
                normalize_wo(record["work_order_no"]),
                normalize_code(record["item_code"])
            )

            matched = jms_groups.get(key, []) if all(key) else []
            record["jms_group_count"] = len(matched)
            record["jms_fg_item_id"] = matched[0] if len(matched) == 1 else None


        so_records, so_truncated = [], False
        show_rates = str(session.get("role") or "").strip().lower() == "admin"
        if scope != "wo":
            so_columns = ["l.so_no"]
            if scope == "all":
                so_columns += ["l.item_code", "l.customer_name", "l.model_description", "l.size_description"]
            so_filter = build_filter(so_columns)
            if server_import:
                so_records = _server_imported_so_rows(
                    cur, so_filter, (pattern,) * len(so_columns), show_rates
                )
            else:
                so_records, so_truncated = _imported_so_search(
                    cur, term, pattern, so_filter, len(so_columns), show_rates
                )

        return jsonify(
            success=True,
            wo_records=wo_records,
            so_records=so_records,
            wo_count=len(wo_records),
            so_count=len(so_records),
            so_truncated=so_truncated,
            show_so_rates=show_rates,
        )

    finally:
        cur.close()
        conn.close()

def _server_imported_so_rows(cur, so_filter, params, show_rates):
    """Use the import scope and result order expected by the SERVER bundle."""
    cur.execute("""
        SELECT l.id AS source_id, l.source_row, l.so_no, l.so_date,
               l.item_code, l.customer_name, l.due_qty, l.delivery_date,
               l.unit_rate, l.model_description AS item_description,
               l.size_description AS size
        FROM dispatch_so_source_lines l
        WHERE l.batch_id = (
            SELECT MAX(id)
            FROM dispatch_so_source_batches
            WHERE LEFT(original_name, 13) <> '[Historical] '
        )
        AND (
    """ + so_filter + """)
        ORDER BY l.id DESC
        LIMIT 40
    """, params)
    records = cur.fetchall()
    for row in records:
        row["source"] = "SO with Rate.csv"
        row["work_order_no"] = ""
        row["due_qty"] = str(row["due_qty"]) if row["due_qty"] is not None else ""
        if show_rates:
            row["unit_rate"] = str(row["unit_rate"]) if row["unit_rate"] is not None else ""
        else:
            row.pop("unit_rate")
        for field in ("so_date", "delivery_date"):
            row[field] = row[field].isoformat() if row[field] else ""
        for field in ("item_code", "item_description", "size", "so_no", "customer_name"):
            row[field] = row[field] or ""
    return records


def _imported_so_search(cur, term, pattern, partial_filter, column_count, show_rates):
    from routes.dispatch_so_source_fields import _decode

    select = """
        SELECT l.id AS source_id, l.batch_id, b.original_name AS source_filename,
               l.source_row, l.so_no, l.so_date, l.item_code, l.customer_name,
               l.due_qty, l.delivery_date, l.unit_rate, l.source_values,
               l.model_description AS item_description, l.size_description AS size,
               l.family_key, l.model_key, l.size_key
        FROM dispatch_so_source_lines l
        JOIN dispatch_so_source_batches b ON b.id=l.batch_id
        WHERE
    """
    order = " ORDER BY l.batch_id DESC, l.source_row, l.id"
    # Include older snapshots for historical orders and verified source links.
    # Limit the broad suggestions and let the caller request the full SO.
    cur.execute(select + "l.so_no = %s" + order, (term,))
    rows = cur.fetchall()
    truncated = False
    if not rows:
        cur.execute(select + partial_filter + order + " LIMIT 41", (pattern,) * column_count)
        rows = cur.fetchall()
        truncated = len(rows) > 40
        rows = rows[:40]

    _link_imported_so_rows(cur, rows)
    for row in rows:
        source = _decode(row)
        row.pop("source_values")
        row["source"] = "SO with Rate.csv"
        row["source_sheet"] = source.get("source_sheet")
        row["so_qty"] = source.get("ordered_qty")
        row["due_qty"] = source.get("due_qty", str(row["due_qty"]))
        if show_rates:
            stored_rate = row["unit_rate"]
            row["unit_rate"] = source.get("rate", str(stored_rate) if stored_rate is not None else None)
        else:
            row.pop("unit_rate")
        for field in ("so_date", "delivery_date"):
            if row[field] is not None:
                row[field] = row[field].isoformat()
    return _deduplicate_imported_so_rows(rows), truncated


def _deduplicate_imported_so_rows(rows):
    def normalize(value):
        return " ".join(re.sub(r"_x000D_", " ", str(value or ""), flags=re.I).upper().split())

    def description_key(row):
        return tuple(normalize(row[field]) for field in ("so_no", "item_description", "size"))

    codes = defaultdict(set)
    for row in rows:
        if row["item_code"]:
            codes[description_key(row)].add(normalize(row["item_code"]))

    groups = defaultdict(list)
    for row in rows:
        description = description_key(row)
        code = normalize(row["item_code"])
        if not code and any(description[1:]) and len(codes[description]) == 1:
            code = next(iter(codes[description]))
        key = (*description, code)
        if not any(key[1:]):
            key = (*key, row["source_id"])
        groups[key].append(row)

    results = []
    for group in groups.values():
        newest_batch = group[0]["batch_id"]
        latest = {}
        for row in group:
            if row["batch_id"] != newest_batch:
                continue
            line = tuple(row.get(field) for field in (
                "so_date", "delivery_date", "customer_name", "so_qty", "due_qty", "unit_rate"
            ))
            if line in latest:
                existing = latest[line]
                existing["linked_fgs"] = list({
                    fg["item_id"]: fg for fg in existing["linked_fgs"] + row["linked_fgs"]
                }.values())
            else:
                latest[line] = row
        if len(latest) == 1:
            row = next(iter(latest.values()))
            row["linked_fgs"] = list({
                fg["item_id"]: fg for snapshot in group for fg in snapshot["linked_fgs"]
            }.values())
            if not row["item_code"]:
                row["item_code"] = next((snapshot["item_code"] for snapshot in group if snapshot["item_code"]), "")
        else:
            # A historical line with its own verified FG can represent another WO.
            represented = {fg["item_id"] for row in latest.values() for fg in row["linked_fgs"]}
            for row in group:
                missing = [fg for fg in row["linked_fgs"] if fg["item_id"] not in represented]
                if missing:
                    results.append(dict(row, linked_fgs=missing))
                    represented.update(fg["item_id"] for fg in missing)
        results.extend(latest.values())
    return results


def _link_imported_so_rows(cur, rows):
    from routes.so_source_lookup import _product

    if not rows:
        return

    def key(value):
        return str(value or "").strip().upper()

    so_numbers = sorted({key(row["so_no"]) for row in rows})
    marks = ",".join(["%s"] * len(so_numbers))
    cur.execute(f"""
        SELECT a.fg_item_id, a.so_no, jc.work_order_no,
               COALESCE(s.source_line_id, a.source_line_id) AS source_id
        FROM dispatch_wo_so_allocations a
        JOIN job_card_items ji ON ji.id=a.fg_item_id AND COALESCE(ji.is_deleted, 0)=0
        JOIN job_cards jc ON jc.job_card_no=ji.job_card_no
        LEFT JOIN dispatch_so_source_allocations s ON s.allocation_id=a.id
        WHERE a.so_no IN ({marks})
    """, tuple(so_numbers))
    allocations = cur.fetchall()
    work_orders = sorted({row["work_order_no"] for row in allocations if row["work_order_no"]})
    match = f"jc.so_no IN ({marks})"
    if work_orders:
        match += " OR jc.work_order_no IN (" + ",".join(["%s"] * len(work_orders)) + ")"

    cur.execute(f"""
        SELECT MIN(ji.id) AS item_id, jc.so_no, jc.work_order_no, jc.parent_code,
               jc.assembly_name, jc.customer_name, i.item_description, i.size
        FROM job_cards jc
        JOIN job_card_items ji ON ji.job_card_no=jc.job_card_no
        LEFT JOIN items i ON i.item_code=jc.parent_code
        WHERE COALESCE(ji.is_deleted, 0)=0 AND ({match})
          AND NULLIF(TRIM(jc.work_order_no), '') IS NOT NULL
          AND NULLIF(TRIM(jc.parent_code), '') IS NOT NULL
        GROUP BY jc.so_no, jc.work_order_no, jc.parent_code, jc.assembly_name,
                 jc.customer_name, i.item_description, i.size
        ORDER BY item_id
    """, (*so_numbers, *work_orders))

    groups, by_so, by_source = {}, defaultdict(dict), defaultdict(dict)
    for group in cur.fetchall():
        if is_assembly_placeholder(group["assembly_name"]):
            continue
        group["product"] = _product(group.pop("item_description"), group.pop("size"))
        item_id = group["item_id"]
        groups[item_id] = group
        by_so[key(group["so_no"])][item_id] = group
    for allocation in allocations:
        item_id = allocation["fg_item_id"]
        if item_id in groups:
            group = groups[item_id]
            so_no = key(allocation["so_no"])
            if allocation["source_id"] is None:
                by_so[so_no][item_id] = group
            else:
                by_source[(so_no, allocation["source_id"])][item_id] = group

    for row in rows:
        so_no, item_code = key(row["so_no"]), key(row["item_code"])
        product = tuple(row.pop(field) for field in ("family_key", "model_key", "size_key"))
        candidates = by_so[so_no].values()
        linked = list(by_source[(so_no, row["source_id"])].values())
        if not linked and item_code:
            linked = [group for group in candidates if key(group["parent_code"]) == item_code]
        if not linked and not item_code and all(product):
            matched = [group for group in candidates if group["product"] == product]
            if len({key(group["parent_code"]) for group in matched}) == 1:
                linked = matched
        row["linked_fgs"] = [
            {field: group[field] for field in ("item_id", "so_no", "work_order_no", "parent_code",
                                                "assembly_name", "customer_name")}
            for group in linked
        ]


# Global planning search uses source identities without making source rows actionable.
def identifier_source_matches(cur, term):
    from collections import defaultdict

    term = term.upper()
    if not re.fullmatch(r"(?:S[0-9]{5,}|W[0-9]{8,})", term):
        return None
    is_so = term.startswith("S")
    limit = 250
    identifier = "so_no" if is_so else "work_order_no"
    cur.execute(f"""
        SELECT id AS source_id, so_no, work_order_no, item_code, item_description,
               '' AS customer_name, pending_wo_qty, so_date, so_qty
        FROM dispatch_wo_so_source_lines
        WHERE batch_id=(SELECT MAX(id) FROM dispatch_wo_so_source_batches)
          AND {identifier}=%s
        ORDER BY id
        LIMIT {limit + 1}
    """, (term,))
    wo_rows = cur.fetchall()
    so_rows = []
    if is_so:
        from routes.dispatch_so_source_fields import _decode, decimal_text, decimal_value, pending_value

        cur.execute(f"""
            SELECT l.id AS source_id,l.so_no,l.item_code,l.customer_name,l.model_description AS item_description,
                   l.delivery_date,l.due_qty,l.so_date,l.unit_rate,l.size_description,l.source_values,
                   l.source_row,l.batch_id,b.original_name AS source_filename
            FROM dispatch_so_source_lines l
            JOIN dispatch_so_source_batches b ON b.id=l.batch_id
            WHERE l.batch_id=(SELECT MAX(batch_id) FROM dispatch_so_source_lines WHERE so_no=%s)
              AND l.so_no=%s
            ORDER BY l.id
            LIMIT {limit + 1}
        """, (term,term))
        so_rows = cur.fetchall()
        for row in so_rows:
            source = _decode(row)
            row.pop('source_values', None)
            row['unit_rate'] = source.get('rate') if source else decimal_text(row['unit_rate'])
            row['original_amount'] = source.get('original_amount')
            row['original_amount_scope'] = source.get('original_amount_scope')
            row['pending_line_value'] = source.get('pending_line_value') if source else decimal_text(
                pending_value(decimal_value(row['due_qty']), decimal_value(row['unit_rate']))
            )
            row['ordered_qty'] = source.get('ordered_qty')
            row['source_sheet'] = source.get('source_sheet')
            row['conflicts'] = source.get('ambiguous_fields', [])
    for row in wo_rows + so_rows:
        for field in ("so_date", "delivery_date"):
            if row.get(field):
                row[field] = row[field].isoformat()

    truncated = len(wo_rows) > limit or len(so_rows) > limit
    wo_rows, so_rows = wo_rows[:limit], so_rows[:limit]

    def normalized(value):
        return str(value or "").strip().upper()

    # The WO mapping report can carry a header label in the party field.
    # Use the workbook customer only when the same SO has one verified name.
    customers_by_so = defaultdict(set)
    customer_rows = so_rows
    if not is_so:
        source_sos = sorted({row["so_no"] for row in wo_rows if normalized(row["so_no"])})
        if source_sos:
            marks = ",".join(["%s"] * len(source_sos))
            cur.execute("""
                SELECT DISTINCT so_no, customer_name
                FROM dispatch_so_source_lines
                WHERE batch_id=(SELECT MAX(id) FROM dispatch_so_source_batches WHERE LEFT(original_name, 13) <> '[Historical] ')
                  AND so_no IN (""" + marks + """)
            """, tuple(source_sos))
            customer_rows = cur.fetchall()
    for row in customer_rows:
        name = str(row["customer_name"] or "").strip()
        if name:
            customers_by_so[normalized(row["so_no"])].add(name)
    for row in wo_rows:
        if normalized(row["customer_name"]) in ("", "PEND W.O QTY"):
            names = customers_by_so[normalized(row["so_no"])]
            row["customer_name"] = next(iter(names)) if len(names) == 1 else None

    work_orders = sorted({r["work_order_no"] for r in wo_rows if r["work_order_no"]} |
                         ({term} if not is_so else set()))
    ambiguous_source_keys = set()
    if work_orders:
        marks = ",".join(["%s"] * len(work_orders))
        cur.execute("""
            SELECT work_order_no, item_code
            FROM dispatch_wo_so_source_lines
            WHERE batch_id=(SELECT MAX(id) FROM dispatch_wo_so_source_batches)
              AND work_order_no IN (""" + marks + """)
            GROUP BY work_order_no, item_code
            HAVING COUNT(DISTINCT NULLIF(TRIM(so_no), '')) > 1
        """, tuple(work_orders))
        ambiguous_source_keys = {
            (normalized(row["work_order_no"]), normalized(row["item_code"]))
            for row in cur.fetchall()
        }
    conditions, params = [], []
    if work_orders:
        conditions.append("jc.work_order_no IN (" + ",".join(["%s"] * len(work_orders)) + ")")
        params.extend(work_orders)
    if is_so:
        conditions.append("(jc.so_no=%s OR a.id IS NOT NULL)")
        params.append(term)

    cur.execute("""
        SELECT MIN(ji.id) AS item_id, jc.work_order_no, jc.parent_code,
               jc.so_no, jc.assembly_name, jc.customer_name,
               MAX(a.id IS NOT NULL) AS allocated
        FROM job_cards jc
        JOIN job_card_items ji ON ji.job_card_no=jc.job_card_no
        LEFT JOIN dispatch_wo_so_allocations a ON a.fg_item_id=ji.id AND a.so_no=%s
        WHERE COALESCE(ji.is_deleted,0)=0 AND (""" + " OR ".join(conditions) + """)
        GROUP BY jc.work_order_no, jc.parent_code, jc.so_no, jc.assembly_name, jc.customer_name
    """, (term, *params))
    by_wo, by_so_code = defaultdict(list), defaultdict(list)
    incomplete = []
    for group in cur.fetchall():
        code = normalized(group["parent_code"])
        wo = normalized(group["work_order_no"])
        so = normalized(group["so_no"])
        group["eligible"] = bool(wo and code and group["assembly_name"] and
                                 group["assembly_name"].strip() and
                                 not is_assembly_placeholder(group["assembly_name"]))
        by_wo[wo].append(group)
        if (is_so and (so == term or group["allocated"])) and code:
            by_so_code[code].append(group)
        if not group["eligible"] and (wo == term or so == term or group["allocated"]):
            incomplete.append(group)

    linked, unlinked = defaultdict(set), []
    seen = set()

    def add(row, source, reason):
        key = (source, normalized(row.get("so_no")), normalized(row.get("work_order_no")),
               normalized(row.get("item_code")), normalized(row.get("item_description")),
               normalized(row.get("customer_name")), row.get("delivery_date"),
               row.get("pending_wo_qty"), row.get("due_qty"), row.get("so_qty"),
               row.get("so_date"), row.get("unit_rate"), normalized(row.get("size_description")),
               row.get("original_amount"), row.get("pending_line_value"), row.get("ordered_qty"))
        if key not in seen:
            seen.add(key)
            unlinked.append(dict(row, source=source, review=reason))

    for row in wo_rows:
        wo = normalized(row["work_order_no"])
        code = normalized(row["item_code"])
        groups = by_wo[wo] if wo else []
        exact = [g for g in groups if code and normalized(g["parent_code"]) == code]
        source_so = normalized(row["so_no"])
        if len(exact) == 1 and exact[0]["eligible"]:
            group = exact[0]
            saved_so = normalized(group["so_no"])
            verified_so = source_so and (source_so == saved_so or (is_so and group["allocated"]))
            source_can_link = ((wo, code) not in ambiguous_source_keys and
                               (not source_so or not saved_so))
            if verified_so or source_can_link:
                linked[group["item_id"]].update(value for value in (source_so, wo) if value)
                if is_so:
                    by_so_code[code].append(group)
                continue
        add(row, "WO SO.csv",
            "Review required: JMS FG identity is missing, conflicting, or ambiguous." if groups else "")

    unlinked_by_code = defaultdict(list)
    for row in unlinked:
        if row.get("item_code"):
            unlinked_by_code[normalized(row["item_code"])].append(row)
    so_rows_by_code = defaultdict(list)
    for row in so_rows:
        code = normalized(row["item_code"])
        comparable = (normalized(row["customer_name"]), normalized(row["item_description"]),
                      normalized(row["size_description"]), row["so_date"],
                      row["delivery_date"], row["due_qty"], row["unit_rate"], row["original_amount"],
                      row["pending_line_value"], row["ordered_qty"])
        if not any(key == comparable for key, _ in so_rows_by_code[code]):
            so_rows_by_code[code].append((comparable, row))

    for code, lines in so_rows_by_code.items():
        groups = {g["item_id"]: g for g in by_so_code[code]} if code else {}
        if len(groups) == 1 and next(iter(groups.values()))["eligible"]:
            linked[next(iter(groups))].add(term)
            continue
        matching_wo = unlinked_by_code[code]
        for _, row in lines:
            if not code and len(so_rows_by_code) > 1 and not (
                row["item_description"] or row["size_description"] or row["due_qty"] is not None
            ):
                continue
            if code and len(lines) == 1 and len(matching_wo) == 1:
                # The same uploaded SO item has one WO mapping. Retain both sources
                # and the workbook due information on that single result.
                matching_wo[0].update(source="WO SO.csv + Sales Order Due with rate.xlsx",
                                      delivery_date=row["delivery_date"], due_qty=row["due_qty"],
                                      unit_rate=row["unit_rate"], size_description=row["size_description"],
                                      original_amount=row["original_amount"], original_amount_scope=row["original_amount_scope"],
                                      pending_line_value=row["pending_line_value"],
                                      ordered_qty=row["ordered_qty"], source_filename=row["source_filename"],
                                      source_row=row["source_row"], source_sheet=row["source_sheet"],
                                      batch_id=row["batch_id"], conflicts=row["conflicts"])
            else:
                add(row, "Sales Order Due with rate.xlsx",
                    "Review required: JMS FG identity is incomplete or ambiguous." if groups else "")

    for group in incomplete:
        if not any(normalized(row["work_order_no"]) == normalized(group["work_order_no"])
                   for row in wo_rows):
            add(dict(source_id=group["item_id"], so_no=group["so_no"],
                     work_order_no=group["work_order_no"], item_code=group["parent_code"],
                     customer_name=group["customer_name"]), "JMS Job Cards",
                "Review required: verify the saved FG code and assembly.")
    return {"linked": linked, "unlinked": unlinked[:limit],
            "truncated": truncated or len(unlinked) > limit}


# Register the LOCAL imported workflows beside the Traceability search routes.
from routes.dispatch_imported_traceability import bp as imported_traceability_bp

bp.register_blueprint(imported_traceability_bp)
