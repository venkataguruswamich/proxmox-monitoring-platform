# Backup & Rollback Guide

Clearly separate **local development rollback** from **live infrastructure rollback**.

## Local Development Rollback
- **Config files (`hosts.yaml`):**
  ```bash
  PYTHONPATH=src python3 -m proxmox_mon.cli backup --file config/hosts.yaml
  PYTHONPATH=src python3 -m proxmox_mon.cli rollback --target config/hosts.yaml
  ```
- **Git changes:** Use `git status` and `git diff` to inspect changes; revert committed PRs with `git revert <commit>` (avoid destructive `git reset --hard` on shared branches).
- **Exporter plans:** `proxmox-mon rollback-exporter --target-id <id> --registry exporters/registry.json` generates a validated rollback plan (plan-only).

## Live Infrastructure Rollback (Approved Change Window Only)
- **Prometheus configuration & alert rules:** Always keep a timestamped copy of `prometheus.yml`, `targets/*.json`, and `rules/*.yml` before editing. Restore backups, run `promtool check config`, and reload (`/-/reload`) only during an approved window.
- **Grafana dashboards:** Export existing dashboards before importing updates. Protected UID `10347` is never overwritten; `disableDeletion: true` prevents accidental removal.
- **Exporters:** Stop/disable the newly deployed exporter service and restore the prior backed-up binary/config if a regression occurs.
- **Stage 4B read-only API pilot:** Stop the probe process and unset ephemeral token environment variables (zero Proxmox mutations occur).
