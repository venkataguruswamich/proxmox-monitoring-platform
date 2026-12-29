import concurrent.futures
import tempfile
import unittest
from pathlib import Path

from proxmox_mon.config import ConfigError, load_config
from proxmox_mon.host_registry import add_proxmox_host, remove_proxmox_host

BASE_YAML = """monitoring:
  host_ip: "192.168.10.23"
  prometheus_url: "http://192.168.10.23:9090"
  grafana_url: "http://192.168.10.23:3000"
proxmox_hosts:
  - host_id: "exfservps1"
    hostname: "EXFSERVPS1"
    address: "192.0.2.1"
    port: 8006
    node_name: "EXFSERVPS1"
    api_user: "monitoring@pve"
    token_name: "${PVE_EXFSERVPS1_TOKEN_NAME}"
    token_value: "${PVE_EXFSERVPS1_TOKEN_VALUE}"
    exporter_module: "pve_exfservps1"
    tls_verify: true
    enabled: true
"""


class TestHostRegistry(unittest.TestCase):
    def test_add_idempotent_and_remove_idempotent_with_backups(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "hosts.yaml"
            bak_dir = Path(tmp) / "backups"
            cfg_path.write_text(BASE_YAML, encoding="utf-8")

            # Dry-run makes no changes
            status, bak = add_proxmox_host(
                cfg_path,
                host_id="pve-host2",
                address="192.0.2.2",
                backup_dir=bak_dir,
                dry_run=True,
            )
            self.assertEqual(status, "dry-run")
            self.assertIsNone(bak)
            self.assertEqual(len(load_config(cfg_path).proxmox_hosts), 1)

            # First add writes entry (disabled by default) and creates backup
            status, bak = add_proxmox_host(
                cfg_path,
                host_id="pve-host2",
                address="192.0.2.2",
                backup_dir=bak_dir,
            )
            self.assertEqual(status, "added")
            self.assertIsNotNone(bak)
            loaded = load_config(cfg_path)
            self.assertEqual(len(loaded.proxmox_hosts), 2)
            self.assertFalse(loaded.proxmox_hosts[1].enabled)

            # Second identical add is idempotent
            status2, bak2 = add_proxmox_host(
                cfg_path,
                host_id="pve-host2",
                address="192.0.2.2",
                backup_dir=bak_dir,
            )
            self.assertEqual(status2, "unchanged")
            self.assertIsNone(bak2)

            # Remove creates backup and removes host
            r_status, r_bak = remove_proxmox_host(
                cfg_path, host_id="pve-host2", backup_dir=bak_dir
            )
            self.assertEqual(r_status, "removed")
            self.assertIsNotNone(r_bak)
            self.assertEqual(len(load_config(cfg_path).proxmox_hosts), 1)

            # Second remove is idempotent
            r_status2, r_bak2 = remove_proxmox_host(
                cfg_path, host_id="pve-host2", backup_dir=bak_dir
            )
            self.assertEqual(r_status2, "not_found")
            self.assertIsNone(r_bak2)

    def test_rejects_duplicate_address(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "hosts.yaml"
            cfg_path.write_text(BASE_YAML, encoding="utf-8")
            with self.assertRaises(ConfigError):
                add_proxmox_host(
                    cfg_path,
                    host_id="another",
                    address="192.0.2.1",
                    backup_dir=Path(tmp) / "backups",
                )

    def test_rejects_symlinked_registry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real.yaml"
            real.write_text(BASE_YAML, encoding="utf-8")
            link = root / "hosts.yaml"
            link.symlink_to(real)
            with self.assertRaises(ValueError):
                add_proxmox_host(
                    link,
                    host_id="pve-host2",
                    address="192.0.2.2",
                    backup_dir=root / "backups",
                )

    def test_concurrent_registry_additions_do_not_lose_updates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "hosts.yaml"
            bak_dir = root / "backups"
            cfg_path.write_text(BASE_YAML, encoding="utf-8")

            def _worker(idx: int):
                return add_proxmox_host(
                    cfg_path,
                    host_id=f"pve-node-{idx}",
                    address=f"192.0.2.{10 + idx}",
                    backup_dir=bak_dir,
                )

            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                results = list(pool.map(_worker, range(6)))

            self.assertTrue(all(status == "added" for status, _ in results))
            loaded = load_config(cfg_path)
            self.assertEqual(len(loaded.proxmox_hosts), 7)


if __name__ == "__main__":
    unittest.main()
