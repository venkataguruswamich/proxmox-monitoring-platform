# Enterprise Proxmox Centralized Monitoring Platform

Production-oriented, reusable monitoring platform for **three independent (standalone, non-clustered) Proxmox VE hosts**, their QEMU VMs, LXC containers, and guest operating systems using **Prometheus** and **Grafana**.

> **Note:** Development and testing so far use **mocked API responses only**. No live Proxmox, Prometheus, Grafana, or production `/opt/monitoring` validation has been executed yet.

## Milestone Status

- **Milestone 1 (Complete):** Project foundation, architecture & security docs, config loader, structured JSON logging with secret redaction, atomic writes, timestamped backups & rollback, deterministic Grafana VM UID generator, 10-command CLI skeleton.
- **Milestone 2 (Complete):** Read-only multi-host Proxmox API client (`GET`-only, per-host `PVEAPIToken`, default TLS verification, timeout/retry with exponential backoff), node/QEMU/LXC/storage discovery, OS family classification (`linux`, `kali`, `windows`, `other`), JSON & CSV inventory reports, idempotent `add-proxmox` / `remove-proxmox`.
- **Milestone 2.1 (Complete):** Security hardening (`allow_redirects=False`, endpoint/node path validation, RFC-1123 & strict port validation, `fcntl.flock` registry locking, `0700` backup dirs, `0600` sensitive files, symlink rejection, traceback & short-secret redaction, CSV formula-injection defense, CLI arg validation) and local Git baseline.
- **Milestone 3 (Complete):** Prometheus `file_sd` target generation & safe synchronization (`sync-targets`), multi-module exporter profiles (`linux`, `windows`, `proxmox_node`) with per-host/guest overrides, read-only QEMU Guest Agent IP discovery (`GET .../agent/network-get-interfaces`), IPv4/IPv6 formatting, duplicate detection, configurable Linux/Windows/Proxmox alert rules, and Prometheus integration guide. **Exporters are NOT installed by Milestone 3.**
- **Milestone 4 (Complete):** Grafana dashboard automation (`grafana_client.py`, `dashboard_models.py`, `dashboard_generator.py`, `dashboard_registry.py`, `dashboard_sync.py`), 4 fleet/overview dashboards + optional UID-stable per-QEMU VM dashboards (never LXCs), provisioning examples, `sync-dashboards`, `validate-dashboards`, and `list-managed-dashboards`. **Validated with mocked Grafana APIs only; NOT deployed to production.**
- **Milestone 5 (Complete):** Exporter installation planning, validation, rollback planning, lock-safe registry, and strictly mocked local executor (`exporter_*.py`), `plan-exporter-install`, `validate-exporter-plan`, `list-managed-exporters`, and `rollback-exporter`. **Does NOT install exporters on real hosts or execute remote commands.**
- **Milestone 6 (Complete):** Pre-deployment audit, cross-module offline integration tests, metric compatibility matrix (all live metrics marked `NOT VERIFIED`), security & threat-model review, production prerequisites checklist, and Stage 0–4 staged rollout plan. **Audit & planning only; NOT deployed to production.**
- **Milestone 6.1 (Complete):** Integration defect remediation: aligned `config/prometheus.yml.example` with managed target files (`pve_hosts.json` explicitly marked externally managed), standardized canonical `host_id` label across targets/alerts/dashboards, wired `--include-individual-vms --inventory-json` into `sync-dashboards`, added local SHA-256 `artifact_integrity.py` verifier, and documented legacy script & tool availability as `NOT VERIFIED`. **Local only; NOT deployed to production.**
- **Milestone 7 (Complete — container stack blocked on missing local images):** Isolated localhost-only staging structure (`staging/`), `docker-compose.yml` validated (`127.0.0.1:19090` / `13000`), localhost HTTP mock exporters (normal, high CPU/RAM, low disk, missing metric, `503` unavailable, recovery), production-IP safety guard, backup/restore tests, and staging documentation. **Prometheus/Grafana containers NOT started (images not present locally; no pull performed).**
- **Milestone 7.1A–7.2 (Complete):** Digest-pinned staging images (`prom/prometheus:v3.13.7`, `grafana/grafana:13.4.0`, `python:3.12-slim`), isolated `staging-net`, full Prometheus/Grafana runtime validation, `ProxmoxMonitoringTargetDown` (`for: 2m`) verified `inactive -> pending -> firing -> inactive`, metric compatibility audit, and production-readiness gap report.
- **Milestone 8 Stage 0A (Complete — offline only):** Stage 0 readiness checklist, configuration review, trusted SHA-256 installer integrity design, and Stage 0–4 rollout approval matrix. **No production systems contacted.**

## Architecture Overview

See [docs/architecture.md](docs/architecture.md) and [docs/repository-structure.md](docs/repository-structure.md) for the full design.

### Top-Level Directories
- `src/proxmox_mon/` — core Python package (27 modules + `__init__.py`).
- `tests/` — offline unit, consistency, hygiene, and end-to-end integration tests.
- `config/` — sanitized example YAML configs (RFC 5737 documentation IPs, `${ENV_VAR}` placeholders only).
- `inventory/` — example inventory JSON fixture and local export directory (live exports gitignored).
- `exporters/` — example exporter registry and placeholder SHA-256 checksum manifest.
- `prometheus/` — managed alert rule YAML files (`linux-alerts.yml`, `windows-alerts.yml`, `proxmox-alerts.yml`) and `file_sd` snippet.
- `grafana/` — 4 fleet/overview dashboard JSONs and provisioning examples.
- `staging/` — isolated localhost-only Docker Compose staging stack, mock HTTP exporters, safety guard, and tests.
- `scripts/` — offline validation runner (`validate_all.sh`) and portable secret/hygiene scanner (`secret_scan.py`).
- `docs/` — architecture, security, integration, rollout, and audit documentation.

### Modules under `src/proxmox_mon/`
- **Core & Config:** `models.py`, `validators.py`, `config.py`, `fs_utils.py`, `logging_utils.py`, `uid.py`
- **Discovery & Reporting:** `proxmox_client.py`, `host_registry.py`, `reports.py`
- **Prometheus & Alerts:** `profile_manager.py`, `target_generator.py`, `target_sync.py`, `alert_rules.py`
- **Grafana:** `grafana_client.py`, `dashboard_models.py`, `dashboard_generator.py`, `dashboard_registry.py`, `dashboard_sync.py`
- **Exporters & Integrity:** `exporter_models.py`, `exporter_profiles.py`, `exporter_planner.py`, `exporter_executor.py`, `exporter_validator.py`, `exporter_registry.py`, `exporter_rollback.py`, `artifact_integrity.py`
- **CLI:** `cli.py`

## Installation (Development)

Requires Python 3.11+, `PyYAML>=6.0`, and `requests>=2.31` (see `requirements.txt` and `pyproject.toml`).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
```

Or run directly with `PYTHONPATH=src` using system packages (`PyYAML`, `requests`).

## Configuration & Environment Variables

```bash
cp .env.example .env
chmod 600 .env
cp config/hosts.example.yaml config/hosts.yaml
chmod 600 config/hosts.yaml
```

- Real credentials belong only in `.env` or secret files outside Git (`0600`).
- `config/hosts.yaml` references secrets exclusively via `${ENV_VAR}` placeholders.
- Example configs use RFC 5737 documentation IPs (`192.0.2.0/24`) — never commit real production IPs or tokens.
- Newly added hosts default to `enabled: false` until identity, version, and read-only credentials are verified.

## CLI Usage

```bash
# Validate config
PYTHONPATH=src python3 -m proxmox_mon.cli --config config/hosts.example.yaml health-check

# Dry-run discovery, reports, and target sync (no network calls)
PYTHONPATH=src python3 -m proxmox_mon.cli --dry-run --config config/hosts.example.yaml discover
PYTHONPATH=src python3 -m proxmox_mon.cli --dry-run --config config/hosts.example.yaml report --format csv
PYTHONPATH=src python3 -m proxmox_mon.cli --dry-run --config config/hosts.example.yaml sync-targets

# Validate dashboards and preview per-VM dashboard generation from example inventory
PYTHONPATH=src python3 -m proxmox_mon.cli validate-dashboards --dir grafana/dashboards
PYTHONPATH=src python3 -m proxmox_mon.cli --dry-run sync-dashboards \
  --include-individual-vms --inventory-json inventory/inventory.example.json
PYTHONPATH=src python3 -m proxmox_mon.cli list-managed-dashboards --registry grafana/registry.json

# Plan, validate, inspect, and plan rollback for exporters (offline planning only)
PYTHONPATH=src python3 -m proxmox_mon.cli plan-exporter-install \
  --target-id vm-101 --os linux --arch amd64 --profile linux_node_exporter --output /tmp/plan.json
PYTHONPATH=src python3 -m proxmox_mon.cli validate-exporter-plan --plan /tmp/plan.json
PYTHONPATH=src python3 -m proxmox_mon.cli list-managed-exporters --registry exporters/registry.example.json
PYTHONPATH=src python3 -m proxmox_mon.cli rollback-exporter --target-id example-vm-101 --registry exporters/registry.example.json

# Manage hosts (creates backup, validates candidate config, requires confirmation or --yes)
PYTHONPATH=src python3 -m proxmox_mon.cli --config config/hosts.yaml add-proxmox --host-id pve-lab --address 192.0.2.50
PYTHONPATH=src python3 -m proxmox_mon.cli --config config/hosts.yaml remove-proxmox --host-id pve-lab

# Back up and restore config files (rollback procedure)
PYTHONPATH=src python3 -m proxmox_mon.cli backup --file config/hosts.yaml
PYTHONPATH=src python3 -m proxmox_mon.cli rollback --target config/hosts.yaml
```

> **Note:** `install-exporters` is intentionally disabled by safety policy (exits non-zero) and directs operators to the offline planning commands above.

## Running Tests & Offline Validation

```bash
# Full offline validation suite (compile, unit/staging tests, safety, secret scan, JSON/YAML, dashboards, promtool)
./scripts/validate_all.sh

# Or individually:
python3 -m compileall -q src tests staging scripts
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m unittest discover -s staging/tests -v
python3 staging/scripts/check_staging_safety.py
python3 scripts/secret_scan.py
```

## Security Model

- Strictly read-only (`GET` only) Proxmox API access with independent per-host tokens.
- TLS certificate verification enabled by default; `tls_verify: false` requires documented `tls_insecure_reason`.
- HTTP redirects are disabled and rejected (`allow_redirects=False`).
- Path traversal, malformed hostnames, invalid ports, and symlinked config/backup paths are rejected.
- Protected Grafana dashboard UID `10347` is preserved by default.
- Stopped VMs and LXCs are never automatically started.
- SHA-256 artifact integrity verification (`artifact_integrity.py`) is provided for future remote installer workflows.

## Rollback Procedures

- **Configuration files:** `proxmox-mon rollback --target config/hosts.yaml` (restores newest `0600` backup from `backups/`, or pass `--backup <path>`).
- **Prometheus targets:** `sync-targets` creates timestamped backups before modifying `linux.json`, `windows.json`, or `proxmox-nodes.json`; restore from `backups/` and reload Prometheus only during an approved change window.
- **Grafana dashboards:** `sync-dashboards` preserves protected UID `10347` and backs up overwritten managed dashboards.
- **Exporters:** `proxmox-mon rollback-exporter --target-id <id> --registry exporters/registry.json` emits a validated rollback plan (plan-only).

## Current Limitations

- **Live production validation not yet performed:** No live Proxmox API, production `/opt/monitoring`, production Prometheus, or production Grafana connections have been executed.
- **Remote exporter execution intentionally disabled:** `exporter_executor.py` provides `MockExporterExecutor` only; SSH/WinRM/Ansible execution requires a separate approved milestone with out-of-band verified SHA-256 digests.
- **Legacy script audit pending:** `/opt/monitoring/automation/proxmox_monitor.py` has not been audited (no local copy inside this repository).
- **External scanners optional:** `bandit`, `pip-audit`, `ruff`, and `coverage` are not pre-installed in the offline host environment (portable stdlib `scripts/secret_scan.py` is included).
- **`promtool` validation:** Available via the local `prom/prometheus:v3.13.7` container image (`--network none`, read-only mount) inside `scripts/validate_all.sh`.

## Documentation

- [Stage 0 Readiness Checklist](docs/stage-0-readiness-checklist.md)
- [Stage 0 Configuration Review](docs/stage-0-configuration-review.md)
- [Exporter Integrity Design](docs/exporter-integrity-design.md)
- [Production Rollout Approval Matrix](docs/production-rollout-approval-matrix.md)
- [Production Readiness Gap Report](docs/production-readiness-gap-report.md)
- [Local Staging Guide](staging/README.md)
- [Local Staging Architecture](docs/local-staging-architecture.md)
- [Local Staging Validation](docs/local-staging-validation.md)
- [Staging Metric Results](docs/staging-metric-results.md)
- [Staging Security Review](docs/staging-security-review.md)
- [Pre-Deployment Audit](docs/pre-deployment-audit.md)
- [Staged Rollout Plan](docs/staged-rollout-plan.md)
- [Production Prerequisites](docs/production-prerequisites.md)
- [Metric Compatibility Matrix](docs/metric-compatibility-matrix.md)
- [Security Review](docs/security-review.md)
- [Exporter Installation Guide](docs/exporter-installation.md)
- [Grafana Integration Guide](docs/grafana-integration.md)
- [Prometheus Integration Guide](docs/prometheus-integration.md)
- [Architecture](docs/architecture.md)
- [Implementation Plan](docs/implementation-plan.md)
- [Repository Structure](docs/repository-structure.md)
- [Security Design](docs/security-design.md)
- [Test Strategy](docs/test-strategy.md)
