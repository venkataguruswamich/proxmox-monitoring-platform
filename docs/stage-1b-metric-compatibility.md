# Stage 1B — Offline Exporter Metric Compatibility

> **Superseded (2026-12-31):** canonical Windows memory names are now `windows_memory_available_bytes` and `windows_memory_physical_total_bytes`, and `host_id` is required only on scraped series, not raw pve-exporter output. See [metric-compatibility-matrix.md](metric-compatibility-matrix.md) and [CHANGELOG.md](CHANGELOG.md).

## Purpose
Stage 1B adds an offline, deterministic Prometheus text exposition parser and exporter metric compatibility validator in `src/proxmox_mon/metric_compatibility.py`. It reuses `MetricCompatibilityResult` from `src/proxmox_mon/readiness_models.py` without modifying existing models.

## Supported Exporter Families and Versions
Aligned with `docs/metric-compatibility-matrix.md`:

| Exporter | Supported Version Family | Required Metrics | Required Labels | Optional Metrics (`WARN` if missing) |
| --- | --- | --- | --- | --- |
| `node_exporter` | `1.10.x` (e.g., `1.10.2`) | `node_cpu_seconds_total`, `node_memory_MemAvailable_bytes`, `node_memory_MemTotal_bytes`, `node_filesystem_avail_bytes`, `node_filesystem_size_bytes`, `node_disk_read_bytes_total`, `node_disk_written_bytes_total`, `node_network_receive_bytes_total`, `node_network_transmit_bytes_total`, `node_boot_time_seconds` | `mode` (CPU), `fstype` & `mountpoint` (filesystem) | `node_load1`, `node_uname_info` |
| `windows_exporter` | `0.29.x` | `windows_cpu_time_total`, `windows_os_physical_memory_free_bytes`, `windows_cs_physical_memory_bytes`, `windows_logical_disk_free_bytes`, `windows_logical_disk_size_bytes`, `windows_net_bytes_received_total`, `windows_net_bytes_sent_total`, `windows_system_system_up_time` | `mode` (CPU), `volume` (logical disk) | None |
| `pve-exporter` | Unpinned (verify live image) | `pve_up`, `pve_cpu_usage_ratio`, `pve_memory_usage_bytes`, `pve_memory_size_bytes`, `pve_disk_usage_bytes`, `pve_disk_size_bytes` | `host_id` on all samples | `pve_cpu_usage_limit` |

## Windows Memory Alias Handling
- Canonical names: `windows_os_physical_memory_free_bytes` and `windows_cs_physical_memory_bytes`.
- Explicitly allowed documented v0.29+ aliases (emits `supported_alias_used` `WARN`):
  - `windows_memory_available_bytes` → `windows_os_physical_memory_free_bytes`
  - `windows_memory_physical_total_bytes` → `windows_cs_physical_memory_bytes`
- Any other `windows_memory_*` or `windows_os_physical_memory_*` metric (e.g., `windows_os_physical_memory_total_bytes`) is flagged as `unsupported_alias` (`WARN`) and is **never** silently accepted as a substitute for a missing canonical metric.

## Proxmox `host_id` Requirements
All `pve_*` metrics must include a non-empty `host_id` label. When `expected_host_id` is supplied to `validate_exporter_metrics(...)`, any sample carrying a different `host_id` fails with `invalid_host_id`.

## Compatibility Status Meanings
- `PASS`: Metric is present with all required labels (and matching `host_id` where checked).
- `WARN`: Non-blocking caveat (optional metric missing, duplicate sample, documented alias used, unsupported alias seen, malformed `# HELP`/`# TYPE` metadata).
- `FAIL`: Blocking compatibility defect (empty input, missing required metric, missing required label, `host_id` mismatch, malformed sample/label syntax, unknown exporter, unsupported version family).

`compatible=True` only when there are zero `FAIL` results and zero `FAIL` issues.

## Synthetic Test Methodology
`tests/test_metric_compatibility.py` validates parsing and exporter rules exclusively against synthetic Prometheus exposition fixtures. No real exporters, Proxmox hosts, or network endpoints are contacted.

## Known Limitations
- **Offline validation does not prove live exporter health:** Passing synthetic exposition fixtures confirms parser behavior and rule alignment only. Live metric names, label cardinality, scrape timeouts, and exporter versions on `EXFSERVPS1`, Linux/Kali VMs, and Windows VMs remain `NOT VERIFIED` until real captured samples are inspected in an approved Stage 1/2 window.
- OpenMetrics EOF markers (`# EOF`) and exemplar comments are not parsed as samples.
- No CLI subcommand is wired yet.
