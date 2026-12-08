"""NMTG JMS central routing service V1 (read-only foundation).

Callers own cursors and transactions. This module never writes, commits, or
silently falls back to PDF, legacy process_master or Job Card route data.
Execution route reconciliation is a preview, not a migration authorization.
"""
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
import re


class RouteError(ValueError):
    """Route cannot be safely used for the requested operation."""


def process_key(value):
    name = ' '.join(str(value or '').split()).casefold()
    return {'rm': 'raw material', 'rawmat': 'raw material',
            'rawmaterial': 'raw material', 'qc': 'quality check',
            'qualitycheck': 'quality check', 'quality': 'quality check'}.get(name, name)


def incoming_process_name(value):
    """Canonical labels for incoming/new routes; do not rename execution history."""
    name = ' '.join(str(value or '').split())
    return {'cnc machining': 'Finish Operation',
            'finish operation': 'Finish Operation',
            'cnc machining 2st side': 'CNC Machining 2nd Side'}.get(name.casefold(), name)


SYSTEM_KEYS = frozenset(('drawing', 'raw material', 'quality check', 'store', 'assembly'))


@dataclass(frozen=True)
class MasterStep:
    step_no: int
    process_id: int
    process_name: str
    item_process_id: int


@dataclass(frozen=True)
class MasterRoute:
    item_code: str
    steps: tuple

    @property
    def signature(self):
        # Stable for a re-save of the same master steps; not a historical revision ID.
        payload = [self.item_code, [(s.step_no, s.process_id, s.process_name) for s in self.steps]]
        return sha256(json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()

    @property
    def manufacturing(self):
        return tuple(s for s in self.steps if process_key(s.process_name) not in SYSTEM_KEYS)


def _dict(row, fields):
    if isinstance(row, dict):
        return row
    return dict(zip(fields, row))


def load_master_route(cursor, child_code):
    """Read normalized master by exact Child Code (DB collation applies).

    Preserve step order and occurrences. LEFT JOIN detects orphaned process IDs.
    Missing or invalid routes raise RouteError; never supply a default route.
    Supports MySQL tuple and dictionary cursors.
    """
    code = str(child_code or '').strip()
    if not code:
        raise RouteError('CHILD_CODE_REQUIRED')
    cursor.execute('SELECT item_code FROM items WHERE item_code = %s', (code,))
    item = cursor.fetchone()
    if not item:
        raise RouteError('ITEM_NOT_FOUND: ' + code)
    code = str(_dict(item, ('item_code',))['item_code'])
    cursor.execute('''SELECT ip.step_no, ip.process_id, p.process_name, ip.id AS item_process_id
        FROM item_processes ip LEFT JOIN processes p ON p.id = ip.process_id
        WHERE ip.item_code = %s ORDER BY ip.step_no, ip.id''', (code,))
    steps = []
    seen = set()
    for raw in cursor.fetchall():
        row = _dict(raw, ('step_no', 'process_id', 'process_name', 'item_process_id'))
        pos = int(row['step_no'])
        name = str(row['process_name'] or '').strip()
        if pos <= 0 or pos in seen or not name or len(name) > 100:
            raise RouteError('INVALID_MASTER_STEP: %s / %s' % (code, pos))
        seen.add(pos)
        steps.append(MasterStep(pos, int(row['process_id']), name, int(row['item_process_id'])))
    if not steps:
        raise RouteError('PROCESS_ROUTE_NOT_FOUND: ' + code)
    return MasterRoute(code, tuple(steps))


def load_job_card_master(cursor, job_card_no):
    """Resolve JC -> child code -> normalized master, never use JC stages as master."""
    jc = str(job_card_no or '').strip()
    if not jc:
        raise RouteError('JOB_CARD_REQUIRED')
    cursor.execute('SELECT child_code FROM job_cards WHERE job_card_no = %s', (jc,))
    row = cursor.fetchone()
    if not row:
        raise RouteError('JOB_CARD_NOT_FOUND: ' + jc)
    return load_master_route(cursor, _dict(row, ('child_code',))['child_code'])


def compare_uploaded(master, uploaded_processes):
    """Compare manufacturing names/order including repeated occurrences.

    This is not an approval gate or a replacement for the current review API.
    """
    if isinstance(uploaded_processes, (str, bytes)) or uploaded_processes is None:
        raise RouteError('UPLOADED_ROUTE_MUST_BE_SEQUENCE')
    expected = [process_key(incoming_process_name(s.process_name)) for s in master.manufacturing]
    actual = [process_key(incoming_process_name(p)) for p in uploaded_processes]
    if any(not x for x in actual):
        raise RouteError('BLANK_UPLOADED_PROCESS')
    actual = [p for p in actual if p not in SYSTEM_KEYS]
    missing = list((Counter(expected) - Counter(actual)).elements())
    extra = list((Counter(actual) - Counter(expected)).elements())
    return {'match': expected == actual, 'missing': missing, 'extra': extra,
            'order_mismatch': not missing and not extra and expected != actual}


def build_execution_route(master, *, child_c=False):
    """Existing JMS system stages + exact master manufacturing sequence.

    Child-C ends at Quality Check, no Store. Assembly is not a JC stage.
    Cutting is not injected. No 25-step truncation or name deduplication.
    """
    return ('Drawing', 'Raw Material') + tuple(s.process_name for s in master.manufacturing) + ('Quality Check',) + (() if child_c else ('Store',))


def child_c_policy(item_names):
    """Mirror the current JC item-name suffix rule; reject mixed/unknown items."""
    names = [str(n or '').strip() for n in item_names]
    if not names or any(not n for n in names):
        raise RouteError('ACTIVE_ITEM_NAME_REQUIRED')
    flags = {re.sub(r'\s+', '', n).upper().endswith('-C') for n in names}
    if len(flags) != 1:
        raise RouteError('MIXED_CHILD_C_POLICY')
    return flags.pop()


def route_position(route, name, *, occurrence=None):
    """One-based position. Ambiguous duplicate names require occurrence (1-based)."""
    k = process_key(name)
    matches = [i for i, p in enumerate(route, 1) if process_key(p) == k]
    if not matches:
        raise RouteError('PROCESS_NOT_IN_ROUTE: ' + str(name))
    if occurrence is None:
        if len(matches) != 1:
            raise RouteError('AMBIGUOUS_PROCESS_OCCURRENCE: ' + str(name))
        return matches[0]
    if not isinstance(occurrence, int) or isinstance(occurrence, bool) or not 1 <= occurrence <= len(matches):
        raise RouteError('INVALID_PROCESS_OCCURRENCE')
    return matches[occurrence - 1]


def neighbors(route, position):
    """Return previous/current/next names using a one-based route position."""
    if not isinstance(position, int) or isinstance(position, bool) or not 1 <= position <= len(route):
        raise RouteError('INVALID_ROUTE_POSITION')
    return {'previous': route[position - 2] if position > 1 else None,
            'current': route[position - 1], 'next': route[position] if position < len(route) else None}


def preview_reconciliation(master, existing_rows, *, child_c=False, final_status=None):
    """Describe changes only; never imply a mismatch is safe to auto-apply.

    All existing IDs are retained as evidence. ORDER BY id is legacy execution
    sequence. Reordering requires an explicit migration strategy; not renaming
    existing rows or treating a process ID as a route position.
    """
    desired = build_execution_route(master, child_c=child_c)
    existing = sorted(existing_rows, key=lambda r: int(r['id']))
    actual = tuple(str(r['process_name'] or '') for r in existing)
    wanted_keys = tuple(map(process_key, desired))
    actual_keys = tuple(map(process_key, actual))
    missing = list((Counter(wanted_keys) - Counter(actual_keys)).elements())
    extra = list((Counter(actual_keys) - Counter(wanted_keys)).elements())
    matches = wanted_keys == actual_keys
    warnings = []
    if str(final_status or '').strip().casefold() == 'completed':
        warnings.append('COMPLETED_JC_HISTORY_PROTECTED')
    if len(set(wanted_keys)) != len(wanted_keys) or len(set(actual_keys)) != len(actual_keys):
        warnings.append('REPEATED_NAMES_REQUIRE_OCCURRENCE_AWARE_INTEGRATION')
    protected = [r['id'] for r in existing if r.get('is_completed') or r.get('is_subcontract') or r.get('vendor_name') or r.get('subcontract_lead_days') or any(r.get(k) is not None for k in ('in_time','out_time','end_date','actual_days','subcontract_start_date','subcontract_expected_date'))]
    if not matches:
        warnings += ['EXECUTION_ROUTE_DIFFERS', 'CHECK_ALL_DOWNSTREAM_REFERENCES_BEFORE_ANY_WRITE']
        if protected:
            warnings.append('EXISTING_EXECUTION_METADATA_PROTECTED')
    return {'item_code': master.item_code, 'master_signature': master.signature,
            'current_route': actual, 'desired_route': desired, 'match': matches,
            'missing': missing, 'extra': extra, 'order_mismatch': not missing and not extra and not matches,
            'existing_ids': [r['id'] for r in existing], 'protected_ids': protected,
            'warnings': warnings, 'writes_authorized': False}
