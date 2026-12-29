# Metric Compatibility Matrix (Updated — Milestone 7.2)

**Evidence Classification:**
- `VERIFIED`: Supported by an authoritative local source or actual exporter output.
- `MOCK-VERIFIED`: Verified only in isolated staging Prometheus against `staging/mock_exporters/server.py` (does **not** prove real exporter compatibility).
- `ASSUMED`: Based on documentation / untested version assumption.
- `NOT VERIFIED`: No reliable evidence available locally.

| Component | Metric | Expected Exporter | Version Assumption | Evidence | Live Status |
| --- | --- | --- | --- | --- | --- |
| Prometheus | `up` (`job="proxmox-pve"`, `proxmox-nodes`, `proxmox-linux`, `proxmox-windows`) | Prometheus | `v3.13.7` | **VERIFIED** (native Prometheus scrape metric) | Verified in staging |
| Proxmox / `pve-exporter` | `pve_up` | `pve-exporter` | Verify deployed image | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Proxmox / `pve-exporter` | `pve_cpu_usage_ratio` | `pve-exporter` | Verify deployed image | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Proxmox / `pve-exporter` | `pve_cpu_usage_limit` | `pve-exporter` | Verify deployed image | **ASSUMED** | **NOT VERIFIED** live |
| Proxmox / `pve-exporter` | `pve_memory_usage_bytes` | `pve-exporter` | Verify deployed image | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Proxmox / `pve-exporter` | `pve_memory_size_bytes` | `pve-exporter` | Verify deployed image | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Proxmox / `pve-exporter` | `pve_disk_usage_bytes` | `pve-exporter` | Verify deployed image | **MOCK-VERIFIED** (storage only; never LXC guest FS) | **NOT VERIFIED** live |
| Proxmox / `pve-exporter` | `pve_disk_size_bytes` | `pve-exporter` | Verify deployed image | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Linux | `node_cpu_seconds_total` | `node_exporter` | `1.10.2` | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Linux | `node_memory_MemAvailable_bytes` | `node_exporter` | `1.10.2` | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Linux | `node_memory_MemTotal_bytes` | `node_exporter` | `1.10.2` | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Linux | `node_filesystem_avail_bytes` | `node_exporter` | `1.10.2` | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Linux | `node_filesystem_size_bytes` | `node_exporter` | `1.10.2` | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Linux | `node_disk_read_bytes_total`, `node_disk_written_bytes_total` | `node_exporter` | `1.10.2` | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Linux | `node_network_receive_bytes_total`, `node_network_transmit_bytes_total` | `node_exporter` | `1.10.2` | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Linux | `node_boot_time_seconds` | `node_exporter` | `1.10.2` | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Linux | `node_load1`, `node_uname_info` | `node_exporter` | `1.10.2` | **ASSUMED** (`node_uname_info` in missing-metric mock only) | **NOT VERIFIED** live |
| Windows | `windows_cpu_time_total` | `windows_exporter` | `0.29.x` | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Windows | `windows_os_physical_memory_free_bytes` | `windows_exporter` | Pre-0.29 / alias on 0.29+ | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Windows | `windows_cs_physical_memory_bytes` | `windows_exporter` | Pre-0.29 / alias on 0.29+ | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Windows | `windows_os_physical_memory_total_bytes` | `windows_exporter` | Version-dependent (`v0.29+` uses `windows_memory_*`) | **ASSUMED** | **NOT VERIFIED** live |
| Windows | `windows_logical_disk_free_bytes`, `windows_logical_disk_size_bytes` | `windows_exporter` | `0.29.x` | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Windows | `windows_net_bytes_received_total`, `windows_net_bytes_sent_total` | `windows_exporter` | `0.29.x` | **MOCK-VERIFIED** | **NOT VERIFIED** live |
| Windows | `windows_system_system_up_time` | `windows_exporter` | `0.29.x` | **MOCK-VERIFIED** | **NOT VERIFIED** live |

## Canonical Host Identity Label
All generated targets (`target_generator.py`), alert rules (`alert_rules.py`, `config/alert_rules.yml.example`), staging fixtures, and Grafana dashboards (`dashboard_generator.py`) consistently use **`host_id`**. Verified zero legacy `pve_host_id` label references in generated dashboards or alert rules.
