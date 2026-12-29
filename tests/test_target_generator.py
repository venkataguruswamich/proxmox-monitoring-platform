import json
import unittest

from proxmox_mon.models import DiscoveredGuest, DiscoveredNode, HostDiscoveryResult
from proxmox_mon.profile_manager import GuestTargetOverride, ProfileConfig, default_profiles
from proxmox_mon.target_generator import format_target_endpoint, generate_targets


class TestTargetGenerator(unittest.TestCase):
    def test_ipv4_and_ipv6_formatting(self):
        self.assertEqual(format_target_endpoint("192.0.2.10", 9100), "192.0.2.10:9100")
        self.assertEqual(format_target_endpoint("2001:db8::10", 9100), "[2001:db8::10]:9100")
        with self.assertRaises(ValueError):
            format_target_endpoint("192.0.2.10", 70000)
        with self.assertRaises(ValueError):
            format_target_endpoint("bad..host", 9100)

    def test_multi_host_linux_windows_nodes_and_edge_cases(self):
        results = [
            HostDiscoveryResult(
                pve_host_id="exfservps1",
                hostname="EXFSERVPS1",
                address="192.0.2.1",
                reachable=True,
                nodes=(
                    DiscoveredNode(
                        pve_host_id="exfservps1",
                        pve_host="192.0.2.1",
                        node_name="EXFSERVPS1",
                        status="online",
                    ),
                ),
                guests=(
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=101, name="ubuntu-web", guest_type="qemu", status="running",
                        os_family="linux", guest_ip="192.0.2.101", ip_resolution_status="resolved",
                    ),
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=102, name="win-dc", guest_type="qemu", status="running",
                        os_family="windows", guest_ip="2001:db8::102", ip_resolution_status="resolved",
                    ),
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=103, name="kali-no-agent", guest_type="qemu", status="running",
                        os_family="kali", guest_ip=None, ip_resolution_status="unresolved",
                        ip_resolution_reason="guest agent unavailable or disabled",
                    ),
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=104, name="stopped-vm", guest_type="qemu", status="stopped",
                        os_family="linux", guest_ip=None, ip_resolution_status="unresolved",
                        ip_resolution_reason="guest status is stopped",
                    ),
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=105, name="unknown-os", guest_type="qemu", status="running",
                        os_family="other", guest_ip="192.0.2.105", ip_resolution_status="resolved",
                    ),
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=106, name="disabled-vm", guest_type="qemu", status="running",
                        os_family="linux", guest_ip="192.0.2.106", ip_resolution_status="resolved",
                    ),
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=107, name="dup-ip-vm", guest_type="qemu", status="running",
                        os_family="linux", guest_ip="192.0.2.101", ip_resolution_status="resolved",
                    ),
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=108, name="static-override-vm", guest_type="qemu", status="stopped",
                        os_family="linux", guest_ip=None,
                    ),
                    # LXC must NOT generate individual guest target
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=201, name="dns-ct", guest_type="lxc", status="running",
                        os_family="linux",
                    ),
                ),
            ),
            HostDiscoveryResult(
                pve_host_id="pve-host2",
                hostname="NODE2",
                address="192.0.2.2",
                reachable=True,
                guests=(
                    DiscoveredGuest(
                        pve_host_id="pve-host2", pve_host="192.0.2.2", node_name="NODE2",
                        vmid=110, name="kali-live", guest_type="qemu", status="running",
                        os_family="kali", guest_ip="192.0.2.110",
                    ),
                ),
            ),
        ]
        profiles = ProfileConfig(
            profiles=default_profiles(),
            guest_overrides={
                ("exfservps1", 106): GuestTargetOverride(host_id="exfservps1", vmid=106, enabled=False),
                ("exfservps1", 108): GuestTargetOverride(host_id="exfservps1", vmid=108, static_ip="192.0.2.108"),
            },
        )

        gen1 = generate_targets(results, profiles)
        gen2 = generate_targets(reversed(results), profiles)
        self.assertEqual(json.dumps(gen1.files_map(), sort_keys=True), json.dumps(gen2.files_map(), sort_keys=True))

        linux_eps = [e["targets"][0] for e in gen1.linux_targets]
        win_eps = [e["targets"][0] for e in gen1.windows_targets]
        node_eps = [e["targets"][0] for e in gen1.proxmox_node_targets]

        self.assertEqual(linux_eps, ["192.0.2.101:9100", "192.0.2.108:9100", "192.0.2.110:9100"])
        self.assertEqual(win_eps, ["[2001:db8::102]:9182"])
        self.assertEqual(node_eps, ["192.0.2.1:9100", "192.0.2.2:9100"])

        self.assertEqual({c.guest_id for c in gen1.disabled}, {"vm-106"})
        self.assertEqual({c.guest_id for c in gen1.invalid}, {"vm-107"})
        self.assertEqual({c.guest_id for c in gen1.unresolved}, {"vm-103", "vm-104", "vm-105"})

        # Verify no secrets in serialized output
        dump = json.dumps(gen1.files_map())
        self.assertNotIn("token", dump.lower())
        self.assertNotIn("secret", dump.lower())

    def test_loopback_or_invalid_guest_ip_rejected(self):
        results = [
            HostDiscoveryResult(
                pve_host_id="exfservps1",
                hostname="EXFSERVPS1",
                address="192.0.2.1",
                reachable=True,
                guests=(
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=120, name="loopback-vm", guest_type="qemu", status="running",
                        os_family="linux", guest_ip="127.0.0.1",
                    ),
                ),
            )
        ]
        gen = generate_targets(results)
        self.assertEqual(gen.linux_targets, ())
        self.assertEqual(len(gen.invalid), 1)


if __name__ == "__main__":
    unittest.main()
