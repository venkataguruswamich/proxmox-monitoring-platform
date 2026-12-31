"""Configurable Prometheus alert rule generator and YAML validator."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .fs_utils import SHARED_DIR_MODE, SHARED_FILE_MODE, atomic_write_text, ensure_output_dir


@dataclass(frozen=True)
class AlertThresholds:
    linux_cpu_percent: float = 85.0
    linux_mem_percent: float = 90.0
    linux_fs_free_percent: float = 15.0
    windows_cpu_percent: float = 85.0
    windows_mem_percent: float = 90.0
    windows_disk_free_percent: float = 15.0
    instance_down_for: str = "5m"
    resource_for: str = "10m"
    host_cpu_percent: float = 90.0
    host_mem_percent: float = 90.0
    storage_used_percent: float = 85.0
    scrape_duration_seconds: float = 8.0


# Proxmox reports guests as id="qemu/<vmid>"; guest targets use guest_id="vm-<vmid>".
# label_replace bridges the two so alerts can ask the hypervisor whether a guest runs.
def _hypervisor_guest_state(value: int) -> str:
    return (
        f'label_replace(pve_up{{job="proxmox-pve",id=~"qemu/.*"}} == {value}, '
        '"guest_id", "vm-$1", "id", "qemu/(.*)")'
    )


def _instance_down_expr(job: str) -> str:
    return f'up{{job="{job}"}} == 0 unless on (host_id, guest_id) {_hypervisor_guest_state(0)}'


_GUEST_LABELS = "job, instance, host_id, guest_id, vm_name"

GUEST_STALE_EXPR = f"""(
  group by ({_GUEST_LABELS}) (present_over_time(up{{job=~"proxmox-(linux|windows)"}}[24h]))
  unless on (host_id, guest_id) up{{job=~"proxmox-(linux|windows)"}}
  and on (host_id, guest_id) {_hypervisor_guest_state(1)}
)
or group by ({_GUEST_LABELS}) (up{{job="proxmox-linux"}} == 1 unless on (job, instance) node_cpu_seconds_total)
or group by ({_GUEST_LABELS}) (up{{job="proxmox-windows"}} == 1 unless on (job, instance) windows_cpu_time_total)
"""


def build_linux_rules(t: AlertThresholds | None = None) -> dict[str, Any]:
    th = t or AlertThresholds()
    return {
        "groups": [
            {
                "name": "proxmox_linux_guest_alerts",
                "rules": [
                    {
                        "alert": "LinuxInstanceDown",
                        "expr": _instance_down_expr("proxmox-linux"),
                        "for": th.instance_down_for,
                        "labels": {"severity": "warning", "os_family": "linux"},
                        "annotations": {
                            "summary": "Linux guest exporter down: {{ $labels.vm_name }} ({{ $labels.guest_id }})",
                            "description": f"Node Exporter target {{{{ $labels.instance }}}} on host {{{{ $labels.host_id }}}} has been unreachable for more than {th.instance_down_for}. Suppressed when Proxmox reports the VM stopped; check the exporter service, guest firewall and network.",
                        },
                    },
                    {
                        "alert": "LinuxHighCPUUsage",
                        "expr": f'100 - (avg by (instance, host_id, guest_id, vm_name) (rate(node_cpu_seconds_total{{mode="idle",job="proxmox-linux"}}[5m])) * 100) > {th.linux_cpu_percent}',
                        "for": th.resource_for,
                        "labels": {"severity": "warning", "os_family": "linux"},
                        "annotations": {
                            "summary": "High CPU on Linux guest {{ $labels.vm_name }}",
                            "description": f"CPU usage exceeded {th.linux_cpu_percent}% for {th.resource_for}.",
                        },
                    },
                    {
                        "alert": "LinuxHighMemoryUsage",
                        "expr": f'(1 - (node_memory_MemAvailable_bytes{{job="proxmox-linux"}} / node_memory_MemTotal_bytes{{job="proxmox-linux"}})) * 100 > {th.linux_mem_percent}',
                        "for": th.resource_for,
                        "labels": {"severity": "warning", "os_family": "linux"},
                        "annotations": {
                            "summary": "High memory usage on Linux guest {{ $labels.vm_name }}",
                            "description": f"Memory usage exceeded {th.linux_mem_percent}% for {th.resource_for}.",
                        },
                    },
                    {
                        "alert": "LinuxLowFilesystemSpace",
                        "expr": f'(node_filesystem_avail_bytes{{job="proxmox-linux",fstype!~"tmpfs|overlay|squashfs"}} / node_filesystem_size_bytes{{job="proxmox-linux",fstype!~"tmpfs|overlay|squashfs"}}) * 100 < {th.linux_fs_free_percent}',
                        "for": th.resource_for,
                        "labels": {"severity": "warning", "os_family": "linux"},
                        "annotations": {
                            "summary": "Low filesystem space on Linux guest {{ $labels.vm_name }} ({{ $labels.mountpoint }})",
                            "description": f"Available filesystem space dropped below {th.linux_fs_free_percent}%.",
                        },
                    },
                ],
            }
        ]
    }


def build_windows_rules(t: AlertThresholds | None = None) -> dict[str, Any]:
    th = t or AlertThresholds()
    return {
        "groups": [
            {
                "name": "proxmox_windows_guest_alerts",
                "rules": [
                    {
                        "alert": "WindowsInstanceDown",
                        "expr": _instance_down_expr("proxmox-windows"),
                        "for": th.instance_down_for,
                        "labels": {"severity": "warning", "os_family": "windows"},
                        "annotations": {
                            "summary": "Windows guest exporter down: {{ $labels.vm_name }} ({{ $labels.guest_id }})",
                            "description": "Windows Exporter target {{ $labels.instance }} on host {{ $labels.host_id }} has been unreachable. Suppressed when Proxmox reports the VM stopped; check the exporter service, guest firewall and network.",
                        },
                    },
                    {
                        "alert": "WindowsHighCPUUsage",
                        "expr": f'100 - (avg by (instance, host_id, guest_id, vm_name) (rate(windows_cpu_time_total{{mode="idle",job="proxmox-windows"}}[5m])) * 100) > {th.windows_cpu_percent}',
                        "for": th.resource_for,
                        "labels": {"severity": "warning", "os_family": "windows"},
                        "annotations": {
                            "summary": "High CPU on Windows guest {{ $labels.vm_name }}",
                            "description": f"CPU usage exceeded {th.windows_cpu_percent}% for {th.resource_for}.",
                        },
                    },
                    {
                        "alert": "WindowsHighMemoryUsage",
                        "expr": f'(1 - (windows_memory_available_bytes{{job="proxmox-windows"}} / windows_memory_physical_total_bytes{{job="proxmox-windows"}})) * 100 > {th.windows_mem_percent}',
                        "for": th.resource_for,
                        "labels": {"severity": "warning", "os_family": "windows"},
                        "annotations": {
                            "summary": "High memory usage on Windows guest {{ $labels.vm_name }}",
                            "description": f"Memory usage exceeded {th.windows_mem_percent}% for {th.resource_for}. Metric names verified against windows_exporter 0.29.2 source (memory collector).",
                        },
                    },
                    {
                        "alert": "WindowsLowDiskSpace",
                        "expr": f'(windows_logical_disk_free_bytes{{job="proxmox-windows",volume!~"HarddiskVolume.*"}} / windows_logical_disk_size_bytes{{job="proxmox-windows",volume!~"HarddiskVolume.*"}}) * 100 < {th.windows_disk_free_percent}',
                        "for": th.resource_for,
                        "labels": {"severity": "warning", "os_family": "windows"},
                        "annotations": {
                            "summary": "Low disk space on Windows guest {{ $labels.vm_name }} ({{ $labels.volume }})",
                            "description": f"Free disk space dropped below {th.windows_disk_free_percent}%.",
                        },
                    },
                ],
            }
        ]
    }


def _rule(alert: str, expr: str, duration: str, severity: str, summary: str, description: str,
          **labels: str) -> dict[str, Any]:
    return {
        "alert": alert,
        "expr": expr,
        "for": duration,
        "labels": {"severity": severity, **labels},
        "annotations": {"summary": summary, "description": description},
    }


def build_proxmox_rules(t: AlertThresholds | None = None) -> dict[str, Any]:
    th = t or AlertThresholds()
    node = {"os_family": "proxmox_node"}
    exporter_down = 'up{job="pve-exporter"} == 0'
    return {
        "groups": [
            {
                "name": "proxmox_host_monitoring_alerts",
                "rules": [
                    _rule(
                        "ProxmoxNodeExporterDown", 'up{job="proxmox-nodes"} == 0', th.instance_down_for, "critical",
                        "Proxmox node exporter unavailable: {{ $labels.host_id }} ({{ $labels.node_name }})",
                        "Node exporter target {{ $labels.instance }} is down. This alone does not prove the host is down.",
                        **node,
                    ),
                    _rule(
                        "PveExporterDown", exporter_down, "2m", "critical",
                        "pve-exporter service unavailable ({{ $labels.instance }})",
                        "Prometheus cannot scrape the pve-exporter itself. Proxmox host state is unknown; check the exporter service first.",
                    ),
                    _rule(
                        "ProxmoxMonitoringTargetDown",
                        'up{job="proxmox-pve"} == 0 unless on (host_id) (up{job="proxmox-nodes"} == 0)'
                        f" unless on () ({exporter_down})",
                        "2m", "warning",
                        "Proxmox API collection failing: {{ $labels.host_id }}",
                        "pve-exporter cannot collect from {{ $labels.instance }}. Check API token, permissions, TLS and port 8006. This does not prove the host is down.",
                        **node,
                    ),
                    _rule(
                        "ProxmoxHostDown",
                        'up{job="proxmox-pve"} == 0 and on (host_id) (up{job="proxmox-nodes"} == 0)'
                        f" unless on () ({exporter_down})",
                        "2m", "critical",
                        "Proxmox host {{ $labels.host_id }} appears unreachable",
                        "Both the API collection and the host node_exporter are failing from the monitoring server. Confirm via console/IPMI: a network fault between the two looks the same.",
                        **node,
                    ),
                    _rule(
                        "ProxmoxHostHighCPU",
                        f'pve_cpu_usage_ratio{{id=~"node/.*"}} * 100 > {th.host_cpu_percent}',
                        th.resource_for, "warning",
                        "High CPU on Proxmox host {{ $labels.host_id }}",
                        f"Host CPU usage above {th.host_cpu_percent}% for {th.resource_for}. Check guest load on this node.",
                        **node,
                    ),
                    _rule(
                        "ProxmoxHostHighMemory",
                        f'pve_memory_usage_bytes{{id=~"node/.*"}} / pve_memory_size_bytes{{id=~"node/.*"}} * 100 > {th.host_mem_percent}',
                        th.resource_for, "warning",
                        "High memory on Proxmox host {{ $labels.host_id }}",
                        f"Host memory usage above {th.host_mem_percent}% for {th.resource_for}. Review guest memory allocation.",
                        **node,
                    ),
                    _rule(
                        "ProxmoxStorageHighUsage",
                        f'pve_disk_usage_bytes{{id=~"storage/.*"}} / (pve_disk_size_bytes{{id=~"storage/.*"}} > 0) * 100 > {th.storage_used_percent}',
                        "15m", "warning",
                        "Storage {{ $labels.id }} on {{ $labels.host_id }} is filling up",
                        f"Proxmox storage usage above {th.storage_used_percent}%. Free space or extend the storage before guests fail to write.",
                        **node,
                    ),
                ],
            },
            {
                "name": "proxmox_guest_monitoring_alerts",
                "rules": [
                    _rule(
                        "GuestExporterStaleMetrics", GUEST_STALE_EXPR, "5m", "warning",
                        "Guest metrics missing for {{ $labels.vm_name }} ({{ $labels.guest_id }})",
                        "Either a previously monitored guest that Proxmox reports running no longer has a scrape target, or its exporter answers without CPU metrics. Check file_sd output and exporter collectors.",
                    ),
                ],
            },
        ]
    }


def build_monitoring_rules(t: AlertThresholds | None = None) -> dict[str, Any]:
    th = t or AlertThresholds()
    specific = "proxmox-(linux|windows|nodes|pve)|pve-exporter"
    return {
        "groups": [
            {
                "name": "prometheus_monitoring_alerts",
                "rules": [
                    _rule(
                        "PrometheusTargetMissing",
                        'group by (job, instance, host_id) (present_over_time(up{job!~"proxmox-(linux|windows)"}[1h]))'
                        " unless on (job, instance) up",
                        "10m", "warning",
                        "Scrape target disappeared: {{ $labels.job }} / {{ $labels.instance }}",
                        "A target seen in the last hour is no longer configured or discovered. Check file_sd files; expected after an intentional removal (clears within 1h).",
                    ),
                    _rule(
                        "PrometheusScrapeFailure",
                        f'up{{job!~"{specific}"}} == 0 or changes(up[15m]) >= 4',
                        "5m", "warning",
                        "Scrapes failing: {{ $labels.job }} / {{ $labels.instance }}",
                        "A target without a dedicated down alert is down, or any target is flapping (4+ state changes in 15m). Inspect the Prometheus targets page.",
                    ),
                    _rule(
                        "PrometheusScrapeDurationHigh",
                        f"scrape_duration_seconds > {th.scrape_duration_seconds}",
                        "10m", "warning",
                        "Slow scrape: {{ $labels.job }} / {{ $labels.instance }}",
                        f"Scrapes take over {th.scrape_duration_seconds}s, close to the 10s timeout. Check exporter load and network latency.",
                    ),
                ],
            }
        ]
    }


def build_rule_bundles(thresholds: AlertThresholds | None = None) -> dict[str, dict[str, Any]]:
    """Rule documents keyed by the file name they are written to."""
    return {
        "linux-alerts.yml": build_linux_rules(thresholds),
        "windows-alerts.yml": build_windows_rules(thresholds),
        "proxmox-alerts.yml": build_proxmox_rules(thresholds),
        "monitoring-alerts.yml": build_monitoring_rules(thresholds),
    }


def validate_rules_document(doc: Any, label: str = "rules") -> None:
    """Validate structural correctness of a Prometheus rule YAML mapping."""
    if not isinstance(doc, dict) or not isinstance(doc.get("groups"), list) or not doc["groups"]:
        raise ValueError(f"{label}: root must contain a non-empty 'groups' list")
    for g_idx, group in enumerate(doc["groups"]):
        if not isinstance(group, dict) or not group.get("name"):
            raise ValueError(f"{label}: groups[{g_idx}] must have a non-empty 'name'")
        rules = group.get("rules")
        if not isinstance(rules, list) or not rules:
            raise ValueError(f"{label}: groups[{g_idx}].rules must be a non-empty list")
        for r_idx, rule in enumerate(rules):
            if not isinstance(rule, dict):
                raise ValueError(f"{label}: groups[{g_idx}].rules[{r_idx}] must be a mapping")
            for key in ("alert", "expr"):
                if not isinstance(rule.get(key), str) or not rule[key].strip():
                    raise ValueError(f"{label}: groups[{g_idx}].rules[{r_idx}] missing {key!r}")
            labels = rule.get("labels", {})
            if not isinstance(labels, dict) or not labels.get("severity"):
                raise ValueError(f"{label}: groups[{g_idx}].rules[{r_idx}] missing labels.severity")


def write_all_alert_rules(
    output_dir: Path | str,
    thresholds: AlertThresholds | None = None,
) -> list[Path]:
    """Write validated Linux, Windows, Proxmox and Prometheus alert rule files atomically."""
    out_dir = ensure_output_dir(output_dir, SHARED_DIR_MODE)
    bundles = build_rule_bundles(thresholds)
    written: list[Path] = []
    for fname, doc in bundles.items():
        validate_rules_document(doc, fname)
        rendered = yaml.safe_dump(doc, sort_keys=False, allow_unicode=False)
        written.append(atomic_write_text(out_dir / fname, rendered, mode=SHARED_FILE_MODE))
    return written
