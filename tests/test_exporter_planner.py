import json
import unittest
from dataclasses import replace

from proxmox_mon.exporter_models import ExporterTargetSpec
from proxmox_mon.exporter_planner import plan_exporter_installation
from proxmox_mon.exporter_profiles import default_exporter_profiles
from proxmox_mon.exporter_validator import validate_exporter_plan_dict


class TestExporterPlanner(unittest.TestCase):
    def setUp(self):
        self.profiles = default_exporter_profiles()

    def test_linux_install_noop_upgrade_unhealthy_and_idempotency(self):
        lp = self.profiles["linux_node_exporter"]
        p_install = plan_exporter_installation(
            ExporterTargetSpec(target_id="vm-101", os_family="linux", architecture="amd64", profile_name=lp.name),
            lp,
        )
        self.assertEqual(p_install.status, "install")
        self.assertEqual(p_install.desired_version, "1.10.2")
        self.assertEqual(validate_exporter_plan_dict(p_install.to_dict()), [])
        self.assertEqual(
            json.dumps(p_install.to_dict(), sort_keys=True),
            json.dumps(
                plan_exporter_installation(
                    ExporterTargetSpec(target_id="vm-101", os_family="linux", architecture="amd64", profile_name=lp.name),
                    lp,
                ).to_dict(),
                sort_keys=True,
            ),
        )

        p_noop = plan_exporter_installation(
            ExporterTargetSpec(target_id="vm-101", os_family="linux", architecture="arm64", profile_name=lp.name, installed_version="1.10.2", service_healthy=True),
            lp,
        )
        self.assertEqual(p_noop.status, "noop")

        p_upgrade = plan_exporter_installation(
            ExporterTargetSpec(target_id="vm-101", os_family="linux", architecture="amd64", profile_name=lp.name, installed_version="1.9.0"),
            lp,
        )
        self.assertEqual(p_upgrade.status, "upgrade")
        self.assertTrue(len(p_upgrade.rollback_steps) > 0)

        p_unhealthy = plan_exporter_installation(
            ExporterTargetSpec(target_id="vm-101", os_family="linux", architecture="amd64", profile_name=lp.name, installed_version="1.10.2", service_healthy=False),
            lp,
        )
        self.assertEqual(p_unhealthy.status, "service_unhealthy")

    def test_windows_proxmox_conflicts_and_unsupported(self):
        wp = self.profiles["windows_exporter"]
        p_win = plan_exporter_installation(
            ExporterTargetSpec(target_id="vm-201", os_family="windows", architecture="amd64", profile_name=wp.name),
            wp,
        )
        self.assertEqual(p_win.status, "install")
        self.assertEqual(p_win.port, 9182)
        self.assertTrue(any("Defender" in w for w in p_win.warnings))

        pp = self.profiles["proxmox_exporter_plan"]
        p_pve = plan_exporter_installation(
            ExporterTargetSpec(target_id="exfservps1", os_family="proxmox", architecture="amd64", profile_name=pp.name),
            pp,
        )
        self.assertEqual(p_pve.status, "plan_only")

        lp = self.profiles["linux_node_exporter"]
        self.assertEqual(
            plan_exporter_installation(
                ExporterTargetSpec(target_id="x", os_family="freebsd", architecture="amd64", profile_name=lp.name),
                lp,
            ).status,
            "unsupported_os",
        )
        self.assertEqual(
            plan_exporter_installation(
                ExporterTargetSpec(target_id="x", os_family="linux", architecture="riscv64", profile_name=lp.name),
                lp,
            ).status,
            "unsupported_arch",
        )
        self.assertEqual(
            plan_exporter_installation(
                ExporterTargetSpec(target_id="x", os_family="linux", architecture="amd64", profile_name=lp.name, has_custom_config=True),
                lp,
            ).status,
            "config_conflict",
        )
        self.assertEqual(
            plan_exporter_installation(
                ExporterTargetSpec(target_id="x", os_family="linux", architecture="amd64", profile_name=lp.name, port_override=99999),
                lp,
            ).status,
            "validation_failed",
        )

    def test_wildcard_listen_address_generates_security_warning(self):
        for address in ("0.0.0.0", "::"):
            with self.subTest(listen_address=address):
                profile = replace(
                    self.profiles["linux_node_exporter"],
                    listen_address=address,
                )
                plan = plan_exporter_installation(
                    ExporterTargetSpec(
                        target_id="vm-wildcard",
                        os_family="linux",
                        architecture="amd64",
                        profile_name=profile.name,
                    ),
                    profile,
                )
                self.assertTrue(
                    any(
                        f"Listen address {address} binds all interfaces" in warning
                        for warning in plan.warnings
                    )
                )

    def test_loopback_listen_address_does_not_generate_wildcard_warning(self):
        for address in ("127.0.0.1", "::1"):
            with self.subTest(listen_address=address):
                profile = replace(
                    self.profiles["linux_node_exporter"],
                    listen_address=address,
                )
                plan = plan_exporter_installation(
                    ExporterTargetSpec(
                        target_id="vm-loopback",
                        os_family="linux",
                        architecture="amd64",
                        profile_name=profile.name,
                    ),
                    profile,
                )
                self.assertFalse(
                    any("binds all interfaces" in warning for warning in plan.warnings)
                )


if __name__ == "__main__":
    unittest.main()
