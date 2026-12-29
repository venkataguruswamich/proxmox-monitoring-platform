"""Read-only multi-host Proxmox VE API client and discovery service.

Safety guarantees:
- Strictly HTTP GET requests only (never starts, stops, restarts, or modifies resources).
- Independent per-host API token credentials (never shared across standalone hosts).
- TLS certificate verification enabled by default.
- Token secrets are never included in exceptions or logs.
"""

from __future__ import annotations

import ipaddress
import logging
import time
from typing import Any, Callable, Iterable

import requests

from .models import (
    DiscoveredGuest,
    DiscoveredNode,
    DiscoveredStorage,
    GuestStatus,
    HostDiscoveryResult,
    OSFamily,
    ProxmoxHostConfig,
)
from .uid import vm_dashboard_uid
from .validators import validate_address, validate_api_endpoint, validate_node_name

DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_MAX_RETRIES = 2
DEFAULT_BACKOFF_SECONDS = 0.5
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

logger = logging.getLogger("proxmox_mon.proxmox_client")


class ProxmoxAPIError(RuntimeError):
    """Base exception for Proxmox API failures (never contains secrets)."""


class ProxmoxAuthError(ProxmoxAPIError):
    """Raised on HTTP 401/403 authentication or authorization failures."""


class ProxmoxTimeoutError(ProxmoxAPIError):
    """Raised when a Proxmox API request times out after retries."""


class ProxmoxUnreachableError(ProxmoxAPIError):
    """Raised when a Proxmox host cannot be reached over the network."""


def classify_os_family(
    *,
    guest_type: str,
    name: str = "",
    os_type: str | None = None,
    os_detail: str | None = None,
    tags: Iterable[str] = (),
) -> OSFamily:
    """Classify guest OS family into linux, kali, windows, or other."""
    combined = " ".join(
        part.lower()
        for part in [name, os_type or "", os_detail or "", *tags]
        if part
    )
    ost = (os_type or "").lower()

    if "kali" in combined:
        return "kali"
    if ost.startswith("win") or ost in {"wxp", "w2k", "w2k3", "w2k8", "wvista", "win7", "win8", "win10", "win11"} or "windows" in combined:
        return "windows"
    if ost in {"l26", "l24", "debian", "ubuntu", "centos", "fedora", "alpine", "archlinux", "opensuse", "rocky", "alma", "nixos", "devuan", "gentoo"} or any(
        tok in combined for tok in ("ubuntu", "debian", "linux", "centos", "rhel", "rocky", "alma", "fedora", "alpine")
    ):
        return "linux"
    if guest_type == "lxc":
        return "linux"
    return "other"


def extract_usable_guest_ips(agent_payload: Any) -> tuple[str, ...]:
    """Extract sorted, usable IPv4/IPv6 addresses from QEMU guest-agent JSON.

    Excludes loopback, unspecified, link-local, multicast, and malformed
    addresses. Prefers IPv4 ahead of IPv6 for deterministic primary selection.
    """
    if not isinstance(agent_payload, dict):
        return ()
    interfaces = agent_payload.get("result")
    if not isinstance(interfaces, list):
        return ()

    ipv4: set[str] = set()
    ipv6: set[str] = set()

    for iface in interfaces:
        if not isinstance(iface, dict):
            continue
        if str(iface.get("name", "")).strip().lower() == "lo":
            continue
        addrs = iface.get("ip-addresses")
        if not isinstance(addrs, list):
            continue
        for entry in addrs:
            if not isinstance(entry, dict):
                continue
            raw_ip = entry.get("ip-address")
            if not isinstance(raw_ip, str):
                continue
            cleaned = raw_ip.strip().split("%", 1)[0]
            try:
                parsed = ipaddress.ip_address(cleaned)
            except ValueError:
                continue
            if (
                parsed.is_loopback
                or parsed.is_unspecified
                or parsed.is_link_local
                or parsed.is_multicast
            ):
                continue
            if isinstance(parsed, ipaddress.IPv4Address):
                ipv4.add(str(parsed))
            else:
                ipv6.add(str(parsed))

    return tuple(sorted(ipv4) + sorted(ipv6))


def _normalize_status(raw: Any) -> GuestStatus:
    val = str(raw or "").strip().lower()
    if val in {"running", "stopped", "paused"}:
        return val  # type: ignore[return-value]
    return "unknown"


def _parse_tags(raw: Any) -> tuple[str, ...]:
    if not raw:
        return ()
    text = str(raw)
    return tuple(sorted({t.strip() for t in text.replace(",", ";").split(";") if t.strip()}))


def _safe_int(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _safe_float(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


class ProxmoxClient:
    """Read-only Proxmox VE REST API client for a single standalone host."""

    def __init__(
        self,
        host: ProxmoxHostConfig,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
        session: requests.Session | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        if timeout <= 0:
            raise ValueError("timeout must be > 0")
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")

        self.host = host
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self._sleep = sleep_fn
        self.base_url = f"https://{validate_address(host.address, 'address')}:{host.port}/api2/json"

        if not host.api_user or not host.token_name or not host.token_value:
            raise ProxmoxAuthError(
                f"Host {host.host_id!r} is missing required API token credentials"
            )

        self._session = session if session is not None else requests.Session()
        self._auth_header = (
            f"PVEAPIToken={host.api_user}!{host.token_name}={host.token_value}"
        )
        self._verify: bool | str = (
            host.tls_ca_bundle if host.tls_ca_bundle else host.tls_verify
        )
        if not host.tls_verify and not host.tls_ca_bundle:
            logger.warning(
                "TLS verification disabled for host=%s (reason: %s)",
                host.host_id,
                host.tls_insecure_reason or "unspecified",
            )
        elif not host.tls_verify and host.tls_ca_bundle:
            logger.info(
                "Host=%s specifies tls_ca_bundle; TLS verification remains enabled using custom CA bundle",
                host.host_id,
            )

    def _request(self, method: str, endpoint: str) -> Any:
        """Internal HTTP boundary strictly enforcing GET-only, no redirects, and safe paths."""
        if method.upper() != "GET":
            raise ProxmoxAPIError(
                f"Refusing non-GET HTTP method {method!r}: ProxmoxClient is strictly read-only"
            )
        try:
            safe_endpoint = validate_api_endpoint(endpoint)
        except ValueError as exc:
            raise ProxmoxAPIError(f"Rejected invalid Proxmox API endpoint: {exc}") from exc

        url = f"{self.base_url}{safe_endpoint}"
        headers = {
            "Authorization": self._auth_header,
            "Accept": "application/json",
        }

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self._session.get(
                    url,
                    headers=headers,
                    timeout=self.timeout,
                    verify=self._verify,
                    allow_redirects=False,
                )
            except requests.exceptions.SSLError as exc:
                raise ProxmoxAPIError(
                    f"TLS verification failed for host {self.host.host_id} ({self.host.address}:{self.host.port})"
                ) from exc
            except requests.exceptions.Timeout as exc:
                last_exc = ProxmoxTimeoutError(
                    f"Timeout connecting to Proxmox host {self.host.host_id} ({self.host.address}:{self.host.port}) on {safe_endpoint}"
                )
                if attempt < self.max_retries:
                    delay = self.backoff_seconds * (2 ** attempt)
                    logger.warning(
                        "Retry %d/%d for host=%s endpoint=%s after timeout",
                        attempt + 1,
                        self.max_retries,
                        self.host.host_id,
                        safe_endpoint,
                    )
                    self._sleep(delay)
                    continue
                raise last_exc from exc
            except requests.exceptions.ConnectionError as exc:
                last_exc = ProxmoxUnreachableError(
                    f"Unable to reach Proxmox host {self.host.host_id} ({self.host.address}:{self.host.port})"
                )
                if attempt < self.max_retries:
                    delay = self.backoff_seconds * (2 ** attempt)
                    logger.warning(
                        "Retry %d/%d for host=%s endpoint=%s after connection error",
                        attempt + 1,
                        self.max_retries,
                        self.host.host_id,
                        safe_endpoint,
                    )
                    self._sleep(delay)
                    continue
                raise last_exc from exc

            if 300 <= resp.status_code < 400:
                # Never follow redirects: protects PVEAPIToken credentials from leaking.
                raise ProxmoxAPIError(
                    f"Unexpected HTTP redirect ({resp.status_code}) rejected for host {self.host.host_id} endpoint {safe_endpoint}"
                )

            if resp.status_code in (401, 403):
                # Never retry authentication or authorization failures.
                raise ProxmoxAuthError(
                    f"Authentication/authorization failed (HTTP {resp.status_code}) for host {self.host.host_id}"
                )

            if resp.status_code in _RETRYABLE_STATUS_CODES:
                last_exc = ProxmoxAPIError(
                    f"Proxmox API HTTP {resp.status_code} on host {self.host.host_id} endpoint {safe_endpoint}"
                )
                if attempt < self.max_retries:
                    delay = self.backoff_seconds * (2 ** attempt)
                    logger.warning(
                        "Retry %d/%d for host=%s endpoint=%s after HTTP %d",
                        attempt + 1,
                        self.max_retries,
                        self.host.host_id,
                        safe_endpoint,
                        resp.status_code,
                    )
                    self._sleep(delay)
                    continue
                raise last_exc

            if resp.status_code >= 400:
                raise ProxmoxAPIError(
                    f"Proxmox API HTTP {resp.status_code} on host {self.host.host_id} endpoint {safe_endpoint}"
                )

            try:
                payload = resp.json()
            except ValueError as exc:
                raise ProxmoxAPIError(
                    f"Invalid JSON response from host {self.host.host_id} endpoint {safe_endpoint}"
                ) from exc

            if not isinstance(payload, dict) or "data" not in payload:
                raise ProxmoxAPIError(
                    f"Unexpected Proxmox API payload from host {self.host.host_id} endpoint {safe_endpoint}"
                )
            return payload["data"]

        if last_exc is not None:
            raise last_exc
        raise ProxmoxAPIError(f"Unknown failure contacting host {self.host.host_id}")

    def get(self, endpoint: str) -> Any:
        """Perform a read-only GET request against ``/api2/json<endpoint>``."""
        return self._request("GET", endpoint)

    def _safe_node(self, node: str) -> str:
        try:
            return validate_node_name(node)
        except ValueError as exc:
            raise ProxmoxAPIError(str(exc)) from exc

    def get_version(self) -> dict[str, Any]:
        data = self.get("/version")
        return data if isinstance(data, dict) else {}

    def get_nodes(self) -> list[dict[str, Any]]:
        data = self.get("/nodes")
        return data if isinstance(data, list) else []

    def get_qemu_vms(self, node: str) -> list[dict[str, Any]]:
        data = self.get(f"/nodes/{self._safe_node(node)}/qemu")
        return data if isinstance(data, list) else []

    def get_qemu_config(self, node: str, vmid: int) -> dict[str, Any]:
        data = self.get(f"/nodes/{self._safe_node(node)}/qemu/{vmid}/config")
        return data if isinstance(data, dict) else {}

    def get_lxc_containers(self, node: str) -> list[dict[str, Any]]:
        data = self.get(f"/nodes/{self._safe_node(node)}/lxc")
        return data if isinstance(data, list) else []

    def get_lxc_config(self, node: str, vmid: int) -> dict[str, Any]:
        data = self.get(f"/nodes/{self._safe_node(node)}/lxc/{vmid}/config")
        return data if isinstance(data, dict) else {}

    def get_qemu_agent_network_interfaces(self, node: str, vmid: int) -> dict[str, Any]:
        """Read-only GET for QEMU Guest Agent network interfaces."""
        data = self.get(f"/nodes/{self._safe_node(node)}/qemu/{vmid}/agent/network-get-interfaces")
        return data if isinstance(data, dict) else {}

    def _safe_get_guest_ips(self, node: str, vmid: int, status: GuestStatus) -> tuple[tuple[str, ...], str, str | None]:
        """Return ``(ips, resolution_status, reason)`` without failing discovery."""
        if status != "running":
            return (), "unresolved", f"guest status is {status}; guest agent unavailable"
        try:
            payload = self.get_qemu_agent_network_interfaces(node, vmid)
        except ProxmoxAPIError as exc:
            logger.debug(
                "Guest agent network query unavailable for host=%s node=%s vmid=%d: %s",
                self.host.host_id,
                node,
                vmid,
                exc,
            )
            return (), "unresolved", "guest agent unavailable or disabled"

        ips = extract_usable_guest_ips(payload)
        if not ips:
            return (), "unresolved", "guest agent returned no usable non-loopback IP addresses"
        return ips, "resolved", None

    def get_storage(self, node: str) -> list[dict[str, Any]]:
        data = self.get(f"/nodes/{self._safe_node(node)}/storage")
        return data if isinstance(data, list) else []

    def _safe_get_config(self, guest_type: str, node: str, vmid: int) -> dict[str, Any]:
        """Fetch guest config for OS metadata; degrade gracefully if forbidden/unavailable."""
        try:
            if guest_type == "qemu":
                return self.get_qemu_config(node, vmid)
            return self.get_lxc_config(node, vmid)
        except ProxmoxAPIError as exc:
            logger.debug(
                "Could not read %s config for host=%s node=%s vmid=%d: %s",
                guest_type,
                self.host.host_id,
                node,
                vmid,
                exc,
            )
            return {}

    def discover(
        self,
        *,
        fetch_os_config: bool = True,
        fetch_guest_agent: bool = True,
    ) -> HostDiscoveryResult:
        """Discover version, nodes, QEMU VMs, LXCs, and storage for this host."""
        version = self.get_version()
        raw_nodes = self.get_nodes()

        nodes: list[DiscoveredNode] = []
        guests: list[DiscoveredGuest] = []
        storages: list[DiscoveredStorage] = []

        for rn in raw_nodes:
            node_name = str(rn.get("node", "")).strip()
            if not node_name:
                continue
            nodes.append(
                DiscoveredNode(
                    pve_host_id=self.host.host_id,
                    pve_host=self.host.address,
                    node_name=node_name,
                    status=str(rn.get("status", "unknown")).strip().lower(),
                    cpu_usage_ratio=_safe_float(rn.get("cpu")),
                    max_cpu=_safe_int(rn.get("maxcpu")),
                    mem_used_bytes=_safe_int(rn.get("mem")),
                    max_mem_bytes=_safe_int(rn.get("maxmem")),
                    uptime_seconds=_safe_int(rn.get("uptime")),
                )
            )

            # Storage
            for rs in self.get_storage(node_name):
                storages.append(
                    DiscoveredStorage(
                        pve_host_id=self.host.host_id,
                        node_name=node_name,
                        storage=str(rs.get("storage", "")),
                        storage_type=str(rs.get("type", "")),
                        content=str(rs.get("content", "")),
                        total_bytes=_safe_int(rs.get("total")),
                        used_bytes=_safe_int(rs.get("used")),
                        avail_bytes=_safe_int(rs.get("avail")),
                        enabled=bool(rs.get("enabled", 1)),
                        active=bool(rs.get("active", 0)),
                        shared=bool(rs.get("shared", 0)),
                    )
                )

            # QEMU VMs
            for rv in self.get_qemu_vms(node_name):
                vmid = _safe_int(rv.get("vmid"))
                if vmid is None or vmid <= 0:
                    continue
                name = str(rv.get("name", f"vm-{vmid}")).strip()
                tags = _parse_tags(rv.get("tags"))
                cfg = self._safe_get_config("qemu", node_name, vmid) if fetch_os_config else {}
                os_type = str(cfg["ostype"]).strip() if cfg.get("ostype") else None
                os_family = classify_os_family(
                    guest_type="qemu",
                    name=name,
                    os_type=os_type,
                    tags=tags,
                )
                status = _normalize_status(rv.get("status"))
                if fetch_guest_agent:
                    guest_ips, ip_status, ip_reason = self._safe_get_guest_ips(node_name, vmid, status)
                else:
                    guest_ips, ip_status, ip_reason = (), "unresolved", "guest agent discovery skipped"
                guests.append(
                    DiscoveredGuest(
                        pve_host_id=self.host.host_id,
                        pve_host=self.host.address,
                        node_name=node_name,
                        vmid=vmid,
                        name=name,
                        guest_type="qemu",
                        status=status,
                        os_family=os_family,
                        os_type=os_type,
                        guest_ip=guest_ips[0] if guest_ips else None,
                        guest_ips=guest_ips,
                        ip_resolution_status=ip_status,
                        ip_resolution_reason=ip_reason,
                        cpus=_safe_int(rv.get("cpus")),
                        cpu_usage_ratio=_safe_float(rv.get("cpu")),
                        mem_used_bytes=_safe_int(rv.get("mem")),
                        max_mem_bytes=_safe_int(rv.get("maxmem")),
                        max_disk_bytes=_safe_int(rv.get("maxdisk")),
                        uptime_seconds=_safe_int(rv.get("uptime")),
                        template=bool(rv.get("template", 0)),
                        dashboard_uid=vm_dashboard_uid(self.host.host_id, vmid),
                        tags=tags,
                    )
                )

            # LXC containers (no individual dashboard UID generated)
            for rl in self.get_lxc_containers(node_name):
                vmid = _safe_int(rl.get("vmid"))
                if vmid is None or vmid <= 0:
                    continue
                name = str(rl.get("name", f"ct-{vmid}")).strip()
                tags = _parse_tags(rl.get("tags"))
                cfg = self._safe_get_config("lxc", node_name, vmid) if fetch_os_config else {}
                os_type = str(cfg["ostype"]).strip() if cfg.get("ostype") else None
                os_family = classify_os_family(
                    guest_type="lxc",
                    name=name,
                    os_type=os_type,
                    tags=tags,
                )
                guests.append(
                    DiscoveredGuest(
                        pve_host_id=self.host.host_id,
                        pve_host=self.host.address,
                        node_name=node_name,
                        vmid=vmid,
                        name=name,
                        guest_type="lxc",
                        status=_normalize_status(rl.get("status")),
                        os_family=os_family,
                        os_type=os_type,
                        ip_resolution_status="unresolved",
                        ip_resolution_reason="LXC guest IP discovery not supported via QEMU guest agent",
                        cpus=_safe_int(rl.get("cpus")),
                        cpu_usage_ratio=_safe_float(rl.get("cpu")),
                        mem_used_bytes=_safe_int(rl.get("mem")),
                        max_mem_bytes=_safe_int(rl.get("maxmem")),
                        max_disk_bytes=_safe_int(rl.get("maxdisk")),
                        uptime_seconds=_safe_int(rl.get("uptime")),
                        template=bool(rl.get("template", 0)),
                        dashboard_uid=None,
                        tags=tags,
                    )
                )

        # Deterministic ordering for idempotent output & reports
        nodes.sort(key=lambda n: n.node_name)
        guests.sort(key=lambda g: (g.guest_type, g.vmid))
        storages.sort(key=lambda s: (s.node_name, s.storage))

        return HostDiscoveryResult(
            pve_host_id=self.host.host_id,
            hostname=self.host.hostname,
            address=self.host.address,
            pve_version=str(version["version"]) if version.get("version") is not None else None,
            pve_release=str(version["release"]) if version.get("release") is not None else None,
            pve_repoid=str(version["repoid"]) if version.get("repoid") is not None else None,
            reachable=True,
            nodes=tuple(nodes),
            guests=tuple(guests),
            storages=tuple(storages),
        )


def discover_all_hosts(
    hosts: Iterable[ProxmoxHostConfig],
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
    client_factory: Callable[..., ProxmoxClient] | None = None,
    fetch_os_config: bool = True,
    fetch_guest_agent: bool = True,
) -> list[HostDiscoveryResult]:
    """Discover each standalone Proxmox host independently; never fail the whole batch."""
    results: list[HostDiscoveryResult] = []
    factory = client_factory or ProxmoxClient

    for host in hosts:
        try:
            client = factory(
                host,
                timeout=timeout,
                max_retries=max_retries,
                backoff_seconds=backoff_seconds,
            )
            results.append(
                client.discover(
                    fetch_os_config=fetch_os_config,
                    fetch_guest_agent=fetch_guest_agent,
                )
            )
        except ProxmoxAPIError as exc:
            logger.error("Discovery failed for host=%s: %s", host.host_id, exc)
            results.append(
                HostDiscoveryResult(
                    pve_host_id=host.host_id,
                    hostname=host.hostname,
                    address=host.address,
                    reachable=False,
                    error=str(exc),
                    error_type=type(exc).__name__,
                )
            )

    results.sort(key=lambda r: r.pve_host_id)
    return results
