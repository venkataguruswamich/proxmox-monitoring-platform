# Staging Runtime Validation Report (Milestone 7.1C)

**Date:** 2026-12-30  
**Scope:** Isolated localhost-only Docker Compose stack using digest-pinned images and `mock-exporters`.  
**Production access:** None.

## 1. Running Containers & Verified Image IDs

| Container | Image ID | Network | Published Ports | Privileged | Health |
| --- | --- | --- | --- | --- | --- |
| `proxmox-mon-mock-exporters-staging` | `sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76` | `staging_staging-net` | None | `false` | `healthy` |
| `proxmox-mon-prometheus-staging` | `sha256:51c6c8c4b7866c76507995b1a16559e32ea8e96a75f77aba60d681ff40a973b9` | `staging_staging-net` | `127.0.0.1:19090->9090` | `false` | `healthy` |
| `proxmox-mon-grafana-staging` | `sha256:0dcf4655bb133fe9f477dadc16c89b28d3da234b4598221ea693c391ac0d68b2` | `staging_staging-net` | `127.0.0.1:13000->3000` | `false` | `healthy` |

## 2. Prometheus Runtime Results (Real Prometheus over Mock Metrics)
- `/-/healthy`: `Prometheus Server is Healthy.` (**PASS**)
- `/-/ready`: `Prometheus Server is Ready.` (**PASS**)
- All 4 targets discovered & `health=up`: `proxmox-linux`, `proxmox-nodes`, `proxmox-pve`, `proxmox-windows`.
- Queries verified: `up` (4 series), `node_cpu_seconds_total` (4), `node_memory_MemAvailable_bytes` (2), `node_filesystem_avail_bytes` (2), `windows_cpu_time_total` (1), `windows_os_physical_memory_free_bytes` (1), `pve_up` (3), `pve_cpu_usage_ratio` (1).
- Dashboard PromQL spot-checks: nodes=`1`, qemu=`1`, lxc=`1`, availability=`100%`, node memory=`25%`, storage=`25%`.
- Alert rules loaded via `/api/v1/rules`: all **10 rules** `health=ok`, `state=inactive`, `lastError=null`.

## 3. Failure & Recovery Test
- Stopped `proxmox-mon-mock-exporters-staging` -> after 20s: all 4 targets `health=down`; `LinuxInstanceDown`, `ProxmoxNodeExporterDown`, `ProxmoxMonitoringTargetDown`, and `WindowsInstanceDown` transitioned to `state=pending` (**PASS**).
- Restarted `proxmox-mon-mock-exporters-staging` -> after 25s: all 4 targets `health=up`; all 4 alerts returned to `state=inactive` (**PASS**).

## 4. Grafana Runtime Results (Real Grafana over Staging Prometheus)
- `/api/health`: `{"database": "ok", "version": "13.4.0"}` (**PASS**)
- Provisioned datasource: `uid=prometheus-main`, `url=http://prometheus-staging:9090` -> health test: `"status": "OK"`, `"Successfully queried the Prometheus API."` (**PASS**)
- Provisioned dashboards: `proxmox-infrastructure-overview`, `proxmox-linux-vms`, `proxmox-node-overview`, `proxmox-windows-vms` (**PASS**).

## 5. Cleanup & Remaining `NOT VERIFIED` Items
- Staging stack stopped cleanly via `docker compose -f staging/docker-compose.yml down` (staging containers & network removed; staging named volumes preserved).
- **Still NOT VERIFIED:** Real Windows Exporter / `pve-exporter` / live Proxmox metric compatibility, `for:` duration firing transitions (tested `inactive -> pending -> inactive` rather than waiting 5m/10m for `firing`), and alert notification delivery (email/Slack not configured in staging).
