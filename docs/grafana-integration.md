# Grafana Integration Guide (Milestone 4)

> **Important:** Milestone 4 has been developed and tested locally using **mocked Grafana APIs only**. No production Grafana server or existing dashboards (including UID `10347`) have been accessed or modified.

## 1. Architecture
- `grafana_client.py` — Dedicated Grafana HTTP API client (separate from the strictly GET-only `ProxmoxClient`). Supports health, version, search, get, create, update, and explicitly-authorized delete. Always uses `allow_redirects=False` and TLS verification by default.
- `dashboard_models.py` — Schema validation, secret-key scan, Prometheus datasource UID verification, and volatile-field-stripped canonical hashing.
- `dashboard_generator.py` — Deterministic Grafana JSON generator (`schemaVersion: 39`).
- `dashboard_registry.py` — Lock-safe (`fcntl.flock`), atomic (`0600`) ownership registry preventing overwrites of manually managed dashboards.
- `dashboard_sync.py` — Idempotent comparison/sync engine with dry-run, ownership conflict detection, and no automatic deletion.

## 2. Generated Dashboards
| UID | Title | Variables |
| --- | --- | --- |
| `proxmox-infrastructure-overview` | Proxmox Infrastructure Overview | `host_id`, `node_name`, `environment` |
| `proxmox-node-overview` | Proxmox Node Overview | `host_id`, `node_name` |
| `proxmox-linux-vms` | Proxmox Linux VMs | `host_id`, `vm_name`, `guest_id`, `environment` |
| `proxmox-windows-vms` | Proxmox Windows VMs | `host_id`, `vm_name`, `guest_id`, `environment` |
| `pve-vm-<sha256[:16]>` | Individual QEMU VM (optional) | None (scoped directly by `host_id` & `guest_id`) |

## 3. LXC & Individual VM Policy
- LXC containers appear only in aggregate counts on the infrastructure overview. Individual dashboards are **never** generated for LXCs.
- Individual QEMU VM dashboards reuse `vm_dashboard_uid(host_id, vmid)`, so VM renames or IP changes never create duplicates. Stopped VMs keep dashboards with explicit unavailable/stale descriptions.
- `max_individual_vms` (default `100`) prevents unbounded dashboard proliferation.

## 4. Datasource Mapping & Metric Compatibility
- Configure `--datasource-uid` to match your existing Prometheus datasource UID (default example: `prometheus-main`).
- Do **not** create duplicate Prometheus datasources.
- **Version-dependent metrics requiring live validation:**
  - `windows_exporter`: `windows_os_physical_memory_free_bytes`, `windows_cs_physical_memory_bytes` (`v0.29+` introduces `windows_memory_*` aliases), and `windows_system_system_up_time`.
  - `pve-exporter`: `pve_up`, `pve_disk_usage_bytes`, `pve_disk_size_bytes` (storage panels only — never treat LXC `pve_disk_usage_bytes` as guest filesystem usage).

## 5. Grafana API Token Permissions
Use a dedicated Grafana Service Account token stored only in `GRAFANA_API_TOKEN` (`.env`, mode `0600`) with minimal permissions to read/write dashboards in the target folder only.

## 6. CLI Workflow
```bash
# Generate and preview locally (no network calls)
PYTHONPATH=src python3 -m proxmox_mon.cli --dry-run sync-dashboards --output-dir grafana

# Generate with optional per-QEMU VM dashboards from a local inventory report fixture
PYTHONPATH=src python3 -m proxmox_mon.cli --dry-run sync-dashboards \
  --include-individual-vms --inventory-json reports/inventory.json --output-dir grafana

# Validate generated dashboard JSON files
PYTHONPATH=src python3 -m proxmox_mon.cli validate-dashboards --dir grafana/dashboards --datasource-uid prometheus-main

# List ownership registry
PYTHONPATH=src python3 -m proxmox_mon.cli list-managed-dashboards --registry grafana/registry.json
```
