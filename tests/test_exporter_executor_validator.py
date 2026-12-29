import unittest

from proxmox_mon.exporter_executor import ExporterExecutionError, MockExporterExecutor
from proxmox_mon.exporter_models import ExporterTargetSpec
from proxmox_mon.exporter_planner import plan_exporter_installation
from proxmox_mon.exporter_profiles import default_exporter_profiles
from proxmox_mon.exporter_validator import (
    validate_exporter_plan_dict,
    validate_mocked_exporter_health,
)


class TestExporterExecutorAndValidator(unittest.TestCase):
    def test_mock_executor_dry_run_approval_and_failure(self):
        lp = default_exporter_profiles()["linux_node_exporter"]
        plan = plan_exporter_installation(
            ExporterTargetSpec(target_id="vm-101", os_family="linux", architecture="amd64", profile_name=lp.name),
            lp,
        )
        ex = MockExporterExecutor(fail_targets={"vm-fail"})

        # Default dry-run
        r_dry = ex.execute(plan)
        self.assertTrue(r_dry.dry_run)
        self.assertTrue(r_dry.simulated)
        self.assertEqual(ex.executed_plans, [])

        # Apply without approval refused
        with self.assertRaises(ExporterExecutionError):
            ex.execute(plan, dry_run=False, approved=False)

        # Approved simulated apply succeeds
        r_ok = ex.execute(plan, dry_run=False, approved=True)
        self.assertTrue(r_ok.success)
        self.assertEqual(r_ok.resulting_version, "1.10.2")

        # Simulated failure target
        fail_plan = plan_exporter_installation(
            ExporterTargetSpec(target_id="vm-fail", os_family="linux", architecture="amd64", profile_name=lp.name),
            lp,
        )
        r_fail = ex.execute(fail_plan, dry_run=False, approved=True)
        self.assertFalse(r_fail.success)

        # Conflict plan refused
        conflict = plan_exporter_installation(
            ExporterTargetSpec(target_id="vm-c", os_family="linux", architecture="amd64", profile_name=lp.name, has_custom_config=True),
            lp,
        )
        r_conf = ex.execute(conflict, dry_run=False, approved=True)
        self.assertFalse(r_conf.success)
        self.assertEqual(r_conf.action_taken, "refused")

    def test_mocked_health_and_plan_validator(self):
        lp = default_exporter_profiles()["linux_node_exporter"]
        plan = plan_exporter_installation(
            ExporterTargetSpec(target_id="vm-101", os_family="linux", architecture="amd64", profile_name=lp.name),
            lp,
        )
        ok = validate_mocked_exporter_health(
            plan, service_state="active", http_status=200, metrics_body="# HELP node_cpu_seconds_total cpu\n"
        )
        self.assertTrue(ok.valid)

        bad = validate_mocked_exporter_health(
            plan, service_state="failed", http_status=503, metrics_body=""
        )
        self.assertFalse(bad.valid)
        self.assertEqual(len(bad.errors), 3)

        bad_doc = plan.to_dict()
        bad_doc["service_user"] = "root"
        self.assertTrue(any("root" in e for e in validate_exporter_plan_dict(bad_doc)))


if __name__ == "__main__":
    unittest.main()
