"""Configuration loader with env-var substitution and strict validation."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Mapping

import yaml

from .models import (
    PROTECTED_GRAFANA_UIDS,
    MonitoringSettings,
    PlatformConfig,
    ProxmoxHostConfig,
)
from .uid import normalize_host_id
from .validators import validate_address, validate_port

_ENV_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class ConfigError(ValueError):
    """Raised when configuration loading or validation fails."""


def _interpolate_env(value: Any, environ: Mapping[str, str]) -> Any:
    if isinstance(value, str):
        def _replace(match: re.Match[str]) -> str:
            var_name = match.group(1)
            return environ.get(var_name, "")

        return _ENV_VAR_RE.sub(_replace, value)
    if isinstance(value, list):
        return [_interpolate_env(item, environ) for item in value]
    if isinstance(value, dict):
        return {k: _interpolate_env(v, environ) for k, v in value.items()}
    return value


def _validate_address(address: str, field_name: str) -> str:
    try:
        return validate_address(address, field_name)
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc


def _validate_url(url: str, field_name: str, *, required: bool = True) -> str:
    cleaned = url.strip()
    if not cleaned:
        if required:
            raise ConfigError(f"{field_name} must not be empty")
        return ""
    if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
        raise ConfigError(f"{field_name} must start with http:// or https://")
    return cleaned.rstrip("/")


def load_config(
    path: Path | str,
    *,
    environ: Mapping[str, str] | None = None,
    require_secrets: bool = False,
) -> PlatformConfig:
    """Load and validate ``hosts.yaml`` with optional secret enforcement."""
    cfg_path = Path(path)
    if not cfg_path.is_file():
        raise ConfigError(f"Configuration file not found: {cfg_path}")

    raw_text = cfg_path.read_text(encoding="utf-8")
    try:
        parsed = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {cfg_path}: {exc}") from exc

    if not isinstance(parsed, dict):
        raise ConfigError(f"Configuration root must be a mapping in {cfg_path}")

    env = os.environ if environ is None else environ
    data = _interpolate_env(parsed, env)

    mon_raw = data.get("monitoring")
    if not isinstance(mon_raw, dict):
        raise ConfigError("Missing or invalid 'monitoring' section")

    protected_raw = mon_raw.get("protected_dashboard_uids", [])
    if not isinstance(protected_raw, list):
        raise ConfigError("monitoring.protected_dashboard_uids must be a list")
    protected = tuple(sorted(set(str(u).strip() for u in protected_raw if str(u).strip()) | PROTECTED_GRAFANA_UIDS))

    monitoring = MonitoringSettings(
        host_ip=_validate_address(str(mon_raw.get("host_ip", "")), "monitoring.host_ip"),
        prometheus_url=_validate_url(
            str(mon_raw.get("prometheus_url", "")),
            "monitoring.prometheus_url",
            required=require_secrets,
        ),
        grafana_url=_validate_url(
            str(mon_raw.get("grafana_url", "")),
            "monitoring.grafana_url",
            required=require_secrets,
        ),
        grafana_api_token=str(mon_raw.get("grafana_api_token", "")).strip(),
        grafana_folder=str(mon_raw.get("grafana_folder", "Proxmox Monitoring")).strip() or "Proxmox Monitoring",
        protected_dashboard_uids=protected,
        pve_exporter_url=_validate_url(
            str(mon_raw.get("pve_exporter_url", "http://pve-exporter:9221")),
            "monitoring.pve_exporter_url",
        ),
        targets_dir=str(mon_raw.get("targets_dir", "targets")).strip() or "targets",
        backups_dir=str(mon_raw.get("backups_dir", "backups")).strip() or "backups",
        reports_dir=str(mon_raw.get("reports_dir", "reports")).strip() or "reports",
    )

    hosts_raw = data.get("proxmox_hosts")
    if not isinstance(hosts_raw, list) or not hosts_raw:
        raise ConfigError("'proxmox_hosts' must be a non-empty list")

    hosts: list[ProxmoxHostConfig] = []
    seen_ids: set[str] = set()
    seen_addresses: set[str] = set()
    seen_modules: set[str] = set()

    for idx, item in enumerate(hosts_raw):
        if not isinstance(item, dict):
            raise ConfigError(f"proxmox_hosts[{idx}] must be a mapping")
        try:
            host_id = normalize_host_id(str(item.get("host_id", "")))
        except ValueError as exc:
            raise ConfigError(f"proxmox_hosts[{idx}]: {exc}") from exc

        address = _validate_address(str(item.get("address", "")), f"proxmox_hosts[{idx}].address")
        exporter_module = str(item.get("exporter_module", "")).strip()
        if not exporter_module:
            raise ConfigError(f"proxmox_hosts[{idx}].exporter_module must not be empty")

        if host_id in seen_ids:
            raise ConfigError(f"Duplicate host_id: {host_id!r}")
        if address in seen_addresses:
            raise ConfigError(f"Duplicate Proxmox host address: {address!r}")
        if exporter_module in seen_modules:
            raise ConfigError(f"Duplicate exporter_module: {exporter_module!r}")
        seen_ids.add(host_id)
        seen_addresses.add(address)
        seen_modules.add(exporter_module)

        try:
            port = validate_port(item.get("port", 8006), f"proxmox_hosts[{idx}].port")
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc

        tls_verify = bool(item.get("tls_verify", True))
        tls_insecure_reason = item.get("tls_insecure_reason")
        if not tls_verify and not str(tls_insecure_reason or "").strip():
            raise ConfigError(
                f"proxmox_hosts[{idx}] ({host_id}): tls_verify=false requires tls_insecure_reason"
            )

        enabled = bool(item.get("enabled", True))
        token_name = str(item.get("token_name", "")).strip()
        token_value = str(item.get("token_value", "")).strip()
        if require_secrets and enabled and (not token_name or not token_value):
            raise ConfigError(
                f"proxmox_hosts[{idx}] ({host_id}): missing token_name or token_value for enabled host"
            )

        hosts.append(
            ProxmoxHostConfig(
                host_id=host_id,
                hostname=str(item.get("hostname", "")).strip() or host_id,
                address=address,
                port=port,
                node_name=str(item.get("node_name", "")).strip() or host_id,
                expected_version=(
                    str(item["expected_version"]).strip()
                    if item.get("expected_version") is not None
                    else None
                ),
                api_user=str(item.get("api_user", "")).strip(),
                token_name=token_name,
                token_value=token_value,
                exporter_module=exporter_module,
                tls_verify=tls_verify,
                tls_ca_bundle=(
                    str(item["tls_ca_bundle"]).strip()
                    if item.get("tls_ca_bundle") is not None
                    else None
                ),
                tls_insecure_reason=(
                    str(tls_insecure_reason).strip() if tls_insecure_reason else None
                ),
                enabled=enabled,
            )
        )

    return PlatformConfig(monitoring=monitoring, proxmox_hosts=tuple(hosts))
