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

See [docs/architecture.md](docs/architecture.md) for the full design. Key packages under `src/proxmox_mon/`:

- `models.py` — immutable dataclasses for hosts, nodes, guests, storage, and settings.
- `validators.py` — shared RFC-1123 address, port, env-var name, node name, and API endpoint validators.
- `config.py` — YAML loader (`yaml.safe_load`) with `${ENV_VAR}` interpolation and strict validation.
- `proxmox_client.py` — read-only multi-host Proxmox API client and discovery service.
- `host_registry.py` — lock-safe, idempotent `add-proxmox` / `remove-proxmox` mutators.
- `reports.py` — deterministic JSON and formula-safe CSV inventory report writers (`0600`).
- `fs_utils.py` — symlink-safe atomic writes, `0700` backup directories, `0600` backups, rollback.
- `logging_utils.py` — structured JSON/text logging with token, header, short-secret, and traceback redaction.
- `uid.py` — deterministic Grafana dashboard UID generator (`pve-vm-<sha256[:16]>`).
- `cli.py` — CLI entry point for all 10 commands.

## Installation (Development)

Requires Python 3.11+, `PyYAML>=6.0`, and `requests>=2.31`.

```bash
python3 -m venv .venv
source .venv/bin/activate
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
- Newly added hosts default to `enabled: false` until identity, version, and read-only credentials are verified.

## CLI Usage

```bash
# Validate config
PYTHONPATH=src python3 -m proxmox_mon.cli --config config/hosts.example.yaml health-check

# Dry-run discovery and CSV report (no network calls)
PYTHONPATH=src python3 -m proxmox_mon.cli --dry-run --config config/hosts.example.yaml discover
PYTHONPATH=src python3 -m proxmox_mon.cli --dry-run --config config/hosts.example.yaml report --format csv

# Manage hosts (creates backup, validates candidate config, requires confirmation or --yes)
PYTHONPATH=src python3 -m proxmox_mon.cli --config config/hosts.yaml add-proxmox --host-id pve-lab --address 192.0.2.50
PYTHONPATH=src python3 -m proxmox_mon.cli --config config/hosts.yaml remove-proxmox --host-id pve-lab

# Back up and restore config files
PYTHONPATH=src python3 -m proxmox_mon.cli backup --file config/hosts.yaml
PYTHONPATH=src python3 -m proxmox_mon.cli rollback --target config/hosts.yaml
```

## Running Tests (Mocked Only)

```bash
python3 -m compileall -q src tests
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Security Model

- Strictly read-only (`GET` only) Proxmox API access with independent per-host tokens.
- TLS certificate verification enabled by default; `tls_verify: false` requires documented `tls_insecure_reason`.
- HTTP redirects are disabled and rejected (`allow_redirects=False`).
- Path traversal, malformed hostnames, invalid ports, and symlinked config/backup paths are rejected.
- Protected Grafana dashboard UID `10347` is preserved by default.
- Stopped VMs and LXCs are never automatically started.

## Current Limitations

- `sync-targets` (Milestone 3), `sync-dashboards` (Milestone 4), and `install-exporters` (Milestone 5) remain scaffolded.
- No live validation against `EXFSERVPS1`, `192.168.10.4`, `192.168.10.5`, or `test-vl-linux` has been performed.
- Existing `/opt/monitoring/automation/proxmox_monitor.py` has not yet been inspected.
- Dependency CVE scanning (`pip-audit`/`bandit`) and line-coverage reporting (`coverage`) are not installed locally.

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

## Future Milestones

- **Milestone 3:** Prometheus `file_sd` target generation, `pve.yml` multi-module profiles, alert rules, `sync-targets`.
- **Milestone 4:** Grafana dashboard builder (`Proxmox Infrastructure Overview` + per-QEMU VM templates) and `sync-dashboards`.
- **Milestone 5:** Approval-gated guest exporter installation workflow (`192.168.10.23`-scoped firewall rules).
- **Milestone 6:** Production audit of `/opt/monitoring` and staged rollout starting with `EXFSERVPS1`.
