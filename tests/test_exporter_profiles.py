import tempfile
import unittest
from pathlib import Path

from proxmox_mon.config import ConfigError
from proxmox_mon.exporter_profiles import default_exporter_profiles, load_exporter_profiles

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestExporterProfiles(unittest.TestCase):
    def test_defaults_and_example_yaml(self):
        defaults = default_exporter_profiles()
        self.assertEqual(defaults["linux_node_exporter"].port, 9100)
        self.assertNotEqual(defaults["linux_node_exporter"].service_user, "root")
        self.assertEqual(defaults["windows_exporter"].port, 9182)
        self.assertEqual(defaults["proxmox_exporter_plan"].os_family, "proxmox")

        loaded = load_exporter_profiles(REPO_ROOT / "config" / "exporters.example.yaml")
        self.assertEqual(set(loaded.keys()), set(defaults.keys()))

    def test_rejects_root_linux_user_and_bad_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "exp.yaml"
            p.write_text(
                """
exporter_profiles:
  bad_linux:
    exporter: node_exporter
    os_family: linux
    pinned_version: "1.10.2"
    supported_archs: [amd64]
    install_dir: /opt/x
    service_name: node_exporter.service
    service_user: root
    listen_address: 127.0.0.1
    port: 9100
""",
                encoding="utf-8",
            )
            with self.assertRaises(ConfigError):
                load_exporter_profiles(p)

            p.write_text(
                """
exporter_profiles:
  bad_port:
    exporter: node_exporter
    os_family: linux
    pinned_version: "1.10.2"
    supported_archs: [amd64]
    install_dir: /opt/x
    service_name: node_exporter.service
    service_user: node_exporter
    listen_address: 127.0.0.1
    port: true
""",
                encoding="utf-8",
            )
            with self.assertRaises(ConfigError):
                load_exporter_profiles(p)


if __name__ == "__main__":
    unittest.main()
