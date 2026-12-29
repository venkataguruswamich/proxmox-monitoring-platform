"""Inventory report serializers (JSON and CSV) with zero secret fields."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import asdict
from pathlib import Path
from typing import Iterable

from .fs_utils import atomic_write_text
from .models import HostDiscoveryResult

CSV_COLUMNS = [
    "pve_host_id",
    "pve_host",
    "pve_version",
    "reachable",
    "node_name",
    "guest_type",
    "vmid",
    "name",
    "status",
    "os_family",
    "os_type",
    "cpus",
    "max_mem_bytes",
    "max_disk_bytes",
    "uptime_seconds",
    "template",
    "dashboard_uid",
    "tags",
    "error",
]


def results_to_dict(results: Iterable[HostDiscoveryResult]) -> dict[str, object]:
    """Convert discovery results into a deterministic, secret-free JSON structure."""
    items = list(results)
    total_qemu = sum(r.qemu_count for r in items)
    total_lxc = sum(r.lxc_count for r in items)
    return {
        "summary": {
            "total_hosts": len(items),
            "reachable_hosts": sum(1 for r in items if r.reachable),
            "unreachable_hosts": sum(1 for r in items if not r.reachable),
            "total_qemu_vms": total_qemu,
            "total_lxc_containers": total_lxc,
            "total_storage_pools": sum(len(r.storages) for r in items),
        },
        "hosts": [asdict(r) for r in items],
    }


def render_json_report(results: Iterable[HostDiscoveryResult]) -> str:
    """Render discovery results as formatted JSON."""
    return json.dumps(results_to_dict(results), indent=2, sort_keys=True) + "\n"


_FORMULA_PREFIXES = ("=", "+", "-", "@")


def sanitize_csv_cell(value: object) -> object:
    """Neutralize spreadsheet formula injection in untrusted CSV string cells."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def render_csv_report(results: Iterable[HostDiscoveryResult]) -> str:
    """Render flattened guest inventory (plus unreachable host rows) as CSV."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()

    for host in results:
        if not host.reachable or not host.guests:
            row = {
                "pve_host_id": host.pve_host_id,
                "pve_host": host.address,
                "pve_version": host.pve_version or "",
                "reachable": str(host.reachable).lower(),
                "error": host.error or "",
            }
            writer.writerow({k: sanitize_csv_cell(v) for k, v in row.items()})
            continue

        for g in host.guests:
            row = {
                "pve_host_id": host.pve_host_id,
                "pve_host": host.address,
                "pve_version": host.pve_version or "",
                "reachable": "true",
                "node_name": g.node_name,
                "guest_type": g.guest_type,
                "vmid": g.vmid,
                "name": g.name,
                "status": g.status,
                "os_family": g.os_family,
                "os_type": g.os_type or "",
                "cpus": g.cpus if g.cpus is not None else "",
                "max_mem_bytes": g.max_mem_bytes if g.max_mem_bytes is not None else "",
                "max_disk_bytes": g.max_disk_bytes if g.max_disk_bytes is not None else "",
                "uptime_seconds": g.uptime_seconds if g.uptime_seconds is not None else "",
                "template": str(g.template).lower(),
                "dashboard_uid": g.dashboard_uid or "",
                "tags": ";".join(g.tags),
                "error": "",
            }
            writer.writerow({k: sanitize_csv_cell(v) for k, v in row.items()})

    return buf.getvalue()


def write_report(
    results: Iterable[HostDiscoveryResult],
    *,
    fmt: str,
    output_path: Path | str,
) -> Path:
    """Atomically write a JSON or CSV inventory report to ``output_path``."""
    if fmt == "json":
        content = render_json_report(results)
    elif fmt == "csv":
        content = render_csv_report(results)
    else:
        raise ValueError(f"Unsupported report format: {fmt!r}")
    return atomic_write_text(output_path, content, mode=0o600)
