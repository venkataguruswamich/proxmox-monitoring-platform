# Stage 0 Configuration Review

## 1. Staging vs. Production Separation
- **Staging:** `staging/docker-compose.yml`, `staging/prometheus/`, `staging/grafana/`, `staging/mock_exporters/`. All targets are `mock-exporters:*` on isolated `staging-net`. Verified zero production IPs via `staging/scripts/check_staging_safety.py`.
- **Production templates:** `config/*.example.yaml`, `prometheus/file_sd.example.yml`, `prometheus/rules/*.yml`, `grafana/dashboards/*.json`, `grafana/provisioning/`.

## 2. Prometheus Configuration Review
- **Managed target files (`sync-targets`):** `linux.json`, `windows.json`, `proxmox-nodes.json` (atomic writes, `0600` files, `0700` dir, symlink-protected).
- **Externally managed target file:** `pve_hosts.json` (explicitly documented in `config/prometheus.yml.example`).
- **Canonical label:** `host_id` across all jobs, alert rules, and dashboard queries.
- **Alert rules:** 10 rules across `linux-alerts.yml`, `windows-alerts.yml`, `proxmox-alerts.yml`. Recording rules: none defined yet.
- **Retention & backup:** Production TSDB retention and storage sizing require live verification on `EXFSERGRAFANL1` (no assumptions made). Always back up `prometheus.yml` before merging and reload via `/-/reload` after `promtool check config`.

## 3. Grafana Configuration Review
- **Datasource UID:** Configurable (`prometheus-main` placeholder). **Do not** create a duplicate Prometheus datasource; map to the real production UID during Stage 0.
- **Provisioning:** `disableDeletion: true` in `dashboards.example.yaml`.
- **Ownership & conflict protection:** `dashboard_registry.py` (`0600`, `fcntl.flock`) tracks automation-owned UIDs; unmanaged existing dashboards are marked `conflict_unmanaged` and never overwritten. Protected UID `10347` is blocked at both client and sync layers.

## 4. Values Requiring Real Production Input (Never Guessed)
1. Exact hostnames, PVE versions, and node names for `192.168.10.4` and `192.168.10.5`.
2. Production Prometheus datasource UID in Grafana.
3. Exact `pve-exporter` image version & relabel rules on `EXFSERGRAFANL1`.
4. Trusted CA bundle paths for standalone Proxmox hosts.
5. Existing Prometheus TSDB retention & Alertmanager endpoint (if configured).
