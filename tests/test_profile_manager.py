import tempfile
import unittest
from pathlib import Path

from proxmox_mon.config import ConfigError
from proxmox_mon.profile_manager import default_profiles, load_profile_config

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestProfileManager(unittest.TestCase):
    def test_default_profiles_contain_linux_windows_proxmox(self):
        defaults = default_profiles()
        self.assertEqual(defaults["linux"].port, 9100)
        self.assertEqual(defaults["windows"].port, 9182)
        self.assertEqual(defaults["proxmox_node"].port, 9100)

    def test_loads_example_profiles_yaml(self):
        cfg = load_profile_config(REPO_ROOT / "config" / "profiles.example.yaml")
        self.assertIn("linux", cfg.profiles)
        self.assertIn("windows", cfg.profiles)
        self.assertIn("proxmox_node", cfg.profiles)

    def test_overrides_and_validation_errors(self):
        good_yaml = """
profiles:
  linux:
    exporter: node_exporter
    os_family: linux
    port: 9100
    scrape_interval: 30s
    scrape_timeout: 10s
  windows:
    exporter: windows_exporter
    os_family: windows
    port: 9182
  proxmox_node:
    exporter: node_exporter
    os_family: proxmox_node
    port: 9100
host_overrides:
  exfservps1:
    node_exporter_port: 9200
    environment: staging
guest_overrides:
  "exfservps1:101":
    static_ip: "192.0.2.101"
    port: 9101
    profile: linux
"""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "profiles.yaml"
            p.write_text(good_yaml, encoding="utf-8")
            cfg = load_profile_config(p)
            self.assertEqual(cfg.host_overrides["exfservps1"].node_exporter_port, 9200)
            self.assertEqual(cfg.guest_overrides[("exfservps1", 101)].static_ip, "192.0.2.101")

            # Invalid port
            p.write_text(
                "profiles:\n  linux:\n    exporter: node_exporter\n    os_family: linux\n    port: true\n",
                encoding="utf-8",
            )
            with self.assertRaises(ConfigError):
                load_profile_config(p)

            # Unknown profile in override
            p.write_text(
                """
profiles:
  linux:
    exporter: node_exporter
    os_family: linux
    port: 9100
guest_overrides:
  "exfservps1:101":
    profile: nonexistent
""",
                encoding="utf-8",
            )
            with self.assertRaises(ConfigError):
                load_profile_config(p)


if __name__ == "__main__":
    unittest.main()
