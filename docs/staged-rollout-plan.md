# Staged Rollout Plan

> **Planning document only.** Do **not** execute any stage without explicit written approval.

## Stage 0 — Pre-Deployment Readiness
- **Entry criteria:** Milestones 1–6 docs reviewed; git clean.
- **Required approvals:** Platform owner + Security reviewer.
- **Actions:** Audit existing `/opt/monitoring/automation/proxmox_monitor.py`; verify hostnames/versions/RO tokens for `192.168.10.4` and `192.168.10.5`; resolve `host_id` vs `pve_host_id` label mapping and `pve_hosts.json` generation; run `promtool check config` / `promtool check rules` on `EXFSERGRAFANL1`; back up existing `prometheus.yml`, `pve.yml`, and Grafana dashboards (verify UID `10347` untouched).
- **Validation checks:** All backups exist (`0600` in `0700` dir); `promtool` exits 0; dry-run commands succeed.
- **Exit criteria:** Signed checklist in `production-prerequisites.md`.
- **Rollback triggers:** Missing backups, failed `promtool` check, or unverified credentials.
- **Responsible operator:** DevOps / Monitoring Lead.

## Stage 1 — Isolated Lab Validation
- **Entry criteria:** Stage 0 complete.
- **Required approvals:** Monitoring Lead.
- **Actions:** Test against non-production Proxmox/Linux/Windows lab hosts; verify SHA256-checked exporter installs; run `sync-targets` and `sync-dashboards`; test alert firing and rollback drill.
- **Validation checks:** Fresh metrics scraped; PromQL panels render non-empty; alerts validate; rollback restores exact prior state.
- **Exit criteria:** 24h stable lab run with documented rollback drill.
- **Rollback triggers:** Scrape failures, label mismatches, dashboard conflicts, or unexpected resource overhead.
- **Responsible operator:** Monitoring Engineer.

## Stage 2 — Limited Canary (`EXFSERVPS1` + Pilot Guests)
- **Entry criteria:** Stage 1 passed.
- **Required approvals:** Change Advisory / Platform Owner.
- **Actions:** Onboard existing `EXFSERVPS1` (`192.168.10.6`) and pilot Ubuntu guest (`test-vl-linux`, `192.168.10.222`) plus 1 approved Windows guest. Leave manual jobs and dashboard UID `10347` untouched.
- **Validation checks:** CPU/RAM overhead nominal; firewall rules restricted solely to `192.168.10.23`; alerts and dashboards accurate.
- **Exit criteria:** 48h clean canary period.
- **Rollback triggers:** Target scrape drop >5%, service instability, or unintended modification to existing dashboards/jobs.
- **Responsible operator:** On-call SRE + Monitoring Lead.

## Stage 3 — Controlled Rollout (Small Batches)
- **Entry criteria:** Stage 2 passed.
- **Required approvals:** Approval per batch (Host 2, then Host 3, then guest VM batches).
- **Actions:** Onboard verified `192.168.10.4` then `192.168.10.5`, followed by approved guest batches. Maintain change log per batch.
- **Validation checks:** Run `health-check`, `sync-targets --dry-run`, verify dashboards and alert state after every batch.
- **Exit criteria:** All approved targets green.
- **Rollback triggers:** Any host/guest failure halts subsequent batches immediately until resolved or rolled back.
- **Responsible operator:** Monitoring Lead.

## Stage 4 — Production Acceptance
- **Entry criteria:** Stage 3 complete across all approved targets.
- **Required approvals:** IT Operations Manager + Security Owner.
- **Actions:** Verify all 3 standalone Proxmox hosts, fleet & VM dashboards, alert routing, backup/rollback runbooks, and credential rotation schedule.
- **Validation checks:** Complete acceptance checklist signed; no unmanaged dashboard overwrites; no secrets in Git/logs/reports.
- **Exit criteria:** Formal handover to operations.
- **Rollback triggers:** Critical monitoring blind spot discovered during acceptance testing.
- **Responsible operator:** Platform Owner.
