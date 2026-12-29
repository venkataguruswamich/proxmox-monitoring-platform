import tempfile
import unittest
from pathlib import Path

import yaml

from proxmox_mon.alert_rules import (
    AlertThresholds,
    build_linux_rules,
    build_proxmox_rules,
    build_windows_rules,
    validate_rules_document,
    write_all_alert_rules,
)


class TestAlertRules(unittest.TestCase):
    def test_generate_and_validate_all_rule_sets(self):
        th = AlertThresholds(linux_cpu_percent=75.0, windows_disk_free_percent=20.0)
        linux = build_linux_rules(th)
        windows = build_windows_rules(th)
        proxmox = build_proxmox_rules(th)

        validate_rules_document(linux, "linux")
        validate_rules_document(windows, "windows")
        validate_rules_document(proxmox, "proxmox")

        self.assertIn("75.0", linux["groups"][0]["rules"][1]["expr"])
        self.assertIn("20.0", windows["groups"][0]["rules"][3]["expr"])
        self.assertEqual(len(proxmox["groups"][0]["rules"]), 2)

    def test_write_all_alert_rules_roundtrip_yaml(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = write_all_alert_rules(Path(tmp) / "rules")
            self.assertEqual(len(paths), 3)
            for p in paths:
                doc = yaml.safe_load(p.read_text(encoding="utf-8"))
                validate_rules_document(doc, p.name)

    def test_invalid_rules_document_rejected(self):
        with self.assertRaises(ValueError):
            validate_rules_document({"groups": []}, "empty")
        with self.assertRaises(ValueError):
            validate_rules_document({"groups": [{"name": "g", "rules": [{"alert": "A"}]}]}, "missing_expr")


if __name__ == "__main__":
    unittest.main()
