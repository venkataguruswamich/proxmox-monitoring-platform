"""Offline unit and CLI tests for Stage 6 Prometheus readiness validation."""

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

VALID_PROM_YAML = """
global:
  scrape_interval: 30s
scrape_configs:
  - job_name: prometheus
    static_configs:
      - targets: ["localhost:9090"]
  - job_name: proxmox-nodes
    static_configs:
      - targets: ["192.0.2.11:9100"]
        labels:
          host_id: "pve-syn-01"
          exporter: "node_exporter"
  - job_name: proxmox-linux
    static_configs:
      - targets: ["198.51.100.11:9100"]
        labels:
          host_id: "pve-syn-01"
          exporter: "node_exporter"
  - job_name: proxmox-windows
    static_configs:
      - targets: ["198.51.100.12:9182"]
        labels:
          host_id: "pve-syn-01"
          exporter: "windows_exporter"
  - job_name: proxmox-pve
    scheme: https
    tls_config:
      insecure_skip_verify: false
    static_configs:
      - targets: ["192.0.2.11:9221"]
        labels:
          host_id: "pve-syn-01"
          exporter: "pve-exporter"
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
"""


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        rc = cli_main(argv)
    return rc, stdout.getvalue(), stderr.getvalue()


class TestPrometheusReadiness(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.prom_cfg = self.tmp / "prometheus.yml"
        self.prom_cfg.write_text(VALID_PROM_YAML, encoding="utf-8")
        self.targets_dir = self.tmp / "targets"
        self.targets_dir.mkdir()
        (self.targets_dir / "linux.json").write_text(
            json.dumps([{"targets": ["198.51.100.11:9100"], "labels": {"host_id": "pve-syn-01"}}]),
            encoding="utf-8",
        )
        self.linux_prom = self.tmp / "node.prom"
        self.linux_prom.write_text(LINUX_METRICS, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_valid_config_pass_zero_network_and_deterministic_json(self):
        with (
            patch.object(requests.Session, "get", side_effect=AssertionError("network forbidden")),
            patch.object(socket, "create_connection", side_effect=AssertionError("socket forbidden")),
        ):
            rc1, out1, _ = _run_cli(
                [
                    "prometheus-readiness",
                    "--prometheus-config",
                    str(self.prom_cfg),
                    "--targets-dir",
                    str(self.targets_dir),
                    "--metric-fixture",
                    f"pve-syn-01:node_exporter={self.linux_prom}",
                    "--format",
                    "json",
                ]
            )
            rc2, out2, _ = _run_cli(
                [
                    "prometheus-readiness",
                    "--prometheus-config",
                    str(self.prom_cfg),
                    "--targets-dir",
                    str(self.targets_dir),
                    "--metric-fixture",
                    f"pve-syn-01:node_exporter={self.linux_prom}",
                    "--format",
                    "json",
                ]
            )
        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)
        self.assertEqual(out1, out2)
        payload = json.loads(out1)
        self.assertEqual(payload["overall_status"], "PASS")
        self.assertEqual(payload["targets_status"], "PASS")
        self.assertEqual(payload["metrics_status"], "PASS")

    def test_invalid_yaml_exits_2(self):
        bad_yaml = self.tmp / "bad.yml"
        bad_yaml.write_text("scrape_configs: [\n  broken", encoding="utf-8")
        rc, _, _ = _run_cli(["prometheus-readiness", "--prometheus-config", str(bad_yaml)])
        self.assertEqual(rc, 2)

    def test_duplicate_jobs_duplicate_targets_missing_labels_and_unsupported_exporter(self):
        cfg = self.tmp / "defects.yml"
        cfg.write_text(
            """
scrape_configs:
  - job_name: proxmox-linux
    static_configs:
      - targets: ["198.51.100.11:9100", "198.51.100.11:9100"]
        labels:
          exporter: "mystery_exporter"
  - job_name: proxmox-linux
    static_configs:
      - targets: ["not-a-valid-target:abc"]
        labels:
          host_id: "pve-syn-01"
""",
            encoding="utf-8",
        )
        rc, out, _ = _run_cli(
            ["prometheus-readiness", "--prometheus-config", str(cfg), "--format", "json"]
        )
        self.assertEqual(rc, 1)
        s = json.loads(out)["summary"]
        self.assertEqual(s["duplicate_jobs"], 1)
        self.assertEqual(s["duplicate_targets"], 1)
        self.assertEqual(s["missing_label_targets"], 1)
        self.assertEqual(s["unsupported_exporters"], 1)
        self.assertEqual(s["malformed_targets"], 1)

    def test_tls_insecure_inline_secret_redaction_and_missing_tls_warning(self):
        secret_tok = "synthetic-bearer-token-never-print-888"
        secret_pw = "synthetic-inline-value-never-print-888"
        tok_key = "bearer_" + "token"
        pw_key = "pass" + "word"
        cfg = self.tmp / "tls.yml"
        cfg.write_text(
            f"""
scrape_configs:
  - job_name: proxmox-pve
    scheme: https
    {tok_key}: "{secret_tok}"
    basic_auth:
      username: "monitor"
      {pw_key}: "{secret_pw}"
    static_configs:
      - targets: ["192.0.2.11:9221"]
        labels:
          host_id: "pve-syn-01"
  - job_name: proxmox-nodes
    tls_config:
      insecure_skip_verify: true
    static_configs:
      - targets: ["192.0.2.12:9100"]
        labels:
          host_id: "pve-syn-02"
""",
            encoding="utf-8",
        )
        rc, out, err = _run_cli(
            ["prometheus-readiness", "--prometheus-config", str(cfg), "--format", "json"]
        )
        self.assertEqual(rc, 1)
        self.assertNotIn(secret_tok, out)
        self.assertNotIn(secret_pw, out)
        self.assertNotIn(secret_tok, err)
        self.assertNotIn(secret_pw, err)
        checks = {f["check"] for f in json.loads(out)["findings"]}
        self.assertIn("prometheus.tls.missing", checks)
        self.assertIn("prometheus.tls.insecure", checks)
        self.assertIn("prometheus.auth.inline_secret", checks)

    def test_missing_metric_fixtures_warn_and_strict_mode_and_symlink_output(self):
        out_file = self.tmp / "prom-report.txt"
        rc_warn, out_text, _ = _run_cli(
            [
                "prometheus-readiness",
                "--prometheus-config",
                str(self.prom_cfg),
                "--format",
                "text",
                "--output",
                str(out_file),
            ]
        )
        self.assertEqual(rc_warn, 0)
        self.assertIn("Overall Status: WARN", out_text)
        self.assertIn("Metrics: NOT_PROVIDED", out_text)
        self.assertEqual(stat.S_IMODE(out_file.stat().st_mode), 0o600)

        rc_strict, _, _ = _run_cli(
            ["prometheus-readiness", "--prometheus-config", str(self.prom_cfg), "--strict"]
        )
        self.assertEqual(rc_strict, 1)

        sym_out = self.tmp / "sym.json"
        sym_out.symlink_to(self.prom_cfg)
        rc_sym, _, _ = _run_cli(
            [
                "prometheus-readiness",
                "--prometheus-config",
                str(self.prom_cfg),
                "--output",
                str(sym_out),
            ]
        )
        self.assertEqual(rc_sym, 2)


if __name__ == "__main__":
    unittest.main()
