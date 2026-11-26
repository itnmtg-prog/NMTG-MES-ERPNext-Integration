# NMTG_AUTO_APPROVAL_V22
# LOCAL: Targeted FG PPC/Quality approval from L1 Traceability completion.
# Actual Job Card process routes are authoritative.
# Manual approval decisions are never overwritten.

import re
from collections import defaultdict


SYSTEM_AUTHOR = "SYSTEM - Traceability"
NEUTRAL_ACTORS = {
    "",
    # NMTG_ATTRIBUTION_FIX_V3: Admin is a valid human account.
    "not assigned",
    "operator",
    "system",
    "system - traceability",
}
GROUP_FIELDS = (
    "so_no",
    "work_order_no",
    "customer_name",
    "parent_code",
    "assembly_name",
)


def _is_c_level_description(name):
    return bool(re.search(r"-\s*C\s*$", str(name or "").strip(), re.I))


def _status(value):
    return str(value or "Pending").strip()


def _manual_decision(status, author, note):
    # An authored Pending is an explicit manual decision. A note also makes
    # the decision manual, even when the stored status remains Pending.
    return (
        bool(str(author or "").strip())
        or bool(str(note or "").strip())
        or _status(status) != "Pending"
    )


def _group_key(row):
    return tuple(row.get(field) for field in GROUP_FIELDS)


def _route_milestones(route):
    """Return PPC/Quality readiness from one saved Job Card route."""
    quality_positions = [
        index
        for index, stage in enumerate(route)
        if str(stage.get("process_name") or "").strip().casefold()
        == "quality check"
    ]

    # Missing or duplicate Quality Check stages are ambiguous and fail closed.
    if len(quality_positions) != 1:
        return False, False

    quality_index = quality_positions[0]
    if quality_index < 1:
        return False, False

    ppc_ready = all(
        int(stage.get("is_completed") or 0) == 1
        for stage in route[:quality_index]
    )
    quality_ready = (
        ppc_ready
        and int(route[quality_index].get("is_completed") or 0) == 1
    )
    return ppc_ready, quality_ready


def _route_milestone_rows(route):
    """Return the saved pre-Quality and Quality completion rows."""
    quality_positions = [
        index
        for index, stage in enumerate(route)
        if str(stage.get("process_name") or "").strip().casefold()
        == "quality check"
    ]
    if len(quality_positions) != 1 or quality_positions[0] < 1:
        return None, None

    quality_index = quality_positions[0]
    return route[quality_index - 1], route[quality_index]


def _normalized_process_name(value):
    name = " ".join(str(value or "").strip().split())
    name = re.sub(r"\s*\(subcontract\)\s*$", "", name, flags=re.I)
    return name.casefold()


def _completion_key(job_card_no, process_name, completed_at):
    return (
        str(job_card_no or "").strip(),
        _normalized_process_name(process_name),
        completed_at,
    )


def _load_completion_audits(cursor, job_cards):
    """Load exact Traceability completion actors in bounded batches."""
    matches = defaultdict(list)
    job_card_list = sorted(set(job_cards))

    for offset in range(0, len(job_card_list), 300):
        batch = job_card_list[offset:offset + 300]
        placeholders = ",".join(["%s"] * len(batch))
        cursor.execute("""
            SELECT
                at.job_card_no,
                at.old_stage,
                at.changed_at,
                COALESCE(
                    NULLIF(TRIM(u.full_name), ''),
                    TRIM(at.changed_by)
                ) AS completion_actor
            FROM audit_trail at
            LEFT JOIN users u
              ON LOWER(TRIM(u.username)) = LOWER(TRIM(at.changed_by))
            WHERE at.job_card_no IN (""" + placeholders + """)
              AND at.changed_at IS NOT NULL
        """, tuple(batch))

        for row in cursor.fetchall() or []:
            key = _completion_key(
                row.get("job_card_no"),
                row.get("old_stage"),
                row.get("changed_at"),
            )
            matches[key].append(str(row.get("completion_actor") or "").strip())

    return matches


def _approval_author(milestone_rows, audit_matches):
    """Select the unique actor whose milestone made the group eligible."""
    if not milestone_rows:
        return SYSTEM_AUTHOR

    completion_times = [row.get("out_time") for row in milestone_rows]
    if any(completed_at is None for completed_at in completion_times):
        return SYSTEM_AUTHOR

    latest_time = max(completion_times)
    latest_rows = [
        row
        for row in milestone_rows
        if row.get("out_time") == latest_time
    ]

    # Simultaneous final milestones cannot be ordered reliably.
    if len(latest_rows) != 1:
        return SYSTEM_AUTHOR

    row = latest_rows[0]
    key = _completion_key(
        row.get("job_card_no"),
        row.get("process_name"),
        row.get("out_time"),
    )
    actors = audit_matches.get(key, [])

    # NMTG_ATTRIBUTION_FIX_V3
    # Exact event match is preferred.
    # A unique nearby audit is accepted only for the
    # same Job Card and normalized completed process.
    if not actors:
        from datetime import datetime

        nearby = []
        job_key = key[0]
        stage_key = key[1]
        completed_at = row.get("out_time")

        for audit_key, audit_actors in audit_matches.items():
            if audit_key[0] != job_key or audit_key[1] != stage_key:
                continue

            audit_time = audit_key[2]

            if not isinstance(completed_at, datetime):
                continue
            if not isinstance(audit_time, datetime):
                continue

            if abs((audit_time - completed_at).total_seconds()) <= 2:
                nearby.extend(audit_actors)

        if len(nearby) == 1:
            actors = nearby

    if len(actors) != 1:
        return SYSTEM_AUTHOR

    actor = actors[0].strip()
    if actor.casefold() in NEUTRAL_ACTORS:
        return SYSTEM_AUTHOR
    return actor


def _target_group_keys(cursor, job_card_no=None, assembly_keys=None):
    keys = set()

    for key in assembly_keys or ():
        if len(key) == len(GROUP_FIELDS):
            keys.add(tuple(key))

    if job_card_no is not None:
        target = str(job_card_no).strip()
        if target:
            cursor.execute("""
                SELECT DISTINCT
                    so_no,
                    work_order_no,
                    customer_name,
                    parent_code,
                    assembly_name
                FROM job_cards
                WHERE job_card_no = %s
                  AND NULLIF(TRIM(so_no), '') IS NOT NULL
                  AND NULLIF(TRIM(work_order_no), '') IS NOT NULL
                  AND NULLIF(TRIM(assembly_name), '') IS NOT NULL
            """, (target,))
            rows = cursor.fetchall() or []

            # Traceability accepts a unique unpadded numeric alias for a JMS
            # Job Card. Use the same safe fallback only when the exact lookup
            # did not resolve anything.
            if not rows and target.isascii() and target.isdecimal():
                cursor.execute("""
                    SELECT DISTINCT
                        so_no,
                        work_order_no,
                        customer_name,
                        parent_code,
                        assembly_name
                    FROM job_cards
                    WHERE TRIM(job_card_no) REGEXP '^[0-9]+$'
                      AND CAST(TRIM(job_card_no) AS UNSIGNED) = %s
                      AND NULLIF(TRIM(so_no), '') IS NOT NULL
                      AND NULLIF(TRIM(work_order_no), '') IS NOT NULL
                      AND NULLIF(TRIM(assembly_name), '') IS NOT NULL
                    LIMIT 2
                """, (int(target),))
                alias_rows = cursor.fetchall() or []
                if len(alias_rows) == 1:
                    rows = alias_rows

            keys.update(_group_key(row) for row in rows)

    return sorted(
        keys,
        key=lambda key: tuple(str(value or "") for value in key),
    )


def _fetch_target_records(cursor, group_keys):
    # NMTG_DP_REQ_REUSE_V5: Within the planning rows API only, reuse
    # hierarchy records already loaded for auto approvals when calculating
    # FG stage quantities. The cache lives in Flask's request context.
    # Other endpoints continue to read fresh rows as before.
    from flask import g, has_request_context

    cache = (
        getattr(g, '_nmtg_dp_group_cache_v5', None)
        if has_request_context() else None
    )
    records = []
    if cache is None:
        fetch_keys = group_keys
    else:
        # Copy to prevent the stage calculation from modifying cached rows.
        for key in group_keys:
            records.extend(dict(row) for row in cache.get(key, ()))
        fetch_keys = list(dict.fromkeys(
            key for key in group_keys if key not in cache
        ))

    for offset in range(0, len(fetch_keys), 100):
        batch = fetch_keys[offset:offset + 100]
        root_codes = sorted({
            str(key[3]).strip()
            for key in batch
            if key[3] is not None and str(key[3]).strip()
        })
        # Keep the recursive CTE syntactically valid for an ambiguous/missing
        # parent code. The sentinel cannot match a real JMS item code.
        if not root_codes:
            root_codes = ["__NMTG_NO_PARENT_CODE__"]
        root_placeholders = ",".join(["%s"] * len(root_codes))
        clauses = " OR ".join(
            [
                "(" + " AND ".join(
                    "jc." + field + " <=> %s" for field in GROUP_FIELDS
                ) + ")"
            ] * len(batch)
        )
        group_params = tuple(value for key in batch for value in key)

        cursor.execute("""
            WITH RECURSIVE assembly_tree AS (
                SELECT
                    link.parent_code AS root_parent_code,
                    link.child_code,
                    1 AS level_no,
                    CAST(
                        CONCAT(
                            '|', link.parent_code,
                            '|', link.child_code, '|'
                        ) AS CHAR(4000)
                    ) AS path_text
                FROM bom_links link
                WHERE link.parent_code IN (""" + root_placeholders + """)
                  AND UPPER(TRIM(COALESCE(link.make_buy, ''))) = 'A'

                UNION ALL

                SELECT
                    tree.root_parent_code,
                    child_link.child_code,
                    tree.level_no + 1,
                    CAST(
                        CONCAT(tree.path_text, child_link.child_code, '|')
                        AS CHAR(4000)
                    ) AS path_text
                FROM assembly_tree tree
                JOIN bom_links child_link
                  ON child_link.parent_code = tree.child_code
                 AND UPPER(
                        TRIM(COALESCE(child_link.make_buy, ''))
                     ) = 'A'
                WHERE tree.level_no < 10
                  AND LOCATE(
                        CONCAT('|', child_link.child_code, '|'),
                        tree.path_text
                      ) = 0
            )
            SELECT
                jc.so_no,
                jc.work_order_no,
                jc.customer_name,
                jc.parent_code,
                jc.assembly_name,
                jc.job_card_no,
                jc.child_code,
                ji.id AS item_id,
                ji.item_name,
                child_item.item_description AS hierarchy_item_name,
                EXISTS (
                    SELECT 1
                    FROM assembly_tree direct_link
                    WHERE direct_link.root_parent_code = jc.parent_code
                      AND direct_link.child_code = jc.child_code
                      AND direct_link.level_no = 1
                ) AS has_direct_assembly_link,
                EXISTS (
                    SELECT 1
                    FROM assembly_tree nested_link
                    WHERE nested_link.root_parent_code = jc.parent_code
                      AND nested_link.child_code = jc.child_code
                      AND nested_link.level_no > 1
                ) AS has_nested_assembly_link,
                COALESCE(dp.is_dispatched, 0) AS is_dispatched,
                COALESCE(dp.ppc_status, 'Pending') AS ppc_status,
                COALESCE(dp.ppc_note, '') AS ppc_note,
                COALESCE(dp.ppc_updated_by, '') AS ppc_updated_by,
                COALESCE(dp.quality_status, 'Pending') AS quality_status,
                COALESCE(dp.quality_note, '') AS quality_note,
                COALESCE(dp.quality_updated_by, '') AS quality_updated_by
            FROM job_cards jc
            JOIN job_card_items ji
              ON ji.job_card_no = jc.job_card_no
            LEFT JOIN items child_item
              ON child_item.item_code = jc.child_code
            LEFT JOIN dispatch_planning_approvals dp
              ON dp.job_card_item_id = ji.id
            WHERE COALESCE(ji.is_deleted, 0) = 0
              AND (""" + clauses + """)
            ORDER BY ji.id
        """, tuple(root_codes) + group_params)
        fetched = cursor.fetchall() or []
        records.extend(fetched)
        if cache is not None:
            # Cache only when every returned row matches an exact group key.
            # If the database collation matches a non-exact spelling, leave
            # this batch uncached; the original fetched result remains intact.
            by_key = {key: [] for key in batch}
            for row in fetched:
                key = _group_key(row)
                if key not in by_key:
                    break
                by_key[key].append(dict(row))
            else:
                for key in batch:
                    cache[key] = tuple(by_key[key])

    return records


def synchronize_automatic_approvals(
        connection, job_card_no=None, assembly_keys=None):
    """
    Synchronize only explicitly targeted FG assembly groups.

    BOM data is used only to verify hierarchy relationships. PPC and Quality
    completion are calculated exclusively from each Job Card's saved
    job_card_process_days route, ordered by its persisted row id.
    """
    cursor = connection.cursor(dictionary=True)

    try:
        group_keys = _target_group_keys(
            cursor,
            job_card_no=job_card_no,
            assembly_keys=assembly_keys,
        )
        if not group_keys:
            return 0

        records = _fetch_target_records(cursor, group_keys)
        groups = defaultdict(list)
        for row in records:
            groups[_group_key(row)].append(row)

        candidates = []
        job_cards = set()

        for members in groups.values():
            if any(int(member["is_dispatched"] or 0) for member in members):
                continue

            primary = min(members, key=lambda member: int(member["item_id"]))
            ppc_needed = not _manual_decision(
                primary["ppc_status"],
                primary["ppc_updated_by"],
                primary["ppc_note"],
            )
            quality_needed = not _manual_decision(
                primary["quality_status"],
                primary["quality_updated_by"],
                primary["quality_note"],
            )
            if not (ppc_needed or quality_needed):
                continue

            # A final L1 milestone must be a directly linked assembled child.
            # Nested links are L0/deeper hierarchy. A direct child carrying the
            # established -C designation is also L0, but the suffix alone is
            # never sufficient: the verified BOM assembly link is required.
            l1_members = [
                member
                for member in members
                if int(member.get("has_direct_assembly_link") or 0) == 1
                and int(member.get("has_nested_assembly_link") or 0) == 0
                and bool(str(member.get("hierarchy_item_name") or "").strip())
                and not _is_c_level_description(
                    member.get("hierarchy_item_name")
                )
            ]
            if not l1_members:
                continue

            l1_job_cards = sorted({
                str(member.get("job_card_no") or "").strip()
                for member in l1_members
                if str(member.get("job_card_no") or "").strip()
            })
            if not l1_job_cards:
                continue

            candidates.append((
                int(primary["item_id"]),
                l1_job_cards,
                ppc_needed,
                quality_needed,
            ))
            job_cards.update(l1_job_cards)

        if not candidates:
            return 0

        processes = defaultdict(list)
        job_card_list = sorted(job_cards)

        for offset in range(0, len(job_card_list), 300):
            batch = job_card_list[offset:offset + 300]
            placeholders = ",".join(["%s"] * len(batch))
            cursor.execute("""
                SELECT
                    id,
                    job_card_no,
                    process_name,
                    is_completed,
                    out_time
                FROM job_card_process_days
                WHERE job_card_no IN (""" + placeholders + """)
                ORDER BY job_card_no, id
            """, tuple(batch))
            for process in cursor.fetchall() or []:
                processes[str(process["job_card_no"]).strip()].append(process)

        approval_candidates = []
        for item_id, l1_job_cards, ppc_needed, quality_needed in candidates:
            results = [
                _route_milestones(processes.get(job_card, []))
                for job_card in l1_job_cards
            ]
            ppc_eligible = ppc_needed and all(result[0] for result in results)
            quality_eligible = (
                quality_needed and all(result[1] for result in results)
            )
            if not (ppc_eligible or quality_eligible):
                continue

            milestone_rows = [
                _route_milestone_rows(processes.get(job_card, []))
                for job_card in l1_job_cards
            ]
            approval_candidates.append((
                item_id,
                ppc_eligible,
                quality_eligible,
                [rows[0] for rows in milestone_rows],
                [rows[1] for rows in milestone_rows],
            ))

        if not approval_candidates:
            return 0

        audit_job_cards = {
            str(row.get("job_card_no") or "").strip()
            for candidate in approval_candidates
            for rows in (candidate[3], candidate[4])
            for row in rows
            if str(row.get("job_card_no") or "").strip()
        }
        audit_matches = _load_completion_audits(cursor, audit_job_cards)
        updates = 0

        for (
            item_id,
            ppc_eligible,
            quality_eligible,
            ppc_milestones,
            quality_milestones,
        ) in approval_candidates:
            ppc_author = _approval_author(ppc_milestones, audit_matches)
            quality_author = _approval_author(
                quality_milestones,
                audit_matches,
            )

            cursor.execute("""
                INSERT IGNORE INTO dispatch_planning_approvals
                    (job_card_item_id)
                VALUES (%s)
            """, (item_id,))

            if ppc_eligible:
                cursor.execute("""
                    UPDATE dispatch_planning_approvals
                    SET ppc_status = 'Approved',
                        ppc_updated_by = %s,
                        ppc_updated_at = NOW()
                    WHERE job_card_item_id = %s
                      AND COALESCE(ppc_status, 'Pending') = 'Pending'
                      AND COALESCE(TRIM(ppc_updated_by), '') = ''
                      AND COALESCE(TRIM(ppc_note), '') = ''
                """, (ppc_author, item_id))
                updates += cursor.rowcount

            if quality_eligible:
                cursor.execute("""
                    UPDATE dispatch_planning_approvals
                    SET quality_status = 'Approved',
                        quality_updated_by = %s,
                        quality_updated_at = NOW()
                    WHERE job_card_item_id = %s
                      AND COALESCE(quality_status, 'Pending') = 'Pending'
                      AND COALESCE(TRIM(quality_updated_by), '') = ''
                      AND COALESCE(TRIM(quality_note), '') = ''
                """, (quality_author, item_id))
                updates += cursor.rowcount

        if updates:
            connection.commit()
        return updates

    except Exception:
        connection.rollback()
        raise

    finally:
        cursor.close()
