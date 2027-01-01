"""Regression tests: generated files stay readable and existing directories are not re-permissioned."""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path

from proxmox_mon.alert_rules import write_all_alert_rules
from proxmox_mon.dashboard_generator import generate_dashboards, write_dashboards
from proxmox_mon.fs_utils import create_backup, rollback_file
from proxmox_mon.inventory_audit import _EXPECTED_ALERT_FILES, _EXPECTED_DASHBOARD_FILES
from proxmox_mon.target_generator import generate_targets
from proxmox_mon.target_sync import sync_targets

ROOT = Path(__file__).resolve().parents[1]


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


class TestPermissions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live = self.root / "live"
        self.live.mkdir()
        os.chmod(self.live, 0o775)

    def test_existing_output_directory_keeps_its_mode(self):
        sync_targets(generate_targets([]), self.live, backup_dir=self.root / "bak", dry_run=False)
        self.assertEqual(mode(self.live), 0o775)
        write_all_alert_rules(self.live)
        write_dashboards(generate_dashboards(), self.live)
        self.assertEqual(mode(self.live), 0o775)

    def test_generated_files_are_readable_by_other_users(self):
        for path in [*write_all_alert_rules(self.live), *write_dashboards(generate_dashboards(), self.live)]:
            self.assertEqual(mode(path), 0o644, path)

    def test_target_file_mode_is_selectable_and_repaired(self):
        out = self.root / "targets"
        sync_targets(generate_targets([]), out, backup_dir=self.root / "bak", dry_run=False, file_mode=0o600)
        self.assertEqual(mode(out / "linux.json"), 0o600)
        sync_targets(generate_targets([]), out, backup_dir=self.root / "bak", dry_run=False)
        self.assertEqual(mode(out / "linux.json"), 0o644)

    def test_rollback_keeps_the_destination_mode(self):
        cfg = self.root / "linux.json"
        cfg.write_text("[]\n", encoding="utf-8")
        os.chmod(cfg, 0o644)
        backup = create_backup(cfg, self.root / "bak")
        self.assertEqual(mode(backup), 0o600)
        cfg.write_text("[1]\n", encoding="utf-8")
        rollback_file(backup, cfg)
        self.assertEqual((cfg.read_text(encoding="utf-8"), mode(cfg)), ("[]\n", 0o644))


class TestAssetList(unittest.TestCase):
    def test_audit_expects_every_shipped_rule_file_and_dashboard(self):
        rules = {f"prometheus/rules/{p.name}" for p in (ROOT / "prometheus" / "rules").glob("*.yml")}
        dashboards = {f"grafana/dashboards/{p.name}" for p in (ROOT / "grafana" / "dashboards").glob("*.json")}
        self.assertEqual(set(_EXPECTED_ALERT_FILES), rules)
        self.assertEqual(set(_EXPECTED_DASHBOARD_FILES), dashboards)


if __name__ == "__main__":
    unittest.main()
