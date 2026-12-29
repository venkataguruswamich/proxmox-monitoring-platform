import json
import unittest
from pathlib import Path

import yaml

from proxmox_mon.models import DiscoveredGuest, HostDiscoveryResult
from proxmox_mon.target_generator import MANAGED_TARGET_FILES, generate_targets

REPO_ROOT = Path(__file__).resolve().parents[1]
EXTERNALLY_MANAGED_TARGET_FILES = frozenset({"pve_hosts.json"})


class TestConfigConsistency(unittest.TestCase):
    def test_prometheus_example_files_match_managed_or_documented_external(self):
        allowed = set(MANAGED_TARGET_FILES) | EXTERNALLY_MANAGED_TARGET_FILES
        for rel in ("config/prometheus.yml.example", "prometheus/file_sd.example.yml"):
            doc = yaml.safe_load((REPO_ROOT / rel).read_text(encoding="utf-8"))
            for job in doc["scrape_configs"]:
                for sd in job.get("file_sd_configs", []):
                    for fp in sd.get("files", []):
                        fname = Path(fp).name
                        self.assertIn(fname, allowed, f"Unexpected target file {fname!r} in {rel}")

    def test_canonical_host_id_label_across_targets_alerts_and_dashboards(self):
        # Verify generated target labels emit host_id (not pve_host_id)
        gen = generate_targets(
            [
                HostDiscoveryResult(
                    pve_host_id="exfservps1",
                    hostname="EXFSERVPS1",
                    address="192.0.2.1",
                    reachable=True,
                    guests=(
                        DiscoveredGuest(
                            pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                            vmid=101, name="ubuntu-app", guest_type="qemu", status="running",
                            os_family="linux", guest_ip="192.0.2.101",
                        ),
                    ),
                )
            ]
        )
        labels = gen.linux_targets[0]["labels"]
        self.assertIn("host_id", labels)
        self.assertNotIn("pve_host_id", labels)

        # Ensure dashboards & alert rules do not reference legacy pve_host_id label
        for dash in (REPO_ROOT / "grafana" / "dashboards").glob("*.json"):
            text = dash.read_text(encoding="utf-8")
            self.assertNotIn("pve_host_id", text, f"Legacy pve_host_id found in {dash}")
            doc = json.loads(text)
            self.assertTrue(doc["uid"])

        alert_text = (REPO_ROOT / "config" / "alert_rules.yml.example").read_text(encoding="utf-8")
        self.assertNotIn("pve_host_id", alert_text)
        self.assertNotIn("proxmox-guests-", alert_text)


if __name__ == "__main__":
    unittest.main()
