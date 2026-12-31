"""Safe filesystem helpers: atomic writes, timestamped backups, rollback, perms."""

from __future__ import annotations

import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

BACKUP_DIR_MODE = 0o700
SENSITIVE_FILE_MODE = 0o600
# Files Prometheus or Grafana must read (targets, rules, dashboards). They hold no secrets.
SHARED_FILE_MODE = 0o644
SHARED_DIR_MODE = 0o755


def ensure_not_symlink(path: Path | str) -> Path:
    """Reject symlinked paths for sensitive configuration and backup operations."""
    target = Path(path)
    if target.is_symlink():
        raise ValueError(f"Refusing to operate on symlink: {target}")
    return target


def ensure_private_dir(path: Path | str, mode: int = BACKUP_DIR_MODE) -> Path:
    """Create a directory if missing and apply restrictive permissions."""
    target = ensure_not_symlink(path)
    target.mkdir(parents=True, exist_ok=True)
    os.chmod(target, mode)
    return target


def ensure_output_dir(path: Path | str, mode: int) -> Path:
    """Create a directory with ``mode``; never change one that already exists.

    Output directories may belong to another service (for example a live
    Prometheus targets directory), so their permissions are left alone.
    """
    target = ensure_not_symlink(path)
    if not target.is_dir():
        target.mkdir(parents=True, exist_ok=True)
        os.chmod(target, mode)
    return target


def atomic_write_text(
    path: Path | str,
    content: str,
    *,
    mode: int | None = None,
    encoding: str = "utf-8",
    reject_symlinks: bool = True,
) -> Path:
    """Atomically write text to ``path`` using a same-directory temp file.

    On any error (including ``PermissionError`` or interrupted writes), the
    temporary file is removed and the existing destination file remains intact.
    """
    target = Path(path)
    if reject_symlinks:
        ensure_not_symlink(target)
    target.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(tmp_path, mode)
        elif target.exists() and not target.is_symlink():
            os.chmod(tmp_path, target.stat().st_mode & 0o777)
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return target


def set_restrictive_permissions(
    path: Path | str, mode: int = SENSITIVE_FILE_MODE
) -> None:
    """Apply restrictive owner-only permissions to sensitive files."""
    target = ensure_not_symlink(path)
    os.chmod(target, mode)


def create_backup(
    source_path: Path | str,
    backup_dir: Path | str,
    *,
    label: str | None = None,
) -> Path:
    """Copy ``source_path`` into ``backup_dir`` (mode 0700) with UTC timestamp."""
    src = ensure_not_symlink(source_path)
    if not src.is_file():
        raise FileNotFoundError(f"Cannot back up missing file: {src}")

    dest_dir = ensure_private_dir(backup_dir, BACKUP_DIR_MODE)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    suffix = f".{label}" if label else ""
    dest = dest_dir / f"{src.name}.{stamp}{suffix}.bak"
    counter = 1
    while dest.exists():
        dest = dest_dir / f"{src.name}.{stamp}{suffix}.{counter}.bak"
        counter += 1

    shutil.copy2(src, dest)
    set_restrictive_permissions(dest, SENSITIVE_FILE_MODE)
    return dest


def list_backups(backup_dir: Path | str, filename: str | None = None) -> list[Path]:
    """Return backups sorted newest-first."""
    base = Path(backup_dir)
    if not base.is_dir():
        return []
    pattern = f"{filename}.*.bak" if filename else "*.bak"
    return sorted(base.glob(pattern), key=lambda p: p.name, reverse=True)


def rollback_file(
    backup_path: Path | str,
    destination_path: Path | str,
    *,
    mode: int | None = None,
) -> Path:
    """Restore ``destination_path`` atomically from ``backup_path``."""
    bak = ensure_not_symlink(backup_path)
    ensure_not_symlink(destination_path)
    if not bak.is_file():
        raise FileNotFoundError(f"Backup file not found: {bak}")
    content = bak.read_text(encoding="utf-8")
    dest = Path(destination_path)
    if mode is not None:
        dest_mode = mode
    elif dest.is_file():
        # Backups are always 0600; restoring must not lock out the file's reader.
        dest_mode = dest.stat().st_mode & 0o777
    else:
        dest_mode = bak.stat().st_mode & 0o777
    return atomic_write_text(destination_path, content, mode=dest_mode)
