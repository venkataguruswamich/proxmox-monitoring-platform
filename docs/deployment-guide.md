# Staged Deployment Guide (Planning Reference Only)

> **Warning:** No live staging or production deployment is authorized by this document. Every live stage requires explicit operator approval, backups, a maintenance window, and a rollback plan.

## Stage A — Offline Validation (Authorized Now)
```bash
bash scripts/validate_all.sh
PYTHONPATH=src python3 -m proxmox_mon.cli readiness --config config/hosts.example.yaml --mode offline
PYTHONPATH=src python3 -m proxmox_mon.cli prometheus-readiness --prometheus-config config/prometheus.yml.example
```
- **Expected:** All offline syntax, test, safety, and `promtool` checks pass.

## Stage B — Read-Only Infrastructure Discovery (Requires Separate Approval)
- Verify all 6 Stage 4B prerequisites in [stage-4b-admin-prerequisites.md](stage-4b-admin-prerequisites.md).
- Run single-host GET-only discovery strictly from the approved monitoring server during an approved window.
- **Rollback:** Stop probe and unset ephemeral token environment variables.

## Stage C — Proxmox Testing Target (`192.168.10.6`, Unverified)
- Requires confirmed hostname, PVE version, node name, trusted CA bundle, read-only `monitoring@pve` token, and TCP `8006` ACL.
- Never disable TLS verification (`tls_verify: true` mandatory).

## Stage D — Staging Monitoring Validation (Requires Separate Approval)
- Validate exporters (`node_exporter 1.10.2:9100`, `windows_exporter 0.29.2:9182`, `pve-exporter 3.4.3:9221` — planning versions) in an isolated staging environment.
- Confirm real metric names and labels against [metric-compatibility-matrix.md](metric-compatibility-matrix.md).

## Stage E — Existing Monitoring Integration (`192.168.10.23`, Unverified)
- Back up existing `prometheus.yml`, target files, alert rules, and Grafana dashboards before any edit.
- Merge only approved `file_sd` target jobs (`linux.json`, `windows.json`, `proxmox-nodes.json`; `pve_hosts.json` remains externally managed).
- Map dashboards to the real Grafana Prometheus datasource UID (never create duplicate datasources). Preserve protected UID `10347`.
- Validate with `promtool check config` and `promtool check rules` before reloading (`/-/reload`).

## Stage F — Operational Handover
- Confirm alert ownership, escalation, retention sizing, backups, and runbook drills with the operations team.
