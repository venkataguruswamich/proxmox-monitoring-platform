"""Deterministic Grafana dashboard JSON generator for Proxmox monitoring."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .dashboard_models import DATASOURCE_VARIABLE_REF, validate_dashboard_json
from .fs_utils import SHARED_DIR_MODE, SHARED_FILE_MODE, atomic_write_text, ensure_output_dir
from .models import DiscoveredGuest
from .uid import vm_dashboard_uid

# A dashboard variable, so whoever imports the dashboard picks the Prometheus
# datasource. Passing a real UID to the builders pins it instead.
DEFAULT_DATASOURCE_UID = DATASOURCE_VARIABLE_REF
SCHEMA_VERSION = 39

UID_INFRA_OVERVIEW = "proxmox-infrastructure-overview"
UID_NODE_OVERVIEW = "proxmox-node-overview"
UID_LINUX_VMS = "proxmox-linux-vms"
UID_WINDOWS_VMS = "proxmox-windows-vms"
UID_PROMETHEUS = "proxmox-prometheus-monitoring"
UID_EXPORTER_HEALTH = "proxmox-exporter-health"


@dataclass(frozen=True)
class GeneratedDashboard:
    uid: str
    title: str
    dashboard_type: str
    relative_path: str
    document: dict[str, Any]
    host_id: str | None = None
    guest_id: str | None = None


def _ds_ref(ds_uid: str) -> dict[str, str]:
    return {"type": "prometheus", "uid": ds_uid}


def _query_var(name: str, label: str, query: str, ds_uid: str, *, include_all: bool = True) -> dict[str, Any]:
    return {
        "name": name,
        "label": label,
        "type": "query",
        "datasource": _ds_ref(ds_uid),
        "query": {"query": query, "refId": f"Var-{name}"},
        "refresh": 2,
        "includeAll": include_all,
        "multi": include_all,
        "current": {"text": "All", "value": "$__all"} if include_all else {},
    }


def _panel(
    panel_id: int,
    title: str,
    panel_type: str,
    expr: str,
    ds_uid: str,
    grid_pos: dict[str, int],
    *,
    unit: str = "short",
    description: str = "",
    legend: str = "{{instance}}",
    thresholds: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    defaults: dict[str, Any] = {"unit": unit}
    if thresholds:
        defaults["thresholds"] = {"mode": "absolute", "steps": thresholds}
    return {
        "id": panel_id,
        "title": title,
        "type": panel_type,
        "description": description,
        "datasource": _ds_ref(ds_uid),
        "gridPos": grid_pos,
        "targets": [
            {
                "refId": "A",
                "datasource": _ds_ref(ds_uid),
                "expr": expr,
                "legendFormat": legend,
            }
        ],
        "fieldConfig": {"defaults": defaults, "overrides": []},
    }


def _base_dashboard(
    uid: str,
    title: str,
    description: str,
    tags: list[str],
    panels: list[dict[str, Any]],
    variables: list[dict[str, Any]],
) -> dict[str, Any]:
    datasources = {p["datasource"]["uid"] for p in panels}
    if DATASOURCE_VARIABLE_REF in datasources:
        variables = [
            {
                "name": "datasource",
                "label": "Data source",
                "type": "datasource",
                "query": "prometheus",
                "current": {},
                "hide": 0,
                "refresh": 1,
                "regex": "",
            },
            *variables,
        ]
    return {
        "id": None,
        "uid": uid,
        "title": title,
        "description": description,
        "tags": tags,
        "timezone": "browser",
        "schemaVersion": SCHEMA_VERSION,
        "version": 1,
        "refresh": "30s",
        "editable": True,
        "time": {"from": "now-6h", "to": "now"},
        "templating": {"list": variables},
        "panels": panels,
    }


def build_infrastructure_overview(ds_uid: str = DEFAULT_DATASOURCE_UID) -> GeneratedDashboard:
    pct_thresholds = [
        {"color": "green", "value": None},
        {"color": "yellow", "value": 75},
        {"color": "red", "value": 90},
    ]
    panels = [
        _panel(1, "Total Proxmox Nodes", "stat", 'count(pve_up{id=~"node/.*",host_id=~"$host_id"})', ds_uid, {"x": 0, "y": 0, "w": 4, "h": 4}, description="Standalone Proxmox VE nodes discovered via pve-exporter. Requires canonical host_id label validation."),
        _panel(2, "Proxmox Node Availability", "stat", 'avg(up{job="proxmox-pve",host_id=~"$host_id"}) * 100', ds_uid, {"x": 4, "y": 0, "w": 5, "h": 4}, unit="percent", description="Percentage of standalone Proxmox targets currently UP."),
        _panel(3, "Total QEMU VMs", "stat", 'count(pve_up{id=~"qemu/.*",host_id=~"$host_id"})', ds_uid, {"x": 9, "y": 0, "w": 4, "h": 4}, description="Total QEMU virtual machines across selected hosts."),
        _panel(4, "Total LXC Containers", "stat", 'count(pve_up{id=~"lxc/.*",host_id=~"$host_id"}) or count(pve_up{id=~"node/.*",host_id=~"$host_id"}) * 0', ds_uid, {"x": 13, "y": 0, "w": 4, "h": 4}, description="Total LXC containers (summary only; no individual LXC dashboards)."),
        _panel(5, "Running vs Stopped VMs", "bargauge", 'sum by (host_id, id) (pve_up{id=~"qemu/.*",host_id=~"$host_id"})', ds_uid, {"x": 17, "y": 0, "w": 7, "h": 4}, description="1 = running, 0 = stopped (requires pve_up metric validation)."),
        _panel(6, "Node CPU Utilization", "timeseries", 'pve_cpu_usage_ratio{id=~"node/.*",host_id=~"$host_id"} * 100', ds_uid, {"x": 0, "y": 4, "w": 12, "h": 8}, unit="percent", legend="{{host_id}}", thresholds=pct_thresholds),
        _panel(7, "Node Memory Utilization", "timeseries", '(pve_memory_usage_bytes{id=~"node/.*",host_id=~"$host_id"} / pve_memory_size_bytes{id=~"node/.*",host_id=~"$host_id"}) * 100', ds_uid, {"x": 12, "y": 4, "w": 12, "h": 8}, unit="percent", legend="{{host_id}}", thresholds=pct_thresholds),
        _panel(8, "Storage Utilization", "timeseries", '(pve_disk_usage_bytes{id=~"storage/.*",host_id=~"$host_id"} / pve_disk_size_bytes{id=~"storage/.*",host_id=~"$host_id"}) * 100', ds_uid, {"x": 0, "y": 12, "w": 12, "h": 8}, unit="percent", legend="{{host_id}} {{id}}", description="Requires metric validation against deployed pve-exporter. Do not interpret LXC pve_disk_usage_bytes as guest FS usage."),
        _panel(9, "Guest Monitoring Availability", "stat", 'avg(up{job=~"proxmox-(linux|windows)",host_id=~"$host_id",environment=~"$environment"}) * 100', ds_uid, {"x": 12, "y": 12, "w": 6, "h": 8}, unit="percent"),
        _panel(10, "Overall Monitoring Health", "stat", 'avg(up{job=~"pve-exporter|proxmox-(pve|nodes|linux|windows)"}) * 100', ds_uid, {"x": 18, "y": 12, "w": 6, "h": 8}, unit="percent"),
    ]
    variables = [
        _query_var("host_id", "Proxmox Host", 'label_values(up{job="proxmox-pve"}, host_id)', ds_uid),
        _query_var("node_name", "Proxmox Node", 'label_values(up{job="proxmox-nodes"}, node_name)', ds_uid),
        _query_var("environment", "Environment", 'label_values(up{job=~"proxmox-(linux|windows)"}, environment)', ds_uid),
    ]
    doc = _base_dashboard(
        UID_INFRA_OVERVIEW,
        "Proxmox Infrastructure Overview",
        "Centralized overview of standalone Proxmox VE hosts, inventory counts, storage, and monitoring health.",
        ["proxmox", "overview", "managed"],
        panels,
        variables,
    )
    validate_dashboard_json(doc, label=UID_INFRA_OVERVIEW, required_datasource_uid=ds_uid)
    return GeneratedDashboard(
        uid=UID_INFRA_OVERVIEW,
        title=doc["title"],
        dashboard_type="overview",
        relative_path=f"dashboards/{UID_INFRA_OVERVIEW}.json",
        document=doc,
    )


def build_node_overview(ds_uid: str = DEFAULT_DATASOURCE_UID) -> GeneratedDashboard:
    panels = [
        _panel(1, "Node CPU Utilization", "timeseries", '100 - (avg by (node_name) (rate(node_cpu_seconds_total{mode="idle",job="proxmox-nodes",node_name=~"$node_name"}[5m])) * 100)', ds_uid, {"x": 0, "y": 0, "w": 12, "h": 8}, unit="percent", legend="{{node_name}}"),
        _panel(2, "Node Memory Usage", "timeseries", '(1 - (node_memory_MemAvailable_bytes{job="proxmox-nodes",node_name=~"$node_name"} / node_memory_MemTotal_bytes{job="proxmox-nodes",node_name=~"$node_name"})) * 100', ds_uid, {"x": 12, "y": 0, "w": 12, "h": 8}, unit="percent", legend="{{node_name}}"),
        _panel(3, "Node Availability", "stat", 'up{job="proxmox-nodes",node_name=~"$node_name"}', ds_uid, {"x": 0, "y": 8, "w": 6, "h": 4}, description="1 = UP, 0 = DOWN"),
        _panel(4, "Exporter Availability", "stat", 'up{job="proxmox-pve",host_id=~"$host_id"}', ds_uid, {"x": 6, "y": 8, "w": 6, "h": 4}, description="PVE Exporter availability for selected host."),
        _panel(5, "Node Filesystem Utilization", "timeseries", '(1 - (node_filesystem_avail_bytes{job="proxmox-nodes",node_name=~"$node_name",fstype!~"tmpfs|overlay|squashfs"} / node_filesystem_size_bytes{job="proxmox-nodes",node_name=~"$node_name",fstype!~"tmpfs|overlay|squashfs"})) * 100', ds_uid, {"x": 12, "y": 8, "w": 12, "h": 8}, unit="percent", legend="{{node_name}} {{mountpoint}}"),
        _panel(6, "Network Traffic", "timeseries", 'rate(node_network_receive_bytes_total{job="proxmox-nodes",node_name=~"$node_name",device!="lo"}[5m])', ds_uid, {"x": 0, "y": 12, "w": 12, "h": 8}, unit="Bps", legend="RX {{device}}"),
    ]
    variables = [
        _query_var("host_id", "Proxmox Host", 'label_values(up{job="proxmox-nodes"}, host_id)', ds_uid),
        _query_var("node_name", "Proxmox Node", 'label_values(up{job="proxmox-nodes",host_id=~"$host_id"}, node_name)', ds_uid),
    ]
    doc = _base_dashboard(
        UID_NODE_OVERVIEW,
        "Proxmox Node Overview",
        "Per-node CPU, memory, filesystem, network, and exporter health for standalone Proxmox VE hosts.",
        ["proxmox", "node", "managed"],
        panels,
        variables,
    )
    validate_dashboard_json(doc, label=UID_NODE_OVERVIEW, required_datasource_uid=ds_uid)
    return GeneratedDashboard(
        uid=UID_NODE_OVERVIEW,
        title=doc["title"],
        dashboard_type="node",
        relative_path=f"dashboards/{UID_NODE_OVERVIEW}.json",
        document=doc,
    )


def build_linux_vms_dashboard(ds_uid: str = DEFAULT_DATASOURCE_UID) -> GeneratedDashboard:
    sel = 'job="proxmox-linux",host_id=~"$host_id",vm_name=~"$vm_name",guest_id=~"$guest_id",environment=~"$environment"'
    panels = [
        _panel(1, "Linux VM Availability", "stat", f"up{{{sel}}}", ds_uid, {"x": 0, "y": 0, "w": 6, "h": 4}, description="1 = UP, 0 = DOWN / Stopped / Unreachable"),
        _panel(2, "Exporter Health", "stat", f"avg(up{{{sel}}}) * 100", ds_uid, {"x": 6, "y": 0, "w": 6, "h": 4}, unit="percent"),
        _panel(3, "Uptime", "stat", f"time() - node_boot_time_seconds{{{sel}}}", ds_uid, {"x": 12, "y": 0, "w": 12, "h": 4}, unit="s", legend="{{vm_name}}"),
        _panel(4, "CPU Utilization", "timeseries", f'100 - (avg by (vm_name, guest_id) (rate(node_cpu_seconds_total{{mode="idle",{sel}}}[5m])) * 100)', ds_uid, {"x": 0, "y": 4, "w": 12, "h": 8}, unit="percent", legend="{{vm_name}}"),
        _panel(5, "Memory Utilization", "timeseries", f"(1 - (node_memory_MemAvailable_bytes{{{sel}}} / node_memory_MemTotal_bytes{{{sel}}})) * 100", ds_uid, {"x": 12, "y": 4, "w": 12, "h": 8}, unit="percent", legend="{{vm_name}}"),
        _panel(6, "Filesystem Usage", "timeseries", f'(1 - (node_filesystem_avail_bytes{{{sel},fstype!~"tmpfs|overlay|squashfs"}} / node_filesystem_size_bytes{{{sel},fstype!~"tmpfs|overlay|squashfs"}})) * 100', ds_uid, {"x": 0, "y": 12, "w": 8, "h": 8}, unit="percent", legend="{{vm_name}} {{mountpoint}}"),
        _panel(7, "Disk I/O", "timeseries", f"rate(node_disk_read_bytes_total{{{sel}}}[5m]) + rate(node_disk_written_bytes_total{{{sel}}}[5m])", ds_uid, {"x": 8, "y": 12, "w": 8, "h": 8}, unit="Bps", legend="{{vm_name}} {{device}}"),
        _panel(8, "Network Traffic", "timeseries", f'rate(node_network_receive_bytes_total{{{sel},device!="lo"}}[5m]) + rate(node_network_transmit_bytes_total{{{sel},device!="lo"}}[5m])', ds_uid, {"x": 16, "y": 12, "w": 8, "h": 8}, unit="Bps", legend="{{vm_name}} {{device}}"),
    ]
    variables = [
        _query_var("host_id", "Proxmox Host", 'label_values(up{job="proxmox-linux"}, host_id)', ds_uid),
        _query_var("vm_name", "VM Name", 'label_values(up{job="proxmox-linux",host_id=~"$host_id"}, vm_name)', ds_uid),
        _query_var("guest_id", "Guest ID", 'label_values(up{job="proxmox-linux",host_id=~"$host_id"}, guest_id)', ds_uid),
        _query_var("environment", "Environment", 'label_values(up{job="proxmox-linux"}, environment)', ds_uid),
    ]
    doc = _base_dashboard(
        UID_LINUX_VMS,
        "Proxmox Linux VMs",
        "Guest OS metrics for Linux and Kali QEMU VMs monitored via Node Exporter.",
        ["proxmox", "linux", "qemu", "managed"],
        panels,
        variables,
    )
    validate_dashboard_json(doc, label=UID_LINUX_VMS, required_datasource_uid=ds_uid)
    return GeneratedDashboard(
        uid=UID_LINUX_VMS,
        title=doc["title"],
        dashboard_type="linux_fleet",
        relative_path=f"dashboards/{UID_LINUX_VMS}.json",
        document=doc,
    )


def build_windows_vms_dashboard(ds_uid: str = DEFAULT_DATASOURCE_UID) -> GeneratedDashboard:
    sel = 'job="proxmox-windows",host_id=~"$host_id",vm_name=~"$vm_name",guest_id=~"$guest_id",environment=~"$environment"'
    panels = [
        _panel(1, "Windows VM Availability", "stat", f"up{{{sel}}}", ds_uid, {"x": 0, "y": 0, "w": 6, "h": 4}, description="1 = UP, 0 = DOWN / Stopped / Unreachable"),
        _panel(2, "Windows Exporter Health", "stat", f"avg(up{{{sel}}}) * 100", ds_uid, {"x": 6, "y": 0, "w": 6, "h": 4}, unit="percent"),
        _panel(3, "System Uptime", "stat", f"time() - windows_system_system_up_time{{{sel}}}", ds_uid, {"x": 12, "y": 0, "w": 12, "h": 4}, unit="s", legend="{{vm_name}}", description="Requires metric validation against installed windows_exporter version."),
        _panel(4, "CPU Utilization", "timeseries", f'100 - (avg by (vm_name, guest_id) (rate(windows_cpu_time_total{{mode="idle",{sel}}}[5m])) * 100)', ds_uid, {"x": 0, "y": 4, "w": 12, "h": 8}, unit="percent", legend="{{vm_name}}"),
        _panel(5, "Memory Utilization", "timeseries", f"(1 - (windows_memory_available_bytes{{{sel}}} / windows_memory_physical_total_bytes{{{sel}}})) * 100", ds_uid, {"x": 12, "y": 4, "w": 12, "h": 8}, unit="percent", legend="{{vm_name}}", description="Uses the windows_exporter 0.29.2 memory collector."),
        _panel(6, "Logical Disk Utilization", "timeseries", f'(1 - (windows_logical_disk_free_bytes{{{sel},volume!~"HarddiskVolume.*"}} / windows_logical_disk_size_bytes{{{sel},volume!~"HarddiskVolume.*"}})) * 100', ds_uid, {"x": 0, "y": 12, "w": 12, "h": 8}, unit="percent", legend="{{vm_name}} {{volume}}"),
        _panel(7, "Network Traffic", "timeseries", f"rate(windows_net_bytes_received_total{{{sel}}}[5m]) + rate(windows_net_bytes_sent_total{{{sel}}}[5m])", ds_uid, {"x": 12, "y": 12, "w": 12, "h": 8}, unit="Bps", legend="{{vm_name}} {{nic}}"),
    ]
    variables = [
        _query_var("host_id", "Proxmox Host", 'label_values(up{job="proxmox-windows"}, host_id)', ds_uid),
        _query_var("vm_name", "VM Name", 'label_values(up{job="proxmox-windows",host_id=~"$host_id"}, vm_name)', ds_uid),
        _query_var("guest_id", "Guest ID", 'label_values(up{job="proxmox-windows",host_id=~"$host_id"}, guest_id)', ds_uid),
        _query_var("environment", "Environment", 'label_values(up{job="proxmox-windows"}, environment)', ds_uid),
    ]
    doc = _base_dashboard(
        UID_WINDOWS_VMS,
        "Proxmox Windows VMs",
        "Guest OS metrics for Windows QEMU VMs monitored via Windows Exporter.",
        ["proxmox", "windows", "qemu", "managed"],
        panels,
        variables,
    )
    validate_dashboard_json(doc, label=UID_WINDOWS_VMS, required_datasource_uid=ds_uid)
    return GeneratedDashboard(
        uid=UID_WINDOWS_VMS,
        title=doc["title"],
        dashboard_type="windows_fleet",
        relative_path=f"dashboards/{UID_WINDOWS_VMS}.json",
        document=doc,
    )


def _finish(uid: str, title: str, description: str, kind: str, tags: list[str],
            panels: list[dict[str, Any]], variables: list[dict[str, Any]], ds_uid: str) -> GeneratedDashboard:
    doc = _base_dashboard(uid, title, description, tags, panels, variables)
    validate_dashboard_json(doc, label=uid, required_datasource_uid=ds_uid)
    return GeneratedDashboard(
        uid=uid, title=title, dashboard_type=kind,
        relative_path=f"dashboards/{uid}.json", document=doc,
    )


def _steps(warn: float, crit: float) -> list[dict[str, Any]]:
    return [{"color": "green", "value": None}, {"color": "yellow", "value": warn}, {"color": "red", "value": crit}]


# 0 = red, 1 = green, for up-style status panels.
_UP_STEPS = [{"color": "red", "value": None}, {"color": "green", "value": 1}]


def build_prometheus_dashboard(ds_uid: str = DEFAULT_DATASOURCE_UID) -> GeneratedDashboard:
    sel = 'job="prometheus"'
    target = "{{job}} {{instance}}"
    panels = [
        _panel(1, "Targets Up", "stat", "count(up == 1) or vector(0)", ds_uid, {"x": 0, "y": 0, "w": 6, "h": 4}, description="Scrape targets currently succeeding."),
        _panel(2, "Targets Down", "stat", "count(up == 0) or vector(0)", ds_uid, {"x": 6, "y": 0, "w": 6, "h": 4}, description="Scrape targets currently failing.", thresholds=[{"color": "green", "value": None}, {"color": "red", "value": 1}]),
        _panel(3, "Config Reload OK", "stat", f"prometheus_config_last_reload_successful{{{sel}}}", ds_uid, {"x": 12, "y": 0, "w": 6, "h": 4}, description="1 = last configuration reload succeeded. Requires the 'prometheus' self-scrape job.", thresholds=_UP_STEPS),
        _panel(4, "Active Series", "stat", f"prometheus_tsdb_head_series{{{sel}}}", ds_uid, {"x": 18, "y": 0, "w": 6, "h": 4}, description="Series held in the TSDB head block."),
        _panel(5, "Scrape Duration", "timeseries", "scrape_duration_seconds", ds_uid, {"x": 0, "y": 4, "w": 12, "h": 8}, unit="s", legend=target, description="Time per scrape; the default timeout is 10s.", thresholds=_steps(5, 8)),
        _panel(6, "Samples per Scrape", "timeseries", "scrape_samples_scraped", ds_uid, {"x": 12, "y": 4, "w": 12, "h": 8}, legend=target, description="A sharp drop means an exporter stopped returning metrics."),
        _panel(7, "Sample Ingestion Rate", "timeseries", f"rate(prometheus_tsdb_head_samples_appended_total{{{sel}}}[5m])", ds_uid, {"x": 0, "y": 12, "w": 8, "h": 8}, unit="cps", legend="samples/s"),
        _panel(8, "Prometheus Memory", "timeseries", f"process_resident_memory_bytes{{{sel}}}", ds_uid, {"x": 8, "y": 12, "w": 8, "h": 8}, unit="bytes", description="Resident memory of the Prometheus process."),
        _panel(9, "Rule and Notification Failures", "timeseries", f"(sum(rate(prometheus_rule_evaluation_failures_total{{{sel}}}[5m])) or sum(up{{{sel}}}) * 0) + (sum(rate(prometheus_notifications_dropped_total{{{sel}}}[5m])) or sum(up{{{sel}}}) * 0)", ds_uid, {"x": 16, "y": 12, "w": 8, "h": 8}, unit="cps", legend="failures/s", description="Should stay at zero.", thresholds=[{"color": "green", "value": None}, {"color": "red", "value": 0.001}]),
    ]
    return _finish(UID_PROMETHEUS, "Prometheus Monitoring", "Health of the Prometheus server and its scrapes.", "prometheus", ["proxmox", "prometheus", "managed"], panels, [], ds_uid)


def build_exporter_health_dashboard(ds_uid: str = DEFAULT_DATASOURCE_UID) -> GeneratedDashboard:
    sel = 'job=~"$job",host_id=~"$host_id|"'
    name = "{{job}} {{instance}}"
    panels = [
        _panel(1, "Exporter Status", "stat", f"up{{{sel}}}", ds_uid, {"x": 0, "y": 0, "w": 24, "h": 6}, legend=name, description="1 = scrape succeeded, 0 = failed.", thresholds=_UP_STEPS),
        _panel(2, "Availability (24h)", "bargauge", f"avg_over_time(up{{{sel}}}[24h]) * 100", ds_uid, {"x": 0, "y": 6, "w": 12, "h": 8}, unit="percent", legend=name, thresholds=[{"color": "red", "value": None}, {"color": "yellow", "value": 95}, {"color": "green", "value": 99}]),
        _panel(3, "Scrape Duration", "timeseries", f"scrape_duration_seconds{{{sel}}}", ds_uid, {"x": 12, "y": 6, "w": 12, "h": 8}, unit="s", legend=name, thresholds=_steps(5, 8)),
        _panel(4, "pve-exporter Request Errors", "timeseries", "rate(pve_request_errors_total[5m])", ds_uid, {"x": 0, "y": 14, "w": 12, "h": 8}, unit="cps", legend="{{module}}", description="Failed Proxmox API collections per module. Requires the 'pve-exporter' self-scrape job."),
        _panel(5, "pve-exporter Collection Time", "timeseries", "rate(pve_collection_duration_seconds_sum[5m]) / rate(pve_collection_duration_seconds_count[5m])", ds_uid, {"x": 12, "y": 14, "w": 12, "h": 8}, unit="s", legend="{{module}}", thresholds=_steps(5, 8)),
        _panel(6, "Failed node_exporter Collectors", "timeseries", f"count(node_scrape_collector_success{{{sel}}} == 0) or count(node_scrape_collector_success{{{sel}}}) * 0", ds_uid, {"x": 0, "y": 22, "w": 12, "h": 8}, legend="failed collectors", description="Number of failing collectors; 0 is healthy."),
        _panel(7, "Failed windows_exporter Collectors", "timeseries", f"count(windows_exporter_collector_success{{{sel}}} == 0) or count(windows_exporter_collector_success{{{sel}}}) * 0", ds_uid, {"x": 12, "y": 22, "w": 12, "h": 8}, legend="failed collectors", description="Number of failing collectors; 0 is healthy."),
    ]
    variables = [
        _query_var("job", "Job", "label_values(up, job)", ds_uid),
        _query_var("host_id", "Proxmox Host", "label_values(up, host_id)", ds_uid),
    ]
    return _finish(UID_EXPORTER_HEALTH, "Proxmox Exporter Health", "Status and collector health of every exporter.", "exporter_health", ["proxmox", "exporters", "managed"], panels, variables, ds_uid)


def build_individual_vm_dashboard(
    guest: DiscoveredGuest,
    ds_uid: str = DEFAULT_DATASOURCE_UID,
) -> GeneratedDashboard:
    """Build a UID-stable dashboard for a single QEMU VM (never LXC)."""
    if guest.guest_type != "qemu":
        raise ValueError(f"Refusing to build individual dashboard for non-QEMU guest {guest.guest_type!r} (vmid={guest.vmid})")

    uid = guest.dashboard_uid or vm_dashboard_uid(guest.pve_host_id, guest.vmid)
    guest_id = f"vm-{guest.vmid}"
    is_windows = guest.os_family == "windows"
    job = "proxmox-windows" if is_windows else "proxmox-linux"
    sel = f'job="{job}",host_id="{guest.pve_host_id}",guest_id="{guest_id}"'

    status_note = (
        "Guest is currently stopped; guest OS exporter metrics are expected to be unavailable/stale."
        if guest.status == "stopped"
        else f"Guest OS metrics sourced from {job}."
    )

    guest_cpu_expr = (
        f'100 - (avg(rate(windows_cpu_time_total{{mode="idle",{sel}}}[5m])) * 100)'
        if is_windows
        else f'100 - (avg(rate(node_cpu_seconds_total{{mode="idle",{sel}}}[5m])) * 100)'
    )
    guest_mem_expr = (
        f"(1 - (windows_memory_available_bytes{{{sel}}} / windows_memory_physical_total_bytes{{{sel}}})) * 100"
        if is_windows
        else f"(1 - (node_memory_MemAvailable_bytes{{{sel}}} / node_memory_MemTotal_bytes{{{sel}}})) * 100"
    )
    panels = [
        # Hypervisor layer
        _panel(1, "Hypervisor: VM Status", "stat", f'pve_up{{host_id="{guest.pve_host_id}",id="qemu/{guest.vmid}"}}', ds_uid, {"x": 0, "y": 0, "w": 6, "h": 4}, description="Proxmox VE reported status (1=running, 0=stopped)."),
        _panel(2, "Hypervisor: Memory Used", "timeseries", f'pve_memory_usage_bytes{{host_id="{guest.pve_host_id}",id="qemu/{guest.vmid}"}}', ds_uid, {"x": 6, "y": 0, "w": 9, "h": 6}, unit="bytes"),
        _panel(3, "Hypervisor: Virtual Disk Capacity", "stat", f'pve_disk_size_bytes{{host_id="{guest.pve_host_id}",id="qemu/{guest.vmid}"}}', ds_uid, {"x": 15, "y": 0, "w": 9, "h": 6}, unit="bytes"),
        # Guest OS layer
        _panel(4, "Guest OS: Exporter Availability", "stat", f"up{{{sel}}}", ds_uid, {"x": 0, "y": 4, "w": 6, "h": 4}, description=status_note),
        _panel(5, "Guest OS: CPU Utilization", "timeseries", guest_cpu_expr, ds_uid, {"x": 0, "y": 8, "w": 12, "h": 8}, unit="percent", description=status_note),
        _panel(6, "Guest OS: Memory Utilization", "timeseries", guest_mem_expr, ds_uid, {"x": 12, "y": 8, "w": 12, "h": 8}, unit="percent", description=status_note),
    ]
    doc = _base_dashboard(
        uid,
        f"VM {guest.vmid} — {guest.name} ({guest.pve_host_id})",
        f"Individual QEMU VM dashboard ({guest.os_family}). Hypervisor and Guest OS metrics kept strictly distinct. {status_note}",
        ["proxmox", "qemu", "individual-vm", guest.os_family, "managed"],
        panels,
        [],
    )
    validate_dashboard_json(doc, label=uid, required_datasource_uid=ds_uid)
    return GeneratedDashboard(
        uid=uid,
        title=doc["title"],
        dashboard_type="individual_vm",
        relative_path=f"dashboards/individual/{uid}.json",
        document=doc,
        host_id=guest.pve_host_id,
        guest_id=guest_id,
    )


def generate_dashboards(
    *,
    datasource_uid: str = DEFAULT_DATASOURCE_UID,
    guests: Iterable[DiscoveredGuest] = (),
    include_individual_vms: bool = False,
    disabled_guest_keys: set[tuple[str, int]] | None = None,
    max_individual_vms: int = 100,
) -> list[GeneratedDashboard]:
    """Generate all standard dashboards plus optional individual QEMU VM dashboards."""
    dashboards = [
        build_infrastructure_overview(datasource_uid),
        build_node_overview(datasource_uid),
        build_linux_vms_dashboard(datasource_uid),
        build_windows_vms_dashboard(datasource_uid),
        build_prometheus_dashboard(datasource_uid),
        build_exporter_health_dashboard(datasource_uid),
    ]

    if include_individual_vms:
        disabled = disabled_guest_keys or set()
        seen_uids: set[str] = {d.uid for d in dashboards}
        count = 0
        for guest in sorted(guests, key=lambda g: (g.pve_host_id, g.vmid)):
            if guest.guest_type != "qemu":
                continue
            if (guest.pve_host_id, guest.vmid) in disabled:
                continue
            if count >= max_individual_vms:
                break
            d = build_individual_vm_dashboard(guest, datasource_uid)
            if d.uid in seen_uids:
                continue
            seen_uids.add(d.uid)
            dashboards.append(d)
            count += 1

    return dashboards


def write_dashboards(
    dashboards: Iterable[GeneratedDashboard],
    output_dir: Path | str,
) -> list[Path]:
    """Write validated dashboard JSON files deterministically (world-readable, no secrets)."""
    base = ensure_output_dir(output_dir, SHARED_DIR_MODE)
    written: list[Path] = []
    for d in dashboards:
        validate_dashboard_json(d.document, label=d.uid)
        dest = base / d.relative_path
        ensure_output_dir(dest.parent, SHARED_DIR_MODE)
        rendered = json.dumps(d.document, indent=2, sort_keys=True) + "\n"
        written.append(atomic_write_text(dest, rendered, mode=SHARED_FILE_MODE))
    return written
