"""Offline end-to-end cross-module integration tests (Milestones 1–5)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

import yaml

from proxmox_mon.alert_rules import validate_rules_document, write_all_alert_rules
from proxmox_mon.artifact_integrity import ArtifactIntegrityError, verify_artifact_sha256
from proxmox_mon.dashboard_generator import generate_dashboards, write_dashboards
from proxmox_mon.dashboard_models import DashboardValidationError, validate_dashboard_json
from proxmox_mon.dashboard_registry import load_registry
from proxmox_mon.dashboard_sync import sync_dashboards
from proxmox_mon.exporter_executor import MockExporterExecutor
from proxmox_mon.exporter_models import ExporterTargetSpec, ManagedExporterRecord
from proxmox_mon.exporter_planner import plan_exporter_installation
from proxmox_mon.exporter_profiles import default_exporter_profiles
from proxmox_mon.exporter_registry import load_exporter_registry, upsert_exporter_records
from proxmox_mon.exporter_rollback import build_rollback_plan
from proxmox_mon.exporter_validator import validate_mocked_exporter_health
from proxmox_mon.models import (
    DiscoveredGuest,
    DiscoveredNode,
    HostDiscoveryResult,
)
from proxmox_mon.profile_manager import ProfileConfig, default_profiles
from proxmox_mon.reports import render_csv_report, render_json_report
from proxmox_mon.target_generator import generate_targets
from proxmox_mon.target_sync import TargetSyncError, sync_targets, validate_file_sd_payload


class TestEndToEndIntegration(unittest.TestCase):
    def _mock_discovery_results(self) -> list[HostDiscoveryResult]:
        return [
            HostDiscoveryResult(
                pve_host_id="exfservps1",
                hostname="EXFSERVPS1",
                address="192.0.2.1",
                pve_version="9.1.0",
                reachable=True,
                nodes=(
                    DiscoveredNode(
                        pve_host_id="exfservps1",
                        pve_host="192.0.2.1",
                        node_name="EXFSERVPS1",
                        status="online",
                        max_cpu=16,
                    ),
                ),
                guests=(
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=101, name="ubuntu-app", guest_type="qemu", status="running",
                        os_family="linux", guest_ip="192.0.2.101", ip_resolution_status="resolved",
                    ),
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=102, name="win-app", guest_type="qemu", status="running",
                        os_family="windows", guest_ip="192.0.2.102", ip_resolution_status="resolved",
                    ),
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=103, name="stopped-linux", guest_type="qemu", status="stopped",
                        os_family="linux", guest_ip=None, ip_resolution_status="unresolved",
                        ip_resolution_reason="guest status is stopped",
                    ),
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=104, name="missing-ip-linux", guest_type="qemu", status="running",
                        os_family="linux", guest_ip=None, ip_resolution_status="unresolved",
                        ip_resolution_reason="guest agent unavailable or disabled",
                    ),
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=105, name="dup-ip-linux", guest_type="qemu", status="running",
                        os_family="linux", guest_ip="192.0.2.101", ip_resolution_status="resolved",
                    ),
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=106, name="other-appliance", guest_type="qemu", status="running",
                        os_family="other", guest_ip="192.0.2.106", ip_resolution_status="resolved",
                    ),
                    DiscoveredGuest(
                        pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                        vmid=201, name="lxc-proxy", guest_type="lxc", status="running",
                        os_family="linux",
                    ),
                ),
            ),
            HostDiscoveryResult(
                pve_host_id="pve-host2",
                hostname="NODE2",
                address="192.0.2.2",
                reachable=False,
                error="Unable to reach Proxmox host pve-host2",
                error_type="ProxmoxUnreachableError",
            ),
        ]

    def test_full_pipeline_offline_and_idempotent(self):
        results = self._mock_discovery_results()
        all_guests = [g for r in results for g in r.guests]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            targets_dir = root / "targets"
            rules_dir = root / "rules"
            grafana_dir = root / "grafana"
            bak_dir = root / "backups"
            dash_reg = root / "dashboard_registry.json"
            exp_reg = root / "exporter_registry.json"

            # 1-2. Reports (JSON & CSV)
            inv_json = json.loads(render_json_report(results))
            self.assertEqual(inv_json["summary"]["total_hosts"], 2)
            self.assertEqual(inv_json["summary"]["unreachable_hosts"], 1)
            csv_out = render_csv_report(results)
            self.assertIn("ubuntu-app", csv_out)
            self.assertIn("pve-host2", csv_out)

            # 3-4. Prometheus targets + idempotent sync
            gen = generate_targets(results, ProfileConfig(profiles=default_profiles()))
            self.assertEqual(len(gen.linux_targets), 1)
            self.assertEqual(len(gen.windows_targets), 1)
            self.assertEqual(len(gen.proxmox_node_targets), 1)
            self.assertEqual({c.guest_id for c in gen.invalid}, {"vm-105"})
            self.assertTrue({"vm-103", "vm-104", "vm-106"}.issubset({c.guest_id for c in gen.unresolved}))

            t_plan1 = sync_targets(gen, targets_dir, backup_dir=bak_dir, dry_run=False)
            self.assertTrue(t_plan1.applied)
            t_plan2 = sync_targets(gen, targets_dir, backup_dir=bak_dir, dry_run=False)
            self.assertEqual(t_plan2.backups_created, ())

            # Invalid target payload rejected
            with self.assertRaises(TargetSyncError):
                validate_file_sd_payload([{"targets": ["not-valid-dup"], "labels": {}}, {"targets": ["not-valid-dup"], "labels": {}}], "dup.json")

            # 5. Alert rules
            rule_paths = write_all_alert_rules(rules_dir)
            self.assertEqual(len(rule_paths), 4)
            for rp in rule_paths:
                validate_rules_document(yaml.safe_load(rp.read_text(encoding="utf-8")), rp.name)

            # 6. Grafana dashboards (6 fleet + 6 QEMU individual; LXC excluded)
            dashboards = generate_dashboards(
                datasource_uid="prometheus-main",
                guests=all_guests,
                include_individual_vms=True,
            )
            self.assertEqual(len(dashboards), 12)
            written_dash = write_dashboards(dashboards, grafana_dir)
            self.assertEqual(len(written_dash), 12)

            # Invalid datasource UID check
            with self.assertRaises(DashboardValidationError):
                validate_dashboard_json(dashboards[0].document, required_datasource_uid="wrong-ds")

            # Sync dashboards to mocked Grafana + unmanaged conflict test + idempotency
            remote_store: dict[str, dict] = {}
            client = MagicMock()
            client.get_dashboard.side_effect = lambda uid: remote_store.get(uid)
            def _create(doc, folder_uid=None):
                remote_store[doc["uid"]] = {"dashboard": {**doc, "version": 1}}
                return {"uid": doc["uid"], "version": 1}
            client.create_dashboard.side_effect = _create

            # Simulate pre-existing unmanaged dashboard conflict on first UID
            conflict_uid = dashboards[0].uid
            remote_store[conflict_uid] = {"dashboard": {**dashboards[0].document, "title": "Manual"}}

            d_plan1 = sync_dashboards(dashboards, client, dash_reg, backup_dir=bak_dir, dry_run=False)
            self.assertEqual(d_plan1.items[0].action, "conflict_unmanaged")
            self.assertEqual(len(load_registry(dash_reg)), 11)

            # Re-run sync: all 11 managed dashboards unchanged, 0 updates, 0 deletes
            d_plan2 = sync_dashboards(dashboards, client, dash_reg, backup_dir=bak_dir, dry_run=False)
            self.assertTrue(all(i.action in ("unchanged", "conflict_unmanaged") for i in d_plan2.items))
            self.assertEqual(client.update_dashboard.call_count, 0)
            self.assertEqual(client.delete_dashboard.call_count, 0)

            # 7-9. Exporter planning, unsupported OS/arch, failed health check, rollback
            exp_profiles = default_exporter_profiles()
            linux_prof = exp_profiles["linux_node_exporter"]

            bad_os = plan_exporter_installation(
                ExporterTargetSpec(target_id="vm-106", os_family="other", architecture="amd64", profile_name=linux_prof.name),
                linux_prof,
            )
            bad_arch = plan_exporter_installation(
                ExporterTargetSpec(target_id="vm-101", os_family="linux", architecture="mips", profile_name=linux_prof.name),
                linux_prof,
            )
            self.assertEqual(bad_os.status, "unsupported_os")
            self.assertEqual(bad_arch.status, "unsupported_arch")

            ok_plan = plan_exporter_installation(
                ExporterTargetSpec(target_id="vm-101", os_family="linux", architecture="amd64", profile_name=linux_prof.name, installed_version="1.9.0"),
                linux_prof,
            )
            self.assertEqual(ok_plan.status, "upgrade")

            # Simulated failure and failed health validation
            exec_res = MockExporterExecutor(fail_targets={"vm-101"}).execute(ok_plan, dry_run=False, approved=True)
            self.assertFalse(exec_res.success)

            health = validate_mocked_exporter_health(ok_plan, service_state="failed", http_status=503, metrics_body="")
            self.assertFalse(health.valid)

            upsert_exporter_records(
                exp_reg,
                [
                    ManagedExporterRecord(
                        target_id="vm-101",
                        exporter="node_exporter",
                        os_family="linux",
                        architecture="amd64",
                        installed_version="1.10.2",
                        previous_version="1.9.0",
                        port=9100,
                        service_name="node_exporter.service",
                        install_dir="/opt/monitoring/exporters/node_exporter",
                    )
                ],
                backup_dir=bak_dir,
            )
            rb_plan = build_rollback_plan(load_exporter_registry(exp_reg)["vm-101"])
            self.assertTrue(rb_plan.valid)
            self.assertEqual(rb_plan.to_version, "1.9.0")

            # 10. Artifact SHA-256 verification
            import hashlib
            artifact = root / "node_exporter.tar.gz"
            artifact.write_bytes(b"mock-release-archive")
            digest = hashlib.sha256(b"mock-release-archive").hexdigest()
            self.assertTrue(verify_artifact_sha256(artifact, digest).verified)
            with self.assertRaises(ArtifactIntegrityError):
                verify_artifact_sha256(artifact, "0" * 64)


if __name__ == "__main__":
    unittest.main()
