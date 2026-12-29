"""Safe, idempotent synchronization of Grafana dashboards with ownership tracking."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .dashboard_generator import GeneratedDashboard
from .dashboard_models import (
    ManagedDashboardRecord,
    canonical_dashboard_hash,
    validate_dashboard_json,
)
from .dashboard_registry import load_registry, upsert_registry_records
from .grafana_client import GrafanaClient
from .models import PROTECTED_GRAFANA_UIDS


@dataclass(frozen=True)
class DashboardSyncItem:
    uid: str
    title: str
    dashboard_type: str
    action: str  # "create" | "update" | "unchanged" | "conflict_unmanaged" | "protected"
    reason: str = ""


@dataclass(frozen=True)
class DashboardSyncPlan:
    items: tuple[DashboardSyncItem, ...] = ()
    applied: bool = False
    registry_backup: str | None = None
    missing_from_desired: tuple[str, ...] = ()

    def to_summary_dict(self) -> dict[str, object]:
        counts: dict[str, int] = {}
        for item in self.items:
            counts[item.action] = counts.get(item.action, 0) + 1
        return {
            "applied": self.applied,
            "counts": dict(sorted(counts.items())),
            "missing_from_desired": list(self.missing_from_desired),
            "registry_backup": self.registry_backup,
            "items": [
                {
                    "uid": i.uid,
                    "title": i.title,
                    "type": i.dashboard_type,
                    "action": i.action,
                    "reason": i.reason,
                }
                for i in self.items
            ],
        }


def sync_dashboards(
    dashboards: Iterable[GeneratedDashboard],
    grafana_client: GrafanaClient,
    registry_path: Path | str,
    *,
    backup_dir: Path | str = "backups",
    protected_uids: Iterable[str] = (),
    dry_run: bool = True,
    folder_uid: str | None = None,
) -> DashboardSyncPlan:
    """Compare and optionally synchronize managed dashboards to Grafana.

    Safety guarantees:
    - Never overwrites manually managed (unregistered) existing dashboards.
    - Never overwrites protected UIDs (always including ``10347``).
    - Never deletes dashboards automatically.
    - Tracks ownership and content hash in a lock-safe registry.
    """
    desired_list = list(dashboards)
    protected = frozenset(set(protected_uids) | PROTECTED_GRAFANA_UIDS)
    registry = load_registry(registry_path)

    desired_uids = {d.uid for d in desired_list}
    missing = tuple(sorted(uid for uid in registry.keys() if uid not in desired_uids))

    items: list[DashboardSyncItem] = []
    to_upsert_records: list[ManagedDashboardRecord] = []

    for d in desired_list:
        validate_dashboard_json(d.document, label=d.uid)
        if d.uid in protected:
            items.append(
                DashboardSyncItem(
                    uid=d.uid,
                    title=d.title,
                    dashboard_type=d.dashboard_type,
                    action="protected",
                    reason="UID is in protected dashboard guardlist",
                )
            )
            continue

        desired_hash = canonical_dashboard_hash(d.document)
        remote = grafana_client.get_dashboard(d.uid)
        reg_entry = registry.get(d.uid)

        if remote is None:
            items.append(
                DashboardSyncItem(
                    uid=d.uid,
                    title=d.title,
                    dashboard_type=d.dashboard_type,
                    action="create",
                    reason="dashboard does not exist in Grafana",
                )
            )
            if not dry_run:
                resp = grafana_client.create_dashboard(d.document, folder_uid=folder_uid)
                version = int(resp.get("version", 1)) if isinstance(resp, dict) else 1
                to_upsert_records.append(
                    ManagedDashboardRecord(
                        uid=d.uid,
                        title=d.title,
                        dashboard_type=d.dashboard_type,
                        local_file=d.relative_path,
                        ownership_status="managed",
                        host_id=d.host_id,
                        guest_id=d.guest_id,
                        version=version,
                        content_hash=desired_hash,
                    )
                )
            continue

        # Remote exists — verify ownership before updating
        if reg_entry is None or reg_entry.ownership_status != "managed":
            items.append(
                DashboardSyncItem(
                    uid=d.uid,
                    title=d.title,
                    dashboard_type=d.dashboard_type,
                    action="conflict_unmanaged",
                    reason="existing dashboard is not owned by automation registry",
                )
            )
            continue

        remote_doc = remote.get("dashboard", {})
        remote_hash = canonical_dashboard_hash(remote_doc) if isinstance(remote_doc, dict) else ""
        if remote_hash == desired_hash:
            items.append(
                DashboardSyncItem(
                    uid=d.uid,
                    title=d.title,
                    dashboard_type=d.dashboard_type,
                    action="unchanged",
                    reason="remote dashboard matches desired definition",
                )
            )
            continue

        items.append(
            DashboardSyncItem(
                uid=d.uid,
                title=d.title,
                dashboard_type=d.dashboard_type,
                action="update",
                reason="managed dashboard content changed",
            )
        )
        if not dry_run:
            resp = grafana_client.update_dashboard(d.document, folder_uid=folder_uid)
            version = int(resp.get("version", reg_entry.version + 1)) if isinstance(resp, dict) else reg_entry.version + 1
            to_upsert_records.append(
                ManagedDashboardRecord(
                    uid=d.uid,
                    title=d.title,
                    dashboard_type=d.dashboard_type,
                    local_file=d.relative_path,
                    ownership_status="managed",
                    host_id=d.host_id,
                    guest_id=d.guest_id,
                    version=version,
                    content_hash=desired_hash,
                )
            )

    reg_backup_str: str | None = None
    if not dry_run and to_upsert_records:
        _, bak = upsert_registry_records(registry_path, to_upsert_records, backup_dir=backup_dir)
        reg_backup_str = str(bak) if bak else None

    return DashboardSyncPlan(
        items=tuple(items),
        applied=not dry_run,
        registry_backup=reg_backup_str,
        missing_from_desired=missing,
    )
