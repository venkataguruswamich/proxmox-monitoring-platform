# Proxmox Monitoring Platform

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![License](https://img.shields.io/badge/Status-Offline%20Validated%20%7C%20Not%20Deployed-orange)
![CI](https://img.shields.io/badge/GitHub%20Actions-PR%20%231%E2%80%93%238%20Merged-brightgreen)

A secure, modular, offline-validated monitoring readiness and automation platform for standalone **Proxmox VE** hosts, **Linux/Ubuntu/Kali** virtual machines, and **Windows** virtual machines using **Prometheus** and **Grafana**.

> **Important Status Notice:** All development and validation completed to date is **offline and mocked**. Zero live Proxmox API calls, zero exporter deployments, and zero production Prometheus/Grafana modifications have been executed. Live infrastructure verification remains **BLOCKED** pending administrator approval of six Stage 4B prerequisites.

---

## Table of Contents

1. [Project Overview](#project-overview)
2. [Project Progress and Completion Status](#project-progress-and-completion-status)
3. [Architecture Diagram](#architecture-diagram)
4. [Technology Stack](#technology-stack)
5. [System Requirements](#system-requirements)
6. [How to Clone the GitHub Repository](#how-to-clone-the-github-repository)
7. [Local Installation and Development Setup](#local-installation-and-development-setup)
8. [Project Directory Structure](#project-directory-structure)
9. [CLI Commands and Usage](#cli-commands-and-usage)
10. [Monitoring Architecture and Exporters](#monitoring-architecture-and-exporters)
11. [Prometheus Configuration](#prometheus-configuration)
12. [Grafana Dashboards](#grafana-dashboards)
13. [Prometheus Alert Rules](#prometheus-alert-rules)
14. [Deployment Guide](#deployment-guide)
15. [Network and Firewall Requirements](#network-and-firewall-requirements)
16. [Security Best Practices](#security-best-practices)
17. [Testing and Validation](#testing-and-validation)
18. [Troubleshooting Guide](#troubleshooting-guide)
19. [Backup and Rollback](#backup-and-rollback)
20. [Project Roadmap and Pending Work](#project-roadmap-and-pending-work)
21. [Contribution Guide](#contribution-guide)
22. [Documentation References](#documentation-references)
23. [Disclaimer and Authorization Requirements](#disclaimer-and-authorization-requirements)

---

## Project Overview

The **Proxmox Monitoring Platform** provides a structured, security-first path from offline configuration validation to controlled, centralized infrastructure monitoring.

- **What problem does it solve?** It eliminates ad-hoc, unvalidated monitoring setups, prevents accidental credential leaks or destructive API actions, catches configuration and metric incompatibilities before deployment, and maintains clear ownership boundaries for Prometheus targets and Grafana dashboards.
- **What does it monitor (intended scope)?** Standalone Proxmox VE hosts, QEMU virtual machines (Ubuntu/Linux, Kali, Windows), host-level LXC summaries, Prometheus itself, and (optionally) Grafana. Historical project context references approximately 58 Windows/Ubuntu VMs (**not verified live**).
- **Why Prometheus & Grafana?** Prometheus provides reliable pull-based time-series collection and PromQL alerting; Grafana provides centralized, UID-stable dashboards for infrastructure visibility.
- **Who benefits?** Beginners learning DevOps monitoring, Linux/Proxmox administrators, DevOps/infrastructure engineers, and maintainers operating the platform.
- **Expected outcome:** A fully validated, least-privilege, reversible monitoring stack integrating cleanly with the monitoring server (`192.168.10.23`, unverified live) and Proxmox test/production hosts (`192.168.10.6`, `192.168.10.4`, `192.168.10.5`, unverified live).

---

## Project Progress and Completion Status

### Overall Weighted Summary

| Dimension | Weight | Completion | Calculation / Basis |
| --- | ---: | ---: | --- |
| **Development** (offline stages 0–6, 7C) | 35% | **87.5%** | 7 of 8 code stages merged (`0, 1, 2, 3, 4A, 5, 6` = 100%; `7C` = 0%) |
| **Validation** (offline tests & security) | 20% | **90.0%** | 201 main + 7 staging tests, `validate_all.sh`, Bandit, `pip-audit`, `secret_scan.py`, CI PR #1–#8 passed; `-10%` for `gitleaks` not installed locally |
| **Deployment** (staging + live + prod) | 35% | **16.7%** | Local staging harness validated (50%); live verification (0%); production deployment (0%) |
| **Operational Handover** | 10% | **40.0%** | Runbooks, checklists, and admin handover drafted; live validation & legacy script audit pending |
| **Overall Project Completion** | **100%** | **58.5%** | `(0.35 × 87.5) + (0.20 × 90.0) + (0.35 × 16.7) + (0.10 × 40.0)` |

### Stage-by-Stage Evidence Table

| Stage | Description | Status | Completion | Evidence |
| --- | --- | --- | ---: | --- |
| Stage 0 | Project foundation, security baseline, CI automation | `COMPLETED` | 100% | PRs [#1](https://github.com/venkataguruswamich/proxmox-monitoring-platform/pull/1) (`d202e89`), [#2](https://github.com/venkataguruswamich/proxmox-monitoring-platform/pull/2) (`786546c`) |
| Stage 1 (1A–1F) | Offline readiness, metric compatibility, mocked API probe, staging target checks | `COMPLETED` | 100% | PR [#3](https://github.com/venkataguruswamich/proxmox-monitoring-platform/pull/3) (`05e2718`), 55 Stage 1 unit tests |
| Stage 2 | Unified offline readiness CLI (`proxmox-mon readiness`) | `COMPLETED` | 100% | PR [#4](https://github.com/venkataguruswamich/proxmox-monitoring-platform/pull/4) (`56775d3`), 13 tests |
| Stage 3 | Offline inventory audit (`proxmox-mon inventory-audit`) | `COMPLETED` | 100% | PR [#5](https://github.com/venkataguruswamich/proxmox-monitoring-platform/pull/5) (`67e5747`), 10 tests |
| Stage 4A | Controlled API pilot preflight (`proxmox-mon api-pilot-preflight`) | `COMPLETED` | 100% | PR [#6](https://github.com/venkataguruswamich/proxmox-monitoring-platform/pull/6) (`c2e1ff5`), 12 tests |
| Stage 4B | Administrative prerequisites & live pilot readiness | `BLOCKED` | 0% | All 6 prerequisites `NOT VERIFIED` ([audit](docs/stage-4b-readiness-audit.md), [checklist](docs/stage-4b-admin-prerequisites.md)) |
| Stage 5 | Offline exporter coverage analysis (`proxmox-mon exporter-coverage`) | `COMPLETED` | 100% | PR [#7](https://github.com/venkataguruswamich/proxmox-monitoring-platform/pull/7) (`53768c1`), 6 tests |
| Stage 6 | Offline Prometheus readiness (`proxmox-mon prometheus-readiness`) | `COMPLETED` | 100% | PR [#8](https://github.com/venkataguruswamich/proxmox-monitoring-platform/pull/8) (`1399be8`), 5 tests |
| Stage 7C | Existing Grafana/Prometheus integration pack (new dashboards & expanded alerts) | `NOT STARTED` | 0% | 4/6 intended dashboards & 10/13 planned alert concepts exist |
| Future | Controlled live discovery & staging deployment | `NOT STARTED` | 0% | Blocked on Stage 4B prerequisites & separate approval |
| Future | Production integration (`192.168.10.23`) | `NOT STARTED` | 0% | Requires change request, backup, and rollback approval |

- **Current Blockers:** 6 unverified Stage 4B prerequisites (host identity, CA bundle, dedicated `monitoring@pve` token, least-privilege permissions, TCP `8006` ACL, change-window approval) and inaccessible legacy script `/opt/monitoring/automation/proxmox_monitor.py` (`Permission denied`).
- **Next Milestone:** Complete offline **Stage 7C** (Prometheus Monitoring & Exporter Health dashboards, expanded alerts, integration docs) while awaiting administrator confirmation of Stage 4B prerequisites.
- **To Reach 100%:** Finish Stage 7C, verify all 6 Stage 4B prerequisites, execute approved read-only pilot, validate real exporter metrics in staging, deploy incrementally to production with backups, and complete operational handover.

---

## Architecture Diagram

> **Note:** This diagram represents the **intended / proposed** architecture. It has **not** been deployed or verified live against production hosts.

```mermaid
flowchart LR
    PVE["Proxmox VE Hosts<br/>(API :8006 — planned)"] --> PVEE["pve-exporter<br/>(:9221 — planned)"]
    PVE --> PNODE["node_exporter<br/>(:9100 — planned)"]
    LINUX["Linux / Ubuntu / Kali VMs"] --> LNODE["node_exporter<br/>(:9100 — planned)"]
    WIN["Windows VMs"] --> WEXP["windows_exporter<br/>(:9182 — planned)"]

    PVEE --> PROM["Prometheus<br/>(:9090 — planned)"]
    PNODE --> PROM
    LNODE --> PROM
    WEXP --> PROM
    PROM -->|"Self-monitoring"| PROM

    PROM --> GRAF["Grafana<br/>(:3000 — planned)"]
    PROM --> ALERTS["Alert Rules<br/>(linux / windows / proxmox)"]
```

---

## Technology Stack

| Technology | Purpose | Required For | Version / Requirement | Documentation |
| --- | --- | --- | --- | --- |
| Ubuntu / Linux | Development, monitoring server, Linux VMs | All phases | Modern LTS Linux | https://ubuntu.com |
| Python | CLI, validation, API client, readiness engine | Offline dev & testing | `>=3.11` (`pyproject.toml`) | https://www.python.org |
| PyYAML | YAML config and rule parsing | Runtime | `>=6.0` (`requirements.txt`) | https://pyyaml.org |
| requests | Read-only Proxmox & Grafana HTTP clients | Runtime / mocked tests | `>=2.31` (`requirements.txt`) | https://requests.readthedocs.io |
| Prometheus | Time-series scraping and alerting | Staging & production | `v3.13.7` planned (`NOT VERIFIED` live) | https://prometheus.io/docs |
| Grafana | Dashboards and visualization | Staging & production | `13.4.0` planned (`NOT VERIFIED` live) | https://grafana.com/docs |
| Proxmox VE | Hypervisor platform (API `:8006`) | Target infrastructure | Verify live per host | https://pve.proxmox.com |
| `pve-exporter` | Proxmox API metrics | Staging & production | `3.4.3` planned (`NOT VERIFIED` live) | https://github.com/prometheus-pve/prometheus_pve_exporter |
| `node_exporter` | Linux & Proxmox host OS metrics | Staging & production | `1.10.2` pinned profile (`NOT VERIFIED` live) | https://github.com/prometheus/node_exporter |
| `windows_exporter` | Windows VM metrics | Staging & production | `0.29.2` pinned profile (`NOT VERIFIED` live) | https://github.com/prometheus-community/windows_exporter |
| `unittest` | Automated unit & integration tests | Offline dev & CI | Python stdlib | https://docs.python.org/3/library/unittest.html |
| `promtool` | Prometheus config & rule validation | Validation & CI | Via Docker `prom/prometheus:v3.13.7` | https://prometheus.io/docs/prometheus/latest/command-line/promtool/ |
| `secret_scan.py` | Portable repository secret & hygiene scan | Offline dev & CI | Included (`scripts/secret_scan.py`) | Local script |
| Bandit | Python static security analysis | Optional / CI | Installed in security venv (`-ll`) | https://bandit.readthedocs.io |
| `pip-audit` | Dependency vulnerability audit | Optional / CI | Installed in security venv | https://pypi.org/project/pip-audit/ |
| Gitleaks | Git secret scanning | Optional (NOT installed locally) | `NOT RUN` locally | https://github.com/gitleaks/gitleaks |
| Docker | Isolated staging validation & `promtool` | Staging / optional | Local container runtime | https://docs.docker.com |
| Git & GitHub | Version control, PR review, CI | Development | Git + `gh` CLI | https://git-scm.com |

---

## System Requirements

| Environment | Minimum (Offline / Planning) | Recommended (Planning) |
| --- | --- | --- |
| **Development Workstation** | Ubuntu/Linux, Python 3.11+, Git, 2 GB RAM, 1 GB free disk | 4 GB+ RAM, virtual environment, Docker (for `promtool`) |
| **Monitoring Server** *(to verify)* | 2 vCPU, 4 GB RAM, 20 GB disk (Prometheus + Grafana) | 4+ vCPU, 8–16 GB RAM, SSD sized for TSDB retention |
| **Proxmox VE Host** *(to verify)* | Supported PVE release, HTTPS `:8006`, trusted CA cert, read-only `monitoring@pve` token | Firewall ACL restricting `:8006` to monitoring server IP |
| **Linux / Ubuntu VM** | systemd, non-root `node_exporter` user, port `:9100` restricted | Verified SHA-256 binary, explicit collector allowlist |
| **Windows VM** | `NT SERVICE\windows_exporter`, port `:9182` restricted | Windows Firewall & Defender enabled; explicit collectors |

---

## How to Clone the GitHub Repository

```bash
# Clone the repository to your local workstation
git clone https://github.com/venkataguruswamich/proxmox-monitoring-platform.git

# Enter the repository directory
cd proxmox-monitoring-platform

# Verify the remote URL
git remote -v

# Check current branch and working-tree status
git branch --show-current
git status -sb

# List local and remote branches
git branch -a

# Fetch and pull latest approved changes on master
git fetch origin
git checkout master
git pull --ff-only origin master

# Create a feature branch before making changes (never edit master directly)
git checkout -b feature/your-change-name origin/master
```

- Always use `git pull --ff-only` to avoid unexpected merge commits.
- Check `git status` before switching branches so uncommitted local work is never overwritten.

---

## Local Installation and Development Setup

```bash
# 1. Install system prerequisites on Ubuntu/Debian
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip

# 2. Clone and enter the repository
git clone https://github.com/venkataguruswamich/proxmox-monitoring-platform.git
cd proxmox-monitoring-platform

# 3. Create and activate a Python virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 4. Install runtime dependencies and the package in editable mode
pip install -r requirements.txt
pip install -e .

# 5. Verify CLI installation
proxmox-mon --help
# Or run without installing the package:
PYTHONPATH=src python3 -m proxmox_mon.cli --help

# 6. Run tests and offline validation
PYTHONPATH=src python3 -m unittest discover -s tests -v
bash scripts/validate_all.sh
```

**Common setup issues:**
- `proxmox-mon: command not found`: activate `.venv` or run with `PYTHONPATH=src python3 -m proxmox_mon.cli`.
- `ModuleNotFoundError: No module named 'yaml'`: run `pip install -r requirements.txt` inside the activated virtual environment.
- `Python version < 3.11`: install Python 3.11+ (`python3 --version`).

---

## Project Directory Structure

```text
proxmox-monitoring-platform/
├── config/                    # Sanitized example YAML configs (RFC 5737 IPs only)
│   ├── alert_rules.yml.example
│   ├── exporters.example.yaml
│   ├── hosts.example.yaml
│   ├── profiles.example.yaml
│   ├── prometheus.yml.example
│   └── pve.yml.example
├── docs/                      # Architecture, security, Stage 0–6 & Stage 4B docs
├── exporters/                 # Example exporter registry & SHA-256 manifest
├── grafana/
│   ├── dashboards/            # 4 core fleet/overview dashboard JSONs
│   └── provisioning/          # Example datasource & dashboard provisioning YAML
├── inventory/                 # Sanitized example inventory JSON (live exports gitignored)
├── prometheus/
│   ├── file_sd.example.yml    # Example file_sd config snippet
│   └── rules/                 # 3 alert rule YAML files (10 rules total)
├── scripts/
│   ├── secret_scan.py         # Portable stdlib secret & hygiene scanner
│   └── validate_all.sh        # Full offline validation suite
├── src/proxmox_mon/           # Core Python package (CLI, clients, validators, planners)
├── staging/                   # Isolated localhost-only staging stack, mocks & safety guard
├── tests/                     # 201 offline unit & integration tests
├── .env.example               # Example env-var placeholder template (no secrets)
├── pyproject.toml             # Packaging & `proxmox-mon` entry point
├── requirements.txt           # Core runtime deps (`PyYAML>=6.0`, `requests>=2.31`)
└── README.md
```

---

## CLI Commands and Usage

All 21 subcommands verified via `proxmox-mon --help`. Readiness, audit, preflight, coverage, and planning commands are **strictly offline**.

| Command | Mode | Purpose |
| --- | --- | --- |
| `readiness` | Offline only | Unified Stage 1–2 readiness check (`--config`, `--discovery-json`, `--metric-fixture`, `--strict`, `--format text\|json`, `--output`) |
| `inventory-audit` | Offline only | Host, guest, exporter registry, asset, and staging safety audit (`--check-assets`, `--staging-dir`) |
| `api-pilot-preflight` | Offline only | Single-host Stage 4A safety-gate preflight (`--host-id`, `--authorize-pilot`, `--timeout`, `--retries`) |
| `exporter-coverage` | Offline only | Exporter assignment, duplicate target, label, version, and metric gap report |
| `prometheus-readiness` | Offline only | Validates Prometheus YAML, jobs, targets, labels, TLS/auth hygiene, `file_sd` JSON, and metric fixtures |
| `health-check` | Offline | Validates `hosts.yaml` structure with masked summaries |
| `validate-dashboards` | Offline | Validates Grafana dashboard JSON schema and datasource UIDs |
| `list-managed-dashboards` | Offline | Lists dashboards tracked in the ownership registry |
| `plan-exporter-install` | Offline / mocked | Generates deterministic install/upgrade plans (no remote execution) |
| `validate-exporter-plan` | Offline | Validates an exported installation plan JSON |
| `list-managed-exporters` | Offline | Lists exporters tracked in the ownership registry |
| `rollback-exporter` | Offline | Generates a rollback plan for a managed exporter (plan-only) |
| `add-proxmox` / `remove-proxmox` | Local file | Edits `hosts.yaml` with backup, validation, and confirmation |
| `backup` / `rollback` | Local file | Creates and restores timestamped `0600` config backups |
| `install-exporters` | **Disabled** | Blocked by safety policy (exits `2`) |
| `discover` / `report` / `sync-targets` / `sync-dashboards` | `--dry-run` safe | Support live Proxmox/Grafana APIs only when explicitly invoked with valid runtime credentials *(not verified live)* |

**Common offline examples:**

```bash
# Unified offline readiness report
PYTHONPATH=src python3 -m proxmox_mon.cli readiness \
  --config config/hosts.example.yaml --mode offline --format text

# Offline inventory audit against example fixtures
PYTHONPATH=src python3 -m proxmox_mon.cli inventory-audit \
  --config config/hosts.example.yaml \
  --inventory-json inventory/inventory.example.json \
  --exporters-registry exporters/registry.example.json \
  --staging-dir staging --check-assets --format text

# Single-host API pilot preflight (strictly offline in Stage 4A)
PYTHONPATH=src python3 -m proxmox_mon.cli api-pilot-preflight \
  --config config/hosts.example.yaml --host-id exfservps1 --format json

# Exporter coverage and Prometheus readiness
PYTHONPATH=src python3 -m proxmox_mon.cli exporter-coverage \
  --inventory-json inventory/inventory.example.json \
  --exporters-registry exporters/registry.example.json --format text
PYTHONPATH=src python3 -m proxmox_mon.cli prometheus-readiness \
  --prometheus-config config/prometheus.yml.example --format text
```

**Standard exit codes (readiness / audit / coverage / prometheus-readiness):**
- `0` — `PASS` (or `WARN` without `--strict`).
- `1` — `FAIL` (or `WARN` with `--strict`, or `BLOCKED` for `api-pilot-preflight`).
- `2` — Execution/configuration/input error (missing file, invalid YAML/JSON, symlink rejected, invalid option).

---

## Monitoring Architecture and Exporters

All versions and ports below are **planned/expected** values until verified live:

- **`pve-exporter` (plan `3.4.3`, port `9221`, `/pve`):** Collects Proxmox VE API metrics (`pve_up`, `pve_cpu_usage_ratio`, `pve_memory_*`, `pve_disk_*`) using isolated per-host read-only `monitoring@pve` tokens (`verify_ssl: true`, credentials via env vars).
- **`node_exporter` (pinned `1.10.2`, port `9100`, `/metrics`):** Collects Linux VM and Proxmox host OS metrics (CPU, memory, filesystem, disk I/O, network, load, boot time). Runs as non-root `node_exporter`.
- **`windows_exporter` (pinned `0.29.2`, port `9182`, `/metrics`):** Collects Windows VM metrics (CPU, memory with v0.29+ alias support, logical disk, network, uptime). Runs as `NT SERVICE\windows_exporter` with an explicit collector allowlist.
- **LXC containers:** Summarized at Proxmox host level; no individual guest exporter targets are generated.

---

## Prometheus Configuration

Reference template: [`config/prometheus.yml.example`](config/prometheus.yml.example) (uses RFC 5737 placeholders and zero secrets).

- **Managed `file_sd` target files (`sync-targets`):** `linux.json`, `windows.json`, `proxmox-nodes.json` (atomic `0600` writes, `0700` dir, symlink-protected).
- **Externally managed target file:** `pve_hosts.json`.
- **Canonical label:** `host_id` across all jobs, alert rules, and dashboards.
- **Validation:** `PYTHONPATH=src python3 -m proxmox_mon.cli prometheus-readiness --prometheus-config config/prometheus.yml.example` and `promtool check config` / `promtool check rules` (run automatically via Docker inside `scripts/validate_all.sh`).

---

## Grafana Dashboards

Four core dashboard JSON files currently exist under `grafana/dashboards/` (all validated offline via `proxmox-mon validate-dashboards`; **not deployed to production**):

| Dashboard | File | Panels | Variables | Status |
| --- | --- | ---: | --- | --- |
| Proxmox Infrastructure Overview | `proxmox-infrastructure-overview.json` | 10 | `host_id`, `node_name`, `environment` | Implemented (offline) |
| Proxmox Node Overview | `proxmox-node-overview.json` | 6 | `host_id`, `node_name` | Implemented (offline) |
| Proxmox Linux VMs | `proxmox-linux-vms.json` | 8 | `host_id`, `vm_name`, `guest_id`, `environment` | Implemented (offline) |
| Proxmox Windows VMs | `proxmox-windows-vms.json` | 7 | `host_id`, `vm_name`, `guest_id`, `environment` | Implemented (offline) |
| Prometheus Monitoring | *(planned — Stage 7C)* | — | — | `PLANNED` |
| Exporter Health | *(planned — Stage 7C)* | — | — | `PLANNED` |

- Provisioning keeps `disableDeletion: true` and protects dashboard UID `10347`.
- Datasource UID (`prometheus-main` placeholder) **must** be mapped to the real production datasource UID during approved integration — never create a duplicate datasource.

---

## Prometheus Alert Rules

Ten alert rules are currently implemented under `prometheus/rules/` and validated via `promtool check rules`:

| File | Implemented Alert | Severity | Condition |
| --- | --- | --- | --- |
| `linux-alerts.yml` | `LinuxInstanceDown` | `warning` | `up{job="proxmox-linux"} == 0` for `5m` |
| `linux-alerts.yml` | `LinuxHighCPUUsage` | `warning` | CPU > `85%` for `10m` |
| `linux-alerts.yml` | `LinuxHighMemoryUsage` | `warning` | Memory > `90%` for `10m` |
| `linux-alerts.yml` | `LinuxLowFilesystemSpace` | `warning` | Available FS < `15%` for `10m` |
| `windows-alerts.yml` | `WindowsInstanceDown` | `warning` | `up{job="proxmox-windows"} == 0` for `5m` |
| `windows-alerts.yml` | `WindowsHighCPUUsage` | `warning` | CPU > `85%` for `10m` |
| `windows-alerts.yml` | `WindowsHighMemoryUsage` | `warning` | Memory > `90%` for `10m` *(confirm v0.29+ aliases)* |
| `windows-alerts.yml` | `WindowsLowDiskSpace` | `warning` | Free disk < `15%` for `10m` |
| `proxmox-alerts.yml` | `ProxmoxNodeExporterDown` | `critical` | `up{job="proxmox-nodes"} == 0` for `5m` |
| `proxmox-alerts.yml` | `ProxmoxMonitoringTargetDown` | `critical` | `up{job="proxmox-pve"} == 0` for `2m` |

**Planned (not yet implemented — Stage 7C):** `ProxmoxStorageHighUsage`, `PrometheusTargetMissing`, `PrometheusScrapeFailure`, `PrometheusScrapeDurationHigh`.

---

## Deployment Guide

- **A. Offline development:** Follow [Local Installation and Development Setup](#local-installation-and-development-setup). No network or infrastructure access is needed.
- **B. Staging deployment (requires separate approval):** Uses isolated `staging/` Docker Compose configuration with `mock-exporters` and `staging/scripts/check_staging_safety.py`. Never connect staging targets to production.
- **C. Existing monitoring integration (NOT deployed):** Intended target is `192.168.10.23` (Grafana/Prometheus) and `192.168.10.6` (Proxmox testing server) — **both unverified**. Requires completed Stage 4B prerequisites, backup, approved change window, and rollback plan before any live action.

---

## Network and Firewall Requirements

All flows below are **proposed planning references** (`NOT VERIFIED` live):

| Source | Destination | Port | Purpose |
| --- | --- | ---: | --- |
| Prometheus | `pve-exporter` | `9221` | Proxmox API metrics |
| Prometheus | `node_exporter` | `9100` | Linux & Proxmox host OS metrics |
| Prometheus | `windows_exporter` | `9182` | Windows VM metrics |
| Prometheus | Prometheus | `9090` | Self-monitoring |
| Administrator | Grafana | `3000` | Dashboard access |
| Monitoring host (`192.168.10.23`*) | Proxmox API | `8006` | Read-only API access |

*\*Unverified historical reference. Restrict all exporter and API ports strictly to approved source IPs; never expose exporters publicly or store secrets in Git.*

---

## Security Best Practices

- **Read-only Proxmox access:** `ProxmoxClient` enforces `GET`-only requests, `allow_redirects=False`, default TLS verification, bounded retries (never retrying `401`/`403`), and strict endpoint/node validation.
- **Secret redaction:** `SecretRedactingFilter` scrubs tokens, passwords, and `PVEAPIToken` headers across JSON logs, text logs, and reports.
- **File safety:** Atomic writes (`0600`), private backup dirs (`0700`), `fcntl.flock` registry locking, and symlink rejection (`ensure_not_symlink`).
- **Staging safety:** `staging/scripts/check_staging_safety.py` enforces authoritative `FORBIDDEN_PRODUCTION_IPS` using exact `ipaddress` matching.
- **Automated scanning:** `scripts/secret_scan.py`, Bandit (`-ll`), and `pip-audit`. (`gitleaks` is recommended locally when installed.)

---

## Testing and Validation

```bash
# Full offline validation suite
bash scripts/validate_all.sh

# Individual test & security checks
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m unittest discover -s staging/tests -v
python3 scripts/secret_scan.py
git diff --check
```

**Latest Verified Offline Audit Results (on `1399be8` / `feature/stage-6-prometheus-integration`):**

| Check | Status | Result |
| --- | --- | --- |
| `scripts/validate_all.sh` | **PASS** | All 8 offline stages completed |
| Main test suite (`tests/`) | **PASS** | 201 tests OK |
| Staging test suite (`staging/tests/`) | **PASS** | 7 tests OK |
| `scripts/secret_scan.py` | **PASS** | 158 files scanned, 0 findings |
| `promtool` (via Docker) | **PASS** | All rule files & staging `prometheus.yml` valid |
| Bandit (`-r src/proxmox_mon -ll`) | **PASS** | 0 High, 0 Medium (2 pre-existing Low outside `-ll`) |
| `pip-audit -r requirements.txt` | **PASS** | 0 known vulnerabilities |
| Gitleaks | **NOT RUN** | Binary not installed in local environment |
| `git diff --check` | **PASS** | Clean |

---

## Troubleshooting Guide

- **Git — wrong branch or uncommitted changes:** Run `git status -sb` and `git branch -a`. Never run `git reset --hard` or `git clean -fd` without backing up local work.
- **Python — `ModuleNotFoundError` / CLI not found:** Activate `.venv`, reinstall with `pip install -r requirements.txt`, or prepend `PYTHONPATH=src`.
- **Proxmox — TLS / `401` / `403` / redirect:** Verify CA bundle path (absolute, non-symlink, regular file), confirm `monitoring@pve` token expiry & read-only roles, and inspect `proxmox-mon api-pilot-preflight`.
- **Exporters — connection refused / missing metrics:** Confirm exporter service state, listening port (`9100`/`9182`/`9221`), firewall ACLs, and validate raw output with `metric_compatibility.py`.
- **Prometheus — target `DOWN` / invalid YAML:** Run `proxmox-mon prometheus-readiness` and `promtool check config` before reloading during an approved window.
- **Grafana — no data / import error:** Confirm real Prometheus datasource UID matches dashboard references and verify `proxmox-mon validate-dashboards`.

---

## Backup and Rollback

- **Local config files:** `proxmox-mon backup --file config/hosts.yaml` creates `0600` timestamped backups in `backups/`; restore with `proxmox-mon rollback --target config/hosts.yaml`.
- **Prometheus targets:** `sync-targets` backs up managed JSON files before updating; restore from `backups/` and reload only during an approved change window.
- **Grafana dashboards:** Protected UID `10347` is never overwritten; managed dashboards are backed up prior to updates.
- **Exporters:** `proxmox-mon rollback-exporter` emits a validated rollback plan (plan-only).
- **Stage 4B live pilot:** Stop the probe and unset ephemeral token environment variables (zero Proxmox mutations occur).

---

## Project Roadmap and Pending Work

1. **Completed & merged:** Stages 0, 1 (1A–1F), 2, 3, 4A, 5, and 6 (PRs #1–#8).
2. **Next offline milestone:** Stage 7C — Prometheus Monitoring & Exporter Health dashboards, expanded alert rules, and isolated integration pack.
3. **Blocked:** Stage 4B — awaiting administrator confirmation of 6 prerequisites.
4. **Future (requires separate approval):** Read-only discovery on `192.168.10.6`, exporter staging validation, existing monitoring integration (`192.168.10.23`), incremental production rollout, live alert verification, and operational handover.

---

## Contribution Guide

1. Fork or clone the repository and branch from `origin/master` (`feature/<name>`).
2. Keep changes minimal, secure, offline-testable, and free of real IPs or credentials (use RFC 5737 documentation IPs).
3. Add unit tests under `tests/` and run `bash scripts/validate_all.sh` plus `git diff --check`.
4. Open a pull request against `master`; wait for CI checks (`CI and Security Validation`) and review approval before merging.

---

## Documentation References

- [Project Status & Completion Report](docs/project-status.md)
- [Installation Guide](docs/installation-guide.md)
- [Deployment Guide](docs/deployment-guide.md)
- [Troubleshooting Guide](docs/troubleshooting-guide.md)
- [Security Guide](docs/security-guide.md)
- [Rollback Guide](docs/rollback-guide.md)
- [Project Roadmap](docs/project-roadmap.md)
- [Stage 1 Final Review](docs/stage-1-final-review.md)
- [Stage 2 Unified Readiness CLI](docs/stage-2-unified-readiness.md)
- [Stage 3 Inventory Audit](docs/stage-3-inventory-audit.md)
- [Stage 4A API Pilot Preparation](docs/stage-4a-api-pilot-preparation.md)
- [Stage 4B Readiness Audit (`BLOCKED`)](docs/stage-4b-readiness-audit.md)
- [Stage 4B Administrator Prerequisites](docs/stage-4b-admin-prerequisites.md)
- [Stage 5 Exporter Coverage](docs/stage-5-exporter-coverage.md)
- [Stage 6 Prometheus Integration](docs/stage-6-prometheus-integration.md)
- [Metric Compatibility Matrix](docs/metric-compatibility-matrix.md)
- [Architecture](docs/architecture.md) · [Security Design](docs/security-design.md) · [Staged Rollout Plan](docs/staged-rollout-plan.md) · [Local Staging Guide](staging/README.md)

---

## License and Ownership

No `LICENSE` file is currently present in this repository. Licensing terms and distribution permissions require confirmation by the repository owner.

---

## Disclaimer and Authorization Requirements

This repository provides **offline readiness, planning, and validation tooling**. No part of this repository authorizes connecting to live Proxmox servers, accessing credentials, installing exporters, modifying firewall rules, or changing production Prometheus/Grafana services without **explicit operator approval, verified prerequisites, backups, and a rollback plan**.
