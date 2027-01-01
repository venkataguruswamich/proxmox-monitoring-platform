"""Deterministic, idempotent planner for Linux, Windows, and Proxmox exporters."""

from __future__ import annotations

import ipaddress

from .exporter_models import (
    ExporterInstallPlan,
    ExporterInstallProfile,
    ExporterTargetSpec,
)
from .validators import validate_address, validate_port


def _is_wildcard(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_unspecified
    except ValueError:  # a hostname
        return False


def _parse_version_tuple(version: str) -> tuple[int, ...] | None:
    parts = version.strip().lstrip("v").split(".")
    nums: list[int] = []
    for p in parts:
        if not p.isdigit():
            return None
        nums.append(int(p))
    return tuple(nums) if nums else None


def plan_exporter_installation(
    target: ExporterTargetSpec,
    profile: ExporterInstallProfile,
) -> ExporterInstallPlan:
    """Generate a deterministic, side-effect-free installation or upgrade plan."""
    os_family = target.os_family.strip().lower()
    arch = target.architecture.strip().lower()
    listen_address = target.listen_address_override or profile.listen_address
    port = target.port_override if target.port_override is not None else profile.port

    warnings: list[str] = []
    unresolved: list[str] = []

    try:
        listen_address = validate_address(listen_address, "listen_address")
        port = validate_port(port, "port")
    except ValueError as exc:
        return ExporterInstallPlan(
            target_id=target.target_id,
            os_family=os_family,
            architecture=arch,
            exporter=profile.exporter,
            profile_name=profile.name,
            current_version=target.installed_version,
            desired_version=profile.pinned_version,
            status="validation_failed",
            service_name=profile.service_name,
            service_user=profile.service_user,
            listen_address=listen_address,
            port=port,
            install_dir=profile.install_dir,
            warnings=(str(exc),),
            unresolved_requirements=("Valid listen address and TCP port required",),
        )

    # Validation only: warn on wildcard listen addresses without binding a socket.
    if _is_wildcard(listen_address):
        warnings.append(
            f"Listen address {listen_address} binds all interfaces; restrict firewall strictly to monitoring server IP."
        )

    # OS compatibility check
    if os_family != profile.os_family:
        return ExporterInstallPlan(
            target_id=target.target_id,
            os_family=os_family,
            architecture=arch,
            exporter=profile.exporter,
            profile_name=profile.name,
            current_version=target.installed_version,
            desired_version=profile.pinned_version,
            status="unsupported_os",
            service_name=profile.service_name,
            service_user=profile.service_user,
            listen_address=listen_address,
            port=port,
            install_dir=profile.install_dir,
            warnings=(f"Profile {profile.name!r} targets {profile.os_family!r}, got {os_family!r}",),
            unresolved_requirements=("Select a matching OS exporter profile",),
        )

    # Architecture check
    if arch not in profile.supported_archs:
        return ExporterInstallPlan(
            target_id=target.target_id,
            os_family=os_family,
            architecture=arch,
            exporter=profile.exporter,
            profile_name=profile.name,
            current_version=target.installed_version,
            desired_version=profile.pinned_version,
            status="unsupported_arch",
            service_name=profile.service_name,
            service_user=profile.service_user,
            listen_address=listen_address,
            port=port,
            install_dir=profile.install_dir,
            warnings=(f"Architecture {arch!r} not in supported list {list(profile.supported_archs)}",),
            unresolved_requirements=("Provide a supported architecture binary/profile",),
        )

    # Proxmox API exporter is planning-only (never installed via guest OS workflow)
    if os_family == "proxmox":
        return ExporterInstallPlan(
            target_id=target.target_id,
            os_family=os_family,
            architecture=arch,
            exporter=profile.exporter,
            profile_name=profile.name,
            current_version=target.installed_version,
            desired_version=profile.pinned_version,
            status="plan_only",
            service_name=profile.service_name,
            service_user=profile.service_user,
            listen_address=listen_address,
            port=port,
            install_dir=profile.install_dir,
            validation_steps=(
                f"Verify external pve-exporter HTTP GET {profile.metrics_path} on port {port}",
                "Confirm Proxmox API metrics are distinct from host Node Exporter and guest OS metrics",
            ),
            warnings=("Proxmox exporter is not installed via Linux guest exporter workflow",),
            unresolved_requirements=("Verify standalone host API token and exporter container health",),
        )

    # Custom config conflict check
    if target.has_custom_config or not target.is_managed:
        return ExporterInstallPlan(
            target_id=target.target_id,
            os_family=os_family,
            architecture=arch,
            exporter=profile.exporter,
            profile_name=profile.name,
            current_version=target.installed_version,
            desired_version=profile.pinned_version,
            status="config_conflict",
            service_name=profile.service_name,
            service_user=profile.service_user,
            listen_address=listen_address,
            port=port,
            install_dir=profile.install_dir,
            warnings=("Existing unmanaged installation or custom configuration detected; refusing silent overwrite",),
            unresolved_requirements=("Review and reconcile existing configuration before proceeding",),
        )

    # Platform-specific permissions, actions, validation, rollback
    if os_family == "linux":
        permissions = ("Create non-root system user", "Write systemd unit file", "Reload systemd daemon")
        config_changes = (
            f"Configure {profile.service_name} to run as non-root user {profile.service_user}",
            f"Set listen endpoint to {listen_address}:{port}",
            f"Enable collectors: {','.join(profile.collectors) if profile.collectors else 'default'}",
        )
        warnings.append("Firewall rules are NOT modified automatically.")
        validation_steps = (
            f"Verify {profile.service_name} is active and enabled",
            f"Verify HTTP GET http://{listen_address}:{port}{profile.metrics_path} returns 200",
        )
    else:
        permissions = ("Local Administrator required for Windows service registration",)
        config_changes = (
            f"Configure Windows service {profile.service_name} on {listen_address}:{port}",
            f"Explicit collector allowlist: {','.join(profile.collectors) if profile.collectors else 'default'}",
        )
        warnings.append("Windows Defender and Windows Firewall are NOT disabled or modified automatically.")
        validation_steps = (
            f"Verify Windows service {profile.service_name} status is Running",
            f"Verify HTTP GET http://{listen_address}:{port}{profile.metrics_path} returns 200",
        )

    current = target.installed_version
    desired = profile.pinned_version

    if current is None:
        status = "install"
        actions = (
            f"Stage pinned {profile.exporter} v{desired} ({os_family}/{arch}) in {profile.install_dir}",
            f"Install and configure service {profile.service_name} ({profile.service_user})",
            f"Enable and start {profile.service_name}",
        )
        rollback = (
            f"Stop and disable {profile.service_name}",
            f"Remove staged binary from {profile.install_dir}",
        )
    elif current == desired:
        if target.service_healthy is False:
            status = "service_unhealthy"
            actions = (
                f"Inspect {profile.service_name} logs and configuration (do not overwrite custom settings)",
                f"Restart {profile.service_name} only after explicit operator approval",
            )
            rollback = (f"Restore previous known-good unit/config for {profile.service_name}",)
            warnings.append("Exporter is at desired version but reported unhealthy.")
        else:
            status = "noop"
            actions = ()
            rollback = ()
    else:
        cur_t = _parse_version_tuple(current)
        des_t = _parse_version_tuple(desired)
        if cur_t is not None and des_t is not None and cur_t > des_t:
            warnings.append(f"Installed version {current} is newer than pinned version {desired} (downgrade planned).")
        status = "upgrade"
        actions = (
            f"Back up existing {profile.exporter} v{current} binary and config",
            f"Stage pinned {profile.exporter} v{desired} ({os_family}/{arch})",
            f"Switch service {profile.service_name} to v{desired} and restart",
        )
        rollback = (
            f"Stop {profile.service_name}",
            f"Restore backed-up {profile.exporter} v{current} binary and config",
            f"Start {profile.service_name} and verify HTTP 200 on {profile.metrics_path}",
        )

    return ExporterInstallPlan(
        target_id=target.target_id,
        os_family=os_family,
        architecture=arch,
        exporter=profile.exporter,
        profile_name=profile.name,
        current_version=current,
        desired_version=desired,
        status=status,
        service_name=profile.service_name,
        service_user=profile.service_user,
        listen_address=listen_address,
        port=port,
        install_dir=profile.install_dir,
        required_permissions=permissions,
        actions=actions,
        config_changes=config_changes if status != "noop" else (),
        validation_steps=validation_steps,
        rollback_steps=rollback,
        warnings=tuple(warnings),
        unresolved_requirements=tuple(unresolved),
    )
