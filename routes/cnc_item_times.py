from routes.cnc_intake_capabilities import normalized, process_label

def enrich_times(cur, rows):
    """Most recent observed cycle and setup per item, operation and machine."""
    wanted = {}
    for row in rows:
        code = normalized(row.get('item_code'))
        if code:
            key = code, normalized(process_label(row['shop_process']))
            wanted.setdefault(key, []).append(row)

    codes = sorted({code for code, operation in wanted})
    times = {}

    for start in range(0, len(codes), 300):
        chunk = codes[start:start+300]
        placeholders = ','.join(['%s'] * len(chunk))
        cur.execute("""
            SELECT jc.child_code, e.process_name, e.machine_id,
                   e.cycle_minutes, e.cycle_seconds,
                   (SELECT SUM(l.loss_minutes)
                    FROM oee_entry_losses l
                    WHERE l.oee_entry_id=e.id
                      AND l.loss_code_snapshot='A7') AS setup
            FROM oee_entries e
            JOIN job_cards jc ON jc.job_card_no = (e.job_card_no COLLATE utf8mb4_unicode_ci)
            WHERE LOWER(TRIM(jc.child_code)) IN (""" + placeholders + """)
              AND e.machine_id IS NOT NULL
            ORDER BY e.entry_date DESC, e.id DESC
        """, tuple(chunk))

        for entry in cur.fetchall():
            key = (
                normalized(entry['child_code']),
                normalized(process_label(entry['process_name']))
            )
            if key not in wanted:
                continue

            machine = str(entry['machine_id'])
            sample = times.setdefault(key, {}).setdefault(machine, {})
            seconds = (
                float(entry['cycle_minutes'] or 0) * 60
                + float(entry['cycle_seconds'] or 0)
            )
            if seconds > 0 and 'cycle' not in sample:
                sample['cycle'] = round(seconds / 60, 3)
            if entry['setup'] is not None and 'setup' not in sample:
                sample['setup'] = float(entry['setup'])

    for key, jobs in wanted.items():
        for job in jobs:
            job['item_times'] = times.get(key, {})
    return rows
