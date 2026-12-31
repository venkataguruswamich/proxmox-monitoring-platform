"""Unit and CLI integration tests for Stage 2 unified offline readiness workflow."""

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
from proxmox_mon.unified_readiness import (
    UnifiedReadinessError,
    parse_exporter_version_spec,
    parse_metric_fixture_spec,
    run_unified_readiness,
)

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

INVALID_HOST_CONFIG_YAML = """
monitoring:
  host_ip: "192.0.2.10"
  prometheus_url: "http://192.0.2.10:9090"
  grafana_url: "http://192.0.2.10:3000"
proxmox_hosts:
  - host_id: "pve-bad-01"
    hostname: "pve-bad-01.example.test"
    address: "192.0.2.11"
    port: 8006
    node_name: "pve-bad-01"
    expected_version: "invalid-ver"
    api_user: "monitoring@pve"
    token_name: "${PVE_BAD_TOKEN_NAME}"
    token_value: "${PVE_BAD_TOKEN_VALUE}"
    exporter_module: "pve_bad_01"
    tls_verify: true
    enabled: true
"""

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
node_load1 0.1
node_uname_info{nodename="syn-linux"} 1
"""

PVE_METRICS = """
pve_up{host_id="pve-syn-01",id="node/pve-syn-01"} 1
pve_cpu_usage_ratio{host_id="pve-syn-01",id="node/pve-syn-01"} 0.2
pve_cpu_usage_limit{host_id="pve-syn-01",id="node/pve-syn-01"} 8
pve_memory_usage_bytes{host_id="pve-syn-01",id="node/pve-syn-01"} 4294967296
pve_memory_size_bytes{host_id="pve-syn-01",id="node/pve-syn-01"} 17179869184
pve_disk_usage_bytes{host_id="pve-syn-01",id="storage/pve-syn-01/local"} 1000
pve_disk_size_bytes{host_id="pve-syn-01",id="storage/pve-syn-01/local"} 10000
"""

DISCOVERY_JSON = {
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
                    "name": "syn-linux",
                    "guest_type": "qemu",
                    "status": "running",
                    "os_family": "linux",
                    "guest_ip": "198.51.100.11",
                }
            ],
        }
    ]
}


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        rc = cli_main(argv)
    return rc, stdout.getvalue(), stderr.getvalue()


class TestUnifiedReadinessCLI(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.cfg_path = self.tmp / "hosts.yaml"
        self.cfg_path.write_text(VALID_CONFIG_YAML, encoding="utf-8")
        self.linux_prom = self.tmp / "node.prom"
        self.linux_prom.write_text(LINUX_METRICS, encoding="utf-8")
        self.pve_prom = self.tmp / "pve.prom"
        self.pve_prom.write_text(PVE_METRICS, encoding="utf-8")
        self.disc_path = self.tmp / "discovery.json"
        self.disc_path.write_text(json.dumps(DISCOVERY_JSON), encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_full_offline_pass_json_and_text_with_zero_network(self):
        with (
            patch.dict(
                os.environ,
                {
                    "PVE_SYN_01_TOKEN_NAME": "synthetic-pass-token-id",
                    "PVE_SYN_01_TOKEN_VALUE": "synthetic-pass-token-secret-000",
                },
                clear=False,
            ),
            patch.object(requests.Session, "get", side_effect=AssertionError("network forbidden")),
            patch.object(socket, "create_connection", side_effect=AssertionError("socket forbidden")),
        ):
            rc_json, out_json, _ = _run_cli(
                [
                    "readiness",
                    "--config",
                    str(self.cfg_path),
                    "--mode",
                    "offline",
                    "--discovery-json",
                    str(self.disc_path),
                    "--metric-fixture",
                    f"pve-syn-01:node_exporter={self.linux_prom}",
                    "--metric-fixture",
                    f"pve-syn-01:pve-exporter={self.pve_prom}",
                    "--exporter-version",
                    "node_exporter=1.10.2",
                    "--format",
                    "json",
                ]
            )
            rc_text, out_text, _ = _run_cli(
                [
                    "--config",
                    str(self.cfg_path),
                    "readiness",
                    "--discovery-json",
                    str(self.disc_path),
                    "--metric-fixture",
                    f"pve-syn-01:node_exporter={self.linux_prom}",
                    "--metric-fixture",
                    f"pve-syn-01:pve-exporter={self.pve_prom}",
                    "--exporter-version",
                    "node_exporter=1.10.2",
                    "--format",
                    "text",
                ]
            )

        self.assertEqual(rc_json, 0)
        self.assertEqual(rc_text, 0)
        payload = json.loads(out_json)
        self.assertEqual(payload["overall_status"], "PASS")
        self.assertTrue(payload["passed"])
        self.assertEqual(payload["metrics_status"], "PASS")
        self.assertEqual(payload["staging_status"], "PASS")
        self.assertIn("Overall Status: PASS", out_text)
        self.assertIn("Metrics Validation: PASS", out_text)
        self.assertIn("Staging Validation: PASS", out_text)

    def test_deterministic_json_output(self):
        args = [
            "readiness",
            "--config",
            str(self.cfg_path),
            "--discovery-json",
            str(self.disc_path),
            "--metric-fixture",
            f"pve-syn-01:pve-exporter={self.pve_prom}",
            "--metric-fixture",
            f"pve-syn-01:node_exporter={self.linux_prom}",
            "--format",
            "json",
        ]
        args_rev = [
            "readiness",
            "--config",
            str(self.cfg_path),
            "--discovery-json",
            str(self.disc_path),
            "--metric-fixture",
            f"pve-syn-01:node_exporter={self.linux_prom}",
            "--metric-fixture",
            f"pve-syn-01:pve-exporter={self.pve_prom}",
            "--format",
            "json",
        ]
        rc1, out1, _ = _run_cli(args)
        rc2, out2, _ = _run_cli(args_rev)
        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)
        self.assertEqual(out1, out2)

    def test_missing_metric_fixtures_not_treated_as_pass_and_strict_fails(self):
        rc_default, out_json, _ = _run_cli(
            ["readiness", "--config", str(self.cfg_path), "--format", "json"]
        )
        self.assertEqual(rc_default, 0)
        payload = json.loads(out_json)
        self.assertEqual(payload["overall_status"], "WARN")
        self.assertEqual(payload["metrics_status"], "NOT_PROVIDED")
        self.assertEqual(payload["staging_status"], "SKIPPED")
        self.assertTrue(
            any(f["check"] == "readiness.metrics.missing" for f in payload["findings"])
        )

        rc_strict, out_strict, _ = _run_cli(
            ["readiness", "--config", str(self.cfg_path), "--strict", "--format", "json"]
        )
        self.assertEqual(rc_strict, 1)
        self.assertFalse(json.loads(out_strict)["passed"])

    def test_missing_config_and_invalid_mode_exit_2(self):
        rc_missing, _, err_missing = _run_cli(
            ["readiness", "--config", str(self.tmp / "does-not-exist.yaml")]
        )
        self.assertEqual(rc_missing, 2)
        self.assertIn("not found", err_missing.lower())

        with self.assertRaises(SystemExit) as ctx:
            _run_cli(["readiness", "--config", str(self.cfg_path), "--mode", "live"])
        self.assertEqual(ctx.exception.code, 2)

        with self.assertRaises(UnifiedReadinessError):
            run_unified_readiness(self.cfg_path, mode="live")

    def test_host_readiness_failure_exits_1(self):
        bad_cfg = self.tmp / "bad-hosts.yaml"
        bad_cfg.write_text(INVALID_HOST_CONFIG_YAML, encoding="utf-8")
        rc, out, _ = _run_cli(["readiness", "--config", str(bad_cfg), "--format", "json"])
        self.assertEqual(rc, 1)
        payload = json.loads(out)
        self.assertEqual(payload["overall_status"], "FAIL")
        self.assertFalse(payload["passed"])
        self.assertGreater(payload["summary"]["hosts_failed"], 0)

    def test_metric_compatibility_failure_exits_1(self):
        bad_prom = self.tmp / "bad.prom"
        bad_prom.write_text("node_boot_time_seconds 1\n", encoding="utf-8")
        rc, out, _ = _run_cli(
            [
                "readiness",
                "--config",
                str(self.cfg_path),
                "--discovery-json",
                str(self.disc_path),
                "--metric-fixture",
                f"pve-syn-01:node_exporter={bad_prom}",
                "--format",
                "json",
            ]
        )
        self.assertEqual(rc, 1)
        payload = json.loads(out)
        self.assertEqual(payload["metrics_status"], "FAIL")
        self.assertEqual(payload["staging_status"], "FAIL")
        self.assertEqual(payload["overall_status"], "FAIL")

    def test_staging_safety_failure_blocks_forbidden_production_ip(self):
        prod_ip = ".".join(("192", "168", "10", "4"))
        prod_cfg = self.tmp / "prod-guard.yaml"
        prod_cfg.write_text(VALID_CONFIG_YAML.replace("192.0.2.11", prod_ip), encoding="utf-8")
        prod_disc = self.tmp / "prod-disc.json"
        disc_obj = json.loads(json.dumps(DISCOVERY_JSON))
        disc_obj["hosts"][0]["address"] = prod_ip
        prod_disc.write_text(json.dumps(disc_obj), encoding="utf-8")

        rc, out, _ = _run_cli(
            [
                "readiness",
                "--config",
                str(prod_cfg),
                "--discovery-json",
                str(prod_disc),
                "--format",
                "json",
            ]
        )
        self.assertEqual(rc, 1)
        payload = json.loads(out)
        self.assertEqual(payload["staging_status"], "FAIL")
        self.assertFalse(payload["staging_summary"]["staging_safe"])
        self.assertFalse(payload["staging_summary"]["all_approved"])

    def test_secret_redaction_in_json_text_and_logs(self):
        secret_val = "synthetic-stage2-secret-value-never-leak-777"
        secret_name = "synthetic-stage2-token-id-777"
        with patch.dict(
            os.environ,
            {
                "PVE_SYN_01_TOKEN_NAME": secret_name,
                "PVE_SYN_01_TOKEN_VALUE": secret_val,
            },
            clear=False,
        ):
            rc_j, out_j, err_j = _run_cli(
                ["readiness", "--config", str(self.cfg_path), "--format", "json"]
            )
            rc_t, out_t, err_t = _run_cli(
                ["readiness", "--config", str(self.cfg_path), "--format", "text"]
            )
        self.assertEqual(rc_j, 0)
        self.assertEqual(rc_t, 0)
        for blob in (out_j, err_j, out_t, err_t):
            self.assertNotIn(secret_val, blob)
            self.assertNotIn(secret_name, blob)

    def test_output_file_written_with_private_permissions(self):
        out_file = self.tmp / "report.json"
        rc, _, _ = _run_cli(
            [
                "readiness",
                "--config",
                str(self.cfg_path),
                "--format",
                "json",
                "--output",
                str(out_file),
            ]
        )
        self.assertEqual(rc, 0)
        self.assertTrue(out_file.is_file())
        mode = stat.S_IMODE(out_file.stat().st_mode)
        self.assertEqual(mode, 0o600)
        data = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual(data["mode"], "offline")

    def test_invalid_specs_and_symlink_rejection(self):
        with self.assertRaises(UnifiedReadinessError):
            parse_metric_fixture_spec("missing-equals")
        with self.assertRaises(UnifiedReadinessError):
            parse_metric_fixture_spec("no-colon=file.prom")
        with self.assertRaises(UnifiedReadinessError):
            parse_exporter_version_spec("bad-version-spec")

        link_path = self.tmp / "link.prom"
        link_path.symlink_to(self.linux_prom)
        rc, _, _ = _run_cli(
            [
                "readiness",
                "--config",
                str(self.cfg_path),
                "--metric-fixture",
                f"pve-syn-01:node_exporter={link_path}",
            ]
        )
        self.assertEqual(rc, 2)

    def test_discovery_without_metric_fixtures_marks_staging_incomplete_not_approved(self):
        with patch.dict(
            os.environ,
            {
                "PVE_SYN_01_TOKEN_NAME": "synthetic-inc-token-id",
                "PVE_SYN_01_TOKEN_VALUE": "synthetic-inc-token-secret-000",
            },
            clear=False,
        ):
            rc_normal, out_normal, _ = _run_cli(
                [
                    "readiness",
                    "--config",
                    str(self.cfg_path),
                    "--discovery-json",
                    str(self.disc_path),
                    "--format",
                    "json",
                ]
            )
            rc_strict, out_strict, _ = _run_cli(
                [
                    "readiness",
                    "--config",
                    str(self.cfg_path),
                    "--discovery-json",
                    str(self.disc_path),
                    "--strict",
                    "--format",
                    "json",
                ]
            )
        self.assertEqual(rc_normal, 0)
        payload = json.loads(out_normal)
        self.assertEqual(payload["overall_status"], "WARN")
        self.assertTrue(payload["passed"])
        self.assertEqual(payload["metrics_status"], "NOT_PROVIDED")
        self.assertEqual(payload["staging_status"], "INCOMPLETE")
        self.assertTrue(payload["staging_summary"]["staging_safe"])
        self.assertFalse(payload["staging_summary"]["all_approved"])
        self.assertTrue(
            any(f["check"] == "readiness.staging.incomplete" for f in payload["findings"])
        )

        self.assertEqual(rc_strict, 1)
        strict_payload = json.loads(out_strict)
        self.assertFalse(strict_payload["passed"])
        self.assertEqual(strict_payload["staging_status"], "INCOMPLETE")
        self.assertFalse(strict_payload["staging_summary"]["all_approved"])

    def test_duplicate_normalized_metric_fixture_keys_rejected(self):
        rc, _, err = _run_cli(
            [
                "readiness",
                "--config",
                str(self.cfg_path),
                "--metric-fixture",
                f"pve-syn-01:pve-exporter={self.pve_prom}",
                "--metric-fixture",
                f"pve-syn-01:pve_exporter={self.pve_prom}",
            ]
        )
        self.assertEqual(rc, 2)
        self.assertIn("duplicate", err.lower())

    def test_example_config_offline_execution(self):
        rc, out, _ = _run_cli(
            ["readiness", "--config", "config/hosts.example.yaml", "--mode", "offline", "--format", "json"]
        )
        # hosts.example.yaml contains intentional unverified placeholder hostnames/duplicate node names.
        self.assertEqual(rc, 1)
        payload = json.loads(out)
        self.assertEqual(payload["mode"], "offline")
        self.assertEqual(payload["overall_status"], "FAIL")
        self.assertFalse(payload["passed"])
        self.assertEqual(payload["metrics_status"], "NOT_PROVIDED")
        self.assertEqual(payload["staging_status"], "SKIPPED")
        self.assertEqual(payload["summary"]["hosts_total"], 3)
        self.assertEqual(payload["summary"]["hosts_failed"], 2)


if __name__ == "__main__":
    unittest.main()
