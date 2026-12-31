# Project Roadmap

## Completed & Merged Milestones
- **Stage 0 (PRs #1–#2):** Foundation, security hardening, CI & security validation automation.
- **Stage 1A–1F (PR #3):** Offline readiness engine, metric compatibility parser, mocked API probe, staging target validation.
- **Stage 2 (PR #4):** Unified offline readiness CLI (`proxmox-mon readiness`).
- **Stage 3 (PR #5):** Offline inventory audit (`proxmox-mon inventory-audit`).
- **Stage 4A (PR #6):** Controlled read-only API pilot preflight (`proxmox-mon api-pilot-preflight`).
- **Stage 5 (PR #7):** Offline exporter coverage matrix & analyzer (`proxmox-mon exporter-coverage`).
- **Stage 6 (PR #8):** Offline Prometheus readiness validator (`proxmox-mon prometheus-readiness`).

## Blocked Milestone
- **Stage 4B:** Single-host read-only Proxmox API pilot — **BLOCKED** pending administrator confirmation of 6 prerequisites ([stage-4b-admin-prerequisites.md](stage-4b-admin-prerequisites.md)).

## Next Milestones (Not Started)
1. **Stage 7C (offline):** Add *Prometheus Monitoring* and *Exporter Health* Grafana dashboards, expand alert rules (`ProxmoxStorageHighUsage`, `PrometheusTargetMissing`, `PrometheusScrapeFailure`, `PrometheusScrapeDurationHigh`), and build isolated integration pack.
2. **Controlled read-only discovery:** Separately approved discovery against `192.168.10.6` (and read-only audit of `192.168.10.23`).
3. **Staging validation:** Real exporter testing in an approved isolated staging environment.
4. **Production integration:** Incremental, reversible integration with `192.168.10.23` after change-window approval and backups.
5. **Operational handover:** Live alert verification, runbook drills, legacy script review (`/opt/monitoring/automation/proxmox_monitor.py`), and final sign-off.
