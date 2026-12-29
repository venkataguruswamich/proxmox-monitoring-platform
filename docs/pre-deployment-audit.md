# Pre-Deployment Audit (Milestone 6)

**Scope:** Local, offline audit of Milestones 1–5 (commit `b530e25` + Milestone 6 integration tests).  
**Production status:** **NOT DEPLOYED / NOT VERIFIED against live systems.**

## 1. Status Legend
- **Implemented & tested locally (mocked):** Code exists and passes offline `unittest` suite.
- **Requires real-environment verification:** Cannot be confirmed without approved access to target infrastructure.
- **Not implemented:** Intentionally deferred; requires separate milestone & approval.

## 2. Module-by-Module Architecture Audit

| Module | Milestone | Local Status | Cross-Module Findings |
| --- | --- | --- | --- |
| `models.py`, `uid.py`, `validators.py` | M1 / M2.1 | Implemented & tested | Clean shared RFC-1123, port, node, endpoint, and UID logic. |
| `config.py`, `host_registry.py` | M1 / M2 / M2.1 | Implemented & tested | `yaml.safe_load`, `fcntl.flock`, atomic writes, `0600` files, `0700` backups. Inline YAML comments are not preserved on rewrite (`yaml.safe_dump`). |
| `proxmox_client.py` | M2 / M2.1 / M3 | Implemented & tested (mocked) | Strictly `GET`-only, `allow_redirects=False`, per-host token, default TLS verify, QEMU Guest Agent IP discovery. `expected_version` field is parsed but not yet compared against live `pve_version`. |
| `reports.py` | M2 / M2.1 | Implemented & tested | Deterministic JSON & formula-safe CSV (`0600`). |
| `profile_manager.py`, `target_generator.py`, `target_sync.py` | M3 / M6.1 | Implemented & tested (mocked) | Manages `linux.json`, `windows.json`, `proxmox-nodes.json`. **Resolved (M6.1):** `config/prometheus.yml.example` now aligns with those exact 3 files and explicitly marks `pve_hosts.json` as externally managed (Stage 0). |
| `alert_rules.py` | M3 | Implemented & tested (YAML schema) | `promtool check rules` **NOT VERIFIED** (`promtool` not installed locally). |
| `grafana_client.py`, `dashboard_models.py`, `dashboard_registry.py`, `dashboard_sync.py`, `dashboard_generator.py` | M4 / M6.1 | Implemented & tested (mocked) | **Resolved (M6.1):** `--include-individual-vms` now requires and loads `--inventory-json <local_report.json>`. Canonical Prometheus label standardized to **`host_id`** across targets, alert rules, and dashboards. |
| `exporter_*.py`, `artifact_integrity.py` | M5 / M6.1 | Implemented & tested (mocked) | **Resolved foundation (M6.1):** `artifact_integrity.py` implements local SHA-256 verification against trusted digests. Real remote execution (SSH/WinRM/Ansible) and trusted checksum provenance remain **Not implemented** by design. |

## 2.1 Legacy Script Audit (`/opt/monitoring/automation/proxmox_monitor.py`)
- **Status:** **NOT VERIFIED** — no local copy exists in this repository. A reviewed copy must be supplied by the operator before Stage 0 migration. Never retrieved from production automatically.

## 2.2 Local Security & Validation Tools
- `promtool`: **NOT VERIFIED** (not installed locally). Future command: `promtool check config config/prometheus.yml.example && promtool check rules prometheus/rules/*.yml`
- `pip-audit`: **NOT VERIFIED** (not installed locally). Future command: `pip-audit`
- `bandit`: **NOT VERIFIED** (not installed locally). Future command: `bandit -r src/proxmox_mon`

## 3. Exporter Artifact Verification Design (For Future Real Execution)
Before any future installer may execute on a real host:
1. Pin exact official release URL and semantic version in profile config.
2. Require a trusted SHA256 checksum (verified out-of-band or signed release manifest).
3. Download to an isolated staging directory (`0700`), verify SHA256 **before** extraction or execution, and abort immediately on mismatch.
4. Keep separate workflows for:
   - **Proxmox API exporter (`pve_exporter :9221`)** — external container/service scraping Proxmox HTTPS API with RO token.
   - **Proxmox host Node Exporter (`:9100`)** — host OS metrics on standalone Proxmox nodes.
   - **Linux guest Node Exporter (`:9100`)** — non-root systemd unit inside Linux/Kali VMs.
   - **Windows Exporter (`:9182`)** — Windows service with explicit collector allowlist; Defender/Firewall untouched.

## 4. Production Deployment Readiness
**Verdict: NOT READY for direct production rollout.** Proceed only via Stage 0 → Stage 1 (see [staged-rollout-plan.md](staged-rollout-plan.md)) after closing the 3 integration items above and inspecting existing `/opt/monitoring/automation/proxmox_monitor.py`.
