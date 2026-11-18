# NMTG_FG_AUTO_APPROVAL_V1
# Automatic approvals from verified FG traceability events only.
# Does not modify PPC or Quality auto approval logic.

ALLOWED_DEPARTMENTS = {
    "Assembly": (
        "assembly_status",
        "assembly_note",
        "assembly_updated_by",
        "assembly_updated_at",
    ),
    "Packaging": (
        "packaging_status",
        "packaging_note",
        "packaging_updated_by",
        "packaging_updated_at",
    ),
    "Store": (
        "store_status",
        "store_note",
        "store_updated_by",
        "store_updated_at",
    ),
}

AUTO_AUTHOR_PREFIX = "FG TRACEABILITY - "


def approve_fg_department(cur, item_id, department, actor):
    """
    Called inside the caller's existing database transaction.

    Only an untouched Pending decision can be automatically approved.
    Returns True when a status update was actually applied.
    """
    if department not in ALLOWED_DEPARTMENTS:
        raise ValueError("Unsupported FG approval department")

    fields = ALLOWED_DEPARTMENTS[department]
    status_field, note_field, author_field, time_field = fields

    if not isinstance(item_id, int) or item_id <= 0:
        raise ValueError("Invalid FG item ID")

    actual_actor = str(actor or "").strip()[:200]
    if not actual_actor:
        raise ValueError("Actual employee identity required")

    author = (AUTO_AUTHOR_PREFIX + actual_actor)[:255]

    # The approval row may not exist yet. Initialize without
    # overriding any existing status or decision.
    cur.execute("""
        INSERT IGNORE INTO dispatch_planning_approvals
            (job_card_item_id)
        VALUES (%s)
    """, (item_id,))

    # Whitelisted column names only.
    sql = f"""
        UPDATE dispatch_planning_approvals
        SET {status_field}='Approved',
            {author_field}=%s,
            {time_field}=NOW()
        WHERE job_card_item_id=%s
          AND COALESCE({status_field}, 'Pending')='Pending'
          AND TRIM(COALESCE({author_field}, ''))=''
          AND TRIM(COALESCE({note_field}, ''))=''
          AND {time_field} IS NULL
          AND COALESCE(is_dispatched, 0)=0
    """

    cur.execute(sql, (author, item_id))
    return cur.rowcount == 1
