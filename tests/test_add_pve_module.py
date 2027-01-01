import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("add_pve_module", REPO_ROOT / "deploy" / "add_pve_module.py")
add_pve_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(add_pve_module)


class TestAddPveModule(unittest.TestCase):
    def test_keeps_existing_modules_is_rerunnable_and_prints_no_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "certs").mkdir()
            (base / "pve.yml").write_text("default: {user: existing}\n", encoding="utf-8")
            (base / "certs" / "pve-root-ca.pem").write_text("CA-ONE\n", encoding="utf-8")
            (base / "ca.pem").write_text("CA-TWO\n", encoding="utf-8")
            token = {"full-tokenid": "u@pve!exporter", "value": "dummy-secret"}
            (base / "token.json").write_text(json.dumps(token), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                for _ in range(2):
                    args = [str(base / "token.json"), str(base / "ca.pem"), "pve-4", "--base", tmp]
                    self.assertEqual(add_pve_module.main(args), 0)
            config = yaml.safe_load((base / "pve.yml").read_text(encoding="utf-8"))
            self.assertEqual(list(config), ["default", "pve-4"])
            self.assertEqual(config["pve-4"]["token_name"], "exporter")
            self.assertEqual((base / "certs" / "pve-root-ca.pem").read_text(encoding="utf-8"), "CA-ONE\nCA-TWO\n")
            self.assertNotIn("dummy-secret", out.getvalue())


if __name__ == "__main__":
    unittest.main()
