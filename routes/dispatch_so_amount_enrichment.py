"""NMTG_EXISTING_SO_AMOUNT_MATCH_V1

Read-only matching against the latest uploaded SO Excel.
Never updates Job Cards, allocations, or source lines.
"""
from collections import Counter, defaultdict
from decimal import Decimal
import re

from flask import current_app, session


def _key(value):
    return re.sub(r'\s+', '', str(value or '')).casefold()


def enrich_so_due_amounts(cur, rows):
    if str(session.get('role') or '').strip().lower() != 'admin':
        return

    if not rows:
        return

    from routes.so_source_lookup import _product

    try:
        cur.execute(
            "SELECT MAX(id) AS id FROM dispatch_so_source_batches"
        )
        batch_id = (cur.fetchone() or {}).get('id')

        if batch_id is None:
            return

        cur.execute("""
            SELECT so_no, customer_name, family_key,
                   model_key, size_key, due_qty, unit_rate
            FROM dispatch_so_source_lines
            WHERE batch_id=%s
              AND due_qty>0
              AND unit_rate IS NOT NULL
        """, (batch_id,))

        source = defaultdict(lambda: [Decimal('0'), 0])

        for line in cur.fetchall() or []:
            family = line['family_key']
            model = line['model_key']
            size = line['size_key']

            if not all((family, model, size)):
                continue

            qty = int(line['due_qty'])
            rate = Decimal(str(line['unit_rate']))
            amount = rate * qty

            if qty <= 0 or not amount.is_finite() or amount < 0:
                continue

            key = (
                _key(line['so_no']),
                _key(line['customer_name']),
                family, model, size
            )

            source[key][0] += amount
            source[key][1] += qty

        codes = sorted({
            str(row.get('parent_code') or '').strip()
            for row in rows
            if row.get('parent_code')
        })

        products = {}

        for start in range(0, len(codes), 300):
            chunk = codes[start:start + 300]
            marks = ','.join(['%s'] * len(chunk))

            cur.execute("""
                SELECT item_code, item_description, size
                FROM items
                WHERE item_code IN (""" + marks + """)
            """, tuple(chunk))

            for item in cur.fetchall() or []:
                products[_key(item['item_code'])] = _product(
                    item.get('item_description'),
                    item.get('size')
                )

        # Count actual WOs in JMS, not only the current filtered page.
        so_numbers = sorted({
            str(row.get('so_no') or '').strip()
            for row in rows
            if str(row.get('so_no') or '').strip()
        })

        all_wos = defaultdict(set)

        for start in range(0, len(so_numbers), 300):
            chunk = so_numbers[start:start + 300]
            marks = ','.join(['%s'] * len(chunk))

            cur.execute("""
                SELECT DISTINCT so_no, customer_name,
                                parent_code, work_order_no
                FROM job_cards
                WHERE so_no IN (""" + marks + """)
                  AND work_order_no IS NOT NULL
                  AND TRIM(work_order_no)<>''
            """, tuple(chunk))

            for jc in cur.fetchall() or []:
                key = (
                    _key(jc['so_no']),
                    _key(jc['customer_name']),
                    _key(jc['parent_code'])
                )
                all_wos[key].add(_key(jc['work_order_no']))

        row_counts = Counter(
            (
                _key(row.get('so_no')),
                _key(row.get('customer_name')),
                _key(row.get('parent_code')),
                _key(row.get('work_order_no'))
            )
            for row in rows
            if str(row.get('so_no') or '').strip()
        )

        for row in rows:
            if not str(row.get('so_no') or '').strip():
                continue

            key = (
                _key(row.get('so_no')),
                _key(row.get('customer_name')),
                _key(row.get('parent_code'))
            )

            product = products.get(key[2])

            if not product or not all(product):
                continue

            match = source.get(
                (key[0], key[1], *product)
            )

            if not match:
                continue

            identity = (
                *key,
                _key(row.get('work_order_no'))
            )

            # Avoid repeating the full SO amount on multiple WOs.
            if (
                len(all_wos.get(key, set())) != 1
                or row_counts[identity] != 1
            ):
                row['so_source_amount_status'] = (
                    'Multiple WO rows: allocation reconciliation needed'
                )
                continue

            row['so_source_amount'] = str(
                match[0].quantize(Decimal('0.01'))
            )
            row['so_source_due_qty'] = match[1]
            row['so_source_amount_status'] = (
                'Matched from latest SO Due Excel'
            )

    except Exception:
        current_app.logger.exception(
            'Read-only SO Amount matching failed'
        )