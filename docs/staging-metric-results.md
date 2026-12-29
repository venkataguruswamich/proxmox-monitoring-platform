# Staging Metric Results (Milestone 7)

All metrics served by `staging/mock_exporters/server.py` are **MOCKED METRIC SOURCE** — they do **not** prove live compatibility with real Windows Exporter or `pve-exporter` binaries.

| Metric Family | Example Labels | Expected Exporter | Version Assumption | Source Type | Status |
| --- | --- | --- | --- | --- | --- |
| `node_cpu_seconds_total`, `node_memory_*`, `node_filesystem_*`, `node_disk_*`, `node_network_*`, `node_boot_time_seconds` | `mode`, `mountpoint`, `device` | `node_exporter` | `1.10.2` | **MOCKED METRIC SOURCE** | **LIVE COMPATIBILITY NOT VERIFIED** |
| `windows_cpu_time_total`, `windows_cs_physical_memory_bytes`, `windows_os_physical_memory_free_bytes`, `windows_logical_disk_*`, `windows_net_*`, `windows_system_system_up_time` | `mode`, `volume`, `nic` | `windows_exporter` | `0.29.x` | **MOCKED METRIC SOURCE** | **LIVE COMPATIBILITY NOT VERIFIED** |
| `pve_up`, `pve_cpu_usage_ratio`, `pve_memory_*`, `pve_disk_*` | `id`, `host_id="staging-pve-1"` | `pve-exporter` | Verify deployed image | **MOCKED METRIC SOURCE** | **LIVE COMPATIBILITY NOT VERIFIED** |
