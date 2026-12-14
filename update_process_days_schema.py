"""
update_process_days_schema.py
Run ONCE before starting the Flask app.
Adds in_time, out_time, actual_days to job_card_process_days.
Sets in_time for the first process (Cutting) of JC 108553 = 2026-03-10.
"""

import mysql.connector
from mysql.connector import Error

DB_CONFIG = {
    "host"    : "127.0.0.1",
    "port"    : 3306,
    "user"    : "root",
    "password": "admin@123",
    "database": "jms_demo2",
}


def column_exists(cursor, table, column):
    cursor.execute("""
        SELECT COUNT(*) AS cnt
        FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME   = %s
          AND COLUMN_NAME  = %s
    """, (table, column))
    return cursor.fetchone()["cnt"] > 0


def add_column_if_missing(cursor, table, column, definition):
    if column_exists(cursor, table, column):
        print(f"  [SKIP]  Column '{column}' already exists in '{table}'.")
    else:
        cursor.execute(f"ALTER TABLE `{table}` ADD COLUMN `{column}` {definition}")
        print(f"  [ADDED] Column '{column}' added to '{table}'.")


def main():
    print("=" * 60)
    print("update_process_days_schema.py — NMTG JMS Demo 2")
    print("=" * 60)

    try:
        conn   = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor(dictionary=True)
        print("\n[OK] Connected to database:", DB_CONFIG["database"])
    except Error as e:
        print(f"[ERROR] Cannot connect: {e}")
        return

    # ── Step 1: Add new columns ───────────────────────────────────────────────
    print("\nStep 1: Adding columns to job_card_process_days ...")
    try:
        add_column_if_missing(cursor, "job_card_process_days", "in_time",    "DATETIME DEFAULT NULL")
        add_column_if_missing(cursor, "job_card_process_days", "out_time",   "DATETIME DEFAULT NULL")
        add_column_if_missing(cursor, "job_card_process_days", "actual_days","INT DEFAULT NULL")
        conn.commit()
        print("  [OK] Column step complete.")
    except Error as e:
        print(f"  [ERROR] Column step failed: {e}")
        conn.rollback()
        cursor.close(); conn.close()
        return

    # ── Step 2: Set in_time for JC 108553 first process (Cutting) ─────────────
    print("\nStep 2: Setting in_time for first process of JC 108553 ...")
    try:
        cursor.execute("""
            SELECT id, process_name FROM job_card_process_days
            WHERE job_card_no = '108553'
            ORDER BY id
            LIMIT 1
        """)
        first_proc = cursor.fetchone()
        if first_proc:
            cursor.execute("""
                UPDATE job_card_process_days
                SET in_time = '2026-03-10 00:00:00'
                WHERE id = %s AND in_time IS NULL
            """, (first_proc["id"],))
            if cursor.rowcount:
                print(f"  [OK]   JC 108553, process '{first_proc['process_name']}': in_time set to 2026-03-10")
            else:
                print(f"  [SKIP] JC 108553, process '{first_proc['process_name']}': in_time already set.")
            conn.commit()
        else:
            print("  [WARN] No processes found for JC 108553.")
    except Error as e:
        print(f"  [ERROR] {e}")
        conn.rollback()

    cursor.close()
    conn.close()
    print("\n[DONE] update_process_days_schema.py finished.\n")


if __name__ == "__main__":
    main()
