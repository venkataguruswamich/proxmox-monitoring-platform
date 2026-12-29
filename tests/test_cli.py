import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from proxmox_mon.cli import build_parser, main
from proxmox_mon.models import DiscoveredGuest, HostDiscoveryResult

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestCli(unittest.TestCase):
    def test_all_required_commands_registered(self):
        parser = build_parser()
        required = {
            "discover",
            "report",
            "add-proxmox",
            "remove-proxmox",
            "install-exporters",
            "sync-targets",
            "sync-dashboards",
            "health-check",
            "backup",
            "rollback",
        }
        subparsers_action = next(
            a for a in parser._actions if a.dest == "command"
        )
        self.assertTrue(required.issubset(set(subparsers_action.choices.keys())))

    def test_health_check_on_example_config(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(
                ["--config", str(REPO_ROOT / "config" / "hosts.example.yaml"), "health-check"]
            )
        self.assertEqual(rc, 0)
        self.assertIn("config_ok", buf.getvalue())
        self.assertIn("10347", buf.getvalue())

    def test_backup_and_rollback_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "sample.yaml"
            bak_dir = root / "backups"
            target.write_text("k: original\n", encoding="utf-8")

            rc_bak = main(["backup", "--file", str(target), "--backup-dir", str(bak_dir)])
            self.assertEqual(rc_bak, 0)

            target.write_text("k: changed\n", encoding="utf-8")
            rc_dry = main(
                ["--dry-run", "rollback", "--target", str(target), "--backup-dir", str(bak_dir)]
            )
            self.assertEqual(rc_dry, 0)
            self.assertEqual(target.read_text(encoding="utf-8"), "k: changed\n")

            rc_rb = main(["rollback", "--target", str(target), "--backup-dir", str(bak_dir)])
            self.assertEqual(rc_rb, 0)
            self.assertEqual(target.read_text(encoding="utf-8"), "k: original\n")

    def test_discover_and_report_commands_mocked(self):
        fake_results = [
            HostDiscoveryResult(
                pve_host_id="exfservps1",
                hostname="EXFSERVPS1",
                address="192.0.2.1",
                pve_version="9.1.0",
                reachable=True,
                guests=(
                    DiscoveredGuest(
                        pve_host_id="exfservps1",
                        pve_host="192.0.2.1",
                        node_name="EXFSERVPS1",
                        vmid=101,
                        name="test-vl-linux",
                        guest_type="qemu",
                        status="running",
                        os_family="linux",
                        dashboard_uid="pve-vm-abcdef1234567890",
                    ),
                ),
            )
        ]
        with patch("proxmox_mon.cli.discover_all_hosts", return_value=fake_results):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["--config", str(REPO_ROOT / "config" / "hosts.example.yaml"), "discover"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(buf.getvalue())["summary"]["total_qemu_vms"], 1)

            with tempfile.TemporaryDirectory() as tmp:
                out_csv = Path(tmp) / "inv.csv"
                rc2 = main([
                    "--config",
                    str(REPO_ROOT / "config" / "hosts.example.yaml"),
                    "report",
                    "--format",
                    "csv",
                    "--output",
                    str(out_csv),
                ])
                self.assertEqual(rc2, 0)
                self.assertIn("test-vl-linux", out_csv.read_text(encoding="utf-8"))

    def test_add_and_remove_proxmox_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "hosts.yaml"
            bak_dir = root / "backups"
            cfg.write_text(
                (REPO_ROOT / "config" / "hosts.example.yaml").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            rc_add = main([
                "--config", str(cfg), "--yes",
                "add-proxmox",
                "--host-id", "lab-host",
                "--address", "192.0.2.50",
                "--backup-dir", str(bak_dir),
            ])
            self.assertEqual(rc_add, 0)
            rc_rem = main([
                "--config", str(cfg), "--yes",
                "remove-proxmox",
                "--host-id", "lab-host",
                "--backup-dir", str(bak_dir),
            ])
            self.assertEqual(rc_rem, 0)

    def test_cli_rejects_invalid_timeout_and_retries(self):
        cfg = str(REPO_ROOT / "config" / "hosts.example.yaml")
        self.assertEqual(main(["--config", cfg, "discover", "--timeout", "0"]), 2)
        self.assertEqual(main(["--config", cfg, "discover", "--timeout", "-1"]), 2)
        self.assertEqual(main(["--config", cfg, "discover", "--retries", "-1"]), 2)
        self.assertEqual(main(["--config", cfg, "report", "--timeout", "-2"]), 2)
        self.assertEqual(main(["--config", cfg, "report", "--retries", "-1"]), 2)

    def test_non_tty_without_yes_aborts_mutating_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "hosts.yaml"
            cfg.write_text(
                (REPO_ROOT / "config" / "hosts.example.yaml").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            with patch("sys.stdin.isatty", return_value=False):
                rc_add = main([
                    "--config", str(cfg),
                    "add-proxmox",
                    "--host-id", "unconfirmed",
                    "--address", "192.0.2.88",
                ])
                rc_rem = main([
                    "--config", str(cfg),
                    "remove-proxmox",
                    "--host-id", "exfservps1",
                ])
            self.assertEqual(rc_add, 1)
            self.assertEqual(rc_rem, 1)

    def test_sync_targets_cli_dry_run_and_apply_mocked(self):
        cfg = str(REPO_ROOT / "config" / "hosts.example.yaml")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "targets"
            bak_dir = Path(tmp) / "backups"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_dry = main([
                    "--config", cfg, "--dry-run",
                    "sync-targets", "--output-dir", str(out_dir), "--backup-dir", str(bak_dir),
                ])
            self.assertEqual(rc_dry, 0)
            self.assertTrue(json.loads(buf.getvalue())["dry_run"])

            # Non-TTY apply without --yes aborts
            with patch("sys.stdin.isatty", return_value=False):
                rc_abort = main([
                    "--config", cfg, "sync-targets", "--output-dir", str(out_dir),
                ])
            self.assertEqual(rc_abort, 1)

            # Invalid timeout
            self.assertEqual(main(["--config", cfg, "sync-targets", "--timeout", "0"]), 2)

            # Mocked apply
            fake_results = [
                HostDiscoveryResult(
                    pve_host_id="exfservps1",
                    hostname="EXFSERVPS1",
                    address="192.0.2.1",
                    reachable=True,
                    guests=(
                        DiscoveredGuest(
                            pve_host_id="exfservps1", pve_host="192.0.2.1", node_name="EXFSERVPS1",
                            vmid=101, name="ubuntu-web", guest_type="qemu", status="running",
                            os_family="linux", guest_ip="192.0.2.101",
                        ),
                    ),
                )
            ]
            with patch("proxmox_mon.cli.discover_all_hosts", return_value=fake_results):
                buf2 = io.StringIO()
                with redirect_stdout(buf2):
                    rc_apply = main([
                        "--config", cfg, "--yes",
                        "sync-targets", "--output-dir", str(out_dir), "--backup-dir", str(bak_dir),
                    ])
            self.assertEqual(rc_apply, 0)
            self.assertTrue(json.loads(buf2.getvalue())["applied"])
            self.assertTrue((out_dir / "linux.json").is_file())

    def test_dashboard_cli_commands(self):
        # validate-dashboards on generated grafana/dashboards
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc_val = main([
                "validate-dashboards",
                "--dir", str(REPO_ROOT / "grafana" / "dashboards"),
                "--datasource-uid", "prometheus-main",
            ])
        self.assertEqual(rc_val, 0)
        self.assertEqual(json.loads(buf.getvalue())["validated"], 4)

        # sync-dashboards --dry-run
        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc_dry = main(["--dry-run", "sync-dashboards"])
        self.assertEqual(rc_dry, 0)
        self.assertTrue(json.loads(buf2.getvalue())["dry_run"])

        # list-managed-dashboards on empty non-existent registry
        with tempfile.TemporaryDirectory() as tmp:
            buf3 = io.StringIO()
            with redirect_stdout(buf3):
                rc_list = main(["list-managed-dashboards", "--registry", str(Path(tmp) / "registry.json")])
            self.assertEqual(rc_list, 0)
            self.assertEqual(json.loads(buf3.getvalue())["count"], 0)

            # --include-individual-vms without --inventory-json returns exit code 2
            rc_missing = main(["--dry-run", "sync-dashboards", "--include-individual-vms"])
            self.assertEqual(rc_missing, 2)

            # --include-individual-vms with local inventory JSON fixture
            inv_path = Path(tmp) / "inventory.json"
            inv_path.write_text(
                json.dumps(
                    {
                        "hosts": [
                            {
                                "pve_host_id": "exfservps1",
                                "address": "192.0.2.1",
                                "guests": [
                                    {"vmid": 101, "name": "vm-orig", "guest_type": "qemu", "status": "running", "os_family": "linux"},
                                    {"vmid": 201, "name": "ct-ignored", "guest_type": "lxc", "status": "running", "os_family": "linux"},
                                    {"vmid": 0, "name": "bad-vmid", "guest_type": "qemu", "status": "running", "os_family": "linux"},
                                ],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            buf4 = io.StringIO()
            with redirect_stdout(buf4):
                rc_ind = main([
                    "--dry-run", "sync-dashboards",
                    "--include-individual-vms",
                    "--inventory-json", str(inv_path),
                ])
            self.assertEqual(rc_ind, 0)
            parsed4 = json.loads(buf4.getvalue())
            # 4 fleet + 1 valid QEMU VM (LXC and vmid=0 excluded)
            self.assertEqual(len(parsed4["dashboards"]), 5)
            uid_first = [d["uid"] for d in parsed4["dashboards"] if d["type"] == "individual_vm"][0]

            # Rename VM: UID must remain identical
            inv_data = json.loads(inv_path.read_text(encoding="utf-8"))
            inv_data["hosts"][0]["guests"][0]["name"] = "vm-renamed"
            inv_path.write_text(json.dumps(inv_data), encoding="utf-8")
            buf5 = io.StringIO()
            with redirect_stdout(buf5):
                main(["--dry-run", "sync-dashboards", "--include-individual-vms", "--inventory-json", str(inv_path)])
            uid_second = [d["uid"] for d in json.loads(buf5.getvalue())["dashboards"] if d["type"] == "individual_vm"][0]
            self.assertEqual(uid_first, uid_second)

    def test_exporter_cli_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_plan = main([
                    "plan-exporter-install",
                    "--target-id", "vm-101",
                    "--os", "linux",
                    "--arch", "amd64",
                    "--profile", "linux_node_exporter",
                    "--profiles-file", str(REPO_ROOT / "config" / "exporters.example.yaml"),
                    "--output", str(plan_path),
                ])
            self.assertEqual(rc_plan, 0)
            self.assertEqual(json.loads(buf.getvalue())["status"], "install")

            rc_val = main(["validate-exporter-plan", "--plan", str(plan_path)])
            self.assertEqual(rc_val, 0)

            # Non-TTY simulate-apply without --yes aborts
            with patch("sys.stdin.isatty", return_value=False):
                rc_abort = main([
                    "plan-exporter-install",
                    "--target-id", "vm-101",
                    "--os", "linux",
                    "--arch", "amd64",
                    "--profile", "linux_node_exporter",
                    "--simulate-apply",
                ])
            self.assertEqual(rc_abort, 1)

            # list-managed-exporters on empty registry
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc_list = main(["list-managed-exporters", "--registry", str(Path(tmp) / "exp_reg.json")])
            self.assertEqual(rc_list, 0)
            self.assertEqual(json.loads(buf2.getvalue())["count"], 0)

            # rollback-exporter missing target fails cleanly
            rc_rb = main(["rollback-exporter", "--target-id", "vm-101", "--registry", str(Path(tmp) / "exp_reg.json")])
            self.assertEqual(rc_rb, 2)


if __name__ == "__main__":
    unittest.main()
