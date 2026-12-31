# Stage 6 — Offline Prometheus Integration & Scrape Readiness

## 1. Purpose
Stage 6 formalizes the Prometheus scrape configuration design and adds an offline validator (`proxmox-mon prometheus-readiness`) that checks YAML structure, scrape jobs, target formats, duplicates, required labels, exporter assignments, TLS/auth hygiene, optional `file_sd` targets, and metric compatibility fixtures.

**All configurations, ports, jobs, and fixtures are planned/offline specifications — zero production Prometheus changes, live scrapes, or network calls occurred.**

## 2. Planned Scrape Job Design
*(All ports and job definitions are planning values — live production values remain **NOT VERIFIED**.)*

| Job Name | Exporter | Planned Port | Target Source | Interval / Timeout | Required Labels |
| --- | --- | --- | --- | --- | --- |
| `proxmox-pve` | `pve-exporter` | `9221` (`/pve`) | `pve_hosts.json` (externally managed) | `30s` / `10s` | `host_id`, `exporter_module` |
| `proxmox-nodes` | `node_exporter` | `9100` (`/metrics`) | `proxmox-nodes.json` (managed) | `30s` / `10s` | `host_id`, `node_name`, `guest_type=pve_node`, `os_family`, `exporter`, `environment` |
| `proxmox-linux` | `node_exporter` | `9100` (`/metrics`) | `linux.json` (managed) | `30s` / `10s` | `host_id`, `guest_id`, `vm_name`, `guest_type=qemu`, `os_family`, `exporter`, `environment` |
| `proxmox-windows` | `windows_exporter` | `9182` (`/metrics`) | `windows.json` (managed) | `30s` / `10s` | `host_id`, `guest_id`, `vm_name`, `guest_type=qemu`, `os_family=windows`, `exporter`, `environment` |
| `prometheus` | Built-in `/metrics` | `9090` | `localhost:9090` | `30s` / `10s` | `job`, `instance` |
| `grafana` *(optional)* | Built-in `/metrics` | `3000` | Future static/local target | `30s` / `10s` | `job`, `instance` |

## 3. Architecture & Reused Modules
- `src/proxmox_mon/prometheus_readiness.py` — reuses `fs_utils.ensure_not_symlink`, `staging_readiness._check_forbidden_ip` / `_load_forbidden_production_ips`, `target_sync.validate_file_sd_payload`, `metric_compatibility.validate_exporter_metrics`, and `readiness_models.ReadinessFinding`.
- `src/proxmox_mon/cli.py` — adds `proxmox-mon prometheus-readiness`.
- `tests/test_prometheus_readiness.py` — offline unit/CLI tests covering valid configs, invalid YAML, duplicate jobs/targets, missing labels, unsupported exporters, malformed targets, TLS/auth secret redaction, missing fixtures, strict mode, deterministic JSON, and symlinked `--output` rejection.

## 4. CLI Usage
```bash
PYTHONPATH=src python3 -m proxmox_mon.cli prometheus-readiness \
  --prometheus-config config/prometheus.yml.example \
  --format text
```
Optional flags:
- `--targets-dir PATH` — validates local `file_sd` JSON files via `validate_file_sd_payload`.
- `--metric-fixture HOST_ID:EXPORTER=PATH` — repeatable exposition compatibility check.
- `--strict` — exits `1` on any `WARN` (including missing metric fixtures or missing HTTPS `tls_config`).
- `--format {text,json}` — human-readable summary or deterministic JSON.
- `--output PATH` — writes atomically with mode `0600` (rejects symlinks cleanly with exit `2`).

Exit codes: `0` (`PASS` or non-strict `WARN`), `1` (`FAIL`, or `WARN` with `--strict`), `2` (config/YAML/symlink/input error).

## 5. Security Considerations
- Flags `tls_config.insecure_skip_verify: true` as `FAIL`.
- Flags inline `bearer_token` and `basic_auth.password` literals (non-`${ENV_VAR}`) as `FAIL` **without ever echoing raw secret values**.
- Reuses authoritative `FORBIDDEN_PRODUCTION_IPS` from `staging/scripts/check_staging_safety.py`.
- Zero network calls; rejects symlinked config, targets dir, fixture, and output paths.

## 6. Remaining Production Prerequisites (`NOT VERIFIED`)
- Live Prometheus version, `prometheus.yml` layout, TSDB retention, and Alertmanager routing.
- Real production target lists and exporter listening ports.
- All 6 Stage 4B live API pilot prerequisites (`BLOCKED`).
- External legacy script `/opt/monitoring/automation/proxmox_monitor.py` (`Permission denied`).
