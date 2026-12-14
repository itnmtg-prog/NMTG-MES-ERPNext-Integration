#!/usr/bin/env python3
"""Plan or run LOCAL staged Vite builds without writing runtime/LIVE assets."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
DEFAULT_STAGE = ROOT / ".local-build" / "frontend"
SHARED_ROOT = "frontend/shared/"


@dataclass(frozen=True)
class Module:
    name: str
    path: Path
    package_name: str


def discover_modules() -> dict[str, Module]:
    modules: dict[str, Module] = {}
    for package in FRONTEND.rglob("package.json"):
        if "node_modules" in package.parts:
            continue
        data = json.loads(package.read_text(encoding="utf-8"))
        if "build" not in data.get("scripts", {}):
            continue
        relative = package.parent.relative_to(FRONTEND).as_posix()
        modules[relative] = Module(relative, package.parent, data.get("name", relative))
    return modules


def module_uses_shared(module: Module, shared_name: str | None = None) -> bool:
    src = module.path / "src"
    if not src.exists():
        return False
    for path in src.rglob("*"):
        if not path.is_file() or path.suffix not in {".vue", ".js", ".ts"}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if "/shared/" in text and (shared_name is None or shared_name in text):
            return True
    return False


def affected_modules(changed: list[str], modules: dict[str, Module]) -> set[str]:
    affected: set[str] = set()
    for raw in changed:
        path = raw.replace("\\", "/").lstrip("./")
        if path.startswith(SHARED_ROOT):
            shared_name = Path(path).name
            affected.update(name for name, module in modules.items() if module_uses_shared(module, shared_name))
            continue
        if path in {"static/css/erp-grid.css", "static/js/erp-lib.js"} or path.startswith("templates/"):
            continue  # runtime assets/templates do not require a Vite rebuild
        if path.startswith("frontend/"):
            remainder = path[len("frontend/"):]
            matches = [name for name in modules if remainder == name or remainder.startswith(name + "/")]
            if matches:
                affected.add(max(matches, key=len))
    return affected


def safe_stage_root(path: Path) -> Path:
    resolved = path.resolve()
    forbidden = [ROOT / "static", FRONTEND]
    if resolved == ROOT or any(resolved == item.resolve() or item.resolve() in resolved.parents for item in forbidden):
        raise ValueError("stage directory must be outside frontend/ and static/ runtime assets")
    if "server" in {part.lower() for part in resolved.parts}:
        raise ValueError("refusing a stage path containing SERVER")
    return resolved


def build(module: Module, stage_root: Path) -> None:
    destination = stage_root / module.name.replace("/", "__")
    if destination.exists():
        shutil.rmtree(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    npm = "npm.cmd" if os.name == "nt" else "npm"
    command = [npm, "run", "build", "--", "--outDir", str(destination), "--emptyOutDir"]
    print(f"BUILD {module.name} -> {destination.relative_to(ROOT) if destination.is_relative_to(ROOT) else destination}", flush=True)
    subprocess.run(command, cwd=module.path, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--all", action="store_true")
    selection.add_argument("--module", action="append", default=[])
    parser.add_argument("--changed", nargs="*", default=[])
    parser.add_argument("--build", action="store_true", help="run builds; otherwise print the plan")
    parser.add_argument("--stage-dir", type=Path, default=DEFAULT_STAGE)
    args = parser.parse_args()

    modules = discover_modules()
    if args.all:
        selected = set(modules)
    elif args.module:
        selected = set(args.module)
    else:
        selected = affected_modules(args.changed, modules)

    unknown = selected - set(modules)
    if unknown:
        parser.error("unknown module(s): " + ", ".join(sorted(unknown)))

    print("Affected frontend modules: " + (", ".join(sorted(selected)) if selected else "none"))
    if any(p.replace("\\", "/").lstrip("./") in {"static/css/erp-grid.css", "static/js/erp-lib.js"} for p in args.changed):
        print("Runtime shared asset changed: no Vite build required; run compliance and browser validation.")
    if not args.build:
        print("Plan only. Add --build to write LOCAL staged artifacts.")
        return 0

    stage_root = safe_stage_root(args.stage_dir)
    for name in sorted(selected):
        build(modules[name], stage_root)
    print(f"Staged build PASS: {len(selected)} module(s); runtime assets unchanged.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (subprocess.CalledProcessError, ValueError) as exc:
        print(f"Build failed: {exc}", file=sys.stderr)
        sys.exit(1)
