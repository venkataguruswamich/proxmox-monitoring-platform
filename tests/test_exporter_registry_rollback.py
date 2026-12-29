import concurrent.futures
import stat
import tempfile
import unittest
from pathlib import Path

from proxmox_mon.exporter_models import ManagedExporterRecord
from proxmox_mon.exporter_registry import (
    ExporterRegistryError,
    load_exporter_registry,
    upsert_exporter_records,
)
from proxmox_mon.exporter_rollback import build_rollback_plan


class TestExporterRegistryAndRollback(unittest.TestCase):
    def test_registry_locking_atomic_perms_symlink_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reg_path = root / "registry.json"
            bak_dir = root / "backups"

            def _worker(i: int):
                rec = ManagedExporterRecord(
                    target_id=f"vm-{i}",
                    exporter="node_exporter",
                    os_family="linux",
                    architecture="amd64",
                    installed_version="1.10.2",
                    previous_version="1.9.0",
                    port=9100,
                    service_name="node_exporter.service",
                    install_dir="/opt/monitoring/exporters/node_exporter",
                )
                upsert_exporter_records(reg_path, [rec], backup_dir=bak_dir)

            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                list(pool.map(_worker, range(6)))

            final = load_exporter_registry(reg_path)
            self.assertEqual(len(final), 6)
            self.assertEqual(stat.S_IMODE(reg_path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(bak_dir.stat().st_mode), 0o700)

            # Rollback valid
            rb = build_rollback_plan(final["vm-0"])
            self.assertTrue(rb.valid)
            self.assertEqual(rb.to_version, "1.9.0")

            # Rollback to same version invalid
            rb_same = build_rollback_plan(final["vm-0"], to_version="1.10.2")
            self.assertFalse(rb_same.valid)

            # Symlink rejected
            link = root / "link.json"
            link.symlink_to(reg_path)
            with self.assertRaises(ValueError):
                load_exporter_registry(link)

            # Invalid JSON rejected
            bad = root / "bad.json"
            bad.write_text("{corrupt", encoding="utf-8")
            with self.assertRaises(ExporterRegistryError):
                load_exporter_registry(bad)


if __name__ == "__main__":
    unittest.main()
