# Production Prerequisites Checklist

Every item below marked **To Verify** must be confirmed directly on production infrastructure during Stage 0 before deployment.

## Proxmox VE (3 Standalone Hosts)
- [ ] **To Verify:** Exact hostname, PVE version, and node name for `192.168.10.4` and `192.168.10.5` (`EXFSERVPS1` / `192.168.10.6` is reported as `9.1.0`).
- [ ] **To Verify:** Dedicated read-only monitoring user & separate API token (`PVEAuditor` or minimal RO role) on each standalone host.
- [ ] **To Verify:** TLS certificate chain / internal CA bundle path for each host (avoid `tls_verify: false` unless documented).
- [ ] **To Verify:** QEMU Guest Agent installed/running where automatic IP discovery is expected (otherwise configure `static_ip` overrides).
- [ ] **To Verify:** Existing `/opt/monitoring/automation/proxmox_monitor.py` inspected for reusable logic (no local copy available; operator must supply a reviewed copy — never fetched from production automatically).

## Prometheus (`EXFSERGRAFANL1` / `192.168.10.23`)
- [ ] **To Verify:** Existing Prometheus version (`3.13.7` expected) and `prometheus.yml` layout.
- [ ] **To Verify:** `file_sd_configs` target directory path, ownership, and permissions.
- [ ] **To Verify:** `promtool check config` and `promtool check rules` available and passing.
- [ ] **To Verify:** Alertmanager routing (if used) and scrape interval/timeout policy.
- [ ] **To Verify:** Timestamped backups created before any edit (`/-/reload` preferred over restart).

## Grafana (`EXFSERGRAFANL1` / `192.168.10.23`)
- [ ] **To Verify:** Existing Grafana version (`13.4.0` expected) and dedicated Service Account token permissions.
- [ ] **To Verify:** Exact UID of the existing Prometheus datasource (replace `prometheus-main` if different; do **not** create duplicates).
- [ ] **To Verify:** Inventory of manually managed dashboards; confirm UID `10347` is protected.
- [ ] **To Verify:** Provisioning folder behavior and `disableDeletion: true`.
- [ ] **To Verify:** Backup of existing dashboards before first sync.

## Linux & Windows Guests
- [ ] **To Verify:** OS versions, distributions (Ubuntu, Kali, Windows Server/Client), and CPU architectures (`amd64` / `arm64`).
- [ ] **To Verify:** Existing exporters (e.g., pilot `test-vl-linux` at `192.168.10.222`, `node_exporter 1.10.2` on `:9100`).
- [ ] **To Verify:** Non-root service account availability (Linux) and `NT SERVICE\windows_exporter` (Windows).
- [ ] **To Verify:** Firewall rules allow exporter ports **only** from `192.168.10.23` (never disable firewalls globally).
- [ ] **To Verify:** Explicit user approval prior to any exporter installation or upgrade.
