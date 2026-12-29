"""Multi-module exporter profile definitions and per-host/guest overrides."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .config import ConfigError
from .fs_utils import ensure_not_symlink
from .uid import normalize_host_id
from .validators import validate_address, validate_port

VALID_OS_FAMILIES = frozenset({"linux", "kali", "windows", "proxmox_node", "other"})
_DURATION_UNITS = ("s", "m", "h")


def _validate_duration(raw: Any, field_name: str) -> str:
    if not isinstance(raw, str):
        raise ConfigError(f"{field_name} must be a Prometheus duration string (e.g. '30s')")
    val = raw.strip()
    if len(val) < 2 or not val.endswith(_DURATION_UNITS) or not val[:-1].isdigit() or int(val[:-1]) <= 0:
        raise ConfigError(f"Invalid Prometheus duration for {field_name}: {raw!r}")
    return val


@dataclass(frozen=True)
class ExporterProfile:
    name: str
    exporter: str
    os_family: str
    port: int
    scrape_interval: str = "30s"
    scrape_timeout: str = "10s"
    environment: str = "production"
    metrics_path: str = "/metrics"


@dataclass(frozen=True)
class HostTargetOverride:
    host_id: str
    node_exporter_address: str | None = None
    node_exporter_port: int | None = None
    profile: str | None = None
    environment: str | None = None
    enabled: bool = True


@dataclass(frozen=True)
class GuestTargetOverride:
    host_id: str
    vmid: int
    static_ip: str | None = None
    port: int | None = None
    profile: str | None = None
    os_family: str | None = None
    environment: str | None = None
    enabled: bool = True


@dataclass(frozen=True)
class ProfileConfig:
    profiles: dict[str, ExporterProfile] = field(default_factory=dict)
    host_overrides: dict[str, HostTargetOverride] = field(default_factory=dict)
    guest_overrides: dict[tuple[str, int], GuestTargetOverride] = field(default_factory=dict)

    def get_profile(self, name: str) -> ExporterProfile:
        if name not in self.profiles:
            raise ConfigError(f"Unknown exporter profile: {name!r}")
        return self.profiles[name]


def default_profiles() -> dict[str, ExporterProfile]:
    """Return built-in default profiles for linux, windows, and proxmox_node."""
    return {
        "linux": ExporterProfile(
            name="linux",
            exporter="node_exporter",
            os_family="linux",
            port=9100,
            scrape_interval="30s",
            scrape_timeout="10s",
        ),
        "windows": ExporterProfile(
            name="windows",
            exporter="windows_exporter",
            os_family="windows",
            port=9182,
            scrape_interval="30s",
            scrape_timeout="10s",
        ),
        "proxmox_node": ExporterProfile(
            name="proxmox_node",
            exporter="node_exporter",
            os_family="proxmox_node",
            port=9100,
            scrape_interval="30s",
            scrape_timeout="10s",
        ),
    }


def _parse_profile_entry(name: str, raw: Any) -> ExporterProfile:
    if not isinstance(raw, dict):
        raise ConfigError(f"Profile {name!r} must be a mapping")
    cleaned_name = name.strip().lower()
    if not cleaned_name:
        raise ConfigError("Profile name must not be empty")

    exporter = str(raw.get("exporter", "")).strip()
    if not exporter:
        raise ConfigError(f"Profile {cleaned_name!r}: exporter must not be empty")

    os_family = str(raw.get("os_family", "")).strip().lower()
    if os_family not in VALID_OS_FAMILIES:
        raise ConfigError(
            f"Profile {cleaned_name!r}: invalid os_family {os_family!r}; expected one of {sorted(VALID_OS_FAMILIES)}"
        )

    try:
        port = validate_port(raw.get("port"), f"profiles.{cleaned_name}.port")
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc

    scrape_interval = _validate_duration(
        raw.get("scrape_interval", "30s"), f"profiles.{cleaned_name}.scrape_interval"
    )
    scrape_timeout = _validate_duration(
        raw.get("scrape_timeout", "10s"), f"profiles.{cleaned_name}.scrape_timeout"
    )
    environment = str(raw.get("environment", "production")).strip() or "production"
    metrics_path = str(raw.get("metrics_path", "/metrics")).strip() or "/metrics"
    if not metrics_path.startswith("/"):
        raise ConfigError(f"Profile {cleaned_name!r}: metrics_path must start with '/'")

    return ExporterProfile(
        name=cleaned_name,
        exporter=exporter,
        os_family=os_family,
        port=port,
        scrape_interval=scrape_interval,
        scrape_timeout=scrape_timeout,
        environment=environment,
        metrics_path=metrics_path,
    )


def load_profile_config(path: Path | str | None = None) -> ProfileConfig:
    """Load exporter profiles and overrides from YAML (defaults if path is None)."""
    if path is None:
        return ProfileConfig(profiles=default_profiles())

    cfg_path = ensure_not_symlink(path)
    if not cfg_path.is_file():
        raise ConfigError(f"Profiles configuration file not found: {cfg_path}")

    try:
        parsed = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {cfg_path}: {exc}") from exc

    if not isinstance(parsed, dict):
        raise ConfigError(f"Profiles configuration root must be a mapping in {cfg_path}")

    profiles_raw = parsed.get("profiles")
    if profiles_raw is None:
        profiles = default_profiles()
    else:
        if not isinstance(profiles_raw, dict) or not profiles_raw:
            raise ConfigError("'profiles' must be a non-empty mapping")
        profiles = {}
        seen_names: set[str] = set()
        for raw_name, raw_val in profiles_raw.items():
            norm_name = str(raw_name).strip().lower()
            if norm_name in seen_names:
                raise ConfigError(f"Duplicate exporter profile: {norm_name!r}")
            seen_names.add(norm_name)
            profiles[norm_name] = _parse_profile_entry(norm_name, raw_val)

    host_overrides: dict[str, HostTargetOverride] = {}
    ho_raw = parsed.get("host_overrides") or {}
    if not isinstance(ho_raw, dict):
        raise ConfigError("'host_overrides' must be a mapping")
    for raw_hid, val in ho_raw.items():
        if not isinstance(val, dict):
            raise ConfigError(f"host_overrides.{raw_hid} must be a mapping")
        try:
            hid = normalize_host_id(str(raw_hid))
            addr = (
                validate_address(str(val["node_exporter_address"]), f"host_overrides.{hid}.node_exporter_address")
                if val.get("node_exporter_address") is not None
                else None
            )
            port = (
                validate_port(val["node_exporter_port"], f"host_overrides.{hid}.node_exporter_port")
                if val.get("node_exporter_port") is not None
                else None
            )
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
        if hid in host_overrides:
            raise ConfigError(f"Duplicate host_override for host_id {hid!r}")
        prof_name = str(val["profile"]).strip().lower() if val.get("profile") else None
        if prof_name and prof_name not in profiles:
            raise ConfigError(f"host_overrides.{hid}: unknown profile {prof_name!r}")
        host_overrides[hid] = HostTargetOverride(
            host_id=hid,
            node_exporter_address=addr,
            node_exporter_port=port,
            profile=prof_name,
            environment=str(val["environment"]).strip() if val.get("environment") else None,
            enabled=bool(val.get("enabled", True)),
        )

    guest_overrides: dict[tuple[str, int], GuestTargetOverride] = {}
    go_raw = parsed.get("guest_overrides") or {}
    if not isinstance(go_raw, dict):
        raise ConfigError("'guest_overrides' must be a mapping")
    for key_str, val in go_raw.items():
        if not isinstance(val, dict):
            raise ConfigError(f"guest_overrides.{key_str} must be a mapping")
        if ":" not in str(key_str):
            raise ConfigError(f"guest_overrides key {key_str!r} must have format '<host_id>:<vmid>'")
        raw_hid, raw_vmid = str(key_str).split(":", 1)
        try:
            hid = normalize_host_id(raw_hid)
        except ValueError as exc:
            raise ConfigError(f"guest_overrides.{key_str}: {exc}") from exc
        if not raw_vmid.isdigit() or int(raw_vmid) <= 0:
            raise ConfigError(f"guest_overrides.{key_str}: invalid VMID {raw_vmid!r}")
        vmid = int(raw_vmid)
        try:
            static_ip = (
                validate_address(str(val["static_ip"]), f"guest_overrides.{key_str}.static_ip")
                if val.get("static_ip") is not None
                else None
            )
            port = (
                validate_port(val["port"], f"guest_overrides.{key_str}.port")
                if val.get("port") is not None
                else None
            )
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
        prof_name = str(val["profile"]).strip().lower() if val.get("profile") else None
        if prof_name and prof_name not in profiles:
            raise ConfigError(f"guest_overrides.{key_str}: unknown profile {prof_name!r}")
        os_family = str(val["os_family"]).strip().lower() if val.get("os_family") else None
        if os_family and os_family not in VALID_OS_FAMILIES:
            raise ConfigError(f"guest_overrides.{key_str}: invalid os_family {os_family!r}")
        guest_overrides[(hid, vmid)] = GuestTargetOverride(
            host_id=hid,
            vmid=vmid,
            static_ip=static_ip,
            port=port,
            profile=prof_name,
            os_family=os_family,
            environment=str(val["environment"]).strip() if val.get("environment") else None,
            enabled=bool(val.get("enabled", True)),
        )

    return ProfileConfig(
        profiles=profiles,
        host_overrides=host_overrides,
        guest_overrides=guest_overrides,
    )
