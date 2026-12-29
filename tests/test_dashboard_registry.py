import concurrent.futures
import stat
import tempfile
import unittest
from pathlib import Path

from proxmox_mon.dashboard_models import ManagedDashboardRecord
from proxmox_mon.dashboard_registry import (
    DashboardRegistryError,
    load_registry,
    upsert_registry_records,
)


class TestDashboardRegistry(unittest.TestCase):
    def test_upsert_backup_perms_symlink_and_invalid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reg_path = root / "registry.json"
            bak_dir = root / "backups"

            rec1 = ManagedDashboardRecord(
                uid="d1", title="D1", dashboard_type="overview", local_file="d1.json", version=1, content_hash="h1"
            )
            records, bak1 = upsert_registry_records(reg_path, [rec1], backup_dir=bak_dir)
            self.assertIsNone(bak1)
            self.assertEqual(stat.S_IMODE(reg_path.stat().st_mode), 0o600)
            self.assertIn("d1", records)

            # Second identical upsert creates no backup
            _, bak_same = upsert_registry_records(reg_path, [rec1], backup_dir=bak_dir)
            self.assertIsNone(bak_same)

            # Update creates backup with 0700 dir
            rec1_v2 = ManagedDashboardRecord(
                uid="d1", title="D1", dashboard_type="overview", local_file="d1.json", version=2, content_hash="h2"
            )
            _, bak2 = upsert_registry_records(reg_path, [rec1_v2], backup_dir=bak_dir)
            self.assertIsNotNone(bak2)
            self.assertEqual(stat.S_IMODE(bak_dir.stat().st_mode), 0o700)

            # Symlink rejected
            link = root / "link.json"
            link.symlink_to(reg_path)
            with self.assertRaises(ValueError):
                load_registry(link)

            # Invalid JSON rejected
            bad = root / "bad.json"
            bad.write_text("{corrupt", encoding="utf-8")
            with self.assertRaises(DashboardRegistryError):
                load_registry(bad)

    def test_concurrent_registry_upserts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reg_path = root / "registry.json"
            bak_dir = root / "backups"

            def _worker(i: int):
                rec = ManagedDashboardRecord(
                    uid=f"dash-{i}",
                    title=f"Dash {i}",
                    dashboard_type="individual_vm",
                    local_file=f"dash-{i}.json",
                    content_hash=f"hash-{i}",
                )
                upsert_registry_records(reg_path, [rec], backup_dir=bak_dir)

            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                list(pool.map(_worker, range(6)))

            final = load_registry(reg_path)
            self.assertEqual(len(final), 6)


if __name__ == "__main__":
    unittest.main()
