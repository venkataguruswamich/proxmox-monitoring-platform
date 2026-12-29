import json
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from proxmox_mon.fs_utils import list_backups, rollback_file
from proxmox_mon.models import DiscoveredGuest, HostDiscoveryResult
from proxmox_mon.target_generator import generate_targets
from proxmox_mon.target_sync import TargetSyncError, sync_targets, validate_file_sd_payload


class TestTargetSync(unittest.TestCase):
    def _gen_one(self, ip: str = "192.0.2.101", reachable: bool = True):
        guests = (
            DiscoveredGuest(
                pve_host_id="exfservps1",
                pve_host="192.0.2.1",
                node_name="EXFSERVPS1",
                vmid=101,
                name="ubuntu-web",
                guest_type="qemu",
                status="running",
                os_family="linux",
                guest_ip=ip,
            ),
        ) if reachable else ()
        return generate_targets(
            [
                HostDiscoveryResult(
                    pve_host_id="exfservps1",
                    hostname="EXFSERVPS1",
                    address="192.0.2.1",
                    reachable=reachable,
                    guests=guests,
                )
            ]
        )

    def test_dry_run_apply_idempotent_backup_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "targets"
            bak_dir = root / "backups"

            # Dry-run creates no directory or files
            plan_dry = sync_targets(self._gen_one("192.0.2.101"), out_dir, backup_dir=bak_dir, dry_run=True)
            self.assertFalse(plan_dry.applied)
            self.assertFalse(out_dir.exists())
            self.assertEqual(len(plan_dry.file_diffs["linux.json"].added), 1)

            # Apply writes target files (0600) in 0700 dir
            plan_apply = sync_targets(self._gen_one("192.0.2.101"), out_dir, backup_dir=bak_dir, dry_run=False)
            self.assertTrue(plan_apply.applied)
            linux_file = out_dir / "linux.json"
            self.assertEqual(stat.S_IMODE(out_dir.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(linux_file.stat().st_mode), 0o600)

            # Create unmanaged manual target file — must never be touched
            manual = out_dir / "manual.json"
            manual.write_text('[{"targets":["192.0.2.250:9100"]}]\n', encoding="utf-8")

            # Second identical run is idempotent (no new backups)
            plan_idem = sync_targets(self._gen_one("192.0.2.101"), out_dir, backup_dir=bak_dir, dry_run=False)
            self.assertEqual(plan_idem.backups_created, ())
            self.assertEqual(len(plan_idem.file_diffs["linux.json"].unchanged), 1)

            # Modification creates backup and updates target
            plan_mod = sync_targets(self._gen_one("192.0.2.202"), out_dir, backup_dir=bak_dir, dry_run=False)
            self.assertEqual(len(plan_mod.file_diffs["linux.json"].modified), 1)
            self.assertEqual(len(plan_mod.backups_created), 1)
            self.assertEqual(stat.S_IMODE(bak_dir.stat().st_mode), 0o700)
            self.assertIn("192.0.2.202:9100", linux_file.read_text(encoding="utf-8"))

            # Unreachable host preserves existing targets
            plan_unreach = sync_targets(self._gen_one(reachable=False), out_dir, backup_dir=bak_dir, dry_run=False, allow_remove=True)
            self.assertEqual(len(plan_unreach.file_diffs["linux.json"].preserved_unreachable), 1)
            self.assertIn("192.0.2.202:9100", linux_file.read_text(encoding="utf-8"))

            # Rollback restores previous IP
            bak = list_backups(bak_dir, "linux.json")[0]
            rollback_file(bak, linux_file)
            self.assertIn("192.0.2.101:9100", linux_file.read_text(encoding="utf-8"))

            # Unmanaged file untouched
            self.assertEqual(manual.read_text(encoding="utf-8"), '[{"targets":["192.0.2.250:9100"]}]\n')

    def test_symlink_invalid_json_and_permission_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real_dir = root / "real"
            real_dir.mkdir()
            link_dir = root / "link_targets"
            link_dir.symlink_to(real_dir)
            with self.assertRaises(ValueError):
                sync_targets(self._gen_one(), link_dir, dry_run=False)

            # Invalid existing JSON fails cleanly
            bad_dir = root / "bad_targets"
            bad_dir.mkdir()
            (bad_dir / "linux.json").write_text("{not-json", encoding="utf-8")
            with self.assertRaises(TargetSyncError):
                sync_targets(self._gen_one(), bad_dir, dry_run=True)

            # Atomic write failure preserves existing file
            good_dir = root / "good_targets"
            sync_targets(self._gen_one("192.0.2.101"), good_dir, backup_dir=root / "bak", dry_run=False)
            linux_file = good_dir / "linux.json"
            original = linux_file.read_text(encoding="utf-8")
            with patch("proxmox_mon.fs_utils.os.replace", side_effect=PermissionError("denied")):
                with self.assertRaises(PermissionError):
                    sync_targets(self._gen_one("192.0.2.222"), good_dir, backup_dir=root / "bak", dry_run=False)
            self.assertEqual(linux_file.read_text(encoding="utf-8"), original)

    def test_schema_validation_rejects_bad_payloads(self):
        with self.assertRaises(TargetSyncError):
            validate_file_sd_payload({}, "x.json")
        with self.assertRaises(TargetSyncError):
            validate_file_sd_payload([{"targets": []}], "x.json")
        with self.assertRaises(TargetSyncError):
            validate_file_sd_payload(
                [{"targets": ["192.0.2.1:9100"]}, {"targets": ["192.0.2.1:9100"]}],
                "x.json",
            )


if __name__ == "__main__":
    unittest.main()
