"""Core data models for Proxmox hosts, guests, monitoring settings, and targets."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

GuestType = Literal["qemu", "lxc"]
OSFamily = Literal["linux", "kali", "windows", "other"]
GuestStatus = Literal["running", "stopped", "paused", "unknown"]

HOST_ID_MAX_LEN = 48
PROTECTED_GRAFANA_UIDS = frozenset({"10347"})


@dataclass(frozen=True)
class MonitoringSettings:
    host_ip: str
    prometheus_url: str
    grafana_url: str
    grafana_api_token: str = ""
    grafana_folder: str = "Proxmox Monitoring"
    protected_dashboard_uids: tuple[str, ...] = ("10347",)
    pve_exporter_url: str = "http://pve-exporter:9221"
    targets_dir: str = "targets"
    backups_dir: str = "backups"
    reports_dir: str = "reports"


@dataclass(frozen=True)
class ProxmoxHostConfig:
    host_id: str
    hostname: str
    address: str
    node_name: str
    api_user: str
    token_name: str
    token_value: str
    exporter_module: str
    port: int = 8006
    expected_version: str | None = None
    tls_verify: bool = True
    tls_ca_bundle: str | None = None
    tls_insecure_reason: str | None = None
    enabled: bool = True

    def masked_summary(self) -> dict[str, object]:
        """Return a safe representation with no secret material."""
        return {
            "host_id": self.host_id,
            "hostname": self.hostname,
            "address": self.address,
            "port": self.port,
            "node_name": self.node_name,
            "expected_version": self.expected_version,
            "api_user": self.api_user,
            "token_name_set": bool(self.token_name),
            "token_value_set": bool(self.token_value),
            "exporter_module": self.exporter_module,
            "tls_verify": self.tls_verify,
            "enabled": self.enabled,
        }


@dataclass(frozen=True)
class PlatformConfig:
    monitoring: MonitoringSettings
    proxmox_hosts: tuple[ProxmoxHostConfig, ...] = field(default_factory=tuple)

    def enabled_hosts(self) -> list[ProxmoxHostConfig]:
        return [h for h in self.proxmox_hosts if h.enabled]

    def collect_secrets(self) -> list[str]:
        """Return non-empty secret values for log redaction."""
        secrets: list[str] = []
        if self.monitoring.grafana_api_token:
            secrets.append(self.monitoring.grafana_api_token)
        for host in self.proxmox_hosts:
            if host.token_value:
                secrets.append(host.token_value)
        return secrets


@dataclass(frozen=True)
class DiscoveredGuest:
    pve_host_id: str
    pve_host: str
    node_name: str
    vmid: int
    name: str
    guest_type: GuestType
    status: GuestStatus
    os_family: OSFamily = "other"
    os_type: str | None = None
    os_detail: str | None = None
    guest_ip: str | None = None
    guest_ips: tuple[str, ...] = ()
    ip_resolution_status: str = "unknown"
    ip_resolution_reason: str | None = None
    cpus: int | None = None
    cpu_usage_ratio: float | None = None
    mem_used_bytes: int | None = None
    max_mem_bytes: int | None = None
    max_disk_bytes: int | None = None
    uptime_seconds: int | None = None
    template: bool = False
    dashboard_uid: str | None = None
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class DiscoveredStorage:
    pve_host_id: str
    node_name: str
    storage: str
    storage_type: str
    content: str = ""
    total_bytes: int | None = None
    used_bytes: int | None = None
    avail_bytes: int | None = None
    enabled: bool = True
    active: bool = True
    shared: bool = False


@dataclass(frozen=True)
class DiscoveredNode:
    pve_host_id: str
    pve_host: str
    node_name: str
    status: str
    cpu_usage_ratio: float | None = None
    max_cpu: int | None = None
    mem_used_bytes: int | None = None
    max_mem_bytes: int | None = None
    uptime_seconds: int | None = None


@dataclass(frozen=True)
class HostDiscoveryResult:
    pve_host_id: str
    hostname: str
    address: str
    pve_version: str | None = None
    pve_release: str | None = None
    pve_repoid: str | None = None
    reachable: bool = True
    error: str | None = None
    error_type: str | None = None
    nodes: tuple[DiscoveredNode, ...] = ()
    guests: tuple[DiscoveredGuest, ...] = ()
    storages: tuple[DiscoveredStorage, ...] = ()

    @property
    def qemu_count(self) -> int:
        return sum(1 for g in self.guests if g.guest_type == "qemu")

    @property
    def lxc_count(self) -> int:
        return sum(1 for g in self.guests if g.guest_type == "lxc")

