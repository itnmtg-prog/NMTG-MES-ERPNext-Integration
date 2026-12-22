from collections import defaultdict
"""Verified SO/FG billing progress shared by Records and dispatch gates."""
from decimal import Decimal


ALLOCATION_REVIEW = (
    'SO allocation requires reconciliation before billing. '
    'The allocation quantity does not verify the total SO quantity.'
)


def billing_completion(members, routes, moved, quantities):
    """FG-equivalent completion from every required SFG's saved route."""
    from routes.dispatch_auto_approval import _normalized_process_name, _route_requirements

    downstream = {'assembly', 'box packing', 'wooden box packing', 'packing', 'packaging', 'store', 'dispatch'}
    planned = defaultdict(int)
    production = defaultdict(int)
    quality = defaultdict(int)

    for member in members:
        item = member['item_id']
        child = member['child_code']
        target, actual = quantities[item]
        if target is None or target <= 0:
            return {}
        card = str(member['job_card_no'] or '').strip()
        route = routes.get(card, [])
        required_prod, required_qc = _route_requirements(route)
        if not required_qc:
            required_prod = route
        required_prod = [step for step in required_prod
                         if _normalized_process_name(step['process_name']) not in downstream]
        movements = {
            _normalized_process_name(name): value for name, value in moved.get(item, {}).items()
        }

        def completed(step):
            name = _normalized_process_name(step['process_name'])
            recorded = movements.get(name)
            if recorded is None:
                # Older, whole-card completions have a completed route row and
                # a saved actual quantity. Planned quantities are never proof.
                recorded = actual if step['is_completed'] else 0
            return min(target, max(0, recorded or 0))

        planned[child] += target
        production[child] += min((completed(step) for step in required_prod), default=target if required_qc else 0)
        quality[child] += min((completed(step) for step in required_qc), default=0)

    if not planned:
        return {}
    required = min(planned.values())
    return {
        'production_required': required,
        'production_completed': min(required, min(production.values())),
        'qc_required': required,
        'qc_completed': min(required, min(quality.values())),
        'required_sfg_cards': len({m['job_card_no'] for m in members}),
    }


def billing_readiness(completion):
    required = completion.get('production_required')
    if required is None:
        return ('PRODUCTION_PENDING', 'Required Production and Quality Check quantities are unavailable from the saved SFG Job Cards.')
    production = completion['production_completed']
    quality = completion['qc_completed']
    reasons = []
    if production < required:
        reasons.append('Required Production incomplete.')
    if quality < required:
        reasons.append('Required Quality Check incomplete.')
    if reasons:
        return ('PRODUCTION_PENDING' if production < required else 'PENDING_QUALITY', ' '.join(reasons))
    return None


def billing_warnings(progress, source):
    warning = []
    if source.get('billable_rate') is None:
        warning.append('SO Rate unavailable.')
    if progress.get('so_qty') is None:
        warning.append('SO Qty unavailable.')
    if source.get('delivery_date') is None:
        warning.append('Delivery Date unavailable.')
    return warning



def billing_key(so, code):
    return tuple(str(value or '').strip().upper() for value in (so, code))


BILLING_LABELS = {
    'NO': 'Ready to Bill',
    'PARTIAL': 'Partially Billed',
    'YES': 'Fully Billed',
    'RECONCILIATION': 'Reconciliation Required',
    'CUSTOMER_REQUIRED': 'Customer Verification Required',
    'SO_IDENTITY_REQUIRED': 'SO and FG Required',
    'SO_QTY_MISSING': 'SO Qty Missing',
    'RATE_MISSING': 'Rate Missing',
    'RATE_CONFLICT': 'Rate Verification Required',
    'BILLING_TERM_REQUIRED': 'Billing Term Required',
    'PENDING_PPC': 'Pending PPC',
    'PENDING_QUALITY': 'Pending Quality',
    'PENDING_PPC_QUALITY': 'Pending PPC and Quality',
    'ASSEMBLY_IDENTITY_REQUIRED': 'Assembly Identity Required',
    'PRODUCTION_PENDING': 'Production Approvals Pending',
}


def status_label(status):
    return BILLING_LABELS.get(status, 'Billing Status Unavailable')


def billing_progress(cur, keys, sources=None, wo_quantities=None):
    """Read the complete SO/FG scope independently of the Records filters."""
    from routes.dispatch_so_source_fields import context_key, decimal_value, sales_contexts, verified_wo_evidence

    result = {}
    keys = sorted({key for key in keys if all(key)})
    for offset in range(0, len(keys), 200):
        batch = keys[offset:offset + 200]
        pairs = ','.join(['(%s,%s)'] * len(batch))
        params = tuple(value for pair in batch for value in pair)
        cur.execute(f"""
            SELECT UPPER(TRIM(jc.so_no)) AS so, UPPER(TRIM(jc.parent_code)) AS code,
                   COUNT(DISTINCT CASE WHEN jc.so_date_csv_verified=1
                         THEN jc.so_report_qty END) AS quantities,
                   MIN(CASE WHEN jc.so_date_csv_verified=1
                         THEN jc.so_report_qty END) AS so_qty,
                   COUNT(DISTINCT NULLIF(TRIM(jc.customer_name), '')) AS customers,
                   MIN(NULLIF(TRIM(jc.customer_name), '')) AS customer_name,
                   COUNT(DISTINCT CASE WHEN COALESCE(ji.is_deleted,0)=0 AND ji.id IS NOT NULL
                         THEN NULLIF(TRIM(jc.work_order_no), '') END) AS wo_count,
                   COUNT(DISTINCT CASE WHEN dp.sales_status='Done'
                         THEN dp.job_card_item_id END) AS legacy_count
            FROM job_cards jc
            LEFT JOIN job_card_items ji ON ji.job_card_no=jc.job_card_no
            LEFT JOIN dispatch_planning_approvals dp ON dp.job_card_item_id=ji.id
                                                    AND dp.sales_status='Done'
            WHERE (UPPER(TRIM(jc.so_no)), UPPER(TRIM(jc.parent_code))) IN ({pairs})
            GROUP BY 1, 2
        """, params)
        orders = {(row['so'], row['code']): row for row in cur.fetchall()}

        cur.execute(f"""
            SELECT DISTINCT UPPER(TRIM(a.so_no)) AS so,
                            UPPER(TRIM(jc.parent_code)) AS code
            FROM dispatch_wo_so_allocations a
            JOIN job_card_items ji ON ji.id=a.fg_item_id
            JOIN job_cards jc ON jc.job_card_no=ji.job_card_no
            WHERE (UPPER(TRIM(a.so_no)), UPPER(TRIM(jc.parent_code))) IN ({pairs})
        """, params)
        allocated = {(row['so'], row['code']) for row in cur.fetchall()}

        cur.execute(f"""
            SELECT UPPER(TRIM(so_no)) AS so, UPPER(TRIM(fg_item_code)) AS code,
                   COUNT(*) AS bill_count, SUM(billed_qty) AS billed_qty,
                   SUM(billed_amount) AS billed_amount, COUNT(billed_amount) AS amount_count,
                   MIN(NULLIF(so_qty,0)) AS min_bill_so_qty, MAX(NULLIF(so_qty,0)) AS max_bill_so_qty
            FROM dispatch_so_billing_entries
            WHERE (UPPER(TRIM(so_no)), UPPER(TRIM(fg_item_code))) IN ({pairs})
            GROUP BY 1, 2
        """, params)
        totals = {(row['so'], row['code']): row for row in cur.fetchall()}

        resolved = sources if sources is not None else sales_contexts(cur, [
            {'so_no': so, 'parent_code': fg, 'customer_name': order.get('customer_name')}
            for (so, fg), order in orders.items()
            if order.get('customers') == 1
        ])
        wo_evidence = wo_quantities if wo_quantities is not None else verified_wo_evidence(cur, set(batch))[0]
        for key in batch:
            order = orders.get(key, {})
            total = totals.get(key, {})
            qty = order.get('so_qty')
            qty = int(qty) if order.get('quantities') == 1 and qty > 0 else None
            qty_source = 'Verified JMS SO quantity' if qty is not None else None
            source = resolved.get(context_key({'so_no': key[0], 'parent_code': key[1],
                                               'customer_name': order.get('customer_name')}), {})
            quantity_conflict = 'ordered_qty' in source.get('conflicts', ())
            if order.get('quantities') in (0, 1) and order.get('customers') == 1:
                explicit = decimal_value(source.get('ordered_qty'))
                candidates = {explicit} if explicit is not None else set()
                candidates.update(wo_evidence.get(key, ()))
                if qty is not None:
                    candidates.add(Decimal(qty))
                quantity_conflict |= len(candidates) > 1
                if qty is None and len(candidates) == 1:
                    candidate = candidates.pop()
                    if 0 < candidate <= 2147483647 and candidate == candidate.to_integral_value():
                        qty = int(candidate)
                        qty_source = 'Sales source original SO Qty' if explicit is not None else 'Verified uploaded WO report'
            legacy = int(order.get('legacy_count', 0))
            billed = int(total.get('billed_qty', 0))
            count = int(total.get('bill_count', 0))
            amount = total.get('billed_amount') if count else Decimal('0')
            if count != total.get('amount_count', 0):
                amount = None

            reason = None
            blocker = None
            # A legacy flag is evidence of past billing, but does not quantify it.
            if legacy:
                blocker = 'RECONCILIATION'
                reason = 'Historical Billing Done exists for this SO and FG. Reconcile the billed quantity first.'
            elif key in allocated:
                blocker = 'RECONCILIATION'
                reason = ALLOCATION_REVIEW
            elif order.get('customers') != 1:
                blocker = 'CUSTOMER_REQUIRED'
                reason = 'SO customer is missing or conflicting across WOs.'
            elif quantity_conflict or order.get('quantities', 0) > 1:
                blocker = 'RECONCILIATION'
                reason = 'Verified SO quantities conflict for this SO and FG. Reconcile the original ordered quantity.'
            elif qty is None:
                blocker = 'SO_QTY_MISSING'
                reason = 'Verified original SO Qty is missing for this SO and FG.'
            elif not 0 <= billed <= qty or (
                total.get('min_bill_so_qty') is not None and
                (total['min_bill_so_qty'] != qty or total['max_bill_so_qty'] != qty)
            ):
                blocker = 'RECONCILIATION'
                reason = 'Recorded billing quantities require reconciliation against the verified SO Qty.'
            if quantity_conflict:
                qty = qty_source = None
            result[key] = {
                'so_qty': qty, 'so_qty_source': qty_source,
                'so_qty_shared_across_wos': order.get('wo_count', 0) > 1, 'billed_qty': None if legacy and not count else billed,
                'remaining_qty': None if reason else qty - billed,
                'billed_amount': str(amount) if amount is not None and (not legacy or count) else None,
                'bill_count': count, 'legacy_done_count': legacy,
                'has_reported_so_quantity': bool(order.get('quantities') or qty is not None or quantity_conflict),
                'billing_status': blocker or (
                    'NO' if not billed else 'YES' if billed == qty else 'PARTIAL'
                ),
                'review_reason': reason, 'blocker_code': blocker,
            }
    return result


def billing_for_fg(cur, fg, sources=None, wo_quantities=None):
    key = billing_key(fg.get('so_no'), fg.get('parent_code'))
    return billing_progress(cur, [key], sources=sources, wo_quantities=wo_quantities).get(key, {
        'so_qty': None, 'billed_qty': None, 'remaining_qty': None,
        'billed_amount': None, 'bill_count': 0, 'legacy_done_count': 0,
        'billing_status': 'SO_IDENTITY_REQUIRED', 'blocker_code': 'SO_IDENTITY_REQUIRED',
        'review_reason': 'A verified SO and FG are required before billing.',
    })


def billing_complete(progress, legacy_status):
    # Preserve the existing downstream eligibility of a historical Done
    # record with no ledger entries. Mixed history requires reconciliation.
    return progress['billing_status'] == 'YES' or (
        not progress['bill_count'] and legacy_status == 'Done'
    )


def require_legacy_billing(cur, item_id, fg, *, clearing=False):
    """Keep whole-WO checkpoints separate from SO-specific billing."""
    from routes.dispatch_planning import _advance_has_so_reservations

    progress = billing_for_fg(cur, fg)
    if _advance_has_so_reservations(cur, item_id) or progress['bill_count']:
        raise ValueError('Use Dispatch Planning Records for SO quantity billing.')
    if progress.get('has_reported_so_quantity') and not clearing:
        raise ValueError('SO quantity is recorded. Use Dispatch Planning Records for quantity billing.')

