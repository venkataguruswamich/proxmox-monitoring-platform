import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("merge_prometheus", REPO_ROOT / "deploy" / "merge_prometheus.py")
merge_prometheus = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(merge_prometheus)

EXISTING = {
    "global": {"external_labels": {"environment": "internal"}},
    "scrape_configs": [
        {"job_name": "prometheus", "static_configs": [{"targets": ["prometheus:9090"]}]},
        {"job_name": "manual", "static_configs": [{"targets": ["192.0.2.5:9100"]}]},
        {"job_name": "proxmox", "static_configs": [{"targets": ["192.0.2.6"]}]},
    ],
}


class TestDeployTargets(unittest.TestCase):
    def test_node_targets_carry_dashboard_labels(self):
        entries = json.loads((REPO_ROOT / "deploy" / "proxmox-nodes.json").read_text(encoding="utf-8"))
        for entry in entries:
            self.assertLessEqual({"host_id", "node_name", "environment"}, set(entry["labels"]))


class TestMergePrometheus(unittest.TestCase):
    def setUp(self):
        self.project = yaml.safe_load((REPO_ROOT / "config" / "prometheus.yml.example").read_text(encoding="utf-8"))

    def test_keeps_existing_jobs_and_adds_missing_ones(self):
        merged = merge_prometheus.merge(EXISTING, self.project, ("proxmox",))
        names = [j["job_name"] for j in merged["scrape_configs"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertNotIn("proxmox", names)
        self.assertIn("manual", names)
        self.assertIn("proxmox-pve", names)
        self.assertEqual(merged["scrape_configs"][0], EXISTING["scrape_configs"][0])
        self.assertEqual(merged["global"], EXISTING["global"])
        self.assertEqual(merged["rule_files"], self.project["rule_files"])

    def test_refuses_to_overwrite_or_drop_unknown_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "in.yml", Path(tmp) / "out.yml"
            src.write_text(yaml.safe_dump(EXISTING), encoding="utf-8")
            project = str(REPO_ROOT / "config" / "prometheus.yml.example")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(merge_prometheus.main([str(src), project, str(src)]), 2)
                self.assertEqual(merge_prometheus.main([str(src), project, str(out), "--drop", "nope"]), 2)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
