"""Deterministic Prometheus file_sd target generator."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from typing import Iterable

from .config import ConfigError
from .models import HostDiscoveryResult
from .profile_manager import ProfileConfig, default_profiles
from .validators import validate_address, validate_port

MANAGED_TARGET_FILES = ("linux.json", "windows.json", "proxmox-nodes.json")


def format_target_endpoint(address: str, port: int) -> str:
    """Format host/IP and port for Prometheus scrape targets (IPv6 bracketed)."""
    valid_addr = validate_address(address, "address")
    valid_port = validate_port(port, "port")
    try:
        ip = ipaddress.ip_address(valid_addr)
    except ValueError:
        return f"{valid_addr}:{valid_port}"
    if isinstance(ip, ipaddress.IPv6Address):
        return f"[{ip}]:{valid_port}"
    return f"{ip}:{valid_port}"


def _is_usable_ip(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        # Validated DNS hostname
        return True
    return not (ip.is_loopback or ip.is_unspecified or ip.is_link_local or ip.is_multicast)


@dataclass(frozen=True)
class TargetEntry:
    targets: tuple[str, ...]
    labels: dict[str, str]

    def to_dict(self) -> dict[str, object]:
        return {
            "targets": list(self.targets),
            "labels": dict(sorted(self.labels.items())),
        }


@dataclass(frozen=True)
class SkippedCandidate:
    host_id: str
    guest_id: str | None
    reason: str
    category: str  # "unresolved" | "disabled" | "invalid"


@dataclass(frozen=True)
class TargetGenerationResult:
    linux_targets: tuple[dict[str, object], ...] = ()
    windows_targets: tuple[dict[str, object], ...] = ()
    proxmox_node_targets: tuple[dict[str, object], ...] = ()
    unresolved: tuple[SkippedCandidate, ...] = ()
    disabled: tuple[SkippedCandidate, ...] = ()
    invalid: tuple[SkippedCandidate, ...] = ()
    unreachable_host_ids: tuple[str, ...] = ()

    def files_map(self) -> dict[str, list[dict[str, object]]]:
        return {
            "linux.json": list(self.linux_targets),
            "windows.json": list(self.windows_targets),
            "proxmox-nodes.json": list(self.proxmox_node_targets),
        }


def _select_guest_profile(os_family: str, override_profile: str | None, profiles: ProfileConfig):
    if override_profile:
        return profiles.get_profile(override_profile)
    if os_family in ("linux", "kali"):
        return profiles.get_profile("linux")
    if os_family == "windows":
        return profiles.get_profile("windows")
    return None


def _sort_entries(entries: list[dict[str, object]]) -> tuple[dict[str, object], ...]:
    return tuple(
        sorted(
            entries,
            key=lambda e: (
                e["labels"].get("host_id", ""),  # type: ignore[union-attr]
                e["labels"].get("guest_id", ""),  # type: ignore[union-attr]
                e["targets"][0],  # type: ignore[index]
            ),
        )
    )


def generate_targets(
    results: Iterable[HostDiscoveryResult],
    profile_config: ProfileConfig | None = None,
) -> TargetGenerationResult:
    """Generate deterministic Prometheus file_sd target lists from discovery results."""
    profiles = profile_config if profile_config is not None else ProfileConfig(profiles=default_profiles())

    linux_entries: list[dict[str, object]] = []
    windows_entries: list[dict[str, object]] = []
    node_entries: list[dict[str, object]] = []

    unresolved: list[SkippedCandidate] = []
    disabled: list[SkippedCandidate] = []
    invalid: list[SkippedCandidate] = []
    unreachable_hosts: list[str] = []

    seen_endpoints: dict[str, str] = {}

    for host in sorted(results, key=lambda r: r.pve_host_id):
        if not host.reachable:
            unreachable_hosts.append(host.pve_host_id)
            unresolved.append(
                SkippedCandidate(
                    host_id=host.pve_host_id,
                    guest_id=None,
                    reason=host.error or "Proxmox host unreachable",
                    category="unresolved",
                )
            )
            continue

        # 1. Proxmox node target
        h_override = profiles.host_overrides.get(host.pve_host_id)
        if h_override and not h_override.enabled:
            disabled.append(
                SkippedCandidate(
                    host_id=host.pve_host_id,
                    guest_id=None,
                    reason="host target disabled by override",
                    category="disabled",
                )
            )
        else:
            try:
                node_prof = profiles.get_profile(
                    h_override.profile if (h_override and h_override.profile) else "proxmox_node"
                )
                node_addr = (
                    h_override.node_exporter_address
                    if (h_override and h_override.node_exporter_address)
                    else host.address
                )
                node_port = (
                    h_override.node_exporter_port
                    if (h_override and h_override.node_exporter_port is not None)
                    else node_prof.port
                )
                endpoint = format_target_endpoint(node_addr, node_port)
                if not _is_usable_ip(node_addr):
                    raise ValueError(f"unusable node address {node_addr!r}")
                if endpoint in seen_endpoints:
                    raise ValueError(f"duplicate target endpoint {endpoint!r} (already assigned to {seen_endpoints[endpoint]})")
                seen_endpoints[endpoint] = f"{host.pve_host_id}:node"
                node_name = host.nodes[0].node_name if host.nodes else host.hostname
                env = (h_override.environment if (h_override and h_override.environment) else node_prof.environment)
                node_entries.append(
                    TargetEntry(
                        targets=(endpoint,),
                        labels={
                            "host_id": host.pve_host_id,
                            "node_name": node_name,
                            "guest_type": "pve_node",
                            "os_family": "proxmox_node",
                            "exporter": node_prof.exporter,
                            "environment": env,
                        },
                    ).to_dict()
                )
            except (ConfigError, ValueError) as exc:
                invalid.append(
                    SkippedCandidate(
                        host_id=host.pve_host_id,
                        guest_id=None,
                        reason=str(exc),
                        category="invalid",
                    )
                )

        # 2. Guest targets (QEMU VMs; LXCs are summarized on main overview, not individual targets)
        for guest in sorted(host.guests, key=lambda g: (g.guest_type, g.vmid)):
            if guest.guest_type != "qemu":
                continue

            prefix = "vm"
            guest_id = f"{prefix}-{guest.vmid}"
            g_override = profiles.guest_overrides.get((host.pve_host_id, guest.vmid))

            if g_override and not g_override.enabled:
                disabled.append(
                    SkippedCandidate(
                        host_id=host.pve_host_id,
                        guest_id=guest_id,
                        reason="guest disabled by override",
                        category="disabled",
                    )
                )
                continue

            os_family = (
                g_override.os_family
                if (g_override and g_override.os_family)
                else guest.os_family
            )
            try:
                profile = _select_guest_profile(
                    os_family,
                    g_override.profile if g_override else None,
                    profiles,
                )
            except ConfigError as exc:
                invalid.append(
                    SkippedCandidate(
                        host_id=host.pve_host_id,
                        guest_id=guest_id,
                        reason=str(exc),
                        category="invalid",
                    )
                )
                continue

            if profile is None:
                unresolved.append(
                    SkippedCandidate(
                        host_id=host.pve_host_id,
                        guest_id=guest_id,
                        reason=f"unsupported or unknown os_family={os_family!r}",
                        category="unresolved",
                    )
                )
                continue

            ip_source = (
                g_override.static_ip
                if (g_override and g_override.static_ip)
                else guest.guest_ip
            )
            if not ip_source:
                reason = guest.ip_resolution_reason or "no usable guest IP discovered"
                unresolved.append(
                    SkippedCandidate(
                        host_id=host.pve_host_id,
                        guest_id=guest_id,
                        reason=reason,
                        category="unresolved",
                    )
                )
                continue

            port = (
                g_override.port
                if (g_override and g_override.port is not None)
                else profile.port
            )
            try:
                if not _is_usable_ip(ip_source):
                    raise ValueError(f"unusable guest IP {ip_source!r}")
                endpoint = format_target_endpoint(ip_source, port)
                if endpoint in seen_endpoints:
                    raise ValueError(
                        f"duplicate target endpoint {endpoint!r} (already assigned to {seen_endpoints[endpoint]})"
                    )
            except ValueError as exc:
                invalid.append(
                    SkippedCandidate(
                        host_id=host.pve_host_id,
                        guest_id=guest_id,
                        reason=str(exc),
                        category="invalid",
                    )
                )
                continue

            seen_endpoints[endpoint] = f"{host.pve_host_id}:{guest_id}"
            env = (
                g_override.environment
                if (g_override and g_override.environment)
                else profile.environment
            )
            entry = TargetEntry(
                targets=(endpoint,),
                labels={
                    "host_id": host.pve_host_id,
                    "guest_id": guest_id,
                    "vm_name": guest.name,
                    "guest_type": guest.guest_type,
                    "os_family": os_family,
                    "exporter": profile.exporter,
                    "environment": env,
                },
            ).to_dict()

            if os_family in ("linux", "kali"):
                linux_entries.append(entry)
            elif os_family == "windows":
                windows_entries.append(entry)
            else:
                unresolved.append(
                    SkippedCandidate(
                        host_id=host.pve_host_id,
                        guest_id=guest_id,
                        reason=f"no target file bucket for os_family={os_family!r}",
                        category="unresolved",
                    )
                )

    return TargetGenerationResult(
        linux_targets=_sort_entries(linux_entries),
        windows_targets=_sort_entries(windows_entries),
        proxmox_node_targets=_sort_entries(node_entries),
        unresolved=tuple(unresolved),
        disabled=tuple(disabled),
        invalid=tuple(invalid),
        unreachable_host_ids=tuple(sorted(unreachable_hosts)),
    )
