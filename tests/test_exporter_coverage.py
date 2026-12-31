"""Offline unit and CLI tests for Stage 5 exporter coverage and gap analysis."""

from __future__ import annotations

import contextlib
import io
import json
import socket
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from proxmox_mon.cli import main as cli_main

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
                    "name": "syn-other",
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
        },
        {
            "pve_host_id": "pve-syn-02",
            "hostname": "pve-syn-02.example.test",
            "address": "192.0.2.12",
            "pve_version": None,
            "reachable": False,
            "nodes": [],
            "guests": [],
        },
    ]
}

REGISTRY_JSON = {
    "schema_version": 1,
    "exporters": {
        "syn-vm-101": {
            "target_id": "syn-vm-101",
            "exporter": "node_exporter",
            "os_family": "linux",
            "architecture": "amd64",
            "installed_version": "1.8.0",
            "previous_version": None,
            "port": 9100,
            "service_name": "node_exporter.service",
            "install_dir": "/opt/monitoring/exporters/node_exporter",
            "ownership_status": "managed",
        }
    },
}

LINUX_METRICS = """
node_cpu_seconds_total{cpu="0",mode="idle"} 123.0
node_memory_MemAvailable_bytes 4294967296
node_memory_MemTotal_bytes 8589934592
node_filesystem_avail_bytes{fstype="ext4",mountpoint="/"} 10737418240
node_filesystem_size_bytes{fstype="ext4",mountpoint="/"} 21474836480
node_disk_read_bytes_total{device="sda"} 100
node_disk_written_bytes_total{device="sda"} 200
node_network_receive_bytes_total{device="eth0"} 300
node_network_transmit_bytes_total{device="eth0"} 400
node_boot_time_seconds 1700000000
"""


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        rc = cli_main(argv)
    return rc, stdout.getvalue(), stderr.getvalue()


class TestExporterCoverage(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.inv_path = self.tmp / "inv.json"
        self.inv_path.write_text(json.dumps(INVENTORY_JSON), encoding="utf-8")
        self.reg_path = self.tmp / "reg.json"
        self.reg_path.write_text(json.dumps(REGISTRY_JSON), encoding="utf-8")
        self.prom_path = self.tmp / "node.prom"
        self.prom_path.write_text(LINUX_METRICS, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_full_coverage_report_zero_network_and_deterministic_json(self):
        with (
            patch.object(requests.Session, "get", side_effect=AssertionError("network forbidden")),
            patch.object(socket, "create_connection", side_effect=AssertionError("socket forbidden")),
        ):
            rc1, out1, _ = _run_cli(
                [
                    "exporter-coverage",
                    "--inventory-json",
                    str(self.inv_path),
                    "--exporters-registry",
                    str(self.reg_path),
                    "--metric-fixture",
                    f"pve-syn-01:node_exporter={self.prom_path}",
                    "--format",
                    "json",
                ]
            )
            rc2, out2, _ = _run_cli(
                [
                    "exporter-coverage",
                    "--inventory-json",
                    str(self.inv_path),
                    "--exporters-registry",
                    str(self.reg_path),
                    "--metric-fixture",
                    f"pve-syn-01:node_exporter={self.prom_path}",
                    "--format",
                    "json",
                ]
            )
        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)
        self.assertEqual(out1, out2)

        payload = json.loads(out1)
        self.assertEqual(payload["overall_status"], "WARN")
        self.assertEqual(payload["metrics_status"], "PASS")
        s = payload["summary"]
        self.assertEqual(s["total_proxmox_hosts"], 2)
        self.assertEqual(s["unverified_hosts"], 1)
        self.assertEqual(s["total_qemu_guests"], 3)
        self.assertEqual(s["linux_guests"], 1)
        self.assertEqual(s["windows_guests"], 1)
        self.assertEqual(s["other_unverified_guests"], 1)
        self.assertEqual(s["lxc_containers"], 1)
        self.assertEqual(s["assigned_exporters"], 1)
        self.assertEqual(s["unsupported_versions"], 1)

    def test_duplicate_targets_and_missing_metrics_fail(self):
        dup_inv = json.loads(json.dumps(INVENTORY_JSON))
        dup_inv["hosts"][0]["guests"][1]["guest_ip"] = "198.51.100.11"
        dup_inv["hosts"][0]["guests"][1]["os_family"] = "linux"
        dup_path = self.tmp / "dup.json"
        dup_path.write_text(json.dumps(dup_inv), encoding="utf-8")

        bad_prom = self.tmp / "bad.prom"
        bad_prom.write_text("node_boot_time_seconds 1\n", encoding="utf-8")

        rc, out, _ = _run_cli(
            [
                "exporter-coverage",
                "--inventory-json",
                str(dup_path),
                "--metric-fixture",
                f"pve-syn-01:node_exporter={bad_prom}",
                "--format",
                "json",
            ]
        )
        self.assertEqual(rc, 1)
        payload = json.loads(out)
        self.assertEqual(payload["overall_status"], "FAIL")
        self.assertEqual(payload["summary"]["duplicate_targets"], 1)
        self.assertEqual(payload["summary"]["missing_metrics_failures"], 1)

    def test_incomplete_inputs_warn_and_strict_fails_plus_private_output(self):
        out_file = self.tmp / "coverage.txt"
        rc_normal, out_text, _ = _run_cli(
            ["exporter-coverage", "--format", "text", "--output", str(out_file)]
        )
        self.assertEqual(rc_normal, 0)
        self.assertIn("Overall Status: WARN", out_text)
        self.assertIn("Inventory: NOT_PROVIDED", out_text)
        self.assertIn("Registry: NOT_PROVIDED", out_text)
        self.assertIn("Metrics: NOT_PROVIDED", out_text)
        self.assertEqual(stat.S_IMODE(out_file.stat().st_mode), 0o600)

        rc_strict, _, _ = _run_cli(["exporter-coverage", "--strict"])
        self.assertEqual(rc_strict, 1)

    def test_duplicate_metric_fixtures_and_symlink_fixture_exit_2(self):
        rc_dup, _, err_dup = _run_cli(
            [
                "exporter-coverage",
                "--metric-fixture",
                f"pve-syn-01:pve-exporter={self.prom_path}",
                "--metric-fixture",
                f"pve-syn-01:pve_exporter={self.prom_path}",
            ]
        )
        self.assertEqual(rc_dup, 2)
        self.assertIn("duplicate", err_dup.lower())

        sym_prom = self.tmp / "sym.prom"
        sym_prom.symlink_to(self.prom_path)
        rc_sym, _, _ = _run_cli(
            [
                "exporter-coverage",
                "--metric-fixture",
                f"pve-syn-01:node_exporter={sym_prom}",
            ]
        )
        self.assertEqual(rc_sym, 2)

    def test_unsupported_exporter_version_and_comment_redaction(self):
        from proxmox_mon.exporter_coverage import run_exporter_coverage_report

        sentinel = "synthetic-comment-never-echo-555"
        secret_prom = self.tmp / "secret.prom"
        secret_prom.write_text(f"# {sentinel}\n{LINUX_METRICS}", encoding="utf-8")

        rep = run_exporter_coverage_report(
            metric_fixture_specs=[f"pve-syn-01:node_exporter={secret_prom}"],
            exporter_versions={"node_exporter": "1.8.0"},
        )
        self.assertEqual(rep.overall_status, "FAIL")
        self.assertEqual(rep.metrics_status, "FAIL")
        self.assertEqual(rep.summary.missing_metrics_failures, 1)
        self.assertNotIn(sentinel, json.dumps(rep.to_dict(), sort_keys=True))

    def test_malformed_inputs_and_symlinks_exit_2(self):
        bad_json = self.tmp / "bad.json"
        bad_json.write_text("{invalid", encoding="utf-8")
        rc_inv, _, _ = _run_cli(["exporter-coverage", "--inventory-json", str(bad_json)])
        self.assertEqual(rc_inv, 2)

        rc_reg, _, _ = _run_cli(["exporter-coverage", "--exporters-registry", str(bad_json)])
        self.assertEqual(rc_reg, 2)

        sym_out = self.tmp / "sym.json"
        sym_out.symlink_to(self.inv_path)
        rc_sym, _, _ = _run_cli(["exporter-coverage", "--output", str(sym_out)])
        self.assertEqual(rc_sym, 2)


if __name__ == "__main__":
    unittest.main()
