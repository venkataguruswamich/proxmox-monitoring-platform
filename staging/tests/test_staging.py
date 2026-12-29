"""Automated isolated local staging tests (real localhost HTTP mock exporters)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "staging" / "mock_exporters"))
sys.path.insert(0, str(REPO_ROOT / "staging" / "scripts"))

from check_staging_safety import scan_staging_dir  # noqa: E402
from proxmox_mon.alert_rules import validate_rules_document  # noqa: E402
from proxmox_mon.dashboard_generator import generate_dashboards  # noqa: E402
from proxmox_mon.fs_utils import create_backup, rollback_file  # noqa: E402
from proxmox_mon.target_sync import TargetSyncError, validate_file_sd_payload  # noqa: E402
from server import MockExporterServer  # noqa: E402


def _http_get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=3.0) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, ""


class TestLocalStaging(unittest.TestCase):
    def test_no_production_ips_in_staging(self):
        self.assertEqual(scan_staging_dir(REPO_ROOT / "staging"), [])

    def test_staging_safety_guard_catches_production_ip(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "targets.json"
            bad.write_text('[{"targets":["192.168.10.23:9090"]}]', encoding="utf-8")
            violations = scan_staging_dir(tmp)
            self.assertEqual(len(violations), 1)
            self.assertIn("192.168.10.23", violations[0])

    def test_staging_file_sd_and_alert_rules_valid(self):
        for fp in sorted((REPO_ROOT / "staging" / "prometheus" / "file_sd").glob("*.json")):
            data = json.loads(fp.read_text(encoding="utf-8"))
            validate_file_sd_payload(data, fp.name)
            for group in data:
                for t in group["targets"]:
                    self.assertTrue(
                        t.startswith("mock-exporters:") or t.startswith("127.0.0.1:"),
                        f"Non-isolated staging target {t}",
                    )

        for rp in sorted((REPO_ROOT / "staging" / "prometheus" / "alerts").glob("*.yml")):
            doc = yaml.safe_load(rp.read_text(encoding="utf-8"))
            validate_rules_document(doc, rp.name)

        # Invalid target file rejected
        with self.assertRaises(TargetSyncError):
            validate_file_sd_payload({"invalid": True}, "bad.json")

    def test_normal_failure_and_recovery_scenarios_over_localhost_http(self):
        linux_srv = MockExporterServer("linux").start()
        win_srv = MockExporterServer("windows").start()
        pve_srv = MockExporterServer("proxmox").start()
        try:
            # Normal operation
            st_l, body_l = _http_get(f"http://127.0.0.1:{linux_srv.port}/metrics")
            st_w, body_w = _http_get(f"http://127.0.0.1:{win_srv.port}/metrics")
            st_p, body_p = _http_get(f"http://127.0.0.1:{pve_srv.port}/pve")
            self.assertEqual((st_l, st_w, st_p), (200, 200, 200))
            self.assertIn("node_cpu_seconds_total", body_l)
            self.assertIn("windows_cpu_time_total", body_w)
            self.assertIn('pve_up{id="node/STAGING-PVE-1",host_id="staging-pve-1"} 1', body_p)

            # High CPU / High Memory / Low Disk conditions
            linux_srv.mode = "high_cpu"
            _, body = _http_get(f"http://127.0.0.1:{linux_srv.port}/metrics")
            self.assertIn("50.0", body)

            linux_srv.mode = "high_mem"
            _, body = _http_get(f"http://127.0.0.1:{linux_srv.port}/metrics")
            self.assertIn("500000000", body)

            win_srv.mode = "low_disk"
            _, body = _http_get(f"http://127.0.0.1:{win_srv.port}/metrics")
            self.assertIn("5000000000", body)

            # Missing metric scenario
            linux_srv.mode = "missing_metric"
            _, body = _http_get(f"http://127.0.0.1:{linux_srv.port}/metrics")
            self.assertNotIn("node_cpu_seconds_total", body)

            # Unavailable exporter failure scenario
            for srv in (linux_srv, win_srv, pve_srv):
                srv.mode = "unavailable"
            self.assertEqual(_http_get(f"http://127.0.0.1:{linux_srv.port}/metrics")[0], 503)
            self.assertEqual(_http_get(f"http://127.0.0.1:{win_srv.port}/metrics")[0], 503)
            self.assertEqual(_http_get(f"http://127.0.0.1:{pve_srv.port}/pve")[0], 503)

            # Recovery scenario
            for srv in (linux_srv, win_srv, pve_srv):
                srv.mode = "normal"
            self.assertEqual(_http_get(f"http://127.0.0.1:{linux_srv.port}/metrics")[0], 200)
            self.assertEqual(_http_get(f"http://127.0.0.1:{win_srv.port}/metrics")[0], 200)
            self.assertEqual(_http_get(f"http://127.0.0.1:{pve_srv.port}/pve")[0], 200)
        finally:
            linux_srv.stop()
            win_srv.stop()
            pve_srv.stop()

    def test_staging_backup_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "linux.json"
            bak_dir = root / "backups"
            original = (REPO_ROOT / "staging" / "prometheus" / "file_sd" / "linux.json").read_text(encoding="utf-8")
            cfg.write_text(original, encoding="utf-8")

            bak = create_backup(cfg, bak_dir, label="staging-pre-edit")
            cfg.write_text("[]\n", encoding="utf-8")
            rollback_file(bak, cfg)
            self.assertEqual(cfg.read_text(encoding="utf-8"), original)

    def test_staging_dashboards_match_datasource_uid(self):
        ds_yaml = yaml.safe_load(
            (REPO_ROOT / "staging" / "grafana" / "provisioning" / "datasources" / "prometheus.yaml").read_text(encoding="utf-8")
        )
        ds_uid = ds_yaml["datasources"][0]["uid"]
        dashboards = generate_dashboards(datasource_uid=ds_uid)
        self.assertEqual(len(dashboards), 4)

    def test_docker_compose_preflight_security_and_mounts(self):
        compose_path = REPO_ROOT / "staging" / "docker-compose.yml"
        compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
        services = compose["services"]

        self.assertNotIn("ports", services["mock-exporters"])
        self.assertNotIn("docker.sock", compose_path.read_text(encoding="utf-8"))

        for name, svc in services.items():
            img = svc["image"]
            self.assertNotIn(":latest", img, f"{name} must not use floating :latest tag")
            self.assertNotEqual(svc.get("network_mode"), "host", f"{name} must not use host network")
            self.assertFalse(svc.get("privileged", False), f"{name} must not be privileged")
            self.assertIn("no-new-privileges:true", svc.get("security_opt", []))
            self.assertIn("healthcheck", svc, f"{name} missing healthcheck")
            for p in svc.get("ports", []):
                self.assertTrue(str(p).startswith("127.0.0.1:"), f"{name} port {p!r} must bind to 127.0.0.1")
            for vol in svc.get("volumes", []):
                src = str(vol).split(":", 1)[0]
                if src.startswith("./") or src.startswith("../"):
                    resolved = (compose_path.parent / src).resolve()
                    self.assertTrue(resolved.exists(), f"{name} bind mount missing: {resolved}")


if __name__ == "__main__":
    unittest.main()
