"""Grafana HTTP API client (separate from the strictly GET-only Proxmox client)."""

from __future__ import annotations

import logging
from typing import Any, Iterable

import requests

from .models import PROTECTED_GRAFANA_UIDS

DEFAULT_TIMEOUT_SECONDS = 10.0
logger = logging.getLogger("proxmox_mon.grafana_client")


class GrafanaAPIError(RuntimeError):
    """Base Grafana API error (never contains credentials)."""


class GrafanaAuthError(GrafanaAPIError):
    """Raised on HTTP 401/403 authentication or authorization failures."""


class GrafanaProtectedDashboardError(GrafanaAPIError):
    """Raised when an operation attempts to modify or delete a protected UID."""


class GrafanaClient:
    """Minimal, safe Grafana HTTP API client for dashboard lifecycle operations."""

    def __init__(
        self,
        base_url: str,
        api_token: str,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        tls_verify: bool = True,
        tls_ca_bundle: str | None = None,
        protected_uids: Iterable[str] = (),
        session: requests.Session | None = None,
    ) -> None:
        cleaned_url = base_url.strip().rstrip("/")
        if not (cleaned_url.startswith("http://") or cleaned_url.startswith("https://")):
            raise ValueError("Grafana base_url must start with http:// or https://")
        if timeout <= 0:
            raise ValueError("timeout must be > 0")
        if not api_token or not api_token.strip():
            raise GrafanaAuthError("Grafana API token is required")

        self.base_url = cleaned_url
        self.timeout = timeout
        self._verify: bool | str = tls_ca_bundle if tls_ca_bundle else tls_verify
        self._protected_uids = frozenset(set(protected_uids) | PROTECTED_GRAFANA_UIDS)
        self._headers = {
            "Authorization": f"Bearer {api_token.strip()}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        self._session = session if session is not None else requests.Session()

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        allow_404: bool = False,
    ) -> Any:
        if not path.startswith("/"):
            raise GrafanaAPIError(f"Grafana API path must start with '/': {path!r}")
        if ".." in path:
            raise GrafanaAPIError(f"Rejected unsafe Grafana API path: {path!r}")

        url = f"{self.base_url}{path}"
        try:
            resp = self._session.request(
                method.upper(),
                url,
                headers=self._headers,
                json=json_body,
                timeout=self.timeout,
                verify=self._verify,
                allow_redirects=False,
            )
        except requests.exceptions.SSLError as exc:
            raise GrafanaAPIError("TLS verification failed communicating with Grafana") from exc
        except requests.exceptions.Timeout as exc:
            raise GrafanaAPIError(f"Timeout communicating with Grafana on {method} {path}") from exc
        except requests.exceptions.ConnectionError as exc:
            raise GrafanaAPIError(f"Unable to connect to Grafana on {method} {path}") from exc

        if 300 <= resp.status_code < 400:
            raise GrafanaAPIError(
                f"Unexpected HTTP redirect ({resp.status_code}) rejected for Grafana {method} {path}"
            )
        if resp.status_code in (401, 403):
            raise GrafanaAuthError(
                f"Grafana authentication/authorization failed (HTTP {resp.status_code})"
            )
        if allow_404 and resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            raise GrafanaAPIError(
                f"Grafana API HTTP {resp.status_code} on {method} {path}"
            )

        try:
            return resp.json()
        except ValueError as exc:
            raise GrafanaAPIError(
                f"Invalid JSON response from Grafana on {method} {path}"
            ) from exc

    def _assert_not_protected(self, uid: str) -> None:
        if uid in self._protected_uids:
            raise GrafanaProtectedDashboardError(
                f"Refusing to modify or delete protected Grafana dashboard UID {uid!r}"
            )

    def check_health(self) -> dict[str, Any]:
        data = self._request("GET", "/api/health")
        if not isinstance(data, dict):
            raise GrafanaAPIError("Unexpected /api/health response from Grafana")
        return data

    def get_version(self) -> str:
        health = self.check_health()
        version = health.get("version")
        if not isinstance(version, str) or not version.strip():
            raise GrafanaAPIError("Grafana /api/health response missing 'version'")
        return version.strip()

    def list_dashboards(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/api/search?type=dash-db")
        if not isinstance(data, list):
            raise GrafanaAPIError("Unexpected /api/search response from Grafana")
        return [d for d in data if isinstance(d, dict)]

    def get_dashboard(self, uid: str) -> dict[str, Any] | None:
        data = self._request("GET", f"/api/dashboards/uid/{uid}", allow_404=True)
        if data is None:
            return None
        if not isinstance(data, dict) or not isinstance(data.get("dashboard"), dict):
            raise GrafanaAPIError(f"Unexpected dashboard payload for uid={uid!r}")
        return data

    def create_dashboard(
        self,
        dashboard: dict[str, Any],
        *,
        folder_uid: str | None = None,
        message: str = "Managed by proxmox-mon",
    ) -> dict[str, Any]:
        uid = str(dashboard.get("uid", ""))
        self._assert_not_protected(uid)
        payload: dict[str, Any] = {
            "dashboard": {**dashboard, "id": None},
            "overwrite": False,
            "message": message,
        }
        if folder_uid:
            payload["folderUid"] = folder_uid
        data = self._request("POST", "/api/dashboards/db", json_body=payload)
        if not isinstance(data, dict):
            raise GrafanaAPIError("Unexpected response creating Grafana dashboard")
        return data

    def update_dashboard(
        self,
        dashboard: dict[str, Any],
        *,
        folder_uid: str | None = None,
        message: str = "Updated by proxmox-mon",
    ) -> dict[str, Any]:
        uid = str(dashboard.get("uid", ""))
        self._assert_not_protected(uid)
        payload: dict[str, Any] = {
            "dashboard": dashboard,
            "overwrite": True,
            "message": message,
        }
        if folder_uid:
            payload["folderUid"] = folder_uid
        data = self._request("POST", "/api/dashboards/db", json_body=payload)
        if not isinstance(data, dict):
            raise GrafanaAPIError("Unexpected response updating Grafana dashboard")
        return data

    def delete_dashboard(self, uid: str, *, authorized: bool = False) -> dict[str, Any]:
        if not authorized:
            raise GrafanaProtectedDashboardError(
                "Dashboard deletion requires explicit authorization (authorized=True)"
            )
        self._assert_not_protected(uid)
        data = self._request("DELETE", f"/api/dashboards/uid/{uid}")
        if not isinstance(data, dict):
            raise GrafanaAPIError(f"Unexpected response deleting dashboard uid={uid!r}")
        return data
