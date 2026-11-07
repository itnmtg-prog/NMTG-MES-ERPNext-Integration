# NMTG_FG_DERIVED_EXPLAIN_V2
# Read only explainer for derived FG PPC and Quality clearance.
#
# This module NEVER writes. The authoritative rule and the only
# writer is routes/dispatch_auto_approval.py, invoked from
# quality_check.py on process completion and from
# dispatch_planning.py when Records rows are fetched.
#
# Everything here reuses that module's own helpers, so the
# explanation shown on screen cannot drift from the rule that
# actually governs the approval. It adds only the detail the
# writer does not expose: which SFG, and which named processes,
# are holding the FG back.

from collections import defaultdict

from routes.dispatch_auto_approval import (
    GROUP_FIELDS,
    _group_key,
    _is_c_level_description,
    _route_milestones,
    _fetch_target_records,
)

QC_PROCESS_NAME = "quality check"


def _qc_positions(route):
    return [
        index
        for index, stage in enumerate(route)
        if str(stage.get("process_name") or "").strip().casefold()
        == QC_PROCESS_NAME
    ]


def _fg_group_key(cur, item_id):
    item_id = int(item_id or 0)
    if item_id <= 0:
        raise ValueError("Invalid FG item ID")

    cur.execute("""
        SELECT jc.so_no, jc.work_order_no, jc.customer_name,
               jc.parent_code, jc.assembly_name
        FROM job_card_items ji
        JOIN job_cards jc ON jc.job_card_no = ji.job_card_no
        WHERE ji.id = %s
          AND COALESCE(ji.is_deleted, 0) = 0
        LIMIT 1
    """, (item_id,))

    row = cur.fetchone()
    if not row:
        raise ValueError("Active FG record not found")

    return tuple(row.get(field) for field in GROUP_FIELDS)


def _is_l1_member(member):
    """The writer's Level 1 test, copied by reference not by hand."""
    return (
        int(member.get("has_direct_assembly_link") or 0) == 1
        and int(member.get("has_nested_assembly_link") or 0) == 0
        and bool(str(member.get("hierarchy_item_name") or "").strip())
        and not _is_c_level_description(member.get("hierarchy_item_name"))
    )


def _routes_for(cur, job_card_numbers):
    routes = defaultdict(list)

    for offset in range(0, len(job_card_numbers), 300):
        batch = job_card_numbers[offset:offset + 300]
        placeholders = ",".join(["%s"] * len(batch))

        cur.execute("""
            SELECT id, job_card_no, process_name,
                   COALESCE(is_completed, 0) AS is_completed,
                   out_time
            FROM job_card_process_days
            WHERE job_card_no IN (""" + placeholders + """)
            ORDER BY job_card_no, id
        """, tuple(batch))

        for process in cur.fetchall() or []:
            key = str(process.get("job_card_no") or "").strip()
            routes[key].append(process)

    return routes


def explain_fg_clearance(cur, item_id):
    """
    Read only. Returns the derived PPC and Quality readiness for
    one FG, the per SFG reasons behind it, and the stored
    approval statuses for comparison.
    """
    group_key = _fg_group_key(cur, item_id)
    records = _fetch_target_records(cur, [group_key])
    members = [row for row in records if _group_key(row) == group_key]

    result = {
        "item_id": int(item_id),
        "sfg": [],
        "excluded": [],
        "l1_count": 0,
        "ppc_ready": False,
        "quality_ready": False,
        "ppc_blockers": [],
        "quality_blockers": [],
        "stored_ppc_status": "",
        "stored_quality_status": "",
        "stored_ppc_by": "",
        "stored_quality_by": "",
        "is_dispatched": 0,
    }

    if not members:
        reason = "No active job card found for this FG"
        result["ppc_blockers"].append(reason)
        result["quality_blockers"].append(reason)
        return result

    primary = min(members, key=lambda m: int(m.get("item_id") or 0))
    result["stored_ppc_status"] = str(primary.get("ppc_status") or "Pending")
    result["stored_quality_status"] = str(
        primary.get("quality_status") or "Pending"
    )
    result["stored_ppc_by"] = str(primary.get("ppc_updated_by") or "")
    result["stored_quality_by"] = str(
        primary.get("quality_updated_by") or ""
    )
    result["is_dispatched"] = int(primary.get("is_dispatched") or 0)

    l1_members = [m for m in members if _is_l1_member(m)]

    for member in members:
        if _is_l1_member(member):
            continue
        result["excluded"].append({
            "job_card_no": str(member.get("job_card_no") or ""),
            "child_code": str(member.get("child_code") or ""),
            "item_name": str(member.get("hierarchy_item_name") or ""),
            "reason": (
                "not a direct BOM assembly child"
                if int(member.get("has_direct_assembly_link") or 0) != 1
                else "nested below Level 1"
                if int(member.get("has_nested_assembly_link") or 0) == 1
                else "C level item description"
                if _is_c_level_description(
                    member.get("hierarchy_item_name")
                )
                else "no BOM item description"
            ),
        })

    l1_job_cards = sorted({
        str(m.get("job_card_no") or "").strip()
        for m in l1_members
        if str(m.get("job_card_no") or "").strip()
    })
    result["l1_count"] = len(l1_job_cards)

    if not l1_job_cards:
        reason = (
            "No Level 1 assembled child job card is linked to this FG, "
            "so automatic clearance cannot evaluate it"
        )
        result["ppc_blockers"].append(reason)
        result["quality_blockers"].append(reason)
        return result

    code_by_card = {}
    for member in l1_members:
        card = str(member.get("job_card_no") or "").strip()
        if card and card not in code_by_card:
            code_by_card[card] = str(member.get("child_code") or "").strip()

    routes = _routes_for(cur, l1_job_cards)

    for card in l1_job_cards:
        route = routes.get(card, [])
        child_code = code_by_card.get(card, "")
        label = card + (" (" + child_code + ")" if child_code else "")

        # Authoritative readiness, from the writer's own function.
        ppc_ready, quality_ready = _route_milestones(route)

        positions = _qc_positions(route)
        entry = {
            "job_card_no": card,
            "child_code": child_code,
            "label": label,
            "process_count": len(route),
            "qc_row_count": len(positions),
            "ppc_ready": bool(ppc_ready),
            "quality_ready": bool(quality_ready),
            "pre_qc_total": 0,
            "pre_qc_done": 0,
            "pre_qc_pending": [],
            "qc_completed": False,
            "fail_closed": "",
        }

        if len(positions) == 0:
            entry["fail_closed"] = "no Quality Check process on the route"
        elif len(positions) > 1:
            entry["fail_closed"] = (
                str(len(positions))
                + " Quality Check rows on the route, which is ambiguous"
            )
        elif positions[0] < 1:
            entry["fail_closed"] = (
                "Quality Check is the first process, so there is no "
                "pre QC work to verify"
            )
        else:
            qc_index = positions[0]
            pre_qc = route[:qc_index]
            pending = [
                str(p.get("process_name") or "")
                for p in pre_qc
                if not int(p.get("is_completed") or 0)
            ]
            entry["pre_qc_total"] = len(pre_qc)
            entry["pre_qc_done"] = len(pre_qc) - len(pending)
            entry["pre_qc_pending"] = pending
            entry["qc_completed"] = bool(
                int(route[qc_index].get("is_completed") or 0)
            )

        if entry["fail_closed"]:
            message = label + ": " + entry["fail_closed"]
            result["ppc_blockers"].append(message)
            result["quality_blockers"].append(message)
        else:
            if entry["pre_qc_pending"]:
                shown = ", ".join(entry["pre_qc_pending"][:4])
                extra = len(entry["pre_qc_pending"]) - 4
                if extra > 0:
                    shown += " and " + str(extra) + " more"
                result["ppc_blockers"].append(
                    label + ": pending before QC - " + shown
                )
            if not entry["qc_completed"]:
                result["quality_blockers"].append(
                    label + ": Quality Check not completed"
                )

        result["sfg"].append(entry)

    result["ppc_ready"] = all(e["ppc_ready"] for e in result["sfg"])
    result["quality_ready"] = all(
        e["quality_ready"] for e in result["sfg"]
    )

    return result
