# Architecture Document: Enterprise Proxmox Centralized Monitoring Platform

## 1. Purpose and Scope

This platform provides a single, centralized observability stack for **three independent (standalone, non-clustered) Proxmox VE hosts**, their **QEMU virtual machines**, **LXC containers**, and **guest operating systems** (Linux, Kali Linux, Windows, and generic guests).

Production monitoring host:
- **Hostname**: `EXFSERGRAFANL1` (`192.168.10.23`)
- **OS**: Ubuntu 24.04.5
- **Deployment root**: `/opt/monitoring`
- **Existing services**: Grafana 13.4.0 (`:3000`), Prometheus 3.13.7 (`:9090`), custom `pve-exporter-python312:test` (`:9221`)

Target Proxmox VE hosts (standalone, non-clustered):
- `EXFSERVPS1` (`192.168.10.6`, Proxmox VE 9.1.0 — already operational)
- `192.168.10.4` (hostname, version, and API token to verify prior to onboarding)
- `192.168.10.5` (hostname, version, and API token to verify prior to onboarding)

Existing pilot guest:
- `test-vl-linux` (`192.168.10.222`, Node Exporter 1.10.2 on `:9100`)

## 2. High-Level Architecture

```mermaid
flowchart LR
    subgraph PVE["Standalone Proxmox VE Hosts"]
        P1["EXFSERVPS1<br/>192.168.10.6<br/>PVE 9.1.0 (RO Token A)"]
        P2["PVE Host 2<br/>192.168.10.4<br/>(RO Token B - TBD)"]
        P3["PVE Host 3<br/>192.168.10.5<br/>(RO Token C - TBD)"]
    end

    subgraph GUESTS["Guest Operating Systems"]
        L1["Linux / Ubuntu Guests<br/>node_exporter :9100"]
        K1["Kali Linux Guests<br/>node_exporter :9100"]
        W1["Windows Guests<br/>windows_exporter :9182"]
    end

    subgraph MON["Monitoring Host: EXFSERGRAFANL1 (192.168.10.23)"]
        CLI["proxmox-mon CLI<br/>Python Automation"]
        PVE_EXP["prometheus-pve-exporter<br/>:9221 (multi-module profiles)"]
        SD["file_sd JSON Targets<br/>targets/pve_*.json<br/>targets/guests_*.json"]
        PROM["Prometheus 3.13.7<br/>:9090 + Alert Rules"]
        GRAF["Grafana 13.4.0<br/>:3000 (API-managed)"]
    end

    CLI -->|"API discovery (RO)"| PVE
    CLI -->|"Atomic writes + backup"| SD
    CLI -->|"Generate & sync dashboards"| GRAF
    CLI -->|"Validate & reload"| PROM

    PVE_EXP -->|"module=pve_host1..3"| PVE
    PROM -->|"Scrape /pve?module=...&target=..."| PVE_EXP
    PROM -->|"file_sd_configs"| SD
    PROM -->|"Scrape :9100 / :9182<br/>(FW restricted to .23)"| GUESTS
    GRAF -->|"PromQL"| PROM
```

## 3. Core Design Decisions

### 3.1 Multi-Host Standalone Exporter Strategy
Because all three Proxmox servers are standalone (non-clustered), each host has its own independent read-only API user/token (`PVEAuditor` role or equivalent minimal read-only privilege set).

`prometheus-pve-exporter` supports named modules in `pve.yml`:
- `pve_exfservps1` → credentials for `192.168.10.6`
- `pve_<host2_id>` → credentials for `192.168.10.4`
- `pve_<host3_id>` → credentials for `192.168.10.5`

Prometheus scrapes each host through `/pve?target=<host_ip>&module=<module_name>` using a **per-host `file_sd` JSON file** (or a single generated `pve_targets.json` with explicit `module` and `server_id` labels). This ensures:
- Credentials are never shared across hosts.
- Hosts can be onboarded or removed independently.
- Metrics carry non-overlapping labels (`pve_host_id`, `pve_host`, `instance`, `server_role`).

### 3.2 Label Taxonomy

| Label | Scope | Example | Purpose |
| --- | --- | --- | --- |
| `pve_host_id` | All PVE & guest targets | `exfservps1` | Immutable logical host identifier |
| `pve_host` | All PVE & guest targets | `192.168.10.6` | Host IP/address scraped |
| `vmid` | Guest targets | `101` | Proxmox numeric VM/CT ID |
| `vm_name` | Guest targets | `test-vl-linux` | Current Proxmox guest name |
| `guest_type` | Guest targets | `qemu` / `lxc` | Resource type |
| `os_family` | Guest targets | `linux` / `kali` / `windows` / `other` | Drives exporter & dashboard template |
| `exporter` | Guest targets | `node_exporter` / `windows_exporter` | Scrape metric family |
| `source_layer` | Dashboards/queries | `hypervisor` / `guest_os` | Keeps PVE and OS metrics distinct |

### 3.3 Stable Dashboard Identity
Every QEMU VM dashboard derives its Grafana UID deterministically from immutable identity:

```text
UID = "pve-vm-" + sha256(f"{pve_host_id.lower()}:{vmid}")[:16]
```

- Length: 23 chars (well within Grafana's 40-char UID limit, only `[a-z0-9-]`).
- Renaming a VM or changing its IP **never** creates a duplicate dashboard.
- Main overview dashboard uses a dedicated fixed UID: `pve-infra-overview`.
- Existing unmanaged dashboards (explicitly including UID `10347`) are **never** touched or deleted.

### 3.4 Hypervisor vs. Guest OS Separation
- **Main Dashboard (`Proxmox Infrastructure Overview`)**: Exactly the 3 standalone Proxmox hosts (availability, CPU, RAM used/total, uptime, storage utilization/capacity, PVE version, running/stopped QEMU counts, running/stopped LXC counts, LXC inventory summary, monitoring target health). No per-guest panels.
- **Individual QEMU VM Dashboards**: Two clearly separated rows/sections:
  1. **Hypervisor (Proxmox VE)** — VM status, allocated vCPU/RAM, hypervisor-reported memory usage, virtual disk capacity.
  2. **Guest OS (Exporter)** — OS CPU, RAM, filesystem usage, network RX/TX, uptime, exporter health & scrape freshness.
  - Stopped VMs still get dashboards with guest OS panels clearly showing *Unavailable / Stale*. VMs are never auto-started.
- **LXC Containers**: No individual dashboards. Summarized in the main overview only. `pve_disk_usage_bytes` is **not** presented as guest filesystem utilization unless independently verified. No automatic start or periodic `pct mount` operations.

### 3.5 Safe Production Coexistence
- Existing manual scrape jobs in `prometheus.yml` are preserved verbatim.
- Dynamic targets live exclusively in `file_sd` JSON files under `targets/`.
- All writes are atomic (`temp file` + `fsync` + `os.replace`) with timestamped backups.
- Prometheus config changes are validated with `promtool check config` before calling `/-/reload` (no unnecessary restarts).
- Existing `/opt/monitoring/automation/proxmox_monitor.py` will be inspected during the pre-deployment audit on `EXFSERGRAFANL1` and reused/migrated without blind overwrites.
