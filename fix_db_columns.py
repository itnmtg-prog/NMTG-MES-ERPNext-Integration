"""
fix_db_columns.py
Run this ONCE before starting the Flask app.
Safely adds part, dia, length columns to job_card_items
and populates sample data for 5 job cards.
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

SAMPLE_DATA = [
    {"job_card_no": "108553", "part": "SHAFT OF HYDRAULIC", "dia": "60",  "length": "206"},
    {"job_card_no": "108565", "part": "SPLINE SHAFT",       "dia": "105", "length": "475"},
    {"job_card_no": "108567", "part": "SPLINE FLANGE",      "dia": "160", "length": "184"},
    {"job_card_no": "108568", "part": "SPLINE FLANGE",      "dia": "160", "length": "184"},
    {"job_card_no": "108850", "part": "SHRINK DISC",        "dia": "210", "length": "113"},
]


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
    print("fix_db_columns.py — NMTG JMS Demo 2")
    print("=" * 60)

    try:
        conn   = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor(dictionary=True)
        print("\n[OK] Connected to database:", DB_CONFIG["database"])
    except Error as e:
        print(f"[ERROR] Cannot connect to database: {e}")
        return

    # ── Step 1: Add columns ───────────────────────────────────────────────────
    print("\nStep 1: Adding columns to job_card_items …")
    try:
        add_column_if_missing(cursor, "job_card_items", "part",   "VARCHAR(255) DEFAULT NULL")
        add_column_if_missing(cursor, "job_card_items", "dia",    "VARCHAR(50)  DEFAULT NULL")
        add_column_if_missing(cursor, "job_card_items", "length", "VARCHAR(50)  DEFAULT NULL")
        conn.commit()
        print("  [OK] Column step complete.")
    except Error as e:
        print(f"  [ERROR] Column step failed: {e}")
        conn.rollback()
        cursor.close(); conn.close()
        return

    # ── Step 2: Populate sample data ─────────────────────────────────────────
    print("\nStep 2: Populating part/dia/length for sample job cards …")
    for row in SAMPLE_DATA:
        jc  = row["job_card_no"]
        try:
            cursor.execute("""
                UPDATE job_card_items
                SET part = %s, dia = %s, length = %s
                WHERE job_card_no = %s
            """, (row["part"], row["dia"], row["length"], jc))
            affected = cursor.rowcount
            if affected:
                print(f"  [OK]   JC {jc}: {affected} row(s) updated — "
                      f"part={row['part']}, dia={row['dia']}, length={row['length']}")
            else:
                print(f"  [WARN] JC {jc}: no rows found in job_card_items (job card may not exist yet).")
        except Error as e:
            print(f"  [ERROR] JC {jc}: {e}")

    try:
        conn.commit()
        print("  [OK] Data committed.")
    except Error as e:
        print(f"  [ERROR] Commit failed: {e}")
        conn.rollback()

    cursor.close()
    conn.close()
    print("\n[DONE] fix_db_columns.py finished successfully.\n")


if __name__ == "__main__":
    main()
