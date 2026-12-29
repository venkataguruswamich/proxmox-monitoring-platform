import unittest
from unittest.mock import MagicMock

import requests

from proxmox_mon.grafana_client import (
    GrafanaAPIError,
    GrafanaAuthError,
    GrafanaClient,
    GrafanaProtectedDashboardError,
)


def _resp(status: int, payload=None):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = payload if payload is not None else {}
    return r


class TestGrafanaClient(unittest.TestCase):
    def _client(self, session):
        return GrafanaClient(
            "https://grafana.example.local",
            "GRAFANA_SECRET_TOKEN_XYZ",
            timeout=5.0,
            session=session,
        )

    def test_health_version_and_list(self):
        sess = MagicMock()
        sess.request.side_effect = [
            _resp(200, {"version": "13.4.0", "database": "ok"}),
            _resp(200, [{"uid": "abc", "title": "Test"}]),
        ]
        c = self._client(sess)
        self.assertEqual(c.get_version(), "13.4.0")
        self.assertEqual(c.list_dashboards()[0]["uid"], "abc")
        self.assertTrue(sess.request.call_args.kwargs["verify"])
        self.assertFalse(sess.request.call_args.kwargs["allow_redirects"])

    def test_auth_tls_timeout_redirect_and_bad_json_errors(self):
        for status, exc_cls in ((401, GrafanaAuthError), (403, GrafanaAuthError), (302, GrafanaAPIError), (500, GrafanaAPIError)):
            sess = MagicMock()
            sess.request.return_value = _resp(status, {})
            with self.assertRaises(exc_cls) as ctx:
                self._client(sess).check_health()
            self.assertNotIn("GRAFANA_SECRET_TOKEN_XYZ", str(ctx.exception))

        for side_eff in (
            requests.exceptions.SSLError("bad cert"),
            requests.exceptions.Timeout("slow"),
            requests.exceptions.ConnectionError("down"),
        ):
            sess = MagicMock()
            sess.request.side_effect = side_eff
            with self.assertRaises(GrafanaAPIError) as ctx:
                self._client(sess).check_health()
            self.assertNotIn("GRAFANA_SECRET_TOKEN_XYZ", str(ctx.exception))

        sess = MagicMock()
        bad = MagicMock()
        bad.status_code = 200
        bad.json.side_effect = ValueError("not json")
        sess.request.return_value = bad
        with self.assertRaises(GrafanaAPIError):
            self._client(sess).check_health()

    def test_protected_uid_and_delete_authorization(self):
        sess = MagicMock()
        c = self._client(sess)
        with self.assertRaises(GrafanaProtectedDashboardError):
            c.update_dashboard({"uid": "10347", "title": "Legacy"})
        with self.assertRaises(GrafanaProtectedDashboardError):
            c.delete_dashboard("any-uid", authorized=False)
        with self.assertRaises(GrafanaProtectedDashboardError):
            c.delete_dashboard("10347", authorized=True)
        self.assertEqual(sess.request.call_count, 0)

    def test_create_update_and_get_404(self):
        sess = MagicMock()
        sess.request.side_effect = [
            _resp(404, {}),
            _resp(200, {"uid": "d1", "version": 1}),
            _resp(200, {"uid": "d1", "version": 2}),
        ]
        c = self._client(sess)
        self.assertIsNone(c.get_dashboard("d1"))
        self.assertEqual(c.create_dashboard({"uid": "d1", "title": "D1"})["version"], 1)
        self.assertEqual(c.update_dashboard({"uid": "d1", "title": "D1"})["version"], 2)


if __name__ == "__main__":
    unittest.main()
