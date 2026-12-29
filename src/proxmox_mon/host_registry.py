"""Idempotent, lock-safe add/remove management for standalone Proxmox hosts."""

from __future__ import annotations

import fcntl
import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import yaml

from .config import ConfigError, load_config
from .fs_utils import (
    SENSITIVE_FILE_MODE,
    atomic_write_text,
    create_backup,
    ensure_not_symlink,
)
from .uid import normalize_host_id
from .validators import validate_address, validate_env_name, validate_port


@contextmanager
def _registry_lock(config_path: Path) -> Iterator[None]:
    """Acquire an exclusive advisory lock protecting read-modify-write."""
    lock_path = ensure_not_symlink(config_path.parent / f".{config_path.name}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, SENSITIVE_FILE_MODE)
    try:
        os.chmod(lock_path, SENSITIVE_FILE_MODE)
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _load_raw_yaml(path: Path) -> dict[str, Any]:
    ensure_not_symlink(path)
    if not path.is_file():
        raise ConfigError(f"Configuration file not found: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"Configuration root must be a mapping in {path}")
    hosts = data.get("proxmox_hosts")
    if hosts is None:
        data["proxmox_hosts"] = []
    elif not isinstance(hosts, list):
        raise ConfigError("'proxmox_hosts' must be a list")
    return data


def _validate_and_write(
    config_path: Path,
    data: dict[str, Any],
    *,
    backup_dir: Path | str,
    backup_label: str,
) -> Path:
    """Validate candidate YAML with ``load_config`` before backup and atomic replace."""
    rendered = yaml.safe_dump(data, sort_keys=False, allow_unicode=False)

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{config_path.name}.validate.", suffix=".tmp", dir=str(config_path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(rendered)
            handle.flush()
        os.chmod(tmp_path, SENSITIVE_FILE_MODE)
        load_config(tmp_path, require_secrets=False)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    backup_path = create_backup(config_path, backup_dir, label=backup_label)
    atomic_write_text(config_path, rendered, mode=SENSITIVE_FILE_MODE)
    return backup_path


def add_proxmox_host(
    config_path: Path | str,
    *,
    host_id: str,
    address: str,
    hostname: str | None = None,
    node_name: str | None = None,
    api_user: str = "monitoring@pve",
    token_name_env: str | None = None,
    token_value_env: str | None = None,
    exporter_module: str | None = None,
    port: int = 8006,
    tls_verify: bool = True,
    tls_insecure_reason: str | None = None,
    enabled: bool = False,
    backup_dir: Path | str = "backups",
    dry_run: bool = False,
) -> tuple[str, Path | None]:
    """Idempotently add a standalone Proxmox host using env-var secret placeholders.

    Returns ``(status, backup_path)`` where ``status`` is one of:
    ``"added"``, ``"unchanged"``, or ``"dry-run"``.
    """
    path = ensure_not_symlink(config_path)
    norm_id = normalize_host_id(host_id)
    try:
        valid_addr = validate_address(address, "address")
        valid_port = validate_port(port, "port")
        safe_prefix = re.sub(r"[^A-Z0-9]+", "_", norm_id.upper()).strip("_")
        tn_env = validate_env_name(
            token_name_env or f"PVE_{safe_prefix}_TOKEN_NAME", "token_name_env"
        )
        tv_env = validate_env_name(
            token_value_env or f"PVE_{safe_prefix}_TOKEN_VALUE", "token_value_env"
        )
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc

    if not tls_verify and not str(tls_insecure_reason or "").strip():
        raise ConfigError("tls_verify=false requires tls_insecure_reason")

    module = (exporter_module or f"pve_{norm_id.replace('-', '_')}").strip()

    with _registry_lock(path):
        data = _load_raw_yaml(path)
        hosts: list[dict[str, Any]] = data["proxmox_hosts"]

        for existing in hosts:
            ex_id = str(existing.get("host_id", "")).strip().lower()
            ex_addr = str(existing.get("address", "")).strip()
            ex_mod = str(existing.get("exporter_module", "")).strip()
            if ex_id == norm_id:
                if ex_addr == valid_addr and ex_mod == module:
                    return "unchanged", None
                raise ConfigError(
                    f"host_id {norm_id!r} already exists with different address/module"
                )
            if ex_addr == valid_addr:
                raise ConfigError(f"address {valid_addr!r} is already registered as {ex_id!r}")
            if ex_mod == module:
                raise ConfigError(f"exporter_module {module!r} is already registered as {ex_id!r}")

        entry: dict[str, Any] = {
            "host_id": norm_id,
            "hostname": (hostname or norm_id).strip(),
            "address": valid_addr,
            "port": valid_port,
            "node_name": (node_name or hostname or norm_id).strip(),
            "api_user": api_user.strip(),
            "token_name": f"${{{tn_env}}}",
            "token_value": f"${{{tv_env}}}",
            "exporter_module": module,
            "tls_verify": tls_verify,
            "enabled": enabled,
        }
        if not tls_verify and tls_insecure_reason:
            entry["tls_insecure_reason"] = tls_insecure_reason.strip()

        if dry_run:
            return "dry-run", None

        hosts.append(entry)
        backup_path = _validate_and_write(
            path, data, backup_dir=backup_dir, backup_label="pre-add-proxmox"
        )
        return "added", backup_path


def remove_proxmox_host(
    config_path: Path | str,
    *,
    host_id: str,
    backup_dir: Path | str = "backups",
    dry_run: bool = False,
) -> tuple[str, Path | None]:
    """Idempotently remove a standalone Proxmox host by ``host_id``.

    Returns ``(status, backup_path)`` where ``status`` is one of:
    ``"removed"``, ``"not_found"``, or ``"dry-run"``.
    """
    path = ensure_not_symlink(config_path)
    norm_id = normalize_host_id(host_id)

    with _registry_lock(path):
        data = _load_raw_yaml(path)
        hosts: list[dict[str, Any]] = data["proxmox_hosts"]

        remaining = [
            h for h in hosts if str(h.get("host_id", "")).strip().lower() != norm_id
        ]
        if len(remaining) == len(hosts):
            return "not_found", None

        if dry_run:
            return "dry-run", None

        data["proxmox_hosts"] = remaining
        backup_path = _validate_and_write(
            path, data, backup_dir=backup_dir, backup_label="pre-remove-proxmox"
        )
        return "removed", backup_path
