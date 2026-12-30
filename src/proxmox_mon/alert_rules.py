"""Configurable Prometheus alert rule generator and YAML validator."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .fs_utils import SENSITIVE_FILE_MODE, atomic_write_text, ensure_private_dir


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


def build_linux_rules(t: AlertThresholds | None = None) -> dict[str, Any]:
    th = t or AlertThresholds()
    return {
        "groups": [
            {
                "name": "proxmox_linux_guest_alerts",
                "rules": [
                    {
                        "alert": "LinuxInstanceDown",
                        "expr": 'up{job="proxmox-linux"} == 0',
                        "for": th.instance_down_for,
                        "labels": {"severity": "warning", "os_family": "linux"},
                        "annotations": {
                            "summary": "Linux guest exporter down: {{ $labels.vm_name }} ({{ $labels.guest_id }})",
                            "description": f"Node Exporter target {{{{ $labels.instance }}}} on host {{{{ $labels.host_id }}}} has been unreachable for more than {th.instance_down_for}. Verify whether the VM is intentionally stopped.",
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
                        "expr": 'up{job="proxmox-windows"} == 0',
                        "for": th.instance_down_for,
                        "labels": {"severity": "warning", "os_family": "windows"},
                        "annotations": {
                            "summary": "Windows guest exporter down: {{ $labels.vm_name }} ({{ $labels.guest_id }})",
                            "description": "Windows Exporter target {{ $labels.instance }} on host {{ $labels.host_id }} has been unreachable. Verify whether the VM is intentionally stopped.",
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
                        "expr": f'(1 - (windows_os_physical_memory_free_bytes{{job="proxmox-windows"}} / windows_cs_physical_memory_bytes{{job="proxmox-windows"}})) * 100 > {th.windows_mem_percent}',
                        "for": th.resource_for,
                        "labels": {"severity": "warning", "os_family": "windows"},
                        "annotations": {
                            "summary": "High memory usage on Windows guest {{ $labels.vm_name }}",
                            "description": f"Memory usage exceeded {th.windows_mem_percent}% for {th.resource_for}. Note: confirm metric names match installed windows_exporter version (v0.29+ uses windows_memory_* aliases).",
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


def build_proxmox_rules(t: AlertThresholds | None = None) -> dict[str, Any]:
    th = t or AlertThresholds()
    return {
        "groups": [
            {
                "name": "proxmox_host_monitoring_alerts",
                "rules": [
                    {
                        "alert": "ProxmoxNodeExporterDown",
                        "expr": 'up{job="proxmox-nodes"} == 0',
                        "for": th.instance_down_for,
                        "labels": {"severity": "critical", "os_family": "proxmox_node"},
                        "annotations": {
                            "summary": "Proxmox node exporter unavailable: {{ $labels.host_id }} ({{ $labels.node_name }})",
                            "description": "Node exporter target {{ $labels.instance }} is down.",
                        },
                    },
                    {
                        "alert": "ProxmoxMonitoringTargetDown",
                        "expr": 'up{job="proxmox-pve"} == 0',
                        "for": "2m",
                        "labels": {"severity": "critical", "os_family": "proxmox_node"},
                        "annotations": {
                            "summary": "Proxmox PVE exporter target unavailable: {{ $labels.host_id }}",
                            "description": "PVE exporter scrape for {{ $labels.instance }} has failed for 2 minutes.",
                        },
                    },
                ],
            }
        ]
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
    """Write validated Linux, Windows, and Proxmox alert rule files atomically."""
    out_dir = ensure_private_dir(output_dir, 0o700)
    bundles = {
        "linux-alerts.yml": build_linux_rules(thresholds),
        "windows-alerts.yml": build_windows_rules(thresholds),
        "proxmox-alerts.yml": build_proxmox_rules(thresholds),
    }
    written: list[Path] = []
    for fname, doc in bundles.items():
        validate_rules_document(doc, fname)
        rendered = yaml.safe_dump(doc, sort_keys=False, allow_unicode=False)
        written.append(atomic_write_text(out_dir / fname, rendered, mode=SENSITIVE_FILE_MODE))
    return written
