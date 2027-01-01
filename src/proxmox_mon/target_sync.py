"""Safe, idempotent synchronization of managed Prometheus file_sd target JSON."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .fs_utils import (
    SHARED_DIR_MODE,
    SHARED_FILE_MODE,
    atomic_write_text,
    create_backup,
    ensure_not_symlink,
    ensure_output_dir,
)
from .target_generator import MANAGED_TARGET_FILES, TargetGenerationResult


class TargetSyncError(RuntimeError):
    """Raised when Prometheus target validation or synchronization fails."""


def validate_file_sd_payload(data: Any, filename: str) -> list[dict[str, object]]:
    """Validate that ``data`` conforms to Prometheus file_sd JSON schema."""
    if not isinstance(data, list):
        raise TargetSyncError(f"{filename}: file_sd root must be a JSON array")

    validated: list[dict[str, object]] = []
    seen_targets: set[str] = set()
    for idx, item in enumerate(data):
        if not isinstance(item, dict):
            raise TargetSyncError(f"{filename}[{idx}]: target group must be an object")
        targets = item.get("targets")
        labels = item.get("labels", {})
        if not isinstance(targets, list) or not targets or not all(isinstance(t, str) and t.strip() for t in targets):
            raise TargetSyncError(f"{filename}[{idx}]: 'targets' must be a non-empty list of strings")
        if not isinstance(labels, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in labels.items()):
            raise TargetSyncError(f"{filename}[{idx}]: 'labels' must be a string-to-string mapping")
        for t in targets:
            if t in seen_targets:
                raise TargetSyncError(f"{filename}: duplicate target {t!r}")
            seen_targets.add(t)
        validated.append({"targets": list(targets), "labels": dict(sorted(labels.items()))})
    return validated


def _target_key(entry: dict[str, object]) -> str:
    labels = entry.get("labels", {})
    assert isinstance(labels, dict)
    host_id = str(labels.get("host_id", ""))
    guest_id = str(labels.get("guest_id", "node"))
    return f"{host_id}:{guest_id}"


def _read_existing_targets(path: Path) -> list[dict[str, object]]:
    ensure_not_symlink(path)
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise TargetSyncError(f"Invalid existing JSON in {path}: {exc}") from exc
    return validate_file_sd_payload(raw, path.name)


@dataclass(frozen=True)
class FileDiff:
    filename: str
    added: tuple[dict[str, object], ...] = ()
    removed: tuple[dict[str, object], ...] = ()
    modified: tuple[dict[str, object], ...] = ()
    unchanged: tuple[dict[str, object], ...] = ()
    preserved_unreachable: tuple[dict[str, object], ...] = ()
    merged_targets: tuple[dict[str, object], ...] = ()

    @property
    def has_changes(self) -> bool:
        return bool(self.added or self.removed or self.modified)


@dataclass(frozen=True)
class SyncPlan:
    output_dir: str
    file_diffs: dict[str, FileDiff] = field(default_factory=dict)
    unresolved: tuple[dict[str, object], ...] = ()
    disabled: tuple[dict[str, object], ...] = ()
    invalid: tuple[dict[str, object], ...] = ()
    backups_created: tuple[str, ...] = ()
    applied: bool = False

    def to_summary_dict(self) -> dict[str, object]:
        files_summary: dict[str, object] = {}
        for fname, diff in sorted(self.file_diffs.items()):
            files_summary[fname] = {
                "added": len(diff.added),
                "removed": len(diff.removed),
                "modified": len(diff.modified),
                "unchanged": len(diff.unchanged),
                "preserved_unreachable": len(diff.preserved_unreachable),
                "added_targets": [e["targets"][0] for e in diff.added],  # type: ignore[index]
                "removed_targets": [e["targets"][0] for e in diff.removed],  # type: ignore[index]
                "modified_targets": [e["targets"][0] for e in diff.modified],  # type: ignore[index]
            }
        return {
            "output_dir": self.output_dir,
            "applied": self.applied,
            "files": files_summary,
            "unresolved": list(self.unresolved),
            "disabled": list(self.disabled),
            "invalid": list(self.invalid),
            "backups_created": list(self.backups_created),
        }


def _compute_file_diff(
    filename: str,
    existing: list[dict[str, object]],
    generated: list[dict[str, object]],
    *,
    unreachable_host_ids: set[str],
    allow_remove: bool,
) -> FileDiff:
    existing_by_key = {_target_key(e): e for e in existing}
    generated_by_key = {_target_key(e): e for e in generated}

    added: list[dict[str, object]] = []
    removed: list[dict[str, object]] = []
    modified: list[dict[str, object]] = []
    unchanged: list[dict[str, object]] = []
    preserved: list[dict[str, object]] = []
    merged: list[dict[str, object]] = []

    for key, gen_entry in sorted(generated_by_key.items()):
        if key not in existing_by_key:
            added.append(gen_entry)
            merged.append(gen_entry)
        elif existing_by_key[key] == gen_entry:
            unchanged.append(gen_entry)
            merged.append(gen_entry)
        else:
            modified.append(gen_entry)
            merged.append(gen_entry)

    for key, ex_entry in sorted(existing_by_key.items()):
        if key in generated_by_key:
            continue
        labels = ex_entry.get("labels", {})
        host_id = str(labels.get("host_id", "")) if isinstance(labels, dict) else ""
        if host_id in unreachable_host_ids or not allow_remove:
            preserved.append(ex_entry)
            merged.append(ex_entry)
        else:
            removed.append(ex_entry)

    merged.sort(
        key=lambda e: (
            str(e["labels"].get("host_id", "")),  # type: ignore[union-attr]
            str(e["labels"].get("guest_id", "")),  # type: ignore[union-attr]
            str(e["targets"][0]),  # type: ignore[index]
        )
    )
    return FileDiff(
        filename=filename,
        added=tuple(added),
        removed=tuple(removed),
        modified=tuple(modified),
        unchanged=tuple(unchanged),
        preserved_unreachable=tuple(preserved),
        merged_targets=tuple(merged),
    )


def sync_targets(
    generation: TargetGenerationResult,
    output_dir: Path | str,
    *,
    backup_dir: Path | str = "backups",
    dry_run: bool = True,
    allow_remove: bool = False,
    file_mode: int = SHARED_FILE_MODE,
) -> SyncPlan:
    """Diff and optionally apply managed Prometheus file_sd target files safely.

    Only touches ``linux.json``, ``windows.json``, and ``proxmox-nodes.json``.
    Never deletes unmanaged files or targets belonging to unreachable hosts.
    """
    out_dir = ensure_not_symlink(output_dir)
    if out_dir.exists() and not out_dir.is_dir():
        raise TargetSyncError(f"Output path exists and is not a directory: {out_dir}")

    unreachable = set(generation.unreachable_host_ids)
    files_map = generation.files_map()
    diffs: dict[str, FileDiff] = {}

    for fname in MANAGED_TARGET_FILES:
        target_path = out_dir / fname
        existing = _read_existing_targets(target_path) if out_dir.exists() else []
        candidate = validate_file_sd_payload(files_map[fname], fname)
        diffs[fname] = _compute_file_diff(
            fname,
            existing,
            candidate,
            unreachable_host_ids=unreachable,
            allow_remove=allow_remove,
        )

    unresolved_list = tuple(
        {"host_id": c.host_id, "guest_id": c.guest_id, "reason": c.reason}
        for c in generation.unresolved
    )
    disabled_list = tuple(
        {"host_id": c.host_id, "guest_id": c.guest_id, "reason": c.reason}
        for c in generation.disabled
    )
    invalid_list = tuple(
        {"host_id": c.host_id, "guest_id": c.guest_id, "reason": c.reason}
        for c in generation.invalid
    )

    if dry_run:
        return SyncPlan(
            output_dir=str(out_dir),
            file_diffs=diffs,
            unresolved=unresolved_list,
            disabled=disabled_list,
            invalid=invalid_list,
            applied=False,
        )

    ensure_output_dir(out_dir, SHARED_DIR_MODE)
    backups: list[str] = []

    for fname in MANAGED_TARGET_FILES:
        diff = diffs[fname]
        target_path = out_dir / fname
        if target_path.exists() and not diff.has_changes:
            os.chmod(ensure_not_symlink(target_path), file_mode)
            continue

        # Validate final merged JSON before creating backup or replacing target file.
        validated_final = validate_file_sd_payload(list(diff.merged_targets), fname)
        rendered = json.dumps(validated_final, indent=2, sort_keys=True) + "\n"
        # Round-trip parse verification before write.
        json.loads(rendered)

        if target_path.exists():
            bak = create_backup(target_path, backup_dir, label=f"pre-sync-{fname}")
            backups.append(str(bak))

        atomic_write_text(target_path, rendered, mode=file_mode)

    return SyncPlan(
        output_dir=str(out_dir),
        file_diffs=diffs,
        unresolved=unresolved_list,
        disabled=disabled_list,
        invalid=invalid_list,
        backups_created=tuple(backups),
        applied=True,
    )
