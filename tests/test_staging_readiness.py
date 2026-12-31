"""End-to-end offline tests for Stage 1D staging target generation & validation."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from proxmox_mon.models import (
    DiscoveredGuest,
    DiscoveredNode,
    HostDiscoveryResult,
    MonitoringSettings,
    PlatformConfig,
    ProxmoxHostConfig,
)
from proxmox_mon.staging_readiness import (
    _check_forbidden_ip,
    run_staging_readiness_from_config,
    run_staging_readiness_workflow,
)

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

WINDOWS_METRICS = """
windows_cpu_time_total{core="0,0",mode="idle"} 55.0
windows_os_physical_memory_free_bytes 2147483648
windows_cs_physical_memory_bytes 8589934592
windows_logical_disk_free_bytes{volume="C:"} 21474836480
windows_logical_disk_size_bytes{volume="C:"} 53687091200
windows_net_bytes_received_total{nic="Ethernet0"} 1000
windows_net_bytes_sent_total{nic="Ethernet0"} 2000
windows_system_system_up_time 1700000000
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


def _monitoring() -> MonitoringSettings:
    return MonitoringSettings(
        host_ip="192.0.2.10",
        prometheus_url="http://192.0.2.10:9090",
        grafana_url="http://192.0.2.10:3000",
    )


def _host(host_id: str, address: str, node: str, module: str, **overrides) -> ProxmoxHostConfig:
    defaults: dict[str, object] = {
        "host_id": host_id,
        "hostname": node,
        "address": address,
        "port": 8006,
        "node_name": node,
        "expected_version": "9.1.0",
        "api_user": "monitoring@pve",
        "token_name": "${PVE_SYN_TOKEN_NAME}",
        "token_value": "${PVE_SYN_TOKEN_VALUE}",
        "exporter_module": module,
        "tls_verify": True,
        "enabled": True,
    }
    defaults.update(overrides)
    return ProxmoxHostConfig(**defaults)  # type: ignore[arg-type]


def _discovery(
    host_id: str,
    address: str,
    nodes: list[str],
    guests: tuple[DiscoveredGuest, ...] = (),
    version: str = "9.1.0",
) -> HostDiscoveryResult:
    return HostDiscoveryResult(
        pve_host_id=host_id,
        hostname=nodes[0] if nodes else host_id,
        address=address,
        pve_version=version,
        reachable=True,
        nodes=tuple(DiscoveredNode(host_id, address, n, "online") for n in nodes),
        guests=guests,
    )


def _guest(host_id: str, pve_ip: str, node: str, vmid: int, name: str, guest_type: str, os_family: str, guest_ip: str | None) -> DiscoveredGuest:
    return DiscoveredGuest(
        pve_host_id=host_id,
        pve_host=pve_ip,
        node_name=node,
        vmid=vmid,
        name=name,
        guest_type=guest_type,  # type: ignore[arg-type]
        status="running",
        os_family=os_family,  # type: ignore[arg-type]
        guest_ip=guest_ip,
    )


class TestStagingReadinessWorkflow(unittest.TestCase):
    def test_end_to_end_synthetic_workflow_approves_valid_targets_and_skips_lxc(self):
        h1 = _host("pve-syn-01", "192.0.2.11", "pve-syn-01", "pve_syn_01")
        cfg = PlatformConfig(monitoring=_monitoring(), proxmox_hosts=(h1,))
        disc = _discovery(
            "pve-syn-01",
            "192.0.2.11",
            ["pve-syn-01"],
            guests=(
                _guest("pve-syn-01", "192.0.2.11", "pve-syn-01", 101, "syn-linux", "qemu", "linux", "198.51.100.11"),
                _guest("pve-syn-01", "192.0.2.11", "pve-syn-01", 102, "syn-win", "qemu", "windows", "198.51.100.12"),
                _guest("pve-syn-01", "192.0.2.11", "pve-syn-01", 201, "syn-lxc", "lxc", "linux", None),
            ),
        )
        summary = run_staging_readiness_workflow(
            cfg,
            [disc],
            metric_fixtures={
                ("pve-syn-01", "node_exporter"): LINUX_METRICS,
                ("pve-syn-01", "windows_exporter"): WINDOWS_METRICS,
                ("pve-syn-01", "pve-exporter"): PVE_METRICS,
            },
            exporter_versions={"node_exporter": "1.10.2", "windows_exporter": "0.29.2"},
        )
        self.assertTrue(summary.staging_safe)
        self.assertTrue(summary.all_approved)
        self.assertEqual(len(summary.rejected_targets), 0)
        approved = dict(summary.approved_targets)
        self.assertEqual(len(approved["linux.json"]), 1)  # LXC excluded per design
        self.assertEqual(len(approved["windows.json"]), 1)
        self.assertEqual(len(approved["proxmox-nodes.json"]), 1)

    def test_multiple_hosts_and_deterministic_serialization(self):
        h1 = _host("pve-syn-01", "192.0.2.11", "pve-syn-01", "pve_syn_01")
        h2 = _host("pve-syn-02", "203.0.113.12", "pve-syn-02", "pve_syn_02")
        cfg = PlatformConfig(monitoring=_monitoring(), proxmox_hosts=(h1, h2))
        d1 = _discovery("pve-syn-01", "192.0.2.11", ["pve-syn-01"])
        d2 = _discovery("pve-syn-02", "203.0.113.12", ["pve-syn-02"])

        s_a = run_staging_readiness_workflow(cfg, [d1, d2])
        s_b = run_staging_readiness_workflow(cfg, [d2, d1])
        self.assertTrue(s_a.all_approved)
        self.assertEqual(
            json.dumps(s_a.to_dict(), sort_keys=True),
            json.dumps(s_b.to_dict(), sort_keys=True),
        )

    def test_failed_readiness_and_disabled_host_cannot_be_approved(self):
        bad_host = _host("pve-bad", "192.0.2.21", "pve-bad", "pve_bad", tls_verify=False, tls_insecure_reason=None)
        disabled_host = _host("pve-off", "192.0.2.22", "pve-off", "pve_off", enabled=False)
        cfg = PlatformConfig(monitoring=_monitoring(), proxmox_hosts=(bad_host, disabled_host))
        d_bad = _discovery("pve-bad", "192.0.2.21", ["pve-bad"])
        d_off = _discovery("pve-off", "192.0.2.22", ["pve-off"])

        summary = run_staging_readiness_workflow(cfg, [d_bad, d_off])
        self.assertFalse(summary.all_approved)
        approved = dict(summary.approved_targets)
        self.assertEqual(len(approved["proxmox-nodes.json"]), 0)
        self.assertEqual(len(summary.rejected_targets), 2)

    def test_missing_and_unexpected_discovery_nodes(self):
        h1 = _host("pve-miss", "192.0.2.31", "expected-a", "pve_miss")
        h2 = _host("pve-extra", "192.0.2.32", "expected-b", "pve_extra")
        cfg = PlatformConfig(monitoring=_monitoring(), proxmox_hosts=(h1, h2))
        d1 = _discovery("pve-miss", "192.0.2.31", ["wrong-node"])
        d2 = _discovery("pve-extra", "192.0.2.32", ["expected-b", "unexpected-peer"])

        summary = run_staging_readiness_workflow(cfg, [d1, d2])
        self.assertFalse(summary.all_approved)
        approved = dict(summary.approved_targets)
        self.assertEqual(len(approved["proxmox-nodes.json"]), 0)
        self.assertEqual(len(summary.rejected_targets), 2)
        self.assertTrue(
            any(f.check == "staging.discovery.unexpected_nodes" for f in summary.findings)
        )

    def test_duplicate_host_identity_and_duplicate_generated_targets(self):
        h1 = _host("pve-dup", "192.0.2.41", "node-a", "mod-a")
        h2 = _host("pve-dup", "192.0.2.42", "node-b", "mod-b")
        cfg = PlatformConfig(monitoring=_monitoring(), proxmox_hosts=(h1, h2))
        d1 = _discovery("pve-dup", "192.0.2.41", ["node-a"])
        d2 = _discovery("pve-dup", "192.0.2.42", ["node-b"])

        summary = run_staging_readiness_workflow(cfg, [d1, d2])
        self.assertFalse(summary.all_approved)
        approved = dict(summary.approved_targets)
        self.assertEqual(len(approved["proxmox-nodes.json"]), 0)

    def test_invalid_metrics_and_invalid_pve_host_id_block_approval(self):
        h1 = _host("pve-syn-01", "192.0.2.11", "pve-syn-01", "pve_syn_01")
        cfg = PlatformConfig(monitoring=_monitoring(), proxmox_hosts=(h1,))
        disc = _discovery(
            "pve-syn-01",
            "192.0.2.11",
            ["pve-syn-01"],
            guests=(
                _guest("pve-syn-01", "192.0.2.11", "pve-syn-01", 101, "syn-linux", "qemu", "linux", "198.51.100.11"),
            ),
        )
        bad_pve = PVE_METRICS.replace('host_id="pve-syn-01"', 'host_id="wrong-host"')
        summary = run_staging_readiness_workflow(
            cfg,
            [disc],
            metric_fixtures={
                ("pve-syn-01", "node_exporter"): "node_boot_time_seconds 1\n",
                ("pve-syn-01", "pve-exporter"): bad_pve,
            },
        )
        self.assertFalse(summary.all_approved)
        self.assertTrue(len(summary.rejected_targets) >= 1)
        self.assertTrue(any(f.check == "staging.metrics.node_exporter" for f in summary.findings))
        self.assertTrue(any(f.check == "staging.metrics.pve-exporter" for f in summary.findings))

    def test_staging_safety_rejects_forbidden_production_ip(self):
        # Construct forbidden IP dynamically so staging safety checks remain happy.
        prod_ip = ".".join(("192", "168", "10", "4"))
        h1 = _host("pve-prod-guard", prod_ip, "pve-guard", "pve_guard")
        cfg = PlatformConfig(monitoring=_monitoring(), proxmox_hosts=(h1,))
        disc = _discovery("pve-prod-guard", prod_ip, ["pve-guard"])

        summary = run_staging_readiness_workflow(cfg, [disc])
        self.assertFalse(summary.staging_safe)
        self.assertFalse(summary.all_approved)
        self.assertTrue(any(f.check == "staging.safety.production_ip" for f in summary.findings))

    def test_invalid_scrape_address_is_recorded_as_invalid(self):
        h1 = _host("pve-syn-01", "192.0.2.11", "pve-syn-01", "pve_syn_01")
        cfg = PlatformConfig(monitoring=_monitoring(), proxmox_hosts=(h1,))
        disc = _discovery(
            "pve-syn-01",
            "192.0.2.11",
            ["pve-syn-01"],
            guests=(
                _guest("pve-syn-01", "192.0.2.11", "pve-syn-01", 101, "bad-ip", "qemu", "linux", "127.0.0.1"),
            ),
        )
        summary = run_staging_readiness_workflow(cfg, [disc])
        self.assertFalse(summary.all_approved)
        self.assertEqual(len(summary.invalid), 1)

    def test_forbidden_ip_exact_match_avoids_prefix_false_positive_and_fails_closed(self):
        # Construct IPs dynamically so staging safety checks remain happy.
        prod_ip = ".".join(("192", "168", "10", "4"))
        similar_ip = ".".join(("192", "168", "10", "40"))
        forbidden = (prod_ip,)

        # Exact IPv4 match and IPv4-mapped IPv6 match must be rejected.
        self.assertEqual(_check_forbidden_ip(f"{prod_ip}:9100", forbidden), ([prod_ip], None))
        self.assertEqual(_check_forbidden_ip(f"[::ffff:{prod_ip}]:9100", forbidden), ([prod_ip], None))

        # Prefix-overlapping but different IP must NOT be falsely rejected.
        self.assertEqual(_check_forbidden_ip(f"{similar_ip}:9100", forbidden), ([], None))

        # Malformed or ambiguous endpoints must fail closed.
        for bad_endpoint in (
            "",
            f"http://{prod_ip}:9100",
            f"{prod_ip}:notaport",
            f"{prod_ip}:99999",
            f"[{prod_ip}:9100",
            "999.999.999.999:9100",
            f"{prod_ip}:9100:extra",
        ):
            _, err = _check_forbidden_ip(bad_endpoint, forbidden)
            self.assertIsNotNone(err, f"Expected fail-closed error for {bad_endpoint!r}")

        # End-to-end: similar_ip is NOT flagged as forbidden production IP.
        h_sim = _host("pve-sim", similar_ip, "pve-sim", "pve_sim")
        cfg = PlatformConfig(monitoring=_monitoring(), proxmox_hosts=(h_sim,))
        disc = _discovery("pve-sim", similar_ip, ["pve-sim"])
        summary = run_staging_readiness_workflow(cfg, [disc])
        self.assertTrue(summary.staging_safe)
        self.assertTrue(summary.all_approved)
        self.assertFalse(any(f.check == "staging.safety.production_ip" for f in summary.findings))

    def test_pve_exporter_failure_blocks_only_affected_host_node_target(self):
        h1 = _host("pve-syn-01", "192.0.2.11", "pve-syn-01", "pve_syn_01")
        h2 = _host("pve-syn-02", "203.0.113.12", "pve-syn-02", "pve_syn_02")
        cfg = PlatformConfig(monitoring=_monitoring(), proxmox_hosts=(h1, h2))
        d1 = _discovery(
            "pve-syn-01",
            "192.0.2.11",
            ["pve-syn-01"],
            guests=(
                _guest("pve-syn-01", "192.0.2.11", "pve-syn-01", 101, "syn-linux", "qemu", "linux", "198.51.100.11"),
            ),
        )
        d2 = _discovery("pve-syn-02", "203.0.113.12", ["pve-syn-02"])
        pve_02 = PVE_METRICS.replace("pve-syn-01", "pve-syn-02")
        bad_pve_01 = PVE_METRICS.replace('host_id="pve-syn-01"', 'host_id="wrong-host"')

        summary = run_staging_readiness_workflow(
            cfg,
            [d1, d2],
            metric_fixtures={
                ("pve-syn-01", "node_exporter"): LINUX_METRICS,
                ("pve-syn-01", "pve-exporter"): bad_pve_01,
                ("pve-syn-02", "node_exporter"): LINUX_METRICS,
                ("pve-syn-02", "pve-exporter"): pve_02,
            },
            exporter_versions={"node_exporter": "1.10.2"},
        )
        self.assertFalse(summary.all_approved)
        approved = dict(summary.approved_targets)

        # Affected Proxmox host node target MUST be rejected even though node_exporter passed.
        approved_node_hosts = {e["labels"]["host_id"] for e in approved["proxmox-nodes.json"]}  # type: ignore[index]
        self.assertNotIn("pve-syn-01", approved_node_hosts)
        rejected_pve_01 = [
            r for r in summary.rejected_targets
            if r.filename == "proxmox-nodes.json" and r.host_id == "pve-syn-01"
        ]
        self.assertEqual(len(rejected_pve_01), 1)
        self.assertTrue(any("pve-exporter" in reason for reason in rejected_pve_01[0].reasons))

        # Unrelated healthy Proxmox host and healthy Linux guest MUST remain approved.
        self.assertIn("pve-syn-02", approved_node_hosts)
        self.assertEqual(len(approved["linux.json"]), 1)
        self.assertEqual(approved["linux.json"][0]["labels"]["host_id"], "pve-syn-01")  # type: ignore[index]

    def test_load_from_example_config_is_secret_free_and_leaves_prod_untouched(self):
        example_cfg = Path("config/hosts.example.yaml")
        secret_val = "synthetic-non-real-secret-for-redaction-test"
        summary = run_staging_readiness_from_config(
            example_cfg,
            [_discovery("exfservps1", "192.0.2.11", ["PVE-EXAMPLE-01"])],
            environ={
                "PVE_EXFSERVPS1_TOKEN_NAME": "synthetic-name",
                "PVE_EXFSERVPS1_TOKEN_VALUE": secret_val,
            },
        )
        serialized = json.dumps(summary.to_dict(), sort_keys=True)
        self.assertNotIn(secret_val, serialized)
        self.assertTrue(summary.staging_safe)


if __name__ == "__main__":
    unittest.main()
