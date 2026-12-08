#!/usr/bin/env python3
"""Fail CI/LOCAL validation when new JMS tables bypass Framework V1.0."""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "table_compliance.json"
SCAN_ROOTS = ("templates", "frontend", "static/js")
SOURCE_SUFFIXES = {".html", ".vue", ".js", ".ts"}
SKIP_PARTS = {"node_modules", "dist", "static/vue"}
RAW_TABLE = re.compile(r"<table\b|createElement\(\s*['\"]table['\"]", re.I)
STANDARD = re.compile(r"<NMTGStandardTable\b")
NATIVE = re.compile(r"<NMTGNativeTable\b")
CDN_EXPORT = re.compile(r"https?://[^\"']*(?:sheetjs|xlsx|jspdf)", re.I)


@dataclass(frozen=True)
class Finding:
    level: str
    path: str
    message: str


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def source_files():
    for root_name in SCAN_ROOTS:
        root = ROOT / root_name
        for path in root.rglob("*"):
            relative = rel(path)
            if not path.is_file() or path.suffix.lower() not in SOURCE_SUFFIXES:
                continue
            if any(part in path.parts for part in ("node_modules", "dist")):
                continue
            if ".bak" in path.name or relative.startswith("static/vue/"):
                continue
            yield path


def validate_text(relative: str, text: str, config: dict) -> list[Finding]:
    results: list[Finding] = []
    standard = bool(STANDARD.search(text))
    native = bool(NATIVE.search(text))
    raw = bool(RAW_TABLE.search(text))

    if CDN_EXPORT.search(text):
        results.append(Finding("ERROR", relative, "online Excel/PDF dependency; use ERP.export and local SheetJS"))

    if relative.startswith("templates/") and raw:
        extends_base = bool(re.search(r"\{%\s*extends\s+['\"]base\.html['\"]", text))
        if not extends_base and "css/erp-grid.css" not in text:
            results.append(Finding("ERROR", relative, "standalone table page must explicitly load erp-grid.css"))

    if standard:
        if relative not in config["approved_standard"]:
            results.append(Finding("ERROR", relative, "standard-table consumer is not registered in the compliance manifest"))
        if not re.search(r":?preference-key\s*=", text):
            results.append(Finding("ERROR", relative, "NMTGStandardTable requires a stable preference-key"))
        if not re.search(r":?row-key\s*=", text):
            results.append(Finding("ERROR", relative, "NMTGStandardTable requires a unique row-key"))
        if re.search(r"\bSr\.?\s*No\.?\b", text, re.I):
            results.append(Finding("ERROR", relative, "Sr. No. columns are prohibited"))

    if native and relative not in config["approved_native"]:
        results.append(Finding("ERROR", relative, "NMTGNativeTable requires an explicit approved-native entry"))

    infrastructure_tables = {
        "frontend/shared/NMTGStandardTable.vue",
        "static/js/erp-lib.js",
    }
    if raw and relative not in config["frozen_legacy"] and not native and relative not in infrastructure_tables:
        results.append(Finding("ERROR", relative, "raw business table is not an approved frozen legacy implementation"))

    return results


def validate_file(path: Path, config: dict) -> list[Finding]:
    return validate_text(
        rel(path),
        path.read_text(encoding="utf-8", errors="replace"),
        config,
    )


def run() -> tuple[list[Finding], dict[str, int]]:
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    findings: list[Finding] = []
    files = list(source_files())
    for path in files:
        findings.extend(validate_file(path, config))

    for name in ("NMTGStandardTable.vue", "NMTGNativeTable.vue", "useNMTGTable.js"):
        duplicates = [p for p in ROOT.rglob(name) if "frontend/shared" not in rel(p) and ".bak" not in p.name]
        for path in duplicates:
            findings.append(Finding("ERROR", rel(path), f"duplicate shared library {name}"))

    base = (ROOT / "templates/base.html").read_text(encoding="utf-8")
    if "css/erp-grid.css" not in base:
        findings.append(Finding("ERROR", "templates/base.html", "common layout does not load erp-grid.css"))
    if "vendor/sheetjs/0.20.3/xlsx.full.min.js" not in base:
        findings.append(Finding("ERROR", "templates/base.html", "common layout does not load local SheetJS 0.20.3"))

    present = {rel(p) for p in files}
    for category in ("approved_standard", "approved_native", "frozen_legacy", "protected_paths"):
        for path in config[category]:
            if path not in present:
                findings.append(Finding("ERROR", path, f"stale {category} manifest entry"))

    stats = {
        "files": len(files),
        "standard": len(config["approved_standard"]),
        "native": len(config["approved_native"]),
        "legacy": len(config["frozen_legacy"]),
    }
    return findings, stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit machine-readable results")
    args = parser.parse_args()
    findings, stats = run()
    if args.json:
        print(json.dumps({"ok": not findings, "stats": stats, "findings": [f.__dict__ for f in findings]}, indent=2))
    else:
        for finding in findings:
            print(f"{finding.level}: {finding.path}: {finding.message}")
        state = "PASS" if not findings else "FAIL"
        print(f"Table compliance {state}: {stats['files']} files scanned; {stats['standard']} standard, {stats['native']} native, {stats['legacy']} frozen legacy entries.")
    return 0 if not findings else 1


if __name__ == "__main__":
    sys.exit(main())
