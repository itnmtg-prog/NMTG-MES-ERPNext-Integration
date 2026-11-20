#!/usr/bin/env python3
"""Preflight or install attendance using private files kept outside this checkout.

Default --check makes no schema, data, or permission changes.
Use --apply only after reviewing the preflight output. This command registers
the attendance page but never grants access to any role or user.
"""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from attendance_module.maintenance import setup_attendance


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--roster-dir", required=True, type=Path,
                        help="External private folder containing people.json, archived_people.json, and roster_metadata.json")
    parser.add_argument("--backup", type=Path, help="Optional v1 JSON backup to import into empty attendance tables")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Preflight only (default)")
    mode.add_argument("--apply", action="store_true", help="Create attendance tables, import data, and register the page; grant no access")
    args = parser.parse_args(argv)
    try:
        result = setup_attendance(args.roster_dir, backup_path=args.backup, apply=args.apply)
    except Exception as error:
        parser.exit(1, f"Attendance setup failed: {error}\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if not args.apply:
        print("CHECK ONLY: no database changes. Review this result before repeating with --apply.")
    else:
        print("Attendance installed. No role or user permissions were granted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
