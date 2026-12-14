"""Import identity and verified JMS links used only by Dispatch Traceability."""
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import re

from routes.dispatch_so_source_fields import _decode
from routes.so_source_lookup import _product


def normalized(value):
    return " ".join(re.sub(r"_x000d_", " ", str(value or ""), flags=re.I).upper().split())


def work_order_key(value):
    value = normalized(value)
    match = re.fullmatch(r"(?:WO|W)?0*(\d+)", value)
    return str(int(match[1])) if match else value


def line_ref(row):
    return row["kind"], row["source_id"]


def quantity(value):
    try:
        number = Decimal(str(value))
        if number.is_finite() and 0 < number <= 1_000_000 and number == number.to_integral_value():
            return int(number)
    except (InvalidOperation, ValueError):
        pass
    return None


@dataclass
class ImportLine:
    rows: list
    workflow: dict | None = None
    links: dict = field(default_factory=dict)

    @property
    def anchor(self):
        # Import IDs are append-only. Use the earliest exact line unless an
        # existing workflow already owns a different alias.
        if self.workflow:
            return self.workflow["ref"]
        return min((line_ref(row) for row in self.rows), key=lambda ref: (ref[0] != "wo", ref[1]))

    @property
    def description(self):
        return next((row["item_description"] for row in self.rows if row["item_description"]), "")

    @property
    def planned_qty(self):
        if self.workflow and self.workflow["planned_qty"]:
            return int(self.workflow["planned_qty"])
        rows = sorted(self.rows, key=lambda row: (row["kind"] == "wo", row["batch_id"], row["source_id"]), reverse=True)
        anchor = next(row for row in self.rows if line_ref(row) == self.anchor)
        if self.workflow:
            return quantity(anchor["planned_qty"])
        return next((qty for row in rows if (qty := quantity(row["planned_qty"])) is not None), None)

    @property
    def record(self):
        values = {}
        for row in sorted(self.rows, key=lambda row: (row["kind"] == "so", row["batch_id"], row["source_id"])):
            values.update({key: value for key, value in row.items() if value is not None and value != ""})
        newest = max(self.rows, key=lambda row: (row["kind"] == "wo", row["batch_id"], row["source_id"]))
        values.update({key: newest[key] for key in ("kind", "source_id", "source", "source_filename", "batch_id", "source_row")})
        values["item_description"] = self.description
        values["source_ref"] = "/".join(map(str, self.anchor))
        values["linked_fgs"] = list(self.links.values())
        return values


def _read_rows(cur, so_no=None):
    # Detail lookups only need rows from the same SO. The canonical grouping
    # and verified JMS link checks still run on those rows.
    filter_sql = " WHERE UPPER(TRIM(l.so_no))=%s" if so_no is not None else ""
    params = (so_no,) if so_no is not None else ()
    cur.execute("""
        SELECT l.id AS source_id,l.batch_id,b.original_name AS source_filename,l.source_row,
               l.so_no,l.so_date,l.item_code,l.customer_name,l.due_qty,l.delivery_date,l.unit_rate,
               l.model_description AS item_description,l.size_description AS size,l.source_values,
               l.family_key,l.model_key,l.size_key
        FROM dispatch_so_source_lines l JOIN dispatch_so_source_batches b ON b.id=l.batch_id
    """ + filter_sql + " ORDER BY l.batch_id DESC,l.id", params)
    sales = cur.fetchall()
    for row in sales:
        source = _decode(row)
        row.pop("source_values")
        row.update(kind="so", source="SO with Rate.csv", work_order_no="",
                   source_sheet=source.get("source_sheet"), so_qty=source.get("ordered_qty"),
                   due_qty=source.get("due_qty", row["due_qty"]), unit_rate=source.get("rate", row["unit_rate"]))
        row["planned_qty"] = row["so_qty"] if row["so_qty"] not in (None, "") else row["due_qty"]

    cur.execute("""
        SELECT l.id AS source_id,l.batch_id,b.original_name AS source_filename,l.source_row,
               l.work_order_no,l.so_no,l.so_date,l.item_code,l.item_description,
               l.so_qty,l.pending_so_qty,l.wo_date,l.wo_qty,l.pending_wo_qty
        FROM dispatch_wo_so_source_lines l JOIN dispatch_wo_so_source_batches b ON b.id=l.batch_id
    """ + filter_sql + " ORDER BY l.batch_id DESC,l.id", params)
    work = cur.fetchall()
    for row in work:
        row.update(kind="wo", source="WO SO.csv", customer_name=None,
                   planned_qty=row["wo_qty"])
    return sales, work


def _sales_groups(rows):
    def description(row):
        return tuple(normalized(row.get(key)) for key in ("so_no", "item_description", "size"))

    codes = defaultdict(set)
    for row in rows:
        if row["item_code"]:
            codes[description(row)].add(normalized(row["item_code"]))
    variants = defaultdict(set)
    for row in rows:
        so, model, size = description(row)
        if row["item_code"] and (model or size):
            variants[(so, normalized(row["item_code"]), row["batch_id"])].add((model, size))
    split_products = {key[:2] for key, definitions in variants.items() if len(definitions) > 1}

    groups = defaultdict(list)
    for row in rows:
        so, model, size = description(row)
        code = normalized(row["item_code"])
        matches = codes[(so, model, size)]
        if not code and (model or size) and len(matches) == 1:
            code = next(iter(matches))
        has_variants = not code or (so, code) in split_products
        key = (so, code, model if has_variants else "", size if has_variants else "")
        if not (code or model or size):
            key += (row["source_id"],)
        groups[key].append(row)

    def terms(row):
        return tuple(normalized(row.get(key)) for key in ("delivery_date", "so_qty", "due_qty", "unit_rate"))

    for group in groups.values():
        batches = defaultdict(set)
        for row in group:
            batches[row["batch_id"]].add(terms(row))
        if any(len(terms_in_batch) > 1 for terms_in_batch in batches.values()):
            # Keep independent lines when the same product occurs on one SO
            # snapshot with distinct delivery or quantity/rate terms.
            distinct = defaultdict(list)
            terms_by_date = defaultdict(set)
            for row in group:
                values = terms(row)
                terms_by_date[(row["batch_id"], values[0])].add(values)
            split_dates = {key[1] for key, values in terms_by_date.items() if len(values) > 1}
            for row in group:
                values = terms(row)
                distinct[values if values[0] in split_dates else values[:1]].append(row)
            yield from distinct.values()
        else:
            yield group


def _work_groups(rows):
    groups = defaultdict(list)
    for row in rows:
        work = work_order_key(row["work_order_no"])
        product = normalized(row["item_code"] or row["item_description"])
        key = (work, normalized(row["so_no"]), product)
        if not work or not product:
            key += (row["source_id"],)
        groups[key].append(row)
    return groups.values()


def _attach_workflows(cur, groups):
    cur.execute("SELECT id, source_line_id, so_source_line_id, planned_qty FROM dispatch_source_fg_workflows")
    saved = {}
    for row in cur.fetchall():
        ref = ("wo", row["source_line_id"]) if row["source_line_id"] is not None else ("so", row["so_source_line_id"])
        saved[ref] = dict(row, ref=ref)

    for rows in groups:
        owners = [saved[ref] for row in rows if (ref := line_ref(row)) in saved]
        if len(owners) <= 1:
            yield ImportLine(rows, owners[0] if owners else None)
        else:
            # Existing independent ledgers must never be folded into each other.
            owned = {owner["ref"] for owner in owners}
            partitions = {owner["id"]: [] for owner in owners}
            for row in rows:
                owner = saved.get(line_ref(row)) if line_ref(row) in owned else min(
                    owners, key=lambda owner: (abs(owner["ref"][1] - row["source_id"]), owner["id"])
                )
                partitions[owner["id"]].append(row)
            for owner in owners:
                yield ImportLine(partitions[owner["id"]], owner)


def _verified_links(cur, groups):
    from routes.dispatch_fg_search import is_assembly_placeholder

    cur.execute("""
        SELECT MIN(ji.id) AS item_id, jc.so_no, jc.work_order_no, jc.parent_code,
               jc.assembly_name, jc.customer_name, i.item_description, i.size
        FROM job_cards jc JOIN job_card_items ji ON ji.job_card_no=jc.job_card_no
        LEFT JOIN items i ON i.item_code=jc.parent_code
        WHERE COALESCE(ji.is_deleted,0)=0 AND NULLIF(TRIM(jc.work_order_no),'') IS NOT NULL
          AND NULLIF(TRIM(jc.parent_code),'') IS NOT NULL
        GROUP BY jc.so_no,jc.work_order_no,jc.parent_code,jc.assembly_name,jc.customer_name,i.item_description,i.size
        ORDER BY item_id
    """)
    by_wo, by_code, by_product = defaultdict(list), defaultdict(list), defaultdict(list)
    identities = {}
    for fg in cur.fetchall():
        if is_assembly_placeholder(fg["assembly_name"]):
            continue
        so, code = normalized(fg["so_no"]), normalized(fg["parent_code"])
        product = _product(fg.pop("item_description"), fg.pop("size"))
        identities[(so, work_order_key(fg["work_order_no"]), code,
                    normalized(fg["assembly_name"]), normalized(fg["customer_name"]))] = fg
        by_wo[(work_order_key(fg["work_order_no"]), code)].append(fg)
        by_code[(so, code)].append(fg)
        if all(product):
            by_product[(so, product)].append(fg)

    cur.execute("""
        SELECT a.so_no AS allocated_so,COALESCE(s.source_line_id,a.source_line_id) AS source_id,
               jc.so_no,jc.work_order_no,jc.parent_code,jc.assembly_name,jc.customer_name
        FROM dispatch_wo_so_allocations a
        JOIN job_card_items ji ON ji.id=a.fg_item_id AND COALESCE(ji.is_deleted,0)=0
        JOIN job_cards jc ON jc.job_card_no=ji.job_card_no
        LEFT JOIN dispatch_so_source_allocations s ON s.allocation_id=a.id
    """)
    allocated, exact = defaultdict(list), defaultdict(list)
    for row in cur.fetchall():
        identity = (normalized(row["so_no"]), work_order_key(row["work_order_no"]), normalized(row["parent_code"]),
                    normalized(row["assembly_name"]), normalized(row["customer_name"]))
        fg = identities.get(identity)
        if fg:
            so = normalized(row["allocated_so"])
            allocated[(so, identity[1], identity[2])].append(fg)
            if row["source_id"] is not None:
                exact[row["source_id"]].append(fg)
            else:
                by_code[(so, identity[2])].append(fg)

    source_codes, source_products = defaultdict(set), defaultdict(set)

    def sales_keys(group):
        product_keys = set()
        codes = {(normalized(row["so_no"]), normalized(row["item_code"])) for row in group.rows
                 if row["kind"] == "so" and row["item_code"]}
        for row in group.rows:
            if row["kind"] == "so":
                product = tuple(row[field] for field in ("family_key", "model_key", "size_key"))
                if all(product):
                    product_keys.add((normalized(row["so_no"]), product))
        return codes, product_keys

    for group in groups:
        codes, products = sales_keys(group)
        for key in codes:
            source_codes[key].add(group.anchor)
        for key in products:
            source_products[key].add(group.anchor)

    for group in groups:
        direct = {fg["item_id"]: fg for row in group.rows if row["kind"] == "so"
                  for fg in exact[row["source_id"]]}
        if direct:
            group.links.update(direct)
            continue

        codes, products = sales_keys(group)
        for row in group.rows:
            so, code = normalized(row["so_no"]), normalized(row["item_code"])
            if row["kind"] == "wo":
                wo = work_order_key(row["work_order_no"])
                candidates = allocated[(so, wo, code)]
                if not candidates and wo and code:
                    candidates = [fg for fg in by_wo[(wo, code)]
                                  if not so or not normalized(fg["so_no"]) or normalized(fg["so_no"]) == so]
                distinct = {fg["item_id"]: fg for fg in candidates}
                if len(distinct) == 1:
                    group.links.update(distinct)
        # Product-level matches are insufficient when more than one distinct
        # imported line could own the same JMS work order. Exact allocations
        # above remain valid for each individual line.
        for key in codes:
            if len(source_codes[key]) == 1:
                group.links.update((fg["item_id"], fg) for fg in by_code[key])
        if not codes:
            for key in products:
                matching = by_product[key]
                if len(source_products[key]) == 1 and len({normalized(fg["parent_code"]) for fg in matching}) == 1:
                    group.links.update((fg["item_id"], fg) for fg in matching)


def _merge_reports(groups):
    matches = defaultdict(lambda: {"so": [], "wo": []})
    for group in groups:
        row = group.record
        so, code = normalized(row.get("so_no")), normalized(row.get("item_code"))
        if so and code:
            matches[(so, code)][row["kind"]].append(group)
    merged = {}
    for records in matches.values():
        if len(records["so"]) != 1 or len(records["wo"]) != 1:
            continue
        so, wo = records["so"][0], records["wo"][0]
        # A matching SO and product identifies a relationship, but a WO
        # may cover only part of that line. Only a shared verified JMS FG
        # establishes that both results open the same workflow.
        if so.workflow or wo.workflow or not so.links or so.links.keys() != wo.links.keys():
            continue
        result = ImportLine(wo.rows + so.rows, links=wo.links)
        merged[id(wo)] = result
        merged[id(so)] = None
    return [merged.get(id(group), group) for group in groups if merged.get(id(group), group) is not None]


def import_catalog(cur, so_no=None):
    sales, work = _read_rows(cur, so_no)
    groups = list(_attach_workflows(cur, [*_sales_groups(sales), *_work_groups(work)]))
    _verified_links(cur, groups)
    return _merge_reports(groups)


def exact_identifier(row, query, fields):
    value = normalized(query)
    return any(
        (work_order_key(row.get(field)) == work_order_key(value) if field == "work_order_no"
         else normalized(row.get(field)) == value)
        for field in fields
    )


def search_match(line, query, scope):
    query = normalized(query)
    columns = {"so": ("so_no",), "wo": ("work_order_no",)}.get(scope, (
        "so_no", "work_order_no", "item_code", "item_description", "customer_name", "size"))
    return any(
        any(query in normalized(row.get(field)) for field in columns)
        or ("work_order_no" in columns and exact_identifier(row, query, ("work_order_no",)))
        for row in line.rows
    )


def search_record(line, show_rates):
    data = line.record
    if not show_rates:
        data.pop("unit_rate", None)
    for key in ("so_date", "wo_date", "delivery_date"):
        if data.get(key):
            data[key] = data[key].isoformat()
    return data
