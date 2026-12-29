import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from proxmox_mon.fs_utils import (
    atomic_write_text,
    create_backup,
    list_backups,
    rollback_file,
)


class TestFsUtils(unittest.TestCase):
    def test_atomic_write_backup_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "hosts.yaml"
            bak_dir = root / "backups"

            atomic_write_text(cfg, "version: 1\n", mode=0o600)
            self.assertEqual(stat.S_IMODE(cfg.stat().st_mode), 0o600)

            bak = create_backup(cfg, bak_dir, label="pre-change")
            self.assertTrue(bak.is_file())
            self.assertEqual(stat.S_IMODE(bak_dir.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(bak.stat().st_mode), 0o600)
            self.assertEqual(list_backups(bak_dir, "hosts.yaml")[0], bak)

            atomic_write_text(cfg, "version: 2\n")
            self.assertEqual(cfg.read_text(encoding="utf-8"), "version: 2\n")

            rollback_file(bak, cfg)
            self.assertEqual(cfg.read_text(encoding="utf-8"), "version: 1\n")

    def test_missing_backup_source_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                create_backup(Path(tmp) / "nope.yaml", Path(tmp) / "backups")

    def test_symlink_rejected_for_atomic_write_backup_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real.yaml"
            real.write_text("original\n", encoding="utf-8")
            link = root / "link.yaml"
            link.symlink_to(real)

            with self.assertRaises(ValueError):
                atomic_write_text(link, "overwrite\n")
            with self.assertRaises(ValueError):
                create_backup(link, root / "backups")
            with self.assertRaises(ValueError):
                rollback_file(link, real)
            self.assertEqual(real.read_text(encoding="utf-8"), "original\n")

    def test_interrupted_write_and_permission_error_preserve_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "cfg.yaml"
            target.write_text("keep: me\n", encoding="utf-8")

            with patch("proxmox_mon.fs_utils.os.replace", side_effect=PermissionError("denied")):
                with self.assertRaises(PermissionError):
                    atomic_write_text(target, "broken: write\n")

            self.assertEqual(target.read_text(encoding="utf-8"), "keep: me\n")
            leftovers = list(root.glob("*.tmp"))
            self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
