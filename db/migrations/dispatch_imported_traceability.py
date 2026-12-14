"""Extend existing imported FG workflow tables. Run from the project root."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from db import DB_CONFIG, get_connection


WORKFLOWS = "dispatch_source_fg_workflows"
EVENTS = "dispatch_source_fg_stage_events"


def columns(cur, table):
    cur.execute(f"SHOW COLUMNS FROM {table}")
    return {row[0] for row in cur.fetchall()}


def verify(cur):
    cur.execute(f"""
        SELECT COUNT(*) FROM {WORKFLOWS} w
        LEFT JOIN dispatch_wo_so_source_lines wo ON wo.id=w.source_line_id
        LEFT JOIN dispatch_so_source_lines so ON so.id=w.so_source_line_id
        WHERE (wo.id IS NULL) = (so.id IS NULL)
    """)
    if cur.fetchone()[0]:
        raise RuntimeError("Workflow import references are inconsistent")
    cur.execute(f"""
        SELECT COUNT(*) FROM {EVENTS} e
        LEFT JOIN {WORKFLOWS} w ON w.id=e.workflow_id
        LEFT JOIN {EVENTS} original ON original.workflow_id=e.workflow_id AND original.id=e.reverses_event_id
        WHERE w.id IS NULL OR (e.reverses_event_id IS NOT NULL AND original.id IS NULL)
    """)
    if cur.fetchone()[0]:
        raise RuntimeError("Workflow event references are inconsistent")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", type=Path, required=True, help="verified pre-migration SQL dump")
    args = parser.parse_args()
    if DB_CONFIG["host"] not in ("localhost", "127.0.0.1", "::1"):
        parser.error("this migration is restricted to LOCAL MySQL")
    backup = args.backup.read_text(encoding="utf-8")
    if not all(f"CREATE TABLE \u0060{table}\u0060" in backup for table in
               (WORKFLOWS, EVENTS, "dispatch_source_fg_sfg_links")):
        parser.error("backup must contain the three existing workflow objects")

    with get_connection() as conn, conn.cursor() as cur:
        if "so_source_line_id" not in columns(cur, WORKFLOWS):
            cur.execute(f"""
                ALTER TABLE {WORKFLOWS}
                MODIFY source_line_id BIGINT NULL,
                ADD COLUMN so_source_line_id BIGINT UNSIGNED NULL,
                ADD COLUMN planned_qty BIGINT UNSIGNED NULL,
                ADD UNIQUE KEY uq_source_workflow_so_line (so_source_line_id),
                ADD CONSTRAINT fk_source_workflow_so_line FOREIGN KEY (so_source_line_id)
                    REFERENCES dispatch_so_source_lines (id) ON DELETE RESTRICT,
                ADD CONSTRAINT chk_source_workflow_line CHECK
                    ((source_line_id IS NULL) <> (so_source_line_id IS NULL))
            """)
            print("Extended imported workflow source references")
        if "request_id" not in columns(cur, EVENTS):
            cur.execute(f"""
                ALTER TABLE {EVENTS}
                ADD COLUMN request_id VARCHAR(36) NULL,
                ADD COLUMN actor_user_id BIGINT NULL,
                ADD COLUMN reverses_event_id BIGINT UNSIGNED NULL,
                ADD UNIQUE KEY uq_source_action_request (workflow_id, request_id),
                ADD UNIQUE KEY uq_source_workflow_event (workflow_id, id)
            """)
            print("Extended imported workflow audit columns")
        if "request_hash" not in columns(cur, EVENTS):
            cur.execute(f"ALTER TABLE {EVENTS} ADD COLUMN request_hash CHAR(64) NULL")
        cur.execute("""
            SELECT 1 FROM information_schema.REFERENTIAL_CONSTRAINTS
            WHERE CONSTRAINT_SCHEMA=DATABASE() AND CONSTRAINT_NAME='fk_source_event_original'
        """)
        if not cur.fetchone():
            cur.execute(f"""
                ALTER TABLE {EVENTS}
                ADD CONSTRAINT fk_source_event_original FOREIGN KEY (workflow_id, reverses_event_id)
                    REFERENCES {EVENTS} (workflow_id, id) ON DELETE RESTRICT
            """)
        verify(cur)
        cur.execute(f"SELECT (SELECT COUNT(*) FROM {WORKFLOWS}), (SELECT COUNT(*) FROM {EVENTS})")
        workflows, events = cur.fetchone()
        print(f"Verified LOCAL referential integrity: {workflows} workflows, {events} events")


if __name__ == "__main__":
    main()
