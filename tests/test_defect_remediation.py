"""Regression tests for the remediated defects and design gaps (all offline)."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import yaml

from proxmox_mon.alert_rules import build_rule_bundles
from proxmox_mon.dashboard_generator import generate_dashboards
from proxmox_mon.dashboard_models import DashboardValidationError, validate_dashboard_json
from proxmox_mon.exporter_profiles import load_exporter_profiles
from proxmox_mon.metric_compatibility import parse_prometheus_exposition, validate_exporter_metrics

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "metrics"
PVE_EXPORTER_OUTPUT = (FIXTURES / "pve_exporter_3.4.3.prom").read_text(encoding="utf-8")
WINDOWS_OUTPUT = (FIXTURES / "windows_exporter_0.29.2.prom").read_text(encoding="utf-8")


def _rules() -> dict[str, dict]:
    return {
        r["alert"]: r
        for doc in build_rule_bundles().values()
        for g in doc["groups"]
        for r in g["rules"]
    }


def _all_exprs() -> list[str]:
    exprs = [r["expr"] for r in _rules().values()]
    for dash in generate_dashboards():
        exprs += [t["expr"] for p in dash.document["panels"] for t in p["targets"]]
    return exprs


class TestProxmoxClusterParameter(unittest.TestCase):
    def test_pve_scrape_job_enables_cluster_collectors(self):
        doc = yaml.safe_load((ROOT / "config" / "prometheus.yml.example").read_text(encoding="utf-8"))
        jobs = {j["job_name"]: j for j in doc["scrape_configs"]}
        # pve-exporter treats "0", "false" and "" as disabled.
        self.assertEqual(jobs["proxmox-pve"]["params"]["cluster"], ["1"])
        self.assertIn("pve-exporter", jobs)


class TestExporterVersusScrapedLabels(unittest.TestCase):
    def test_real_exporter_output_is_valid_without_host_id(self):
        self.assertNotIn("host_id", PVE_EXPORTER_OUTPUT)
        report = validate_exporter_metrics("pve-exporter", PVE_EXPORTER_OUTPUT, expected_host_id="pve-lab-01")
        self.assertTrue(report.compatible, report.to_dict()["issues"])

    def test_scraped_representation_requires_host_id(self):
        report = validate_exporter_metrics("pve-exporter", PVE_EXPORTER_OUTPUT, scraped=True)
        self.assertFalse(report.compatible)
        scraped = re.sub(r'\{id="', '{host_id="pve-lab-01",id="', PVE_EXPORTER_OUTPUT)
        ok = validate_exporter_metrics("pve-exporter", scraped, expected_host_id="pve-lab-01", scraped=True)
        self.assertTrue(ok.compatible, ok.to_dict()["issues"])

    def test_exporter_id_label_and_metrics_are_still_required(self):
        no_id = PVE_EXPORTER_OUTPUT.replace('pve_up{id="qemu/101"}', "pve_up")
        self.assertFalse(validate_exporter_metrics("pve-exporter", no_id).compatible)
        no_up = "\n".join(line for line in PVE_EXPORTER_OUTPUT.splitlines() if not line.startswith("pve_up"))
        self.assertFalse(validate_exporter_metrics("pve-exporter", no_up).compatible)


class TestWindowsMetricNames(unittest.TestCase):
    def test_fixture_is_compatible_without_alias_fallback(self):
        report = validate_exporter_metrics("windows_exporter", WINDOWS_OUTPUT, version="0.29.2")
        self.assertTrue(report.compatible)
        self.assertEqual(report.warn_count, 0)

    def test_every_queried_windows_metric_exists_in_fixture(self):
        available = {s.metric for s in parse_prometheus_exposition(WINDOWS_OUTPUT).samples}
        used = {m for e in _all_exprs() for m in re.findall(r"\bwindows_[a-z0-9_]+", e)}
        self.assertTrue(used)
        self.assertEqual(used - available, set())

    def test_every_queried_pve_metric_exists_in_exporter_output(self):
        available = {s.metric for s in parse_prometheus_exposition(PVE_EXPORTER_OUTPUT).samples}
        # Served on the exporter's own /metrics, not on /pve.
        available |= {"pve_request_errors_total", "pve_collection_duration_seconds_sum",
                      "pve_collection_duration_seconds_count"}
        used = {m for e in _all_exprs() for m in re.findall(r"\bpve_[a-z0-9_]+", e)}
        self.assertEqual(used - available, set())


class TestAlertDesign(unittest.TestCase):
    def test_required_alerts_exist_once(self):
        names = [r["alert"] for d in build_rule_bundles().values() for g in d["groups"] for r in g["rules"]]
        self.assertEqual(len(names), len(set(names)))
        for required in ("ProxmoxStorageHighUsage", "PrometheusTargetMissing", "PrometheusScrapeFailure",
                         "PrometheusScrapeDurationHigh", "ProxmoxHostDown", "PveExporterDown",
                         "ProxmoxMonitoringTargetDown", "GuestExporterStaleMetrics"):
            self.assertIn(required, names)

    def test_every_alert_is_actionable(self):
        for name, rule in _rules().items():
            self.assertIn(rule["labels"]["severity"], ("warning", "critical"), name)
            self.assertTrue(rule["for"], name)
            self.assertTrue(rule["annotations"]["summary"], name)
            self.assertTrue(rule["annotations"]["description"], name)

    def test_host_and_exporter_alerts_are_distinct(self):
        rules = _rules()
        exprs = {rules[n]["expr"] for n in ("ProxmoxHostDown", "PveExporterDown", "ProxmoxMonitoringTargetDown")}
        self.assertEqual(len(exprs), 3)

    def test_stale_alert_does_not_rely_on_sample_age(self):
        self.assertNotIn("timestamp(", _rules()["GuestExporterStaleMetrics"]["expr"])


class TestGuestIdentifierConsistency(unittest.TestCase):
    def test_no_vmid_label_anywhere(self):
        for name, rule in _rules().items():
            text = json.dumps(rule)
            self.assertNotRegex(text, r"labels\.vmid|\bvmid\s*[=!]~?", name)
        for expr in _all_exprs():
            self.assertNotRegex(expr, r"\bvmid\s*[=!]~?")


class TestCommittedArtifactsMatchGenerators(unittest.TestCase):
    def test_rule_files(self):
        for name, doc in build_rule_bundles().items():
            for folder in ("prometheus/rules", "staging/prometheus/alerts"):
                on_disk = yaml.safe_load((ROOT / folder / name).read_text(encoding="utf-8"))
                self.assertEqual(on_disk, doc, f"{folder}/{name} is stale")

    def test_consolidated_rule_example(self):
        on_disk = yaml.safe_load((ROOT / "config" / "alert_rules.yml.example").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["groups"], [g for d in build_rule_bundles().values() for g in d["groups"]])

    def test_dashboard_files(self):
        generated = {d.uid: d.document for d in generate_dashboards()}
        on_disk = {p.stem: json.loads(p.read_text(encoding="utf-8"))
                   for p in (ROOT / "grafana" / "dashboards").glob("*.json")}
        self.assertEqual(on_disk, generated)


class TestDatasourceSelection(unittest.TestCase):
    def test_dashboards_use_selectable_datasource(self):
        for dash in generate_dashboards():
            self.assertNotIn("prometheus-main", json.dumps(dash.document), dash.uid)
            self.assertEqual(dash.document["templating"]["list"][0]["type"], "datasource", dash.uid)

    def test_dangling_variable_reference_is_rejected(self):
        doc = json.loads(json.dumps(generate_dashboards()[0].document))
        doc["templating"]["list"] = doc["templating"]["list"][1:]
        with self.assertRaises(DashboardValidationError):
            validate_dashboard_json(doc)

    def test_fixed_uid_can_still_be_pinned(self):
        for dash in generate_dashboards(datasource_uid="my-prom"):
            self.assertNotIn("${datasource}", json.dumps(dash.document))


class TestListenAddressExamples(unittest.TestCase):
    def test_default_is_loopback_and_remote_example_is_not_wildcard(self):
        for p in load_exporter_profiles(ROOT / "config" / "exporters.example.yaml").values():
            self.assertEqual(p.listen_address, "127.0.0.1")
        remote = load_exporter_profiles(ROOT / "config" / "exporters.remote-scrape.example.yaml")
        for p in remote.values():
            self.assertNotIn(p.listen_address, ("127.0.0.1", "0.0.0.0", "::"))  # nosec B104


if __name__ == "__main__":
    unittest.main()
