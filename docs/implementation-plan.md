# Implementation Plan (Milestones)

## Milestone 1 — Foundation, Core Config, Safety & CLI Skeleton (Current)
- Create repository structure, `.gitignore`, `.env.example`, `pyproject.toml`.
- Author architecture, implementation plan, repository structure, security design, and test strategy docs.
- Implement core Python package (`proxmox_mon`):
  - Data models & strict validation (`models.py`)
  - YAML/JSON configuration loader with env-var secret resolution (`config.py`)
  - Structured logger with automatic secret redaction (`logging_utils.py`)
  - Atomic writes, timestamped backups, rollback engine, `0600` permission helper (`fs_utils.py`)
  - Deterministic Grafana UID generator (`uid.py`)
  - CLI skeleton with all 10 required subcommands (`cli.py`)
- Provide example config templates (`hosts.example.yaml`, `pve.yml.example`, `prometheus.yml.example`, `alert_rules.yml.example`).
- Unit tests using stdlib `unittest`.

## Milestone 2 — Proxmox Multi-Host API Client & Discovery
- Implement `proxmox_client.py` (timeouts, exponential backoff retries, per-host TLS verification config, read-only endpoints only).
- Implement `discover` and `report` (CSV & JSON output, zero secrets).
- Implement `add-proxmox` and `remove-proxmox` with validation, `--dry-run`, confirmation prompt, backup, and atomic config updates.
- Unit tests with mocked Proxmox API responses for multi-host standalone discovery, QEMU/LXC classification, stopped VMs, and auth failures.

## Milestone 3 — Prometheus Target Sync, PVE Exporter Config & Alert Rules
- Implement `prometheus_sync.py`:
  - Generate `pve.yml` multi-module profiles from host registry (secrets from env vars/files only).
  - Generate `file_sd` JSON target files with stable labels and duplicate prevention.
  - Validate `prometheus.yml` with `promtool check config` (when available) and trigger HTTP reload only.
- Implement `sync-targets` and `health-check`.
- Add production-ready Prometheus alert rules (host down, guest exporter down, stale metrics, high CPU/RAM/disk).
- Unit & integration tests (duplicate prevention, manual job preservation, stale data detection).

## Milestone 4 — Grafana Dashboard Generator & Sync
- Implement `dashboard_builder.py`:
  - `Proxmox Infrastructure Overview` (strictly 3 hosts, LXC summary without unverified `pve_disk_usage_bytes` filesystem claims).
  - Individual QEMU VM templates: `linux`, `kali`, `windows`, `generic`.
  - Explicit hypervisor vs. guest OS separation and stopped/stale states.
- Implement `grafana_client.py` and `sync-dashboards`:
  - Protected UID guardlist (always protects `10347` and any unmanaged dashboard).
  - Folder management and idempotent upsert by stable UID.
- JSON schema/structure tests and UID stability tests (rename/IP change invariance).

## Milestone 5 — Guest Exporter Installation Workflow (Approval-Gated)
- Implement `install-exporters` with mandatory explicit confirmation and dry-run plan preview.
- Linux / Kali compatibility check before installing `node_exporter`.
- Windows `windows_exporter` installation guidance/script (MSI/silent install + Windows Firewall rule scoped to `192.168.10.23` only; never disables firewall).
- No automatic reboots, no OS upgrades, no starting stopped VMs.

## Milestone 6 — Production Audit & Staged Deployment (On EXFSERGRAFANL1)
1. Inspect existing `/opt/monitoring/automation/proxmox_monitor.py`, `prometheus.yml`, `pve.yml`, and Grafana dashboards (including UID `10347`).
2. Validate existing `EXFSERVPS1` (`192.168.10.6`) integration.
3. Validate dashboard generation on `EXFSERVPS1` only.
4. Verify identity & RO credentials for `192.168.10.4` and onboard.
5. Validate all metrics for host 2.
6. Verify identity & RO credentials for `192.168.10.5` and onboard.
7. Validate all three hosts on `Proxmox Infrastructure Overview`.
8. Validate guest exporters (starting with pilot `test-vl-linux` at `192.168.10.222`).
9. Validate individual VM dashboards.
10. Execute rollback drill and finalize operations runbook.
