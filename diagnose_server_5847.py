from db import get_connection

JC = "0000115847"
CHILD = "NCONS0000797"
RM_CODE = "NRRBR0000116"

print("=" * 90)
print("SERVER DIAGNOSIS - JC 0000115847")
print("=" * 90)

conn = get_connection()
cur = conn.cursor(dictionary=True)

try:
    print("\n=== 1. JOB CARD ===")

    cur.execute("""
        SELECT
            job_card_no,
            so_no,
            customer_name,
            work_order_no,
            parent_code,
            child_code,
            job_card_date
        FROM job_cards
        WHERE job_card_no = %s
    """, (JC,))

    print(cur.fetchone() or "NOT FOUND")


    print("\n=== 2. JOB CARD ITEM ===")

    cur.execute("""
        SELECT
            id,
            job_card_no,
            item_name,
            material,
            size,
            part,
            dia,
            length,
            so_qty,
            job_card_qty,
            wip_status
        FROM job_card_items
        WHERE job_card_no = %s
          AND COALESCE(is_deleted, 0) = 0
        ORDER BY id
    """, (JC,))

    rows = cur.fetchall() or []

    if rows:
        for row in rows:
            print(row)
    else:
        print("NOT FOUND")


    print("\n=== 3. JC PROCESS TIMELINE ===")

    cur.execute("""
        SELECT
            id,
            process_name,
            in_time,
            out_time,
            is_completed
        FROM job_card_process_days
        WHERE job_card_no = %s
        ORDER BY id
    """, (JC,))

    rows = cur.fetchall() or []

    for row in rows:
        print(row)


    print("\n=== 4. PROCESS MASTER ROUTE ===")

    cur.execute("""
        SELECT
            ip.step_no,
            p.process_name
        FROM item_processes ip
        JOIN processes p
          ON p.id = ip.process_id
        WHERE ip.item_code = %s
        ORDER BY ip.step_no, ip.id
    """, (CHILD,))

    rows = cur.fetchall() or []

    if rows:
        for row in rows:
            print(row)
    else:
        print("NO ROUTE")


    print("\n=== 5. CHILD ITEM MASTER ===")

    cur.execute("""
        SELECT
            item_code,
            item_description,
            item_type,
            make_default,
            material,
            size,
            part_name
        FROM items
        WHERE item_code = %s
    """, (CHILD,))

    print(cur.fetchone() or "NOT FOUND")


    print("\n=== 6. RAW MATERIAL ITEM MASTER ===")

    cur.execute("""
        SELECT
            item_code,
            item_description,
            item_type,
            make_default,
            material,
            size,
            part_name
        FROM items
        WHERE item_code = %s
    """, (RM_CODE,))

    print(cur.fetchone() or "NOT FOUND")


    print("\n=== 7. BOM LINK ===")

    cur.execute("""
        SELECT
            id,
            bom_no,
            parent_code,
            child_code,
            make_buy,
            quantity,
            uom,
            cutting_size,
            is_alternate
        FROM bom_links
        WHERE parent_code = %s
          AND child_code = %s
        ORDER BY id
    """, (CHILD, RM_CODE))

    rows = cur.fetchall() or []

    if rows:
        for row in rows:
            print(row)
    else:
        print("NOT FOUND")


    print("\n=== 8. CUTTING PLAN TABLE COLUMNS ===")

    cur.execute("SHOW COLUMNS FROM cutting_plans")

    cp_columns = [
        row["Field"]
        for row in cur.fetchall()
    ]

    print(cp_columns)


    print("\n=== 9. CUTTING PLAN FOR THIS JC ===")

    jc_col = None

    for candidate in (
        "source_job_card_no",
        "job_card_no",
    ):
        if candidate in cp_columns:
            jc_col = candidate
            break

    if not jc_col:
        print("NO JC REFERENCE COLUMN FOUND")

    else:
        wanted = [
            col
            for col in (
                "id",
                "source_job_card_no",
                "job_card_no",
                "source_item_id",
                "item_name",
                "material_spec",
                "material",
                "cut_size",
                "dia",
                "total_length",
                "planned_qty",
                "status",
                "remarks",
            )
            if col in cp_columns
        ]

        sql = (
            "SELECT "
            + ", ".join(wanted)
            + " FROM cutting_plans "
            + f"WHERE {jc_col} = %s "
            + "ORDER BY id"
        )

        cur.execute(sql, (JC,))

        cp_rows = cur.fetchall() or []

        if cp_rows:
            for row in cp_rows:
                print(row)
        else:
            print("NO CUTTING PLAN FOUND")


    print("\n=== 10. _resolve_auto_source RESULT ===")

    try:
        from routes.cutting_plan import _resolve_auto_source

        source, error = _resolve_auto_source(
            cur,
            JC,
            None,
            None,
        )

        print("ERROR :", error)
        print("SOURCE:")

        if source:
            for key in sorted(source.keys()):
                print(
                    f"  {key}: {source.get(key)}"
                )
        else:
            print("  NONE")

    except Exception as exc:
        print(
            "_resolve_auto_source diagnostic error:",
            repr(exc)
        )

finally:
    cur.close()
    conn.close()

print("\n" + "=" * 90)
print("EXPECTED FROM PDF")
print("=" * 90)
print("JC           : 0000115847")
print("Child        : NCONS0000797")
print("Raw Material : NRRBR0000116")
print("Material     : Round Bar EN9 56 MM")
print("Cut Size     : 66mm")
print("")
print("READ ONLY - NO DATABASE DATA CHANGED")
