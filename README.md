# Enterprise Proxmox Centralized Monitoring Platform

Production-oriented, reusable monitoring platform for **three independent (standalone, non-clustered) Proxmox VE hosts**, their QEMU VMs, LXC containers, and guest operating systems using **Prometheus** and **Grafana**.

> **Note:** Development and testing so far use **mocked API responses only**. No live Proxmox, Prometheus, Grafana, or production `/opt/monitoring` validation has been executed yet.

## Milestone Status

- **Milestone 1 (Complete):** Project foundation, architecture & security docs, config loader, structured JSON logging with secret redaction, atomic writes, timestamped backups & rollback, deterministic Grafana VM UID generator, 10-command CLI skeleton.
- **Milestone 2 (Complete):** Read-only multi-host Proxmox API client (`GET`-only, per-host `PVEAPIToken`, default TLS verification, timeout/retry with exponential backoff), node/QEMU/LXC/storage discovery, OS family classification (`linux`, `kali`, `windows`, `other`), JSON & CSV inventory reports, idempotent `add-proxmox` / `remove-proxmox`.
- **Milestone 2.1 (Complete):** Security hardening & reliability baseline:
  - `allow_redirects=False` and rejection of all HTTP `3xx` redirects in `ProxmoxClient`.
  - Strict GET-only `_request()` boundary, RFC-1123 hostname validation, strict port validation (rejects `bool` / non-`int`), node-name allowlist, and API endpoint path-traversal rejection via shared `validators.py`.
  - `fcntl.flock` exclusive advisory lock and pre-replace `load_config()` validation in `host_registry.py`.
  - `0700` backup directories, `0600` sensitive files, explicit symlink rejection in `fs_utils.py`.
  - Traceback and short-secret redaction in `logging_utils.py`.
  - CSV spreadsheet formula-injection sanitization in `reports.py`.
  - CLI bounds validation for `--timeout` and `--retries`.
  - Local Git repository initialized with baseline commit (no remote configured).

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
