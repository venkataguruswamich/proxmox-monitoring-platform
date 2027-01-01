"""Offline test of scripts/stage8/pve_node.sh with stub system commands (no Proxmox involved)."""

from __future__ import annotations

import hashlib
import io
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "stage8" / "pve_node.sh"

PVEUM = r'''#!/usr/bin/env bash
db="$STUB"; echo "pveum $*" >> "$db/calls"
case "$1 $2 $3" in
  "user list "*)    [ -e "$db/user" ] && echo '[{"userid":"pmp-monitor@pve"}]' || echo '[]' ;;
  "user add "*)     touch "$db/user" ;;
  "user delete "*)  rm "$db/user" ;;
  "user token list") [ -e "$db/token" ] && echo '[{"tokenid":"exporter"}]' || echo '[]' ;;
  "user token add") touch "$db/token"; echo '{"value":"synthetic-secret"}' ;;
  "user token remove") rm "$db/token" ;;
esac
'''

STUBS = {
    "pveum": PVEUM,
    "id": '#!/bin/sh\n[ "$1" = "-u" ] && { echo 0; exit 0; }\n[ -e "$STUB/sysuser" ]\n',
    "useradd": '#!/bin/sh\ntouch "$STUB/sysuser"\n',
    "userdel": '#!/bin/sh\nrm "$STUB/sysuser"\n',
    "ip": '#!/bin/sh\necho "2: vmbr0    inet ${STUB_IP}/24 brd x scope global vmbr0"\n',
    "ss": '#!/bin/sh\n[ -e "$STUB/port" ] && echo LISTEN || true\n',
    "curl": "#!/bin/sh\nexit 0\n",
    "systemctl": '#!/bin/sh\necho "systemctl $*" >> "$STUB/calls"\n',
}


class TestStage8Script(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.stub = self.dir / "stub"
        bin_dir = self.dir / "bin"
        self.root = self.dir / "root"
        for d in (self.stub, bin_dir, self.root):
            d.mkdir()
        for name, body in STUBS.items():
            (bin_dir / name).write_text(body, encoding="utf-8")
            (bin_dir / name).chmod(0o755)
        self.tarball = self.dir / "ne.tar.gz"
        with tarfile.open(self.tarball, "w:gz") as tar:
            info = tarfile.TarInfo("node_exporter-x/node_exporter")
            info.size = 4
            tar.addfile(info, io.BytesIO(b"fake"))
        self.env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", STUB=str(self.stub),
                        STUB_IP="192.168.10.6", PMP_ROOT=str(self.root),
                        NODE_EXPORTER_SHA256=hashlib.sha256(self.tarball.read_bytes()).hexdigest())

    def run_script(self, *args, **env):
        return subprocess.run(["bash", str(SCRIPT), *args], env=dict(self.env, **env),
                              capture_output=True, text=True, check=False)

    def files(self):
        return sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*") if p.is_file())

    def test_plan_changes_nothing(self):
        self.assertEqual(self.run_script("plan").returncode, 0)
        self.assertEqual(self.files(), [])

    def test_apply_is_idempotent_and_rollback_removes_everything(self):
        for _ in range(2):
            result = self.run_script("apply", str(self.tarball))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("synthetic-secret", result.stdout + result.stderr)
        calls = (self.stub / "calls").read_text()
        self.assertEqual(calls.count("pveum user add"), 1)
        self.assertEqual(calls.count("pveum user token add"), 1)
        token = self.root / "var/lib/pmp-stage8/token.json"
        self.assertEqual(token.stat().st_mode & 0o777, 0o600)
        unit = (self.root / "etc/systemd/system/pmp-node-exporter.service").read_text()
        self.assertIn("IPAddressAllow=192.168.10.23", unit)
        result = self.run_script("verify")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_script("rollback")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.files(), [])
        self.assertEqual(sorted(p.name for p in self.stub.iterdir()), ["calls"])

    def test_refuses_wrong_host(self):
        result = self.run_script("apply", str(self.tarball), STUB_IP="192.168.10.5")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.files(), [])

    def test_refuses_bad_checksum_busy_port_and_foreign_user(self):
        for setup, env in ((None, {"NODE_EXPORTER_SHA256": "0" * 64}), ("port", {}), ("user", {})):
            with self.subTest(setup=setup or "checksum"):
                if setup:
                    (self.stub / setup).touch()
                self.assertNotEqual(self.run_script("apply", str(self.tarball), **env).returncode, 0)
                self.assertNotIn("pveum user add", (self.stub / "calls").read_text()
                                 if (self.stub / "calls").exists() else "")
                if setup:
                    (self.stub / setup).unlink()


if __name__ == "__main__":
    unittest.main()
