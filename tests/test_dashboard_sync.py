import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from proxmox_mon.dashboard_generator import generate_dashboards
from proxmox_mon.dashboard_models import ManagedDashboardRecord
from proxmox_mon.dashboard_registry import load_registry, upsert_registry_records
from proxmox_mon.dashboard_sync import sync_dashboards


class TestDashboardSync(unittest.TestCase):
    def test_create_idempotent_update_and_conflict_protection(self):
        dashboards = generate_dashboards()
        d0 = dashboards[0]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reg_path = root / "registry.json"
            bak_dir = root / "backups"

            client = MagicMock()
            client.get_dashboard.return_value = None
            client.create_dashboard.return_value = {"uid": d0.uid, "version": 1}

            # Dry-run creates nothing
            plan_dry = sync_dashboards([d0], client, reg_path, backup_dir=bak_dir, dry_run=True)
            self.assertEqual(plan_dry.items[0].action, "create")
            self.assertEqual(client.create_dashboard.call_count, 0)

            # Apply creates dashboard and records ownership
            plan_create = sync_dashboards([d0], client, reg_path, backup_dir=bak_dir, dry_run=False)
            self.assertTrue(plan_create.applied)
            self.assertEqual(client.create_dashboard.call_count, 1)
            self.assertIn(d0.uid, load_registry(reg_path))

            # Repeat with matching remote -> unchanged
            client.get_dashboard.return_value = {"dashboard": {**d0.document, "version": 99}}
            plan_same = sync_dashboards([d0], client, reg_path, backup_dir=bak_dir, dry_run=False)
            self.assertEqual(plan_same.items[0].action, "unchanged")
            self.assertEqual(client.update_dashboard.call_count, 0)

            # Remote modified -> update
            modified_remote = {**d0.document, "title": "Drifted Title"}
            client.get_dashboard.return_value = {"dashboard": modified_remote}
            client.update_dashboard.return_value = {"uid": d0.uid, "version": 2}
            plan_upd = sync_dashboards([d0], client, reg_path, backup_dir=bak_dir, dry_run=False)
            self.assertEqual(plan_upd.items[0].action, "update")
            self.assertEqual(client.update_dashboard.call_count, 1)

            # Existing unmanaged dashboard -> conflict_unmanaged (never overwritten)
            reg_unmanaged = root / "reg2.json"
            client.get_dashboard.return_value = {"dashboard": d0.document}
            client.update_dashboard.reset_mock()
            plan_conflict = sync_dashboards([d0], client, reg_unmanaged, backup_dir=bak_dir, dry_run=False)
            self.assertEqual(plan_conflict.items[0].action, "conflict_unmanaged")
            self.assertEqual(client.update_dashboard.call_count, 0)

            # Missing from desired tracked without deleting
            upsert_registry_records(
                reg_path,
                [ManagedDashboardRecord(uid="old-managed", title="Old", dashboard_type="individual_vm", local_file="old.json")],
                backup_dir=bak_dir,
            )
            plan_missing = sync_dashboards([d0], client, reg_path, backup_dir=bak_dir, dry_run=True)
            self.assertIn("old-managed", plan_missing.missing_from_desired)
            self.assertEqual(client.delete_dashboard.call_count, 0)


if __name__ == "__main__":
    unittest.main()
