"""Lock-safe ownership registry for automation-managed Grafana dashboards."""

from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .dashboard_models import ManagedDashboardRecord
from .fs_utils import (
    SENSITIVE_FILE_MODE,
    atomic_write_text,
    create_backup,
    ensure_not_symlink,
    ensure_private_dir,
)


class DashboardRegistryError(RuntimeError):
    """Raised when the managed dashboard registry is corrupt or unsafe."""


@contextmanager
def _registry_lock(registry_path: Path) -> Iterator[None]:
    ensure_private_dir(registry_path.parent, 0o700)
    lock_path = ensure_not_symlink(registry_path.parent / f".{registry_path.name}.lock")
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


def _read_locked(path: Path) -> dict[str, ManagedDashboardRecord]:
    ensure_not_symlink(path)
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise DashboardRegistryError(f"Invalid JSON in dashboard registry {path}: {exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("dashboards"), dict):
        raise DashboardRegistryError(f"Invalid schema in dashboard registry {path}")
    records: dict[str, ManagedDashboardRecord] = {}
    for uid, entry in raw["dashboards"].items():
        if not isinstance(entry, dict):
            raise DashboardRegistryError(f"Invalid entry for uid={uid!r} in {path}")
        records[str(uid)] = ManagedDashboardRecord.from_dict(entry)
    return records


def _write_locked(
    path: Path,
    records: dict[str, ManagedDashboardRecord],
    *,
    backup_dir: Path | str,
) -> Path | None:
    payload = {
        "schema_version": 1,
        "dashboards": {
            uid: records[uid].to_dict() for uid in sorted(records.keys())
        },
    }
    rendered = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    json.loads(rendered)

    bak: Path | None = None
    if path.exists():
        bak = create_backup(path, backup_dir, label="pre-registry-update")
    atomic_write_text(path, rendered, mode=SENSITIVE_FILE_MODE)
    return bak


def load_registry(registry_path: Path | str) -> dict[str, ManagedDashboardRecord]:
    """Load managed dashboard ownership records safely."""
    path = ensure_not_symlink(registry_path)
    if not path.exists():
        return {}
    with _registry_lock(path):
        return _read_locked(path)


def upsert_registry_records(
    registry_path: Path | str,
    updates: list[ManagedDashboardRecord],
    *,
    backup_dir: Path | str = "backups",
) -> tuple[dict[str, ManagedDashboardRecord], Path | None]:
    """Atomically upsert managed dashboard records without deleting existing entries."""
    path = ensure_not_symlink(registry_path)
    with _registry_lock(path):
        records = _read_locked(path)
        changed = False
        for rec in updates:
            prev = records.get(rec.uid)
            if prev is None or prev != rec:
                records[rec.uid] = rec
                changed = True
        bak: Path | None = None
        if changed or not path.exists():
            bak = _write_locked(path, records, backup_dir=backup_dir)
        return records, bak
