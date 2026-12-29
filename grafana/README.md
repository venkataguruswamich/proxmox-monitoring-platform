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
- `provisioning/datasources/prometheus.example.yaml` — Prometheus datasource mapping example (`uid: prometheus-main`).

## Important Notes
- Existing manually managed dashboards (including UID `10347`) are protected and never overwritten or deleted automatically.
- `windows_exporter` memory metric names (`windows_os_physical_memory_free_bytes` / `windows_cs_physical_memory_bytes`) are version-dependent (`v0.29+` exposes `windows_memory_*` aliases). Verify during live validation.
- See [docs/grafana-integration.md](../docs/grafana-integration.md) for the full integration guide.
