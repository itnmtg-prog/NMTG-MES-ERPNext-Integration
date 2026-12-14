import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load_script(name):
    path = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    spec.loader.exec_module(module)
    return module


class TableFrameworkToolingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builds = load_script("build_frontends.py")
        cls.compliance = load_script("table_compliance.py")
        cls.config = json.loads(
            (ROOT / "config" / "table_compliance.json").read_text(encoding="utf-8")
        )

    def test_live_repository_compliance(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "table_compliance.py"), "--json"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        payload = json.loads(result.stdout)
        self.assertEqual(result.returncode, 0, result.stderr or payload)
        self.assertTrue(payload["ok"])

    def test_shared_change_selects_only_consumers(self):
        modules = self.builds.discover_modules()
        affected = self.builds.affected_modules(
            ["frontend/shared/NMTGStandardTable.vue"], modules
        )
        self.assertEqual(
            affected,
            {"data-view-vue", "dispatch-planning-vue", "page1-vue"},
        )

    def test_new_raw_table_is_rejected(self):
        findings = self.compliance.validate_text(
            "frontend/new-module/src/App.vue",
            "<template><table><tr><td>new</td></tr></table></template>",
            self.config,
        )
        self.assertTrue(any("raw business table" in item.message for item in findings))

    def test_registered_legacy_table_is_not_rejected(self):
        path = self.config["frozen_legacy"][0]
        findings = self.compliance.validate_text(
            path,
            "<template><table><tr><td>legacy</td></tr></table></template>",
            self.config,
        )
        self.assertFalse(any("raw business table" in item.message for item in findings))

    def test_runtime_css_does_not_trigger_vite_build(self):
        modules = self.builds.discover_modules()
        self.assertEqual(
            self.builds.affected_modules(["static/css/erp-grid.css"], modules),
            set(),
        )

    def test_stage_rejects_runtime_directories(self):
        with self.assertRaises(ValueError):
            self.builds.safe_stage_root(ROOT / "static" / "vue" / "unsafe")
        with self.assertRaises(ValueError):
            self.builds.safe_stage_root(ROOT / "frontend" / "unsafe")

    def test_offline_vendor_version_is_pinned(self):
        vendor = ROOT / "static" / "vendor" / "sheetjs" / "0.20.3" / "xlsx.full.min.js"
        self.assertTrue(vendor.is_file())
        self.assertIn('version="0.20.3"', vendor.read_text(encoding="utf-8", errors="ignore"))


if __name__ == "__main__":
    unittest.main()
