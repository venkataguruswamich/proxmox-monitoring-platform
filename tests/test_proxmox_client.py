import unittest
from unittest.mock import MagicMock

import requests

from proxmox_mon.models import ProxmoxHostConfig
from proxmox_mon.proxmox_client import (
    ProxmoxAPIError,
    ProxmoxAuthError,
    ProxmoxClient,
    ProxmoxTimeoutError,
    classify_os_family,
    discover_all_hosts,
    extract_usable_guest_ips,
)
from proxmox_mon.uid import vm_dashboard_uid


def _make_response(status_code: int, payload=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload if payload is not None else {}
    return resp


def _host(host_id: str, ip: str, node: str, token: str) -> ProxmoxHostConfig:
    return ProxmoxHostConfig(
        host_id=host_id,
        hostname=node,
        address=ip,
        node_name=node,
        api_user="monitoring@pve",
        token_name="monitoring",
        token_value=token,
        exporter_module=f"pve_{host_id}",
        tls_verify=True,
    )


def _mock_session_for_host(node_name: str, version: str, vms: list, lxcs: list, storages: list, configs: dict):
    session = MagicMock()

    def _get(url, headers=None, timeout=None, verify=None, allow_redirects=None):
        assert allow_redirects is False, f"allow_redirects must be False, got {allow_redirects!r}"
        if url.endswith("/version"):
            return _make_response(200, {"data": {"version": version, "release": version, "repoid": "abc123"}})
        if url.endswith("/nodes"):
            return _make_response(
                200,
                {"data": [{"node": node_name, "status": "online", "cpu": 0.25, "maxcpu": 16, "mem": 4096, "maxmem": 16384, "uptime": 86400}]},
            )
        if url.endswith(f"/nodes/{node_name}/storage"):
            return _make_response(200, {"data": storages})
        if url.endswith(f"/nodes/{node_name}/qemu"):
            return _make_response(200, {"data": vms})
        if url.endswith(f"/nodes/{node_name}/lxc"):
            return _make_response(200, {"data": lxcs})
        for key, val in configs.items():
            if url.endswith(key):
                return _make_response(200, {"data": val})
        return _make_response(404, {})

    session.get.side_effect = _get
    return session


class TestProxmoxClient(unittest.TestCase):
    def test_classify_os_family(self):
        self.assertEqual(classify_os_family(guest_type="qemu", name="win11-dc", os_type="win11"), "windows")
        self.assertEqual(classify_os_family(guest_type="qemu", name="kali-lab", os_type="l26"), "kali")
        self.assertEqual(classify_os_family(guest_type="qemu", name="test-vl-linux", os_type="l26"), "linux")
        self.assertEqual(classify_os_family(guest_type="lxc", name="pihole", os_type="debian"), "linux")
        self.assertEqual(classify_os_family(guest_type="qemu", name="appliance-x", os_type="other"), "other")

    def test_multi_host_discovery_and_separate_tokens(self):
        h1 = _host("exfservps1", "192.0.2.1", "EXFSERVPS1", "SECRET_TOKEN_ONE")
        h2 = _host("pve-host2", "192.0.2.2", "NODE2", "SECRET_TOKEN_TWO")
        h3 = _host("pve-host3", "192.0.2.3", "NODE3", "SECRET_TOKEN_THREE")

        sessions = {
            "exfservps1": _mock_session_for_host(
                "EXFSERVPS1",
                "9.1.0",
                vms=[
                    {"vmid": 101, "name": "test-vl-linux", "status": "running", "cpus": 4, "maxmem": 8589934592, "maxdisk": 68719476736, "tags": "pilot;linux"},
                    {"vmid": 102, "name": "win-srv-stopped", "status": "stopped", "cpus": 2, "maxmem": 4294967296, "maxdisk": 85899345920},
                ],
                lxcs=[{"vmid": 201, "name": "dns-ct", "status": "stopped", "cpus": 1, "maxmem": 536870912, "maxdisk": 8589934592}],
                storages=[{"storage": "local-lvm", "type": "lvmthin", "total": 1000, "used": 250, "avail": 750, "enabled": 1, "active": 1}],
                configs={
                    "/nodes/EXFSERVPS1/qemu/101/config": {"ostype": "l26"},
                    "/nodes/EXFSERVPS1/qemu/102/config": {"ostype": "win11"},
                    "/nodes/EXFSERVPS1/lxc/201/config": {"ostype": "debian"},
                },
            ),
            "pve-host2": _mock_session_for_host(
                "NODE2",
                "9.1.0",
                vms=[{"vmid": 110, "name": "kali-box", "status": "running", "cpus": 2, "maxmem": 4294967296, "maxdisk": 42949672960}],
                lxcs=[],
                storages=[],
                configs={"/nodes/NODE2/qemu/110/config": {"ostype": "l26"}},
            ),
            "pve-host3": _mock_session_for_host(
                "NODE3",
                "8.4.0",
                vms=[],
                lxcs=[{"vmid": 301, "name": "proxy-ct", "status": "running", "cpus": 1}],
                storages=[],
                configs={"/nodes/NODE3/lxc/301/config": {"ostype": "ubuntu"}},
            ),
        }

        def factory(host, **kwargs):
            return ProxmoxClient(host, session=sessions[host.host_id], sleep_fn=lambda _: None, **kwargs)

        results = discover_all_hosts([h1, h2, h3], client_factory=factory)
        self.assertEqual(len(results), 3)
        by_id = {r.pve_host_id: r for r in results}

        # Verify separate auth tokens and TLS verification on every host
        for host, token in [(h1, "SECRET_TOKEN_ONE"), (h2, "SECRET_TOKEN_TWO"), (h3, "SECRET_TOKEN_THREE")]:
            call_kwargs = sessions[host.host_id].get.call_args_list[0].kwargs
            self.assertTrue(call_kwargs["verify"])
            self.assertIn(token, call_kwargs["headers"]["Authorization"])

        r1 = by_id["exfservps1"]
        self.assertTrue(r1.reachable)
        self.assertEqual(r1.pve_version, "9.1.0")
        self.assertEqual(r1.qemu_count, 2)
        self.assertEqual(r1.lxc_count, 1)
        self.assertEqual(len(r1.storages), 1)

        guests_r1 = {g.vmid: g for g in r1.guests}
        self.assertEqual(guests_r1[101].os_family, "linux")
        self.assertEqual(guests_r1[101].dashboard_uid, vm_dashboard_uid("exfservps1", 101))
        self.assertEqual(guests_r1[102].status, "stopped")
        self.assertEqual(guests_r1[102].os_family, "windows")
        self.assertEqual(guests_r1[102].dashboard_uid, vm_dashboard_uid("exfservps1", 102))
        self.assertEqual(guests_r1[201].guest_type, "lxc")
        self.assertIsNone(guests_r1[201].dashboard_uid)

        self.assertEqual(by_id["pve-host2"].guests[0].os_family, "kali")
        self.assertEqual(by_id["pve-host3"].pve_version, "8.4.0")

    def test_auth_failure_does_not_retry_or_leak_secret(self):
        host = _host("exfservps1", "192.0.2.1", "EXFSERVPS1", "TOP_SECRET_999")
        session = MagicMock()
        session.get.return_value = _make_response(401, {})
        client = ProxmoxClient(host, max_retries=3, session=session, sleep_fn=lambda _: None)

        with self.assertRaises(ProxmoxAuthError) as ctx:
            client.get_version()
        self.assertEqual(session.get.call_count, 1)
        self.assertNotIn("TOP_SECRET_999", str(ctx.exception))

    def test_timeout_retries_then_raises(self):
        host = _host("exfservps1", "192.0.2.1", "EXFSERVPS1", "TOP_SECRET_999")
        session = MagicMock()
        session.get.side_effect = requests.exceptions.Timeout("timed out")
        client = ProxmoxClient(host, timeout=2.0, max_retries=2, backoff_seconds=0.01, session=session, sleep_fn=lambda _: None)

        with self.assertRaises(ProxmoxTimeoutError):
            client.get_version()
        self.assertEqual(session.get.call_count, 3)

    def test_transient_503_retries_and_succeeds(self):
        host = _host("exfservps1", "192.0.2.1", "EXFSERVPS1", "TOP_SECRET_999")
        session = MagicMock()
        session.get.side_effect = [
            _make_response(503, {}),
            _make_response(200, {"data": {"version": "9.1.0"}}),
        ]
        client = ProxmoxClient(host, max_retries=2, session=session, sleep_fn=lambda _: None)
        self.assertEqual(client.get_version()["version"], "9.1.0")
        self.assertEqual(session.get.call_count, 2)

    def test_unreachable_host_does_not_block_other_hosts(self):
        h_bad = _host("bad-host", "192.0.2.99", "BAD", "SECRET_BAD")
        h_ok = _host("ok-host", "192.0.2.1", "OK", "SECRET_OK")

        bad_session = MagicMock()
        bad_session.get.side_effect = requests.exceptions.ConnectionError("refused")
        ok_session = _mock_session_for_host("OK", "9.1.0", vms=[], lxcs=[], storages=[], configs={})

        def factory(host, **kwargs):
            s = bad_session if host.host_id == "bad-host" else ok_session
            return ProxmoxClient(host, session=s, sleep_fn=lambda _: None, **kwargs)

        results = discover_all_hosts([h_bad, h_ok], max_retries=0, client_factory=factory)
        by_id = {r.pve_host_id: r for r in results}
        self.assertFalse(by_id["bad-host"].reachable)
        self.assertEqual(by_id["bad-host"].error_type, "ProxmoxUnreachableError")
        self.assertNotIn("SECRET_BAD", str(by_id["bad-host"].error))
        self.assertTrue(by_id["ok-host"].reachable)

    def test_tls_error_raises_api_error(self):
        host = _host("exfservps1", "192.0.2.1", "EXFSERVPS1", "SECRET_TLS")
        session = MagicMock()
        session.get.side_effect = requests.exceptions.SSLError("cert verify failed")
        client = ProxmoxClient(host, session=session, sleep_fn=lambda _: None)
        with self.assertRaises(ProxmoxAPIError) as ctx:
            client.get_version()
        self.assertIn("TLS", str(ctx.exception))
        self.assertNotIn("SECRET_TLS", str(ctx.exception))

    def test_redirects_rejected_without_following_or_leaking(self):
        host = _host("exfservps1", "192.0.2.1", "EXFSERVPS1", "REDIRECT_SECRET_123")
        for code in (300, 301, 302, 303, 307, 308):
            session = MagicMock()
            resp = _make_response(code, {})
            resp.headers = {"Location": "https://attacker.example/steal"}
            session.get.return_value = resp
            client = ProxmoxClient(host, max_retries=2, session=session, sleep_fn=lambda _: None)

            with self.assertRaises(ProxmoxAPIError) as ctx:
                client.get_version()
            self.assertEqual(session.get.call_count, 1)
            self.assertFalse(session.get.call_args.kwargs["allow_redirects"])
            self.assertIn(str(code), str(ctx.exception))
            self.assertNotIn("REDIRECT_SECRET_123", str(ctx.exception))
            self.assertNotIn("attacker.example", str(ctx.exception))

    def test_http_403_400_404_fail_without_retry(self):
        host = _host("exfservps1", "192.0.2.1", "EXFSERVPS1", "SECRET_ERR")
        for code, exc_cls in ((403, ProxmoxAuthError), (400, ProxmoxAPIError), (404, ProxmoxAPIError)):
            session = MagicMock()
            session.get.return_value = _make_response(code, {})
            client = ProxmoxClient(host, max_retries=2, session=session, sleep_fn=lambda _: None)
            with self.assertRaises(exc_cls):
                client.get_version()
            self.assertEqual(session.get.call_count, 1)

    def test_malformed_json_and_missing_data_key(self):
        host = _host("exfservps1", "192.0.2.1", "EXFSERVPS1", "SECRET_JSON")
        session = MagicMock()
        bad_json = MagicMock()
        bad_json.status_code = 200
        bad_json.json.side_effect = ValueError("not json")
        session.get.return_value = bad_json
        client = ProxmoxClient(host, session=session, sleep_fn=lambda _: None)
        with self.assertRaises(ProxmoxAPIError):
            client.get_version()

        session.get.return_value = _make_response(200, {"unexpected": []})
        with self.assertRaises(ProxmoxAPIError):
            client.get_version()

    def test_endpoint_traversal_and_invalid_node_rejected(self):
        host = _host("exfservps1", "192.0.2.1", "EXFSERVPS1", "SECRET_PATH")
        session = MagicMock()
        client = ProxmoxClient(host, session=session, sleep_fn=lambda _: None)
        with self.assertRaises(ProxmoxAPIError):
            client.get("/nodes/../../etc/passwd")
        with self.assertRaises(ProxmoxAPIError):
            client.get_qemu_vms("../etc")
        self.assertEqual(session.get.call_count, 0)

    def test_non_get_methods_rejected(self):
        host = _host("exfservps1", "192.0.2.1", "EXFSERVPS1", "SECRET_METHOD")
        session = MagicMock()
        client = ProxmoxClient(host, session=session, sleep_fn=lambda _: None)
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            with self.assertRaises(ProxmoxAPIError):
                client._request(method, "/version")
        self.assertEqual(session.get.call_count, 0)

    def test_extract_usable_guest_ips_filters_unusable(self):
        payload = {
            "result": [
                {
                    "name": "lo",
                    "ip-addresses": [{"ip-address": "127.0.0.1"}, {"ip-address": "::1"}],
                },
                {
                    "name": "eth0",
                    "ip-addresses": [
                        {"ip-address": "0.0.0.0"},
                        {"ip-address": "169.254.1.5"},
                        {"ip-address": "fe80::1%eth0"},
                        {"ip-address": "not-an-ip"},
                        {"ip-address": "2001:db8::42"},
                        {"ip-address": "192.0.2.42"},
                    ],
                },
            ]
        }
        self.assertEqual(extract_usable_guest_ips(payload), ("192.0.2.42", "2001:db8::42"))
        self.assertEqual(extract_usable_guest_ips({}), ())
        self.assertEqual(extract_usable_guest_ips("malformed"), ())

    def test_guest_agent_unavailable_and_stopped_vm(self):
        host = _host("exfservps1", "192.0.2.1", "EXFSERVPS1", "SECRET_GA")
        session = MagicMock()

        def _get(url, headers=None, timeout=None, verify=None, allow_redirects=None):
            if url.endswith("/version"):
                return _make_response(200, {"data": {"version": "9.1.0"}})
            if url.endswith("/nodes"):
                return _make_response(200, {"data": [{"node": "EXFSERVPS1", "status": "online"}]})
            if url.endswith("/storage"):
                return _make_response(200, {"data": []})
            if url.endswith("/lxc"):
                return _make_response(200, {"data": []})
            if url.endswith("/qemu"):
                return _make_response(200, {"data": [
                    {"vmid": 101, "name": "running-no-ga", "status": "running"},
                    {"vmid": 102, "name": "stopped-vm", "status": "stopped"},
                ]})
            if url.endswith("/config"):
                return _make_response(200, {"data": {"ostype": "l26"}})
            if url.endswith("/agent/network-get-interfaces"):
                return _make_response(500, {})
            return _make_response(404, {})

        session.get.side_effect = _get
        client = ProxmoxClient(host, max_retries=0, session=session, sleep_fn=lambda _: None)
        res = client.discover(fetch_guest_agent=True)
        by_id = {g.vmid: g for g in res.guests}
        self.assertEqual(by_id[101].ip_resolution_status, "unresolved")
        self.assertIsNone(by_id[101].guest_ip)
        self.assertEqual(by_id[102].ip_resolution_status, "unresolved")
        self.assertIn("stopped", by_id[102].ip_resolution_reason)


if __name__ == "__main__":
    unittest.main()
