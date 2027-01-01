# Grafana Dashboards & Provisioning (Milestone 4)

This directory contains locally generated, deterministic Grafana dashboard JSON files and example provisioning configurations.

> **Status:** Validated against **mocked Grafana APIs only**. Not deployed to production Grafana.

## Layout
- `dashboards/proxmox-infrastructure-overview.json` — Standalone hosts overview (`proxmox-infrastructure-overview`).
- `dashboards/proxmox-node-overview.json` — Individual Proxmox node view (`proxmox-node-overview`).
- `dashboards/proxmox-linux-vms.json` — Linux & Kali QEMU VMs (`proxmox-linux-vms`).
- `dashboards/proxmox-windows-vms.json` — Windows QEMU VMs (`proxmox-windows-vms`).
- `dashboards/individual/` — Optional per-QEMU VM dashboards using stable `pve-vm-<sha256[:16]>` UIDs (never LXCs).
- `provisioning/dashboards/dashboards.example.yaml` — File provisioning example (`disableDeletion: true`).
- `dashboards/proxmox-prometheus-monitoring.json` — Prometheus server and scrape health.
- `dashboards/proxmox-exporter-health.json` — Exporter status and collector failures.
- `provisioning/datasources/prometheus.example.yaml` — Prometheus datasource example. Dashboards select their datasource with a `${datasource}` variable, so its UID is free.

## Important Notes
- Existing manually managed dashboards (including UID `10347`) are protected and never overwritten or deleted automatically.
- Windows memory queries use `windows_memory_available_bytes` and `windows_memory_physical_total_bytes` (windows_exporter 0.29.2 `memory` collector).
- See [docs/grafana-integration.md](../docs/grafana-integration.md) for the full integration guide.
