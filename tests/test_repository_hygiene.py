"""Regression tests for repository structure, example hygiene, and CLI safety fixes."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

from proxmox_mon.alert_rules import build_linux_rules
from proxmox_mon.cli import main

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestRepositoryHygiene(unittest.TestCase):
    def test_required_architecture_paths_exist(self):
        required = (
            "src/proxmox_mon",
            "tests",
            "config",
            "inventory",
            "staging",
            "exporters",
            "scripts",
            "docs",
            "requirements.txt",
            "README.md",
            ".env.example",
            ".gitignore",
        )
        for rel in required:
            self.assertTrue((REPO_ROOT / rel).exists(), f"Missing required path: {rel}")

    def test_secret_and_example_config_hygiene_scan_passes(self):
        res = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "secret_scan.py")],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, f"Scan failed:\n{res.stdout}\n{res.stderr}")

    def test_install_exporters_refuses_remote_execution(self):
        rc = main(["install-exporters", "--host-id", "example-host", "--vmid", "101"])
        self.assertEqual(rc, 2)

    def test_linux_instance_down_annotation_avoids_value_as_duration(self):
        doc = build_linux_rules()
        rules = {r["alert"]: r for r in doc["groups"][0]["rules"]}
        desc = rules["LinuxInstanceDown"]["annotations"]["description"]
        self.assertNotIn("{{ $value }}", desc)
        self.assertIn("5m", desc)

    def test_example_inventory_json_works_with_sync_dashboards_dry_run(self):
        rc = main(
            [
                "--dry-run",
                "sync-dashboards",
                "--include-individual-vms",
                "--inventory-json",
                str(REPO_ROOT / "inventory" / "inventory.example.json"),
            ]
        )
        self.assertEqual(rc, 0)

    def test_example_exporter_registry_loads_via_cli(self):
        rc = main(
            [
                "list-managed-exporters",
                "--registry",
                str(REPO_ROOT / "exporters" / "registry.example.json"),
            ]
        )
        self.assertEqual(rc, 0)

    def test_gitignore_excludes_sensitive_and_runtime_files(self):
        gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
        for entry in (
            ".env",
            "*.key",
            "*.pem",
            "*.tfstate",
            "config/hosts.yaml",
            "exporters/registry.json",
            "grafana/registry.json",
            "inventory/inventory.json",
        ):
            self.assertIn(entry, gitignore, f".gitignore missing entry: {entry}")


if __name__ == "__main__":
    unittest.main()
