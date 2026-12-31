"""Unit tests for Stage 1A offline Proxmox readiness engine."""

from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from proxmox_mon.models import DiscoveredNode, HostDiscoveryResult, ProxmoxHostConfig
from proxmox_mon.readiness import (
    validate_host_readiness,
    validate_hosts_readiness,
    validate_pve_version_format,
)
from proxmox_mon.readiness_models import MetricCompatibilityResult


def _make_host(**overrides) -> ProxmoxHostConfig:
    defaults: dict[str, object] = {
        "host_id": "pve-lab-01",
        "hostname": "pve-lab-01.example.test",
        "address": "192.0.2.11",
        "port": 8006,
        "node_name": "pve-lab-01",
        "expected_version": "9.1.0",
        "api_user": "monitoring@pve",
        "token_name": "${PVE_LAB_01_TOKEN_NAME}",
        "token_value": "${PVE_LAB_01_TOKEN_VALUE}",
        "exporter_module": "pve_lab_01",
        "tls_verify": True,
        "tls_ca_bundle": None,
        "tls_insecure_reason": None,
        "enabled": True,
    }
    defaults.update(overrides)
    return ProxmoxHostConfig(**defaults)  # type: ignore[arg-type]


def _find(report, check: str):
    return [f for f in report.findings if f.check == check]


class TestReadinessModels(unittest.TestCase):
    def test_metric_compatibility_result_serialization(self):
        result = MetricCompatibilityResult(
            exporter="node_exporter",
            metric="node_cpu_seconds_total",
            present=True,
            required=True,
            status="PASS",
        )
        self.assertEqual(
            result.to_dict(),
            {
                "exporter": "node_exporter",
                "metric": "node_cpu_seconds_total",
                "present": True,
                "required": True,
                "status": "PASS",
            },
        )


class TestReadinessValidation(unittest.TestCase):
    def test_valid_host_configuration_offline(self):
        host = _make_host()
        report = validate_host_readiness(host, mode="offline")
        self.assertTrue(report.ready)
        self.assertEqual(report.fail_count, 0)
        self.assertEqual(report.warn_count, 0)
        self.assertGreater(report.pass_count, 0)

    def test_missing_host_id(self):
        host = _make_host(host_id="   ")
        report = validate_host_readiness(host)
        self.assertFalse(report.ready)
        findings = _find(report, "config.host_id")
        self.assertEqual(findings[0].status, "FAIL")

    def test_invalid_address(self):
        host = _make_host(address="not valid address!!")
        report = validate_host_readiness(host)
        self.assertFalse(report.ready)
        self.assertEqual(_find(report, "config.address")[0].status, "FAIL")

    def test_invalid_port(self):
        host = _make_host(port=70000)
        report = validate_host_readiness(host)
        self.assertFalse(report.ready)
        self.assertEqual(_find(report, "config.port")[0].status, "FAIL")

    def test_invalid_expected_version_format(self):
        with self.assertRaises(ValueError):
            validate_pve_version_format("proxmox-v9")
        host = _make_host(expected_version="bad-version")
        report = validate_host_readiness(host)
        self.assertFalse(report.ready)
        self.assertEqual(_find(report, "config.expected_version")[0].status, "FAIL")

    def test_duplicate_host_id(self):
        h1 = _make_host(host_id="pve-dup", address="192.0.2.11", node_name="node-a", exporter_module="mod-a")
        h2 = _make_host(host_id="pve-dup", address="192.0.2.12", node_name="node-b", exporter_module="mod-b")
        reports = validate_hosts_readiness([h1, h2])
        self.assertEqual(len(reports), 2)
        for rep in reports:
            self.assertFalse(rep.ready)
            self.assertEqual(_find(rep, "uniqueness.host_id")[0].status, "FAIL")

    def test_duplicate_host_address_and_port(self):
        h1 = _make_host(host_id="pve-a", address="192.0.2.20", port=8006, node_name="node-a", exporter_module="mod-a")
        h2 = _make_host(host_id="pve-b", address="192.0.2.20", port=8006, node_name="node-b", exporter_module="mod-b")
        reports = validate_hosts_readiness([h1, h2])
        for rep in reports:
            self.assertFalse(rep.ready)
            self.assertEqual(_find(rep, "uniqueness.address")[0].status, "FAIL")
            self.assertEqual(_find(rep, "uniqueness.address_port")[0].status, "FAIL")

    def test_duplicate_node_name(self):
        h1 = _make_host(host_id="pve-a", address="192.0.2.21", node_name="same-node", exporter_module="mod-a")
        h2 = _make_host(host_id="pve-b", address="192.0.2.22", node_name="SAME-NODE", exporter_module="mod-b")
        reports = validate_hosts_readiness([h1, h2])
        for rep in reports:
            self.assertFalse(rep.ready)
            self.assertEqual(_find(rep, "uniqueness.node_name")[0].status, "FAIL")

    def test_duplicate_exporter_module(self):
        h1 = _make_host(host_id="pve-a", address="192.0.2.23", node_name="node-a", exporter_module="pve_shared")
        h2 = _make_host(host_id="pve-b", address="192.0.2.24", node_name="node-b", exporter_module="pve_shared")
        reports = validate_hosts_readiness([h1, h2])
        for rep in reports:
            self.assertFalse(rep.ready)
            self.assertEqual(_find(rep, "uniqueness.exporter_module")[0].status, "FAIL")

    def test_tls_verify_disabled_with_and_without_reason(self):
        host_no_reason = _make_host(tls_verify=False, tls_insecure_reason=None)
        rep_fail = validate_host_readiness(host_no_reason)
        self.assertFalse(rep_fail.ready)
        self.assertEqual(_find(rep_fail, "tls.verify")[0].status, "FAIL")

        host_with_reason = _make_host(tls_verify=False, tls_insecure_reason="isolated lab test")
        rep_warn = validate_host_readiness(host_with_reason)
        self.assertTrue(rep_warn.ready)
        self.assertEqual(_find(rep_warn, "tls.verify")[0].status, "WARN")

    def test_valid_custom_ca_bundle_configuration(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ca_file = Path(tmpdir) / "proxmox-ca.pem"
            ca_file.write_text("dummy-ca-bundle-content", encoding="utf-8")

            host = _make_host(tls_verify=True, tls_ca_bundle=str(ca_file))
            report = validate_host_readiness(host, check_ca_bundle_exists=True)
            self.assertTrue(report.ready)
            self.assertEqual(_find(report, "tls.ca_bundle")[0].status, "PASS")

            missing_host = _make_host(tls_verify=True, tls_ca_bundle=str(Path(tmpdir) / "missing.pem"))
            missing_report = validate_host_readiness(missing_host, check_ca_bundle_exists=True)
            self.assertFalse(missing_report.ready)
            self.assertEqual(_find(missing_report, "tls.ca_bundle")[0].status, "FAIL")

            relative_host = _make_host(tls_verify=True, tls_ca_bundle="certs/ca.pem")
            relative_report = validate_host_readiness(relative_host)
            self.assertFalse(relative_report.ready)
            self.assertEqual(_find(relative_report, "tls.ca_bundle")[0].status, "FAIL")

    def test_missing_credential_env_var_reference_in_live_mode(self):
        host = _make_host(
            token_name="${PVE_LAB_01_TOKEN_NAME}",
            token_value="${PVE_LAB_01_TOKEN_VALUE}",
        )
        live_report = validate_host_readiness(host, mode="live")
        self.assertFalse(live_report.ready)
        self.assertEqual(_find(live_report, "credential.token_name")[0].status, "FAIL")
        self.assertEqual(_find(live_report, "credential.token_value")[0].status, "FAIL")

    def test_offline_mode_with_credentials_not_supplied(self):
        host = _make_host(token_name="", token_value="")
        offline_report = validate_host_readiness(host, mode="offline")
        self.assertTrue(offline_report.ready)
        self.assertEqual(_find(offline_report, "credential.token_name")[0].status, "WARN")
        self.assertEqual(_find(offline_report, "credential.token_value")[0].status, "WARN")

        live_report = validate_host_readiness(host, mode="live")
        self.assertFalse(live_report.ready)
        self.assertEqual(_find(live_report, "credential.token_name")[0].status, "FAIL")
        self.assertEqual(_find(live_report, "credential.token_value")[0].status, "FAIL")

    def test_discovered_version_mismatch_and_match(self):
        host = _make_host(expected_version="9.1.0")
        mismatch_discovery = HostDiscoveryResult(
            pve_host_id="pve-lab-01",
            hostname="pve-lab-01.example.test",
            address="192.0.2.11",
            pve_version="8.2.4",
            reachable=True,
            nodes=(DiscoveredNode("pve-lab-01", "192.0.2.11", "pve-lab-01", "online"),),
        )
        rep_mismatch = validate_host_readiness(host, discovery=mismatch_discovery)
        self.assertFalse(rep_mismatch.ready)
        self.assertEqual(_find(rep_mismatch, "discovery.version")[0].status, "FAIL")
        self.assertEqual(rep_mismatch.pve_version, "8.2.4")

        match_discovery = replace(mismatch_discovery, pve_version="9.1.0")
        rep_match = validate_host_readiness(host, discovery=match_discovery)
        self.assertTrue(rep_match.ready)
        self.assertEqual(_find(rep_match, "discovery.version")[0].status, "PASS")

    def test_discovered_node_mismatch(self):
        host = _make_host(node_name="expected-node")
        discovery = HostDiscoveryResult(
            pve_host_id="pve-lab-01",
            hostname="pve-lab-01.example.test",
            address="192.0.2.11",
            pve_version="9.1.0",
            reachable=True,
            nodes=(DiscoveredNode("pve-lab-01", "192.0.2.11", "other-node", "online"),),
        )
        report = validate_host_readiness(host, discovery=discovery)
        self.assertFalse(report.ready)
        self.assertEqual(_find(report, "discovery.node_name")[0].status, "FAIL")

    def test_disabled_host_is_never_ready(self):
        host = _make_host(enabled=False)
        report = validate_host_readiness(host, mode="offline")
        self.assertFalse(report.ready)
        self.assertEqual(_find(report, "config.enabled")[0].status, "WARN")
        self.assertEqual(report.fail_count, 0)

    def test_secret_values_never_appear_in_serialized_output(self):
        synthetic_name = "readonly-placeholder-id"
        synthetic_value = "synthetic-non-real-value-for-redaction-check-000"
        host = _make_host(token_name=synthetic_name, token_value=synthetic_value)
        report = validate_host_readiness(host, mode="live")
        serialized = json.dumps(report.to_dict(), sort_keys=True)
        self.assertNotIn(synthetic_name, serialized)
        self.assertNotIn(synthetic_value, serialized)
        self.assertIn("redacted", serialized)

    def test_deterministic_report_serialization(self):
        h1 = _make_host(host_id="pve-02", address="192.0.2.12", node_name="node-02", exporter_module="mod-02")
        h2 = _make_host(host_id="pve-01", address="192.0.2.11", node_name="node-01", exporter_module="mod-01")
        out_a = json.dumps([r.to_dict() for r in validate_hosts_readiness([h1, h2])], sort_keys=True)
        out_b = json.dumps([r.to_dict() for r in validate_hosts_readiness([h2, h1])], sort_keys=True)
        self.assertEqual(out_a, out_b)


if __name__ == "__main__":
    unittest.main()
