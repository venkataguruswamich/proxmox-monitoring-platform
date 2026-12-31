# Exporter Installation Automation, Validation & Rollback (Milestone 5)

> **Important:** Milestone 5 provides **planning, validation, rollback planning, and mocked local execution only**. It does **not** install, upgrade, restart, or modify exporters on real hosts, and does not execute SSH, WinRM, Ansible, or PowerShell remoting.

## 1. Architecture
- `exporter_models.py` — Immutable dataclasses for profiles, targets, plans, execution results, validation results, registry records, and rollback plans.
- `exporter_profiles.py` — Pinned, least-privilege profiles for Linux (`node_exporter`), Windows (`windows_exporter`), and Proxmox API planning (`pve_exporter`).
- `exporter_planner.py` — Deterministic, idempotent planner distinguishing `install`, `noop`, `upgrade`, `unsupported_os`, `unsupported_arch`, `config_conflict`, `service_unhealthy`, `validation_failed`, and `plan_only`.
- `exporter_executor.py` — Abstract `ExporterExecutor` interface and `MockExporterExecutor` (dry-run by default; requires `approved=True` for simulated apply).
- `exporter_validator.py` — Plan JSON schema validator and mocked health/service/metrics validator.
- `exporter_registry.py` — Lock-safe (`fcntl.flock`), atomic (`0600`), `0700` backup dir, symlink-protected JSON ownership registry.
- `exporter_rollback.py` — Deterministic rollback plan generator & validator.

## 2. Three Distinct Metric Layers
1. **Proxmox API metrics** (`pve_exporter`, port `9221`) — Collected externally via read-only API tokens. Planning-only (`plan_only`); never installed inside guest VMs.
2. **Proxmox host-level Node Exporter** (`node_exporter`, port `9100`) — Host OS metrics on Proxmox servers.
3. **Guest OS exporter metrics** (`node_exporter` `:9100` for Linux, `windows_exporter` `:9182` for Windows) — Inside QEMU guest VMs.

## 3. Security Controls
- **Explicit version pinning** across all profiles.
- **Linux:** Refuses `root` service user; defaults to `127.0.0.1:9100`; never silently modifies firewalls or overwrites custom configs.
- **Windows:** Explicit collector allowlist; defaults to `127.0.0.1:9182`; never disables Windows Defender or modifies Windows Firewall automatically.
- **No remote execution:** Only `MockExporterExecutor` is implemented.
- **Registry safety:** `fcntl.flock`, atomic writes, `0600` files, `0700` backups, symlink rejection.

## 4. CLI Usage (Local Only)
```bash
# Generate a deterministic installation plan (dry-run by default)
PYTHONPATH=src python3 -m proxmox_mon.cli plan-exporter-install \
  --target-id vm-101 --os linux --arch amd64 --profile linux_node_exporter \
  --profiles-file config/exporters.example.yaml --format json

# Validate a saved plan JSON file
PYTHONPATH=src python3 -m proxmox_mon.cli validate-exporter-plan --plan /tmp/plan.json

# List managed exporters in registry
PYTHONPATH=src python3 -m proxmox_mon.cli list-managed-exporters --registry exporters/registry.json

# Generate a rollback plan (plan-only; never modifies any host)
PYTHONPATH=src python3 -m proxmox_mon.cli rollback-exporter \
  --target-id vm-101 --registry exporters/registry.json --to-version 1.9.0
```
