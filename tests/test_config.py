import tempfile
import unittest
from pathlib import Path

from proxmox_mon.config import ConfigError, load_config

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestConfig(unittest.TestCase):
    def test_loads_example_config_and_protects_10347(self):
        cfg = load_config(
            REPO_ROOT / "config" / "hosts.example.yaml",
            environ={
                "PROMETHEUS_URL": "http://192.168.10.23:9090",
                "GRAFANA_URL": "http://192.168.10.23:3000",
                "GRAFANA_API_TOKEN": "g-secret",
                "PVE_EXFSERVPS1_TOKEN_NAME": "monitoring",
                "PVE_EXFSERVPS1_TOKEN_VALUE": "pve1-secret",
            },
            require_secrets=True,
        )
        self.assertEqual(len(cfg.proxmox_hosts), 3)
        self.assertEqual(len(cfg.enabled_hosts()), 1)
        self.assertIn("10347", cfg.monitoring.protected_dashboard_uids)
        masked = cfg.proxmox_hosts[0].masked_summary()
        self.assertNotIn("pve1-secret", str(masked))
        self.assertTrue(masked["token_value_set"])

    def test_duplicate_host_id_rejected(self):
        yaml_text = """
monitoring:
  host_ip: "192.168.10.23"
  prometheus_url: "http://192.168.10.23:9090"
  grafana_url: "http://192.168.10.23:3000"
proxmox_hosts:
  - host_id: "same"
    address: "192.168.10.6"
    exporter_module: "m1"
  - host_id: "same"
    address: "192.168.10.4"
    exporter_module: "m2"
"""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "hosts.yaml"
            p.write_text(yaml_text, encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(p)

    def test_tls_verify_false_requires_reason(self):
        yaml_text = """
monitoring:
  host_ip: "192.168.10.23"
  prometheus_url: "http://192.168.10.23:9090"
  grafana_url: "http://192.168.10.23:3000"
proxmox_hosts:
  - host_id: "exfservps1"
    address: "192.168.10.6"
    exporter_module: "pve_exfservps1"
    tls_verify: false
"""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "hosts.yaml"
            p.write_text(yaml_text, encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(p)

    def test_require_secrets_rejects_missing_token_for_enabled_host(self):
        with self.assertRaises(ConfigError):
            load_config(
                REPO_ROOT / "config" / "hosts.example.yaml",
                environ={
                    "PROMETHEUS_URL": "http://192.168.10.23:9090",
                    "GRAFANA_URL": "http://192.168.10.23:3000",
                },
                require_secrets=True,
            )

    def test_invalid_yaml_syntax_raises_config_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.yaml"
            p.write_text("monitoring: [unclosed\n", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(p)

    def test_invalid_port_types_and_hostname_raise_config_error(self):
        template = """
monitoring:
  host_ip: "192.168.10.23"
  prometheus_url: "http://192.168.10.23:9090"
  grafana_url: "http://192.168.10.23:3000"
proxmox_hosts:
  - host_id: "h1"
    address: "{addr}"
    port: {port}
    exporter_module: "m1"
"""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "hosts.yaml"
            for addr, port in (
                ("192.0.2.1", '"notaport"'),
                ("192.0.2.1", "true"),
                ("192.0.2.1", "70000"),
                ("a..b", "8006"),
                ("bad.", "8006"),
                ("host-.example", "8006"),
            ):
                p.write_text(template.format(addr=addr, port=port), encoding="utf-8")
                with self.assertRaises(ConfigError, msg=f"Should reject {addr}/{port}"):
                    load_config(p)


if __name__ == "__main__":
    unittest.main()
