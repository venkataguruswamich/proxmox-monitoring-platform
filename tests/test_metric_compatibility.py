"""Unit tests for offline exporter metric compatibility validation (Stage 1B)."""

from __future__ import annotations

import json
import unittest

from proxmox_mon.metric_compatibility import (
    parse_prometheus_exposition,
    validate_exporter_metrics,
)

LINUX_VALID_FIXTURE = """
# HELP node_cpu_seconds_total Seconds the CPUs spent in each mode.
# TYPE node_cpu_seconds_total counter
node_cpu_seconds_total{cpu="0",mode="idle"} 1234.5
node_memory_MemAvailable_bytes 4294967296
node_memory_MemTotal_bytes 8589934592
node_filesystem_avail_bytes{fstype="ext4",mountpoint="/"} 10737418240
node_filesystem_size_bytes{fstype="ext4",mountpoint="/"} 21474836480
node_disk_read_bytes_total{device="sda"} 1000
node_disk_written_bytes_total{device="sda"} 2000
node_network_receive_bytes_total{device="eth0"} 5000
node_network_transmit_bytes_total{device="eth0"} 6000
node_boot_time_seconds 1700000000
node_load1 0.15
node_uname_info{nodename="lab-linux-01"} 1
"""

WINDOWS_VALID_FIXTURE = """
# HELP windows_cpu_time_total Time spent in CPU modes.
# TYPE windows_cpu_time_total counter
windows_cpu_time_total{core="0,0",mode="idle"} 555.0
windows_memory_available_bytes 2147483648
windows_memory_physical_total_bytes 8589934592
windows_logical_disk_free_bytes{volume="C:"} 21474836480
windows_logical_disk_size_bytes{volume="C:"} 53687091200
windows_net_bytes_received_total{nic="Ethernet0"} 10000
windows_net_bytes_sent_total{nic="Ethernet0"} 20000
windows_system_system_up_time 1700000000
"""

WINDOWS_ALIAS_FIXTURE = """
windows_cpu_time_total{core="0,0",mode="idle"} 555.0
windows_os_physical_memory_free_bytes 2147483648
windows_cs_physical_memory_bytes 8589934592
windows_logical_disk_free_bytes{volume="C:"} 21474836480
windows_logical_disk_size_bytes{volume="C:"} 53687091200
windows_net_bytes_received_total{nic="Ethernet0"} 10000
windows_net_bytes_sent_total{nic="Ethernet0"} 20000
windows_system_system_up_time 1700000000
"""

PVE_VALID_FIXTURE = """
# HELP pve_up Whether the Proxmox target is up.
# TYPE pve_up gauge
pve_up{host_id="pve-lab-01",id="node/pve-lab-01"} 1
pve_cpu_usage_ratio{host_id="pve-lab-01",id="node/pve-lab-01"} 0.25
pve_cpu_usage_limit{host_id="pve-lab-01",id="node/pve-lab-01"} 8
pve_memory_usage_bytes{host_id="pve-lab-01",id="node/pve-lab-01"} 4294967296
pve_memory_size_bytes{host_id="pve-lab-01",id="node/pve-lab-01"} 17179869184
pve_disk_usage_bytes{host_id="pve-lab-01",id="storage/pve-lab-01/local"} 10737418240
pve_disk_size_bytes{host_id="pve-lab-01",id="storage/pve-lab-01/local"} 107374182400
"""


class TestMetricCompatibility(unittest.TestCase):
    def test_valid_linux_node_exporter_metrics(self):
        report = validate_exporter_metrics("node_exporter", LINUX_VALID_FIXTURE, version="1.10.2")
        self.assertTrue(report.compatible)
        self.assertEqual(report.fail_count, 0)
        self.assertEqual(report.warn_count, 0)
        self.assertGreater(report.pass_count, 0)

    def test_missing_required_linux_metrics(self):
        partial = "node_cpu_seconds_total{mode=\"idle\"} 10\n"
        report = validate_exporter_metrics("node_exporter", partial, version="1.10.2")
        self.assertFalse(report.compatible)
        self.assertGreater(report.fail_count, 0)
        missing = {r.metric for r in report.results if r.status == "FAIL"}
        self.assertIn("node_memory_MemAvailable_bytes", missing)
        self.assertIn("node_boot_time_seconds", missing)

    def test_valid_windows_exporter_metrics(self):
        report = validate_exporter_metrics("windows_exporter", WINDOWS_VALID_FIXTURE, version="0.29.2")
        self.assertTrue(report.compatible)
        self.assertEqual(report.fail_count, 0)
        self.assertEqual(report.warn_count, 0)

    def test_supported_windows_memory_aliases(self):
        report = validate_exporter_metrics("windows_exporter", WINDOWS_ALIAS_FIXTURE, version="0.29.2")
        self.assertTrue(report.compatible)
        alias_issues = [i for i in report.issues if i.code == "supported_alias_used"]
        self.assertEqual(len(alias_issues), 2)

    def test_unsupported_windows_metric_aliases(self):
        unsupported = WINDOWS_ALIAS_FIXTURE.replace(
            "windows_os_physical_memory_free_bytes 2147483648",
            "windows_os_physical_memory_total_bytes 2147483648",
        )
        report = validate_exporter_metrics("windows_exporter", unsupported, version="0.29.2")
        self.assertFalse(report.compatible)
        codes = {i.code for i in report.issues}
        self.assertIn("unsupported_alias", codes)
        self.assertIn("missing_metric", codes)

    def test_missing_required_labels(self):
        bad_linux = LINUX_VALID_FIXTURE.replace(
            'node_cpu_seconds_total{cpu="0",mode="idle"} 1234.5',
            'node_cpu_seconds_total{cpu="0"} 1234.5',
        )
        report = validate_exporter_metrics("node_exporter", bad_linux, version="1.10.2")
        self.assertFalse(report.compatible)
        missing_label_issues = [i for i in report.issues if i.code == "missing_label"]
        self.assertTrue(any(i.metric == "node_cpu_seconds_total" for i in missing_label_issues))

    def test_missing_host_id_on_proxmox_metrics(self):
        bad_pve = PVE_VALID_FIXTURE.replace(
            'pve_up{host_id="pve-lab-01",id="node/pve-lab-01"} 1',
            'pve_up{id="node/pve-lab-01"} 1',
        )
        report = validate_exporter_metrics("pve-exporter", bad_pve, expected_host_id="pve-lab-01", scraped=True)
        self.assertFalse(report.compatible)
        self.assertTrue(any(i.code == "missing_label" and i.metric == "pve_up" for i in report.issues))

    def test_correct_and_mismatched_proxmox_host_id(self):
        ok_report = validate_exporter_metrics("pve-exporter", PVE_VALID_FIXTURE, expected_host_id="pve-lab-01")
        self.assertTrue(ok_report.compatible)
        self.assertEqual(ok_report.fail_count, 0)

        bad_report = validate_exporter_metrics("pve-exporter", PVE_VALID_FIXTURE, expected_host_id="other-host")
        self.assertFalse(bad_report.compatible)
        self.assertTrue(any(i.code == "invalid_host_id" for i in bad_report.issues))

    def test_duplicate_samples(self):
        dup = LINUX_VALID_FIXTURE + '\nnode_memory_MemAvailable_bytes 4294967296\n'
        report = validate_exporter_metrics("node_exporter", dup, version="1.10.2")
        self.assertTrue(report.compatible)
        self.assertTrue(any(i.code == "duplicate_sample" for i in report.issues))

    def test_help_and_type_metadata(self):
        parsed = parse_prometheus_exposition(
            "# HELP test_metric A test gauge.\n"
            "# TYPE test_metric gauge\n"
            "test_metric 1\n"
            "# TYPE bad_metric bogus\n"
        )
        self.assertEqual(dict(parsed.help_text)["test_metric"], "A test gauge.")
        self.assertEqual(dict(parsed.metric_types)["test_metric"], "gauge")
        self.assertTrue(any(i.code == "malformed_type" for i in parsed.issues))

    def test_empty_input(self):
        report = validate_exporter_metrics("node_exporter", "   \n\n  ")
        self.assertFalse(report.compatible)
        self.assertTrue(any(i.code == "empty_exposition" for i in report.issues))

    def test_malformed_metric_lines_and_invalid_labels(self):
        bad = (
            "123bad_metric 1\n"
            'good_metric{bad-label="1"} 1\n'
            'good_metric{a="unclosed} 1\n'
            "good_metric notanumber\n"
            "good_metric 1_000\n"
            "good_metric 1 --123\n"
            "only_one_token\n"
        )
        parsed = parse_prometheus_exposition(bad)
        codes = {i.code for i in parsed.issues}
        self.assertIn("malformed_metric", codes)
        self.assertIn("invalid_labels", codes)
        self.assertIn("malformed_labels", codes)
        self.assertIn("malformed_value", codes)
        self.assertIn("malformed_timestamp", codes)

    def test_deterministic_result_ordering(self):
        lines_a = [ln for ln in LINUX_VALID_FIXTURE.strip().splitlines() if ln and not ln.startswith("#")]
        lines_b = list(reversed(lines_a))
        rep_a = validate_exporter_metrics("node_exporter", "\n".join(lines_a), version="1.10.2")
        rep_b = validate_exporter_metrics("node_exporter", "\n".join(lines_b), version="1.10.2")
        self.assertEqual(
            json.dumps(rep_a.to_dict(), sort_keys=True),
            json.dumps(rep_b.to_dict(), sort_keys=True),
        )

    def test_no_credentials_or_secret_values_in_reports(self):
        sentinel = "synthetic-comment-value-do-not-echo-999"
        fixture = f"# {sentinel}\n" + LINUX_VALID_FIXTURE
        report = validate_exporter_metrics("node_exporter", fixture, version="1.10.2")
        serialized = json.dumps(report.to_dict(), sort_keys=True)
        self.assertNotIn(sentinel, serialized)

    def test_unknown_exporter_and_unsupported_version(self):
        unknown = validate_exporter_metrics("mystery_exporter", LINUX_VALID_FIXTURE)
        self.assertFalse(unknown.compatible)
        self.assertTrue(any(i.code == "unknown_exporter" for i in unknown.issues))

        bad_ver = validate_exporter_metrics("node_exporter", LINUX_VALID_FIXTURE, version="1.8.0")
        self.assertFalse(bad_ver.compatible)
        self.assertTrue(any(i.code == "unsupported_version" for i in bad_ver.issues))


if __name__ == "__main__":
    unittest.main()
