"""Mocked offline unit tests for Proxmox API readiness probe (Stage 1C)."""

from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock

import requests

from proxmox_mon.api_readiness import probe_proxmox_api_readiness
from proxmox_mon.models import ProxmoxHostConfig


def _make_response(status_code: int, payload=None, *, json_error: Exception | None = None):
    resp = MagicMock()
    resp.status_code = status_code
    if json_error is not None:
        resp.json.side_effect = json_error
    else:
        resp.json.return_value = payload if payload is not None else {}
    return resp


def _host(**overrides) -> ProxmoxHostConfig:
    defaults: dict[str, object] = {
        "host_id": "pve-lab-01",
        "hostname": "pve-lab-01.example.test",
        "address": "192.0.2.11",
        "port": 8006,
        "node_name": "pve-lab-01",
        "expected_version": "9.1.0",
        "api_user": "monitoring@pve",
        "token_name": "synthetic-token-name",
        "token_value": "synthetic-non-real-token-value-12345",
        "exporter_module": "pve_lab_01",
        "tls_verify": True,
        "enabled": True,
    }
    defaults.update(overrides)
    return ProxmoxHostConfig(**defaults)  # type: ignore[arg-type]


def _make_session(routes: dict[str, object]) -> tuple[MagicMock, list[str]]:
    session = MagicMock()
    calls: list[str] = []

    def _get(url, headers=None, timeout=None, verify=None, allow_redirects=None):
        assert allow_redirects is False, f"allow_redirects must be False, got {allow_redirects!r}"
        calls.append(url)
        for suffix, handler in routes.items():
            if url.endswith(suffix):
                if isinstance(handler, list):
                    item = handler.pop(0)
                    if isinstance(item, Exception):
                        raise item
                    return item
                if isinstance(handler, Exception):
                    raise handler
                return handler
        raise AssertionError(f"Unexpected GET URL: {url}")

    session.get.side_effect = _get
    session.post.side_effect = AssertionError("POST is forbidden")
    session.put.side_effect = AssertionError("PUT is forbidden")
    session.patch.side_effect = AssertionError("PATCH is forbidden")
    session.delete.side_effect = AssertionError("DELETE is forbidden")
    return session, calls


def _default_routes(
    *,
    version: str = "9.1.0",
    nodes: list[dict[str, object]] | None = None,
    status_resp=None,
    storage_resp=None,
) -> dict[str, object]:
    return {
        "/version": _make_response(200, {"data": {"version": version}}),
        "/nodes": _make_response(
            200,
            {"data": nodes if nodes is not None else [{"node": "pve-lab-01", "status": "online"}]},
        ),
        "/nodes/pve-lab-01/status": status_resp if status_resp is not None else _make_response(200, {"data": {"uptime": 123}}),
        "/nodes/pve-lab-01/storage": storage_resp if storage_resp is not None else _make_response(200, {"data": [{"storage": "local"}]}),
    }


def _find(report, check: str):
    return [f for f in report.findings if f.check == check]


class TestApiReadinessProbe(unittest.TestCase):
    def test_successful_probe_get_only_and_conservative_permissions(self):
        session, calls = _make_session(_default_routes())
        report = probe_proxmox_api_readiness(_host(), session=session, sleep_fn=lambda _: None)

        self.assertTrue(report.ready)
        self.assertEqual(report.pve_version, "9.1.0")
        self.assertEqual(report.fail_count, 0)
        self.assertEqual(_find(report, "api.version")[0].status, "PASS")
        self.assertEqual(_find(report, "api.nodes")[0].status, "PASS")
        self.assertEqual(_find(report, "api.node_status")[0].status, "PASS")
        self.assertEqual(_find(report, "api.storage")[0].status, "PASS")
        self.assertEqual(_find(report, "api.permissions.scope")[0].status, "WARN")
        self.assertEqual(
            [c.split("/api2/json", 1)[1] for c in calls],
            ["/version", "/nodes", "/nodes/pve-lab-01/status", "/nodes/pve-lab-01/storage"],
        )
        self.assertEqual(session.post.call_count, 0)
        self.assertEqual(session.put.call_count, 0)
        self.assertEqual(session.patch.call_count, 0)
        self.assertEqual(session.delete.call_count, 0)

    def test_http_401_and_403_failures(self):
        s401, calls401 = _make_session({"/version": _make_response(401)})
        rep401 = probe_proxmox_api_readiness(_host(), session=s401, sleep_fn=lambda _: None)
        self.assertFalse(rep401.ready)
        self.assertEqual(_find(rep401, "api.version")[0].status, "FAIL")
        self.assertEqual(len(calls401), 1)  # Must not retry 401

        s403, calls403 = _make_session({"/version": _make_response(403)})
        rep403 = probe_proxmox_api_readiness(_host(), session=s403, sleep_fn=lambda _: None)
        self.assertFalse(rep403.ready)
        self.assertEqual(_find(rep403, "api.version")[0].status, "FAIL")
        self.assertEqual(len(calls403), 1)  # Must not retry 403

    def test_timeout_and_tls_verification_failure(self):
        s_timeout, _ = _make_session({"/version": requests.exceptions.Timeout("timed out")})
        rep_timeout = probe_proxmox_api_readiness(_host(), session=s_timeout, max_retries=1, sleep_fn=lambda _: None)
        self.assertFalse(rep_timeout.ready)
        self.assertEqual(_find(rep_timeout, "api.version")[0].status, "FAIL")

        s_tls, _ = _make_session({"/version": requests.exceptions.SSLError("cert failed")})
        rep_tls = probe_proxmox_api_readiness(_host(), session=s_tls, sleep_fn=lambda _: None)
        self.assertFalse(rep_tls.ready)
        self.assertEqual(_find(rep_tls, "api.version")[0].status, "FAIL")
        self.assertIn("TLS", _find(rep_tls, "api.version")[0].message)

    def test_invalid_endpoint_configuration_skips_probe(self):
        session, calls = _make_session(_default_routes())
        report = probe_proxmox_api_readiness(_host(address="invalid host!!"), session=session)
        self.assertFalse(report.ready)
        self.assertEqual(len(calls), 0)
        self.assertEqual(_find(report, "api.probe")[0].status, "FAIL")

    def test_invalid_response_json_and_missing_version(self):
        s_json, _ = _make_session({"/version": _make_response(200, json_error=ValueError("bad json"))})
        rep_json = probe_proxmox_api_readiness(_host(), session=s_json, sleep_fn=lambda _: None)
        self.assertFalse(rep_json.ready)
        self.assertEqual(_find(rep_json, "api.version")[0].status, "FAIL")

        missing_routes = _default_routes()
        missing_routes["/version"] = _make_response(200, {"data": {}})
        s_missing, _ = _make_session(missing_routes)
        rep_missing = probe_proxmox_api_readiness(_host(), session=s_missing, sleep_fn=lambda _: None)
        self.assertFalse(rep_missing.ready)
        self.assertEqual(_find(rep_missing, "api.version")[0].status, "FAIL")

    def test_version_mismatch(self):
        session, _ = _make_session(_default_routes(version="8.2.4"))
        report = probe_proxmox_api_readiness(_host(expected_version="9.1.0"), session=session, sleep_fn=lambda _: None)
        self.assertFalse(report.ready)
        self.assertEqual(_find(report, "api.version")[0].status, "FAIL")
        self.assertEqual(report.pve_version, "8.2.4")

    def test_missing_expected_node_and_unexpected_additional_nodes(self):
        s_missing, _ = _make_session(_default_routes(nodes=[{"node": "other-node", "status": "online"}]))
        rep_missing = probe_proxmox_api_readiness(_host(), session=s_missing, sleep_fn=lambda _: None)
        self.assertFalse(rep_missing.ready)
        self.assertEqual(_find(rep_missing, "api.nodes")[0].status, "FAIL")

        s_extra, _ = _make_session(
            _default_routes(
                nodes=[
                    {"node": "pve-lab-01", "status": "online"},
                    {"node": "pve-lab-02", "status": "online"},
                ]
            )
        )
        rep_extra = probe_proxmox_api_readiness(_host(), session=s_extra, sleep_fn=lambda _: None)
        self.assertTrue(rep_extra.ready)
        self.assertEqual(_find(rep_extra, "api.nodes.unexpected")[0].status, "WARN")

    def test_node_status_unavailable_and_storage_permission_denied(self):
        session, _ = _make_session(
            _default_routes(
                status_resp=_make_response(503),
                storage_resp=_make_response(403),
            )
        )
        report = probe_proxmox_api_readiness(_host(), session=session, max_retries=0, sleep_fn=lambda _: None)
        self.assertTrue(report.ready)
        self.assertEqual(_find(report, "api.node_status")[0].status, "WARN")
        self.assertEqual(_find(report, "api.storage")[0].status, "WARN")

    def test_rate_limiting_retry_and_redirect_rejection(self):
        routes = _default_routes()
        routes["/version"] = [
            _make_response(429),
            _make_response(200, {"data": {"version": "9.1.0"}}),
        ]
        slept: list[float] = []
        session, calls = _make_session(routes)
        report = probe_proxmox_api_readiness(_host(), session=session, max_retries=1, sleep_fn=slept.append)
        self.assertTrue(report.ready)
        self.assertEqual(len(slept), 1)
        self.assertEqual(sum(1 for c in calls if c.endswith("/version")), 2)

        s_redir, _ = _make_session({"/version": _make_response(302)})
        rep_redir = probe_proxmox_api_readiness(_host(), session=s_redir, sleep_fn=lambda _: None)
        self.assertFalse(rep_redir.ready)
        self.assertIn("redirect", _find(rep_redir, "api.version")[0].message.lower())

    def test_secret_redaction_and_deterministic_serialization(self):
        secret_name = "synthetic-token-name"
        secret_val = "synthetic-non-real-token-value-12345"
        s1, _ = _make_session(_default_routes())
        s2, _ = _make_session(_default_routes())
        r1 = probe_proxmox_api_readiness(_host(token_name=secret_name, token_value=secret_val), session=s1, sleep_fn=lambda _: None)
        r2 = probe_proxmox_api_readiness(_host(token_name=secret_name, token_value=secret_val), session=s2, sleep_fn=lambda _: None)

        out1 = json.dumps(r1.to_dict(), sort_keys=True)
        out2 = json.dumps(r2.to_dict(), sort_keys=True)
        self.assertEqual(out1, out2)
        self.assertNotIn(secret_name, out1)
        self.assertNotIn(secret_val, out1)


if __name__ == "__main__":
    unittest.main()
