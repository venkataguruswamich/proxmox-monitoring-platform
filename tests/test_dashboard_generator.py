import json
import tempfile
import unittest

from proxmox_mon.dashboard_generator import (
    UID_EXPORTER_HEALTH,
    UID_INFRA_OVERVIEW,
    UID_LINUX_VMS,
    UID_NODE_OVERVIEW,
    UID_PROMETHEUS,
    UID_WINDOWS_VMS,
    build_individual_vm_dashboard,
    generate_dashboards,
    write_dashboards,
)
from proxmox_mon.dashboard_models import (
    DashboardValidationError,
    validate_dashboard_json,
)
from proxmox_mon.models import DiscoveredGuest


class TestDashboardGenerator(unittest.TestCase):
    def test_standard_six_dashboards_and_determinism(self):
        d1 = generate_dashboards(datasource_uid="prom-custom")
        d2 = generate_dashboards(datasource_uid="prom-custom")
        uids = [d.uid for d in d1]
        self.assertEqual(
            uids,
            [UID_INFRA_OVERVIEW, UID_NODE_OVERVIEW, UID_LINUX_VMS, UID_WINDOWS_VMS, UID_PROMETHEUS, UID_EXPORTER_HEALTH],
        )
        self.assertEqual(
            json.dumps([d.document for d in d1], sort_keys=True),
            json.dumps([d.document for d in d2], sort_keys=True),
        )
        for d in d1:
            validate_dashboard_json(d.document, label=d.uid, required_datasource_uid="prom-custom")

    def test_individual_vm_rename_invariance_stopped_and_lxc_excluded(self):
        vm_old = DiscoveredGuest(
            pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
            vmid=101, name="old-name", guest_type="qemu", status="stopped", os_family="linux",
        )
        vm_renamed = DiscoveredGuest(
            pve_host_id="exfservps1", pve_host="192.0.2.99", node_name="EXFSERVPS1",
            vmid=101, name="new-name", guest_type="qemu", status="running", os_family="linux",
        )
        lxc = DiscoveredGuest(
            pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
            vmid=201, name="dns-ct", guest_type="lxc", status="running", os_family="linux",
        )
        d_old = build_individual_vm_dashboard(vm_old)
        d_new = build_individual_vm_dashboard(vm_renamed)
        self.assertEqual(d_old.uid, d_new.uid)
        self.assertIn("stopped", d_old.document["description"].lower())

        with self.assertRaises(ValueError):
            build_individual_vm_dashboard(lxc)

        all_d = generate_dashboards(
            guests=[vm_old, lxc],
            include_individual_vms=True,
        )
        self.assertEqual(len(all_d), 7)

        # Disabled guest excluded
        disabled = generate_dashboards(
            guests=[vm_old],
            include_individual_vms=True,
            disabled_guest_keys={("exfservps1", 101)},
        )
        self.assertEqual(len(disabled), 6)

    def test_validation_rejects_missing_ds_and_secret_keys(self):
        bad = {"uid": "x", "title": "X", "schemaVersion": 39, "panels": [{"id": 1, "api_token": "leak"}]}
        with self.assertRaises(DashboardValidationError):
            validate_dashboard_json(bad)

        no_ds = {"uid": "x", "title": "X", "schemaVersion": 39, "panels": [{"id": 1}]}
        with self.assertRaises(DashboardValidationError):
            validate_dashboard_json(no_ds, required_datasource_uid="prometheus-main")

    def test_write_dashboards_creates_valid_json_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = write_dashboards(generate_dashboards(), tmp)
            self.assertEqual(len(paths), 6)
            for p in paths:
                doc = json.loads(p.read_text(encoding="utf-8"))
                validate_dashboard_json(doc, label=p.name)


if __name__ == "__main__":
    unittest.main()
