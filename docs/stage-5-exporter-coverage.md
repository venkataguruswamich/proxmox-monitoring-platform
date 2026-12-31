# Stage 5 — Offline Exporter Coverage and Monitoring Design

## 1. Purpose
Stage 5 defines the offline exporter coverage matrix and gap-analysis tooling for monitoring standalone Proxmox VE hosts, Ubuntu/Linux VMs, Windows VMs (~58 historical estimated VM count — **NOT VERIFIED**), Prometheus, and Grafana.

**Zero exporters were installed, zero live hosts were contacted, and zero production configs were modified.**

## 2. Exporter Coverage Matrix
*(All versions, ports, scrape jobs, and required metrics below are **planned/expected** offline specifications — **zero** production exporters, listening ports, active scrape jobs, or live metrics are verified.)*

| Category | Recommended Exporter | Default Port | Prometheus Scrape Job | Required Metrics | Required Labels | TLS / Auth Considerations | Installation Requirements | Operational Risks | Validation Method |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Proxmox VE Host (API)** | `pve-exporter` (planning profile `3.4.3`; live version **NOT VERIFIED**) | `9221` (`/pve`) | `proxmox-pve` (`pve_hosts.json`, externally managed) | `pve_up`, `pve_cpu_usage_ratio`, `pve_memory_usage_bytes`, `pve_memory_size_bytes`, `pve_disk_usage_bytes`, `pve_disk_size_bytes` | `host_id` (canonical), `id` | HTTPS to Proxmox `:8006`, `verify_ssl: true`, per-host isolated `monitoring@pve` RO token via env vars | Isolated container/service on monitoring server (`192.168.10.23`, to verify) | Token over-privilege, TLS mismatch, redirect leaks, scrape timeouts | `metric_compatibility.py` + mocked/future approved Stage 4B GET probe |
| **Proxmox VE Host (OS)** | `node_exporter` (pinned `1.10.2`) | `9100` (`/metrics`) | `proxmox-nodes` (`proxmox-nodes.json`, managed) | Same as Linux VM below | `host_id`, `node_name`, `guest_type=pve_node`, `os_family=proxmox_node`, `exporter`, `environment` | Restrict `:9100` via firewall strictly to `192.168.10.23` | Non-root systemd user `node_exporter` (separate approval required) | Firewall misconfiguration, unintended root execution | Offline exposition validation + future live scrape check |
| **Ubuntu / Linux VM** | `node_exporter` (pinned `1.10.2`) | `9100` (`/metrics`) | `proxmox-linux` (`linux.json`, managed) | `node_cpu_seconds_total`, `node_memory_MemAvailable_bytes`, `node_memory_MemTotal_bytes`, `node_filesystem_avail_bytes`, `node_filesystem_size_bytes`, `node_disk_read_bytes_total`, `node_disk_written_bytes_total`, `node_network_receive_bytes_total`, `node_network_transmit_bytes_total`, `node_boot_time_seconds` | `host_id`, `guest_id`, `vm_name`, `guest_type=qemu`, `os_family`, `exporter`, `environment` (`mode` on CPU; `fstype` & `mountpoint` on FS) | Firewall restricted strictly to monitoring server; no public exposure | Non-root systemd unit `node_exporter.service`, SHA-256 checksum verification | Custom/unmanaged existing exporters, missing QEMU Guest Agent IP | `exporter_planner.py` + `metric_compatibility.py` |
| **Windows VM** | `windows_exporter` (pinned `0.29.2`) | `9182` (`/metrics`) | `proxmox-windows` (`windows.json`, managed) | `windows_cpu_time_total`, `windows_os_physical_memory_free_bytes` (alias `windows_memory_available_bytes`), `windows_cs_physical_memory_bytes` (alias `windows_memory_physical_total_bytes`), `windows_logical_disk_free_bytes`, `windows_logical_disk_size_bytes`, `windows_net_bytes_received_total`, `windows_net_bytes_sent_total`, `windows_system_system_up_time` | `host_id`, `guest_id`, `vm_name`, `guest_type=qemu`, `os_family=windows`, `exporter`, `environment` (`mode` on CPU; `volume` on disk) | Do **not** disable Windows Defender or Firewall; allow `:9182` only from monitoring server | Service account `NT SERVICE\windows_exporter`, explicit collector allowlist | v0.29+ memory metric alias drift, antivirus/firewall interference | `exporter_planner.py` + `metric_compatibility.py` |
| **Prometheus** | Built-in `/metrics` (target `v3.13.7` expected; **NOT VERIFIED**) | `9090` | `prometheus` (`localhost:9090`) | `up`, scrape duration/health metrics | `job`, `instance` | Localhost-bound / internal LAN only | Existing Prometheus server (`EXFSERGRAFANL1`, to verify) | TSDB retention exhaustion, unvalidated rule/config reloads | `promtool check config` & `promtool check rules` |
| **Grafana** | Built-in `/metrics` (target `v13.4.0` expected; **NOT VERIFIED**) | `3000` | Optional future scrape job (not configured yet) | Native Grafana health/HTTP metrics | `job`, `instance` | Service Account token via env var; protected dashboard UID `10347` | Existing Grafana server (`EXFSERGRAFANL1`, to verify) | Duplicate Prometheus datasource creation, overwriting unmanaged dashboards | `proxmox-mon validate-dashboards` + ownership registry |

*Note:* LXC containers are summarized at host level only and do not receive individual guest exporters.

## 3. Offline Coverage & Gap Analysis Tooling
New modules:
- `src/proxmox_mon/exporter_coverage.py` — reuses `exporter_profiles.default_exporter_profiles()`, `exporter_registry.load_exporter_registry()`, `unified_readiness.load_discovery_fixtures_json()`, `metric_compatibility.validate_exporter_metrics()`, `target_generator.generate_targets()`, and `fs_utils.ensure_not_symlink()`.
- `src/proxmox_mon/cli.py` — adds `proxmox-mon exporter-coverage`.
- `tests/test_exporter_coverage.py` — 4 offline unit/CLI tests verifying zero network calls, deterministic JSON, duplicate target & missing metric failure detection, incomplete-input `WARN` / `--strict` behavior, malformed JSON handling, and symlink rejection.

### CLI Usage
```bash
PYTHONPATH=src python3 -m proxmox_mon.cli exporter-coverage \
  --inventory-json inventory/inventory.example.json \
  --exporters-registry exporters/registry.example.json \
  --format text
```
Exit codes: `0` (`PASS` or non-strict `WARN`), `1` (`FAIL`, or `WARN` with `--strict`), `2` (input/config/symlink error).

## 4. Remaining Unknowns (`NOT VERIFIED`)
- Exact list, hostnames, IPs, OS versions, and architectures of the historically estimated ~58 Windows and Ubuntu VMs.
- Whether any exporters are currently installed on production hosts/VMs.
- Live `pve-exporter` image version and Prometheus/Grafana versions.
- External legacy script `/opt/monitoring/automation/proxmox_monitor.py` (`Permission denied`).
- Stage 4B live API pilot prerequisites (all 6 remain `NOT VERIFIED` / `BLOCKED`).
