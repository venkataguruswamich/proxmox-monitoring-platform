"""Unit and CLI tests for Stage 3 offline inventory audit."""

from __future__ import annotations

import contextlib
import io
import json
import os
import socket
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from proxmox_mon.cli import main as cli_main

VALID_CONFIG_YAML = """
monitoring:
  host_ip: "192.0.2.10"
  prometheus_url: "http://192.0.2.10:9090"
  grafana_url: "http://192.0.2.10:3000"
proxmox_hosts:
  - host_id: "pve-syn-01"
    hostname: "pve-syn-01.example.test"
    address: "192.0.2.11"
    port: 8006
    node_name: "pve-syn-01"
    expected_version: "9.1.0"
    api_user: "monitoring@pve"
    token_name: "${PVE_SYN_01_TOKEN_NAME}"
    token_value: "${PVE_SYN_01_TOKEN_VALUE}"
    exporter_module: "pve_syn_01"
    tls_verify: true
    enabled: true
"""

INVENTORY_JSON = {
    "hosts": [
        {
            "pve_host_id": "pve-syn-01",
            "hostname": "pve-syn-01.example.test",
            "address": "192.0.2.11",
            "pve_version": "9.1.0",
            "reachable": True,
            "nodes": [{"node_name": "pve-syn-01", "status": "online"}],
            "guests": [
                {
                    "vmid": 101,
                    "name": "syn-ubuntu",
                    "guest_type": "qemu",
                    "status": "running",
                    "os_family": "linux",
                    "guest_ip": "198.51.100.11",
                },
                {
                    "vmid": 102,
                    "name": "syn-win",
                    "guest_type": "qemu",
                    "status": "running",
                    "os_family": "windows",
                    "guest_ip": "198.51.100.12",
                },
                {
                    "vmid": 103,
                    "name": "syn-unknown",
                    "guest_type": "qemu",
                    "status": "running",
                    "os_family": "other",
                    "guest_ip": None,
                },
                {
                    "vmid": 201,
                    "name": "syn-lxc",
                    "guest_type": "lxc",
                    "status": "running",
                    "os_family": "linux",
                    "guest_ip": None,
                },
            ],
        }
    ]
}

EXPORTER_REGISTRY_JSON = {
    "schema_version": 1,
    "exporters": {
        "syn-vm-101": {
            "target_id": "syn-vm-101",
            "exporter": "node_exporter",
            "os_family": "linux",
            "architecture": "amd64",
            "installed_version": "1.9.0",
            "previous_version": None,
            "port": 9100,
            "service_name": "node_exporter.service",
            "install_dir": "/opt/monitoring/exporters/node_exporter",
            "ownership_status": "managed",
        }
    },
}


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        rc = cli_main(argv)
    return rc, stdout.getvalue(), stderr.getvalue()


class TestInventoryAuditCLI(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.cfg_path = self.tmp / "hosts.yaml"
        self.cfg_path.write_text(VALID_CONFIG_YAML, encoding="utf-8")
        self.inv_path = self.tmp / "inventory.json"
        self.inv_path.write_text(json.dumps(INVENTORY_JSON), encoding="utf-8")
        self.exp_path = self.tmp / "registry.json"
        self.exp_path.write_text(json.dumps(EXPORTER_REGISTRY_JSON), encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_full_offline_audit_zero_network_and_guest_breakdown(self):
        with (
            patch.dict(
                os.environ,
                {
                    "PVE_SYN_01_TOKEN_NAME": "synthetic-audit-name",
                    "PVE_SYN_01_TOKEN_VALUE": "synthetic-audit-secret-999",
                },
                clear=False,
            ),
            patch.object(requests.Session, "get", side_effect=AssertionError("network forbidden")),
            patch.object(socket, "create_connection", side_effect=AssertionError("socket forbidden")),
        ):
            rc, out, err = _run_cli(
                [
                    "inventory-audit",
                    "--config",
                    str(self.cfg_path),
                    "--inventory-json",
                    str(self.inv_path),
                    "--exporters-registry",
                    str(self.exp_path),
                    "--staging-dir",
                    "staging",
                    "--check-assets",
                    "--format",
                    "json",
                ]
            )
        self.assertEqual(rc, 0)
        self.assertNotIn("synthetic-audit-secret-999", out)
        self.assertNotIn("synthetic-audit-secret-999", err)

        payload = json.loads(out)
        self.assertEqual(payload["overall_status"], "WARN")
        self.assertEqual(payload["inventory_status"], "AUDITED")
        self.assertEqual(payload["exporter_registry_status"], "AUDITED")
        self.assertEqual(payload["staging_safety_status"], "PASS")
        self.assertEqual(payload["summary"]["exporters_count"], 1)

        gs = payload["guest_summary"]
        self.assertEqual(gs["qemu_total"], 3)
        self.assertEqual(gs["qemu_linux"], 1)
        self.assertEqual(gs["qemu_windows"], 1)
        self.assertEqual(gs["qemu_other"], 1)
        self.assertEqual(gs["lxc_total"], 1)
        self.assertEqual(gs["missing_os_count"], 1)
        self.assertEqual(gs["missing_ip_qemu_count"], 1)
        self.assertEqual(gs["unmapped_host_count"], 0)

        checks = {f["check"] for f in payload["findings"]}
        self.assertIn("inventory.guest.os_missing", checks)
        self.assertIn("inventory.guest.ip_missing", checks)
        self.assertIn("inventory.exporters.version", checks)
        self.assertIn("inventory.legacy.external_dependency", checks)

    def test_unmapped_inventory_host_fails(self):
        bad_inv = json.loads(json.dumps(INVENTORY_JSON))
        bad_inv["hosts"][0]["pve_host_id"] = "unknown-host"
        bad_path = self.tmp / "bad-inv.json"
        bad_path.write_text(json.dumps(bad_inv), encoding="utf-8")

        rc, out, _ = _run_cli(
            [
                "inventory-audit",
                "--config",
                str(self.cfg_path),
                "--inventory-json",
                str(bad_path),
                "--format",
                "json",
            ]
        )
        self.assertEqual(rc, 1)
        payload = json.loads(out)
        self.assertEqual(payload["overall_status"], "FAIL")
        self.assertEqual(payload["guest_summary"]["unmapped_host_count"], 1)

    def test_staging_production_ip_violation_fails(self):
        bad_staging = self.tmp / "staging_bad"
        bad_staging.mkdir()
        prod_ip = ".".join(("192", "168", "10", "4"))
        (bad_staging / "targets.json").write_text(
            json.dumps([{"targets": [f"{prod_ip}:9100"]}]),
            encoding="utf-8",
        )
        rc, out, _ = _run_cli(
            [
                "inventory-audit",
                "--config",
                str(self.cfg_path),
                "--staging-dir",
                str(bad_staging),
                "--format",
                "json",
            ]
        )
        self.assertEqual(rc, 1)
        payload = json.loads(out)
        self.assertEqual(payload["staging_safety_status"], "FAIL")
        self.assertEqual(payload["overall_status"], "FAIL")

    def test_strict_mode_and_text_output_and_private_output_file(self):
        out_file = self.tmp / "audit.txt"
        rc_strict, out_text, _ = _run_cli(
            [
                "inventory-audit",
                "--config",
                str(self.cfg_path),
                "--strict",
                "--format",
                "text",
                "--output",
                str(out_file),
            ]
        )
        self.assertEqual(rc_strict, 1)
        self.assertIn("Proxmox Offline Inventory Audit", out_text)
        self.assertIn("Overall Status: WARN", out_text)
        self.assertEqual(stat.S_IMODE(out_file.stat().st_mode), 0o600)

    def test_missing_config_and_symlink_registry_exit_2(self):
        rc_missing, _, _ = _run_cli(
            ["inventory-audit", "--config", str(self.tmp / "missing.yaml")]
        )
        self.assertEqual(rc_missing, 2)

        sym = self.tmp / "link.json"
        sym.symlink_to(self.exp_path)
        rc_sym, _, _ = _run_cli(
            [
                "inventory-audit",
                "--config",
                str(self.cfg_path),
                "--exporters-registry",
                str(sym),
            ]
        )
        self.assertEqual(rc_sym, 2)

    def test_symlink_and_missing_staging_dir_rejected(self):
        real_dir = self.tmp / "real_staging"
        real_dir.mkdir()
        (real_dir / "safe.json").write_text(json.dumps([{"targets": ["192.0.2.10:9100"]}]), encoding="utf-8")
        sym_dir = self.tmp / "sym_staging"
        sym_dir.symlink_to(real_dir)

        rc_sym, _, err_sym = _run_cli(
            ["inventory-audit", "--config", str(self.cfg_path), "--staging-dir", str(sym_dir)]
        )
        self.assertEqual(rc_sym, 2)
        self.assertIn("symlink", err_sym.lower())

        rc_missing, _, err_missing = _run_cli(
            ["inventory-audit", "--config", str(self.cfg_path), "--staging-dir", str(self.tmp / "no_such_dir")]
        )
        self.assertEqual(rc_missing, 2)
        self.assertIn("not found", err_missing.lower())

        rc_valid, out_valid, _ = _run_cli(
            ["inventory-audit", "--config", str(self.cfg_path), "--staging-dir", str(real_dir), "--format", "json"]
        )
        self.assertEqual(rc_valid, 0)
        self.assertEqual(json.loads(out_valid)["staging_safety_status"], "PASS")

    def test_duplicate_host_ids_rejected(self):
        dup_yaml = VALID_CONFIG_YAML + """
  - host_id: "pve-syn-01"
    hostname: "pve-syn-02.example.test"
    address: "192.0.2.12"
    port: 8006
    node_name: "pve-syn-02"
    expected_version: "9.1.0"
    api_user: "monitoring@pve"
    token_name: "${PVE_SYN_02_TOKEN_NAME}"
    token_value: "${PVE_SYN_02_TOKEN_VALUE}"
    exporter_module: "pve_syn_02"
    tls_verify: true
    enabled: true
"""
        dup_cfg = self.tmp / "dup-hosts.yaml"
        dup_cfg.write_text(dup_yaml, encoding="utf-8")
        rc, _, err = _run_cli(["inventory-audit", "--config", str(dup_cfg)])
        self.assertEqual(rc, 2)
        self.assertIn("duplicate host_id", err.lower())

    def test_malformed_inventory_json_and_config_yaml_exit_2(self):
        bad_json = self.tmp / "malformed.json"
        bad_json.write_text("{not valid json", encoding="utf-8")
        rc_json, _, _ = _run_cli(
            ["inventory-audit", "--config", str(self.cfg_path), "--inventory-json", str(bad_json)]
        )
        self.assertEqual(rc_json, 2)

        bad_yaml = self.tmp / "malformed.yaml"
        bad_yaml.write_text("proxmox_hosts: [\n  broken", encoding="utf-8")
        rc_yaml, _, _ = _run_cli(["inventory-audit", "--config", str(bad_yaml)])
        self.assertEqual(rc_yaml, 2)

    def test_deterministic_json_output(self):
        args = [
            "inventory-audit",
            "--config",
            str(self.cfg_path),
            "--inventory-json",
            str(self.inv_path),
            "--exporters-registry",
            str(self.exp_path),
            "--format",
            "json",
        ]
        rc1, out1, _ = _run_cli(args)
        rc2, out2, _ = _run_cli(args)
        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)
        self.assertEqual(out1, out2)

    def test_repo_example_inventory_audit_reports_unmapped_host_mismatch(self):
        rc, out, _ = _run_cli(
            [
                "inventory-audit",
                "--config",
                "config/hosts.example.yaml",
                "--inventory-json",
                "inventory/inventory.example.json",
                "--exporters-registry",
                "exporters/registry.example.json",
                "--staging-dir",
                "staging",
                "--check-assets",
                "--format",
                "json",
            ]
        )
        self.assertEqual(rc, 1)
        payload = json.loads(out)
        self.assertEqual(payload["overall_status"], "FAIL")
        self.assertEqual(payload["staging_safety_status"], "PASS")
        self.assertEqual(payload["guest_summary"]["unmapped_host_count"], 1)


if __name__ == "__main__":
    unittest.main()
