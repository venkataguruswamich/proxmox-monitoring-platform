"""Lock-safe ownership registry for managed exporter installations."""

from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .exporter_models import ManagedExporterRecord
from .fs_utils import (
    SENSITIVE_FILE_MODE,
    atomic_write_text,
    create_backup,
    ensure_not_symlink,
    ensure_private_dir,
)


class ExporterRegistryError(RuntimeError):
    """Raised when the managed exporter registry is corrupt or unsafe."""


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


def _read_locked(path: Path) -> dict[str, ManagedExporterRecord]:
    ensure_not_symlink(path)
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ExporterRegistryError(f"Invalid JSON in exporter registry {path}: {exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("exporters"), dict):
        raise ExporterRegistryError(f"Invalid schema in exporter registry {path}")
    records: dict[str, ManagedExporterRecord] = {}
    for target_id, entry in raw["exporters"].items():
        if not isinstance(entry, dict):
            raise ExporterRegistryError(f"Invalid entry for target_id={target_id!r} in {path}")
        records[str(target_id)] = ManagedExporterRecord.from_dict(entry)
    return records


def _write_locked(
    path: Path,
    records: dict[str, ManagedExporterRecord],
    *,
    backup_dir: Path | str,
) -> Path | None:
    payload = {
        "schema_version": 1,
        "exporters": {tid: records[tid].to_dict() for tid in sorted(records.keys())},
    }
    rendered = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    json.loads(rendered)

    bak: Path | None = None
    if path.exists():
        bak = create_backup(path, backup_dir, label="pre-exporter-registry")
    atomic_write_text(path, rendered, mode=SENSITIVE_FILE_MODE)
    return bak


def load_exporter_registry(registry_path: Path | str) -> dict[str, ManagedExporterRecord]:
    """Load managed exporter records safely."""
    path = ensure_not_symlink(registry_path)
    if not path.exists():
        return {}
    with _registry_lock(path):
        return _read_locked(path)


def upsert_exporter_records(
    registry_path: Path | str,
    updates: list[ManagedExporterRecord],
    *,
    backup_dir: Path | str = "backups",
) -> tuple[dict[str, ManagedExporterRecord], Path | None]:
    """Atomically upsert managed exporter records without deleting existing entries."""
    path = ensure_not_symlink(registry_path)
    with _registry_lock(path):
        records = _read_locked(path)
        changed = False
        for rec in updates:
            prev = records.get(rec.target_id)
            if prev is None or prev != rec:
                records[rec.target_id] = rec
                changed = True
        bak: Path | None = None
        if changed or not path.exists():
            bak = _write_locked(path, records, backup_dir=backup_dir)
        return records, bak
