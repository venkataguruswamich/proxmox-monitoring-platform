# Prometheus Integration Guide (Milestone 3)

This document explains how the generated `file_sd` target files and alert rules integrate into an existing Prometheus deployment without overwriting manual scrape jobs.

> **Important:** Milestone 3 does **not** install exporters, modify production Prometheus, or deploy to `/opt/monitoring`.

## 1. Multi-Module Profiles vs. `pve.yml`
- **`config/pve.yml` (gitignored, `0600`)**: Holds per-host Proxmox API authentication profiles (`pve_exporter`). Contains secrets and must never be committed.
- **`config/profiles.example.yaml`**: Non-secret scrape profiles (`linux` `:9100`, `windows` `:9182`, `proxmox_node` `:9100`) plus optional `host_overrides` and `guest_overrides` (static IP, port, profile, environment, enable/disable).

## 2. Guest IP Discovery & Static Overrides
- Discovery uses the strictly read-only `GET /nodes/{node}/qemu/{vmid}/agent/network-get-interfaces` endpoint.
- Loopback (`127.0.0.0/8`, `::1`), unspecified (`0.0.0.0`, `::`), link-local (`169.254.0.0/16`, `fe80::/10`), multicast, and malformed addresses are excluded.
- Stopped VMs or VMs without a running QEMU Guest Agent are reported as `unresolved` with a clear reason. No IP addresses are invented.
- Use `guest_overrides` in a profiles YAML file (`"<host_id>:<vmid>": { static_ip: "192.0.2.100" }`) when a VM lacks a guest agent.

## 3. Managed Target Files
`sync-targets` manages **only** these three files inside `--output-dir`:
- `linux.json` — Linux & Kali QEMU guests (`node_exporter`, default `:9100`).
- `windows.json` — Windows QEMU guests (`windows_exporter`, default `:9182`).
- `proxmox-nodes.json` — Standalone Proxmox host node exporters (default `:9100`).

Unrelated/manual files in `--output-dir` are never modified or deleted. Existing targets belonging to unreachable hosts are preserved automatically.

## 4. Safe Workflow: Dry-Run, Apply, Rollback
```bash
# 1. Preview changes (no network calls, no files written)
PYTHONPATH=src python3 -m proxmox_mon.cli --dry-run --config config/hosts.yaml sync-targets --output-dir targets

# 2. Apply (requires confirmation or --yes; creates 0600 backups in 0700 backups/)
PYTHONPATH=src python3 -m proxmox_mon.cli --config config/hosts.yaml sync-targets --output-dir targets --profiles config/profiles.example.yaml

# 3. Roll back a target file if needed
PYTHONPATH=src python3 -m proxmox_mon.cli rollback --target targets/linux.json --backup-dir backups
```

## 5. Merging into Existing `prometheus.yml`
Reference [prometheus/file_sd.example.yml](../prometheus/file_sd.example.yml) and merge the `scrape_configs` and `rule_files` entries carefully into the existing configuration (always back up first, validate with `promtool check config` and `promtool check rules`, then trigger `/-/reload`).

## 6. Alert Rules
- `prometheus/rules/linux-alerts.yml` — `LinuxInstanceDown`, `LinuxHighCPUUsage`, `LinuxHighMemoryUsage`, `LinuxLowFilesystemSpace`.
- `prometheus/rules/windows-alerts.yml` — `WindowsInstanceDown`, `WindowsHighCPUUsage`, `WindowsHighMemoryUsage`, `WindowsLowDiskSpace`. *(Note: `windows_exporter` v0.29+ exposes `windows_memory_*` aliases; verify installed metric names during live validation.)*
- `prometheus/rules/proxmox-alerts.yml` — `ProxmoxNodeExporterDown`, `ProxmoxMonitoringTargetDown`.
