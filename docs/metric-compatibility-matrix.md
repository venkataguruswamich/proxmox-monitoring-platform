# Metric Compatibility Matrix

> **All metrics below are `NOT VERIFIED` against live production exporters.** Local validation verified YAML/JSON syntax and PromQL structure only.

| Component | Metric | Expected Exporter | Version Assumption | Used In | Status |
| --- | --- | --- | --- | --- | --- |
| Proxmox | `up{job="proxmox-pve"}` | Prometheus / `pve-exporter` | Any | Overview, Node, `proxmox-alerts.yml` | **NOT VERIFIED** |
| Proxmox | `pve_up` | `pve-exporter` | Verify deployed image | Overview, Individual VM | **NOT VERIFIED** |
| Proxmox | `pve_cpu_usage_ratio` | `pve-exporter` | Verify deployed image | Overview | **NOT VERIFIED** |
| Proxmox | `pve_memory_usage_bytes` | `pve-exporter` | Verify deployed image | Overview, Individual VM | **NOT VERIFIED** |
| Proxmox | `pve_memory_size_bytes` | `pve-exporter` | Verify deployed image | Overview | **NOT VERIFIED** |
| Proxmox | `pve_disk_usage_bytes` | `pve-exporter` | Verify deployed image | Overview storage only (not LXC guest FS) | **NOT VERIFIED** |
| Proxmox | `pve_disk_size_bytes` | `pve-exporter` | Verify deployed image | Overview storage, Individual VM capacity | **NOT VERIFIED** |
| Proxmox Node | `up{job="proxmox-nodes"}` | Prometheus / `node_exporter` | Any | Overview, Node, `proxmox-alerts.yml` | **NOT VERIFIED** |
| Linux | `up{job="proxmox-linux"}` | Prometheus / `node_exporter` | Any | Overview, Linux VMs, `linux-alerts.yml` | **NOT VERIFIED** |
| Linux | `node_cpu_seconds_total` | `node_exporter` | `1.10.2` (pilot) | Node, Linux VMs, Individual VM, `linux-alerts.yml` | **NOT VERIFIED** |
| Linux | `node_memory_MemAvailable_bytes` | `node_exporter` | `1.10.2` | Node, Linux VMs, Individual VM, `linux-alerts.yml` | **NOT VERIFIED** |
| Linux | `node_memory_MemTotal_bytes` | `node_exporter` | `1.10.2` | Node, Linux VMs, Individual VM, `linux-alerts.yml` | **NOT VERIFIED** |
| Linux | `node_filesystem_avail_bytes` | `node_exporter` | `1.10.2` | Node, Linux VMs, `linux-alerts.yml` | **NOT VERIFIED** |
| Linux | `node_filesystem_size_bytes` | `node_exporter` | `1.10.2` | Node, Linux VMs, `linux-alerts.yml` | **NOT VERIFIED** |
| Linux | `node_disk_read_bytes_total` | `node_exporter` | `1.10.2` | Linux VMs | **NOT VERIFIED** |
| Linux | `node_disk_written_bytes_total` | `node_exporter` | `1.10.2` | Linux VMs | **NOT VERIFIED** |
| Linux | `node_network_receive_bytes_total` | `node_exporter` | `1.10.2` | Node, Linux VMs | **NOT VERIFIED** |
| Linux | `node_network_transmit_bytes_total` | `node_exporter` | `1.10.2` | Linux VMs | **NOT VERIFIED** |
| Linux | `node_boot_time_seconds` | `node_exporter` | `1.10.2` | Linux VMs | **NOT VERIFIED** |
| Windows | `up{job="proxmox-windows"}` | Prometheus / `windows_exporter` | Any | Overview, Windows VMs, `windows-alerts.yml` | **NOT VERIFIED** |
| Windows | `windows_cpu_time_total` | `windows_exporter` | `0.29.x` | Windows VMs, Individual VM, `windows-alerts.yml` | **NOT VERIFIED** |
| Windows | `windows_os_physical_memory_free_bytes` | `windows_exporter` | Pre-0.29 / alias on 0.29+ | Windows VMs, Individual VM, `windows-alerts.yml` | **NOT VERIFIED** |
| Windows | `windows_cs_physical_memory_bytes` | `windows_exporter` | Pre-0.29 / alias on 0.29+ | Windows VMs, Individual VM, `windows-alerts.yml` | **NOT VERIFIED** |
| Windows | `windows_logical_disk_free_bytes` | `windows_exporter` | `0.29.x` | Windows VMs, `windows-alerts.yml` | **NOT VERIFIED** |
| Windows | `windows_logical_disk_size_bytes` | `windows_exporter` | `0.29.x` | Windows VMs, `windows-alerts.yml` | **NOT VERIFIED** |
| Windows | `windows_net_bytes_received_total` | `windows_exporter` | `0.29.x` | Windows VMs | **NOT VERIFIED** |
| Windows | `windows_net_bytes_sent_total` | `windows_exporter` | `0.29.x` | Windows VMs | **NOT VERIFIED** |
| Windows | `windows_system_system_up_time` | `windows_exporter` | `0.29.x` | Windows VMs | **NOT VERIFIED** |

## Label Alignment Note (Resolved in Milestone 6.1)
- Canonical host label across `target_generator.py`, `config/alert_rules.yml.example`, `prometheus/rules/*.yml`, and `dashboard_generator.py` is **`host_id`**.
- Live `pve-exporter` relabeling on production must ensure `host_id` is attached consistently (still **NOT VERIFIED** against live `EXFSERVPS1`).
