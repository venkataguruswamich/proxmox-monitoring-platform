"""Platform-specific pinned exporter installation profiles."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .config import ConfigError
from .exporter_models import ExporterInstallProfile
from .fs_utils import ensure_not_symlink
from .validators import validate_address, validate_port

VALID_EXPORTER_OS = frozenset({"linux", "windows", "proxmox"})
_FORBIDDEN_LINUX_USERS = frozenset({"root", "0"})


def default_exporter_profiles() -> dict[str, ExporterInstallProfile]:
    """Return built-in pinned, least-privilege exporter installation profiles."""
    return {
        "linux_node_exporter": ExporterInstallProfile(
            name="linux_node_exporter",
            exporter="node_exporter",
            os_family="linux",
            pinned_version="1.10.2",
            supported_archs=("amd64", "arm64"),
            install_dir="/opt/monitoring/exporters/node_exporter",
            service_name="node_exporter.service",
            service_user="node_exporter",
            listen_address="127.0.0.1",
            port=9100,
            collectors=("cpu", "meminfo", "filesystem", "diskstats", "netdev", "loadavg", "uname"),
            metrics_path="/metrics",
            notes="Non-root systemd service. Restrict firewall to monitoring server IP explicitly.",
        ),
        "windows_exporter": ExporterInstallProfile(
            name="windows_exporter",
            exporter="windows_exporter",
            os_family="windows",
            pinned_version="0.29.2",
            supported_archs=("amd64",),
            install_dir="C:\\Program Files\\windows_exporter",
            service_name="windows_exporter",
            service_user="NT SERVICE\\windows_exporter",
            listen_address="127.0.0.1",
            port=9182,
            collectors=("cpu", "memory", "logical_disk", "net", "os", "cs", "system"),
            metrics_path="/metrics",
            notes="Do not disable Windows Defender or Firewall. Explicit collector allowlist only.",
        ),
        "proxmox_exporter_plan": ExporterInstallProfile(
            name="proxmox_exporter_plan",
            exporter="pve_exporter",
            os_family="proxmox",
            pinned_version="3.4.3",
            supported_archs=("amd64",),
            install_dir="/opt/monitoring/pve-exporter",
            service_name="pve-exporter",
            service_user="pve_exporter",
            listen_address="127.0.0.1",
            port=9221,
            collectors=(),
            metrics_path="/pve",
            notes="Planning-only profile: Proxmox API metrics are collected externally by pve-exporter, not installed inside guest VMs.",
        ),
    }


def _parse_profile(name: str, raw: Any) -> ExporterInstallProfile:
    if not isinstance(raw, dict):
        raise ConfigError(f"exporter_profiles.{name} must be a mapping")
    norm_name = name.strip().lower()
    if not norm_name:
        raise ConfigError("Exporter profile name must not be empty")

    exporter = str(raw.get("exporter", "")).strip()
    if not exporter:
        raise ConfigError(f"exporter_profiles.{norm_name}: exporter is required")

    os_family = str(raw.get("os_family", "")).strip().lower()
    if os_family not in VALID_EXPORTER_OS:
        raise ConfigError(
            f"exporter_profiles.{norm_name}: invalid os_family {os_family!r}; expected {sorted(VALID_EXPORTER_OS)}"
        )

    pinned_version = str(raw.get("pinned_version", "")).strip()
    if not pinned_version:
        raise ConfigError(f"exporter_profiles.{norm_name}: pinned_version is required")

    archs_raw = raw.get("supported_archs", [])
    if not isinstance(archs_raw, list) or not archs_raw:
        raise ConfigError(f"exporter_profiles.{norm_name}: supported_archs must be a non-empty list")
    supported_archs = tuple(str(a).strip().lower() for a in archs_raw if str(a).strip())

    install_dir = str(raw.get("install_dir", "")).strip()
    service_name = str(raw.get("service_name", "")).strip()
    service_user = str(raw.get("service_user", "")).strip()
    if not install_dir or not service_name or not service_user:
        raise ConfigError(
            f"exporter_profiles.{norm_name}: install_dir, service_name, and service_user are required"
        )
    if os_family == "linux" and service_user.lower() in _FORBIDDEN_LINUX_USERS:
        raise ConfigError(
            f"exporter_profiles.{norm_name}: Linux exporter must not run as {service_user!r}"
        )

    try:
        listen_addr = validate_address(
            str(raw.get("listen_address", "127.0.0.1")),
            f"exporter_profiles.{norm_name}.listen_address",
        )
        port = validate_port(raw.get("port"), f"exporter_profiles.{norm_name}.port")
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc

    collectors_raw = raw.get("collectors", [])
    if not isinstance(collectors_raw, list):
        raise ConfigError(f"exporter_profiles.{norm_name}: collectors must be a list")
    collectors = tuple(str(c).strip() for c in collectors_raw if str(c).strip())

    return ExporterInstallProfile(
        name=norm_name,
        exporter=exporter,
        os_family=os_family,
        pinned_version=pinned_version,
        supported_archs=supported_archs,
        install_dir=install_dir,
        service_name=service_name,
        service_user=service_user,
        listen_address=listen_addr,
        port=port,
        collectors=collectors,
        metrics_path=str(raw.get("metrics_path", "/metrics")).strip() or "/metrics",
        notes=str(raw.get("notes", "")).strip(),
    )


def load_exporter_profiles(path: Path | str | None = None) -> dict[str, ExporterInstallProfile]:
    """Load exporter installation profiles from YAML (defaults if path is None)."""
    if path is None:
        return default_exporter_profiles()

    cfg_path = ensure_not_symlink(path)
    if not cfg_path.is_file():
        raise ConfigError(f"Exporter profiles file not found: {cfg_path}")
    try:
        parsed = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {cfg_path}: {exc}") from exc

    if not isinstance(parsed, dict):
        raise ConfigError(f"Exporter profiles root must be a mapping in {cfg_path}")

    raw_profiles = parsed.get("exporter_profiles")
    if not isinstance(raw_profiles, dict) or not raw_profiles:
        raise ConfigError("'exporter_profiles' must be a non-empty mapping")

    profiles: dict[str, ExporterInstallProfile] = {}
    for raw_name, raw_val in raw_profiles.items():
        norm_name = str(raw_name).strip().lower()
        if norm_name in profiles:
            raise ConfigError(f"Duplicate exporter profile: {norm_name!r}")
        profiles[norm_name] = _parse_profile(norm_name, raw_val)
    return profiles
