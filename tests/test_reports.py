import csv
import io
import json
import stat
import tempfile
import unittest
from pathlib import Path

from proxmox_mon.models import DiscoveredGuest, DiscoveredNode, HostDiscoveryResult
from proxmox_mon.reports import render_csv_report, render_json_report, write_report


class TestReports(unittest.TestCase):
    def _sample_results(self):
        return [
            HostDiscoveryResult(
                pve_host_id="exfservps1",
                hostname="EXFSERVPS1",
                address="192.0.2.1",
                pve_version="9.1.0",
                reachable=True,
                nodes=(
                    DiscoveredNode(
                        pve_host_id="exfservps1",
                        pve_host="192.0.2.1",
                        node_name="EXFSERVPS1",
                        status="online",
                        max_cpu=16,
                    ),
                ),
                guests=(
                    DiscoveredGuest(
                        pve_host_id="exfservps1",
                        pve_host="192.0.2.1",
                        node_name="EXFSERVPS1",
                        vmid=101,
                        name="test-vl-linux",
                        guest_type="qemu",
                        status="running",
                        os_family="linux",
                        dashboard_uid="pve-vm-1234567890abcdef",
                        tags=("pilot",),
                    ),
                ),
            ),
            HostDiscoveryResult(
                pve_host_id="pve-host2",
                hostname="VERIFY",
                address="192.0.2.2",
                reachable=False,
                error="Unable to reach Proxmox host pve-host2",
                error_type="ProxmoxUnreachableError",
            ),
        ]

    def test_json_and_csv_reports_are_idempotent_and_secret_free(self):
        results = self._sample_results()
        j1 = render_json_report(results)
        j2 = render_json_report(results)
        self.assertEqual(j1, j2)
        parsed = json.loads(j1)
        self.assertEqual(parsed["summary"]["total_hosts"], 2)
        self.assertEqual(parsed["summary"]["reachable_hosts"], 1)
        self.assertEqual(parsed["summary"]["unreachable_hosts"], 1)
        self.assertEqual(parsed["summary"]["total_qemu_vms"], 1)
        self.assertNotIn("token_value", j1)

        csv_text = render_csv_report(results)
        rows = list(csv.DictReader(io.StringIO(csv_text)))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["name"], "test-vl-linux")
        self.assertEqual(rows[1]["reachable"], "false")

    def test_write_report_uses_restrictive_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "inventory.csv"
            write_report(self._sample_results(), fmt="csv", output_path=out)
            self.assertTrue(out.is_file())
            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)

    def test_csv_formula_injection_sanitized(self):
        results = [
            HostDiscoveryResult(
                pve_host_id="exfservps1",
                hostname="EXFSERVPS1",
                address="192.0.2.1",
                reachable=True,
                guests=(
                    DiscoveredGuest(
                        pve_host_id="exfservps1",
                        pve_host="192.0.2.1",
                        node_name="EXFSERVPS1",
                        vmid=101,
                        name="=SUM(1,2)",
                        guest_type="qemu",
                        status="running",
                        tags=("+cmd", "-calc", "@evil"),
                    ),
                ),
            )
        ]
        csv_text = render_csv_report(results)
        rows = list(csv.DictReader(io.StringIO(csv_text)))
        self.assertEqual(rows[0]["name"], "'=SUM(1,2)")
        self.assertTrue(rows[0]["tags"].startswith("'"))


if __name__ == "__main__":
    unittest.main()
