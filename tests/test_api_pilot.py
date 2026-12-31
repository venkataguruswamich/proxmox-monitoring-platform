"""Mocked offline tests for Stage 4A single-host Proxmox API pilot preparation."""

from __future__ import annotations

import contextlib
import io
import json
import os
import socket
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

from proxmox_mon.api_pilot import (
    APPROVED_PILOT_ENDPOINTS,
    ApiPilotError,
    execute_authorized_pilot,
    run_api_pilot_preflight,
)
from proxmox_mon.cli import main as cli_main

BASE_YAML = """
monitoring:
  host_ip: "192.0.2.10"
  prometheus_url: "http://192.0.2.10:9090"
  grafana_url: "http://192.0.2.10:3000"
proxmox_hosts:
  - host_id: "pve-pilot-01"
    hostname: "pve-pilot-01.example.test"
    address: "192.0.2.11"
    port: 8006
    node_name: "pve-pilot-01"
    expected_version: "9.1.0"
    api_user: "monitoring@pve"
    token_name: "${PVE_PILOT_TOKEN_NAME}"
    token_value: "${PVE_PILOT_TOKEN_VALUE}"
    exporter_module: "pve_pilot_01"
    tls_verify: true
    tls_ca_bundle: "__CA_BUNDLE__"
    enabled: true
  - host_id: "pve-pilot-02"
    hostname: "pve-pilot-02.example.test"
    address: "192.0.2.12"
    port: 8006
    node_name: "pve-pilot-02"
    expected_version: "9.1.0"
    api_user: "monitoring@pve"
    token_name: "${PVE_PILOT_2_TOKEN_NAME}"
    token_value: "${PVE_PILOT_2_TOKEN_VALUE}"
    exporter_module: "pve_pilot_02"
    tls_verify: true
    enabled: true
"""


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        rc = cli_main(argv)
    return rc, stdout.getvalue(), stderr.getvalue()


def _mock_response(status_code: int, payload=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload if payload is not None else {}
    return resp


def _mock_session(routes: dict[str, object]) -> MagicMock:
    session = MagicMock()

    def _get(url, headers=None, timeout=None, verify=None, allow_redirects=None):
        assert allow_redirects is False, "allow_redirects must be False"
        for suffix, handler in routes.items():
            if url.endswith(suffix):
                if isinstance(handler, Exception):
                    raise handler
                return handler
        raise AssertionError(f"Unexpected GET URL: {url}")

    session.get.side_effect = _get
    session.post.side_effect = AssertionError("POST forbidden")
    session.put.side_effect = AssertionError("PUT forbidden")
    session.patch.side_effect = AssertionError("PATCH forbidden")
    session.delete.side_effect = AssertionError("DELETE forbidden")
    return session


class TestApiPilotPreparation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.ca_file = self.tmp / "pilot-ca.pem"
        self.ca_file.write_text("dummy-ca-pem", encoding="utf-8")
        self.cfg_path = self.tmp / "hosts.yaml"
        self.cfg_path.write_text(BASE_YAML.replace("__CA_BUNDLE__", str(self.ca_file)), encoding="utf-8")
        self.env = {
            "PVE_PILOT_TOKEN_NAME": "synthetic-pilot-token-id",
            "PVE_PILOT_TOKEN_VALUE": "synthetic-pilot-token-secret-999",
        }

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_preflight_blocks_missing_credentials_and_makes_no_network_calls(self):
        with (
            patch.object(requests.Session, "get", side_effect=AssertionError("network forbidden")),
            patch.object(socket, "create_connection", side_effect=AssertionError("socket forbidden")),
        ):
            rep = run_api_pilot_preflight(
                self.cfg_path,
                host_ids=["pve-pilot-01"],
                mode="offline",
                operator_authorized=False,
                environ={},
            )
        self.assertEqual(rep.overall_status, "FAIL")
        self.assertFalse(rep.live_execution_allowed)
        checks = {f.check: f.status for f in rep.findings}
        self.assertEqual(checks["credential.token_name"], "FAIL")
        self.assertEqual(checks["credential.token_value"], "FAIL")
        self.assertEqual(checks["pilot.authorization"], "WARN")
        self.assertEqual(checks["pilot.permissions.scope"], "WARN")

    def test_preflight_blocks_missing_ca_bundle(self):
        cfg_bad_ca = self.tmp / "bad-ca.yaml"
        cfg_bad_ca.write_text(
            BASE_YAML.replace("__CA_BUNDLE__", str(self.tmp / "missing-ca.pem")),
            encoding="utf-8",
        )
        rep = run_api_pilot_preflight(
            cfg_bad_ca,
            host_ids=["pve-pilot-01"],
            mode="live",
            operator_authorized=True,
            environ=self.env,
        )
        self.assertEqual(rep.overall_status, "FAIL")
        self.assertFalse(rep.live_execution_allowed)
        self.assertTrue(any(f.check == "tls.ca_bundle" and f.status == "FAIL" for f in rep.findings))

    def test_preflight_rejects_zero_or_multiple_hosts(self):
        rep_zero = run_api_pilot_preflight(
            self.cfg_path,
            host_ids=[],
            mode="live",
            operator_authorized=True,
            environ=self.env,
        )
        self.assertEqual(rep_zero.overall_status, "FAIL")
        self.assertFalse(rep_zero.live_execution_allowed)

        rep_multi = run_api_pilot_preflight(
            self.cfg_path,
            host_ids=["pve-pilot-01", "pve-pilot-02"],
            mode="live",
            operator_authorized=True,
            environ=self.env,
        )
        self.assertEqual(rep_multi.overall_status, "FAIL")
        self.assertFalse(rep_multi.live_execution_allowed)

    def test_preflight_blocks_missing_authorization_and_offline_mode(self):
        rep_no_auth = run_api_pilot_preflight(
            self.cfg_path,
            host_ids=["pve-pilot-01"],
            mode="live",
            operator_authorized=False,
            environ=self.env,
        )
        self.assertEqual(rep_no_auth.overall_status, "BLOCKED")
        self.assertFalse(rep_no_auth.live_execution_allowed)

        rep_offline = run_api_pilot_preflight(
            self.cfg_path,
            host_ids=["pve-pilot-01"],
            mode="offline",
            operator_authorized=True,
            environ=self.env,
        )
        self.assertEqual(rep_offline.overall_status, "BLOCKED")
        self.assertFalse(rep_offline.live_execution_allowed)

    def test_preflight_enforces_strict_tls_endpoints_and_limits(self):
        insecure_cfg = self.tmp / "insecure.yaml"
        insecure_cfg.write_text(
            BASE_YAML.replace("__CA_BUNDLE__", str(self.ca_file)).replace(
                "tls_verify: true",
                'tls_verify: false\n    tls_insecure_reason: "documented test exception"',
                1,
            ),
            encoding="utf-8",
        )
        rep_tls = run_api_pilot_preflight(
            insecure_cfg,
            host_ids=["pve-pilot-01"],
            mode="live",
            operator_authorized=True,
            environ=self.env,
        )
        self.assertEqual(rep_tls.overall_status, "FAIL")
        self.assertTrue(any(f.check == "pilot.tls.strict" and f.status == "FAIL" for f in rep_tls.findings))

        rep_ep = run_api_pilot_preflight(
            self.cfg_path,
            host_ids=["pve-pilot-01"],
            mode="live",
            operator_authorized=True,
            endpoints=("/version", "/nodes/{node}/qemu/101/config"),
            environ=self.env,
        )
        self.assertEqual(rep_ep.overall_status, "FAIL")
        self.assertTrue(any(f.check == "pilot.endpoints" and f.status == "FAIL" for f in rep_ep.findings))

        rep_limits = run_api_pilot_preflight(
            self.cfg_path,
            host_ids=["pve-pilot-01"],
            mode="live",
            operator_authorized=True,
            timeout=120.0,
            max_retries=10,
            environ=self.env,
        )
        self.assertEqual(rep_limits.overall_status, "FAIL")
        checks = {f.check for f in rep_limits.findings if f.status == "FAIL"}
        self.assertIn("pilot.timeout", checks)
        self.assertIn("pilot.retries", checks)

    def test_preflight_ready_when_all_gates_pass_and_secret_redacted(self):
        rep = run_api_pilot_preflight(
            self.cfg_path,
            host_ids=["pve-pilot-01"],
            mode="live",
            operator_authorized=True,
            endpoints=APPROVED_PILOT_ENDPOINTS,
            environ=self.env,
        )
        self.assertEqual(rep.overall_status, "READY")
        self.assertTrue(rep.live_execution_allowed)
        serialized = json.dumps(rep.to_dict(), sort_keys=True)
        self.assertNotIn("synthetic-pilot-token-id", serialized)
        self.assertNotIn("synthetic-pilot-token-secret-999", serialized)

    def test_execute_authorized_pilot_blocks_without_mock_session_and_handles_http_errors(self):
        # Must refuse live network call without mocked session in Stage 4A.
        with self.assertRaises(ApiPilotError):
            execute_authorized_pilot(
                self.cfg_path,
                host_ids=["pve-pilot-01"],
                mode="live",
                operator_authorized=True,
                session=None,
                environ=self.env,
            )

        # HTTP 200 GET-only success
        ok_session = _mock_session(
            {
                "/version": _mock_response(200, {"data": {"version": "9.1.0"}}),
                "/nodes": _mock_response(200, {"data": [{"node": "pve-pilot-01", "status": "online"}]}),
                "/nodes/pve-pilot-01/status": _mock_response(200, {"data": {"uptime": 100}}),
                "/nodes/pve-pilot-01/storage": _mock_response(200, {"data": [{"storage": "local"}]}),
            }
        )
        rep_ok = execute_authorized_pilot(
            self.cfg_path,
            host_ids=["pve-pilot-01"],
            mode="live",
            operator_authorized=True,
            session=ok_session,
            environ=self.env,
            sleep_fn=lambda _: None,
        )
        self.assertTrue(rep_ok.ready)

        # HTTP 302 redirect rejected, 401/403 failed, timeout/conn failed
        for handler in (
            _mock_response(302),
            _mock_response(401),
            _mock_response(403),
            requests.exceptions.Timeout("timeout"),
            requests.exceptions.ConnectionError("unreachable"),
        ):
            bad_session = _mock_session({"/version": handler})
            rep_err = execute_authorized_pilot(
                self.cfg_path,
                host_ids=["pve-pilot-01"],
                mode="live",
                operator_authorized=True,
                max_retries=0,
                session=bad_session,
                environ=self.env,
                sleep_fn=lambda _: None,
            )
            self.assertFalse(rep_err.ready)

    def test_preflight_blocks_symlink_and_invalid_ca_paths(self):
        sym_ca = self.tmp / "sym-ca.pem"
        sym_ca.symlink_to(self.ca_file)
        cfg_sym = self.tmp / "sym-ca.yaml"
        cfg_sym.write_text(BASE_YAML.replace("__CA_BUNDLE__", str(sym_ca)), encoding="utf-8")
        rep_sym = run_api_pilot_preflight(
            cfg_sym,
            host_ids=["pve-pilot-01"],
            mode="live",
            operator_authorized=True,
            environ=self.env,
        )
        self.assertEqual(rep_sym.overall_status, "FAIL")
        self.assertTrue(any(f.check == "tls.ca_bundle" and f.status == "FAIL" for f in rep_sym.findings))

        cfg_trav = self.tmp / "trav-ca.yaml"
        cfg_trav.write_text(BASE_YAML.replace("__CA_BUNDLE__", "/etc/ssl/../ca.pem"), encoding="utf-8")
        rep_trav = run_api_pilot_preflight(
            cfg_trav,
            host_ids=["pve-pilot-01"],
            mode="live",
            operator_authorized=True,
            environ=self.env,
        )
        self.assertEqual(rep_trav.overall_status, "FAIL")
        self.assertTrue(any(f.check == "tls.ca_bundle" and f.status == "FAIL" for f in rep_trav.findings))

    def test_preflight_rejects_disabled_and_unknown_hosts(self):
        rep_unknown = run_api_pilot_preflight(
            self.cfg_path,
            host_ids=["does-not-exist"],
            mode="live",
            operator_authorized=True,
            environ=self.env,
        )
        self.assertEqual(rep_unknown.overall_status, "FAIL")
        self.assertFalse(rep_unknown.live_execution_allowed)

        disabled_cfg = self.tmp / "disabled.yaml"
        disabled_cfg.write_text(
            BASE_YAML.replace("__CA_BUNDLE__", str(self.ca_file)).replace("enabled: true", "enabled: false", 1),
            encoding="utf-8",
        )
        rep_disabled = run_api_pilot_preflight(
            disabled_cfg,
            host_ids=["pve-pilot-01"],
            mode="live",
            operator_authorized=True,
            environ=self.env,
        )
        self.assertEqual(rep_disabled.overall_status, "FAIL")
        self.assertFalse(rep_disabled.live_execution_allowed)

    def test_execute_authorized_pilot_blocks_direct_bypass_and_real_session(self):
        unused_session = _mock_session({})
        # Missing authorization must raise before touching session.
        with self.assertRaises(ApiPilotError):
            execute_authorized_pilot(
                self.cfg_path,
                host_ids=["pve-pilot-01"],
                mode="live",
                operator_authorized=False,
                session=unused_session,
                environ=self.env,
            )
        self.assertEqual(unused_session.get.call_count, 0)

        # Subset endpoint must raise because probe_proxmox_api_readiness queries all 4.
        with self.assertRaises(ApiPilotError):
            execute_authorized_pilot(
                self.cfg_path,
                host_ids=["pve-pilot-01"],
                mode="live",
                operator_authorized=True,
                endpoints=("/version",),
                session=unused_session,
                environ=self.env,
            )
        self.assertEqual(unused_session.get.call_count, 0)

        # Real requests.Session must be refused in Stage 4A.
        with requests.Session() as real_session:
            with self.assertRaises(ApiPilotError):
                execute_authorized_pilot(
                    self.cfg_path,
                    host_ids=["pve-pilot-01"],
                    mode="live",
                    operator_authorized=True,
                    session=real_session,
                    environ=self.env,
                )

    def test_cli_rejects_symlink_output_and_emits_deterministic_json(self):
        target = self.tmp / "real-out.json"
        target.write_text("existing", encoding="utf-8")
        sym_out = self.tmp / "sym-out.json"
        sym_out.symlink_to(target)
        with patch.dict(os.environ, self.env, clear=False):
            rc_sym, _, _ = _run_cli(
                [
                    "api-pilot-preflight",
                    "--config",
                    str(self.cfg_path),
                    "--host-id",
                    "pve-pilot-01",
                    "--output",
                    str(sym_out),
                ]
            )
            rc1, out1, _ = _run_cli(
                [
                    "api-pilot-preflight",
                    "--config",
                    str(self.cfg_path),
                    "--host-id",
                    "pve-pilot-01",
                    "--format",
                    "json",
                ]
            )
            rc2, out2, _ = _run_cli(
                [
                    "api-pilot-preflight",
                    "--config",
                    str(self.cfg_path),
                    "--host-id",
                    "pve-pilot-01",
                    "--format",
                    "json",
                ]
            )
        self.assertEqual(rc_sym, 2)
        self.assertEqual(rc1, 1)
        self.assertEqual(rc2, 1)
        self.assertEqual(out1, out2)

    def test_cli_api_pilot_preflight_offline_only_and_private_output(self):
        out_file = self.tmp / "preflight.json"
        with (
            patch.dict(os.environ, self.env, clear=False),
            patch.object(requests.Session, "get", side_effect=AssertionError("network forbidden")),
            patch.object(socket, "create_connection", side_effect=AssertionError("socket forbidden")),
        ):
            rc, out, err = _run_cli(
                [
                    "api-pilot-preflight",
                    "--config",
                    str(self.cfg_path),
                    "--host-id",
                    "pve-pilot-01",
                    "--format",
                    "json",
                    "--output",
                    str(out_file),
                ]
            )
        self.assertEqual(rc, 1)  # offline mode + no --authorize-pilot => BLOCKED
        self.assertNotIn("synthetic-pilot-token-secret-999", out)
        self.assertNotIn("synthetic-pilot-token-secret-999", err)
        self.assertEqual(stat.S_IMODE(out_file.stat().st_mode), 0o600)
        payload = json.loads(out)
        self.assertEqual(payload["overall_status"], "BLOCKED")
        self.assertFalse(payload["live_execution_allowed"])

        # CLI must reject --mode live in Stage 4A
        with self.assertRaises(SystemExit) as ctx:
            _run_cli(
                [
                    "api-pilot-preflight",
                    "--config",
                    str(self.cfg_path),
                    "--host-id",
                    "pve-pilot-01",
                    "--mode",
                    "live",
                ]
            )
        self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
