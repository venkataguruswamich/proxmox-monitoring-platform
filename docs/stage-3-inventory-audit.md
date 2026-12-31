# Stage 3 — Production Inventory Audit and Live-Test Preparation

## 1. Purpose and Methodology
Stage 3 performs an offline audit of the repository's Proxmox monitoring inventory, exporter coverage, legacy dependencies, monitoring assets, and operational prerequisites ahead of any future separately approved read-only Proxmox API test.

New offline tooling:
- `src/proxmox_mon/inventory_audit.py` — reuses `config.load_config`, `readiness.validate_hosts_readiness`, `unified_readiness.load_discovery_fixtures_json`, `exporter_registry.load_exporter_registry`, `exporter_profiles.default_exporter_profiles`, `fs_utils.ensure_not_symlink`, and `staging/scripts/check_staging_safety.py`. Rejects symlinked, missing, and non-directory `--staging-dir` paths before scanning.
- `src/proxmox_mon/cli.py` — adds `proxmox-mon inventory-audit`.
- `tests/test_inventory_audit.py` — 10 automated offline tests asserting zero network access, guest breakdown, unmapped-host detection, duplicate `host_id` rejection, malformed JSON/YAML handling, deterministic JSON output, staging safety failure, symlink/missing `--staging-dir` rejection, strict mode, symlink registry rejection, and secret redaction.

## 2. Historical Context vs. Verified Facts
| Item | Historical / Reported Context | Current Status |
| --- | --- | --- |
| Grafana / Monitoring VM | `EXFSERGRAFANL1` (`192.168.10.23`), same-LAN architecture | **NOT VERIFIED** live |
| Proxmox VE hosts | `192.168.10.4`, `192.168.10.5` (and `EXFSERVPS1` / `192.168.10.6` noted in `docs/production-prerequisites.md`) | **NOT VERIFIED** live |
| Guest fleet | ~58 Windows & Ubuntu VMs (plus LXCs summarized at host level) | **NOT VERIFIED** live |
| Pilot Linux guest | `test-vl-linux` (`192.168.10.222`, `node_exporter 1.10.2`) noted in `docs/production-prerequisites.md` | **NOT VERIFIED** live |
| Prometheus & Grafana versions | Prometheus `3.13.7`, Grafana `13.4.0` expected | **NOT VERIFIED** live |
| Repository monitoring assets | 3 alert rule files (10 rules), 4 core dashboard JSON files, staging safety guard | **VERIFIED** offline |
| Offline CLI & Stage 1–2 suites | Passing offline unit/integration tests, Bandit (`-ll`), `pip-audit`, secret scan | **VERIFIED** offline |

No hostnames, IP addresses, node names, guest operating systems, or exporter versions were invented.

## 3. Repository Inventory Audit Findings
Running:
```bash
PYTHONPATH=src python3 -m proxmox_mon.cli inventory-audit \
  --config config/hosts.example.yaml \
  --inventory-json inventory/inventory.example.json \
  --exporters-registry exporters/registry.example.json \
  --staging-dir staging \
  --check-assets \
  --format json
```
Identifies the following concrete example-fixture gaps:
1. **Placeholder host entries in `config/hosts.example.yaml`:** `pve-host2` and `pve-host3` are disabled with invalid RFC-1123 placeholder hostnames (`VERIFY_HOSTNAME_HOST2`, `VERIFY_HOSTNAME_HOST3`) and duplicate `node_name` (`VERIFY_NODE_NAME`).
2. **Host ID mismatch across example fixtures:** `config/hosts.example.yaml` defines `exfservps1`, while `inventory/inventory.example.json` uses `pve-example-01` (flagged as `inventory.host.unmapped`).
3. **Exporter registry coverage gap:** `exporters/registry.example.json` records only 1 managed exporter (`example-vm-101`, `node_exporter 1.10.2`), with zero `windows_exporter` or `pve_exporter` records.
4. **Staging safety:** `staging/` contains zero forbidden production IPs (`staging_safety_status: "PASS"`).
5. **Monitoring assets:** All 3 alert rule files (`linux-alerts.yml`, `windows-alerts.yml`, `proxmox-alerts.yml`) and all 4 core dashboards (`proxmox-infrastructure-overview.json`, `proxmox-node-overview.json`, `proxmox-linux-vms.json`, `proxmox-windows-vms.json`) are present.

## 4. Legacy Monitoring Dependencies
- **`/opt/monitoring/automation/proxmox_monitor.py`:** Inaccessible in this environment (`Permission denied`). Treated as an **external dependency** requiring operator-supplied sanitized review before migration or cutover; never recreated from assumptions.
- **Prometheus ownership boundary:** `config/prometheus.yml.example` defines `linux.json`, `windows.json`, and `proxmox-nodes.json` as managed by `sync-targets`, while `pve_hosts.json` remains externally managed.
- **Grafana ownership boundary:** `grafana/provisioning/dashboards/dashboards.example.yaml` keeps `disableDeletion: true`, and protected dashboard UID `10347` is preserved.

## 5. Exporter Coverage & Compatibility Matrix
- **Linux / Kali QEMU guests:** `node_exporter` pinned `1.10.2` (`:9100`, non-root systemd unit).
- **Windows QEMU guests:** `windows_exporter` pinned `0.29.2` (`:9182`, `NT SERVICE\windows_exporter`, explicit collector allowlist).
- **Proxmox API exporter:** `pve_exporter` planning-only profile `3.4.3` (`:9221`, `/pve`, per-host isolated modules; live image version unverified).
- **LXC containers:** Summarized at host level only; no individual guest exporter targets generated.

## 6. Read-Only Proxmox API Live-Test Prerequisites Checklist
All items below must be confirmed **before** any separately approved live read-only test:
1. **API Endpoint Information:** Exact HTTPS endpoint (`https://<host>:8006/api2/json`) and verified hostnames for each standalone Proxmox server.
2. **Confirmed Proxmox Version:** Exact `MAJOR.MINOR.PATCH` version recorded in gitignored `config/hosts.yaml` (`0600`).
3. **Trusted TLS CA Certificate:** Absolute non-symlink CA bundle path (`tls_ca_bundle`) and `tls_verify: true`.
4. **DNS and Network Reachability:** Firewall ACLs restricting TCP `8006` access solely from `EXFSERGRAFANL1` (`192.168.10.23`).
5. **Dedicated Least-Privilege API Token:** Independent `monitoring@pve` user and per-host API token (never shared across standalone hosts; supplied only via environment variables).
6. **Required Read-Only Permissions:** `Sys.Audit`, `Datastore.Audit`, and (for future discovery) `VM.Audit` / `VM.Monitor`.
7. **Token Expiry and Rotation:** Documented expiration date, owner, and rotation schedule.
8. **Expected Node Inventory:** Exact standalone node names matching `GET /api2/json/nodes`.
9. **Expected API Response Structure:** JSON `{"data": ...}` payloads on the four approved GET endpoints (`/version`, `/nodes`, `/nodes/{node}/status`, `/nodes/{node}/storage`).
10. **Timeout and Retry Expectations:** Default `10.0s` timeout, `2` retries on transient `429/5xx`/timeout/connection errors only; **no retry** on `401/403`; `allow_redirects=False`.
11. **Audit Logging and Secret Redaction:** Structured logging with `SecretRedactingFilter`; zero raw tokens, passwords, or API response bodies written to logs/reports.
12. **Approval and Rollback Boundaries:** Explicit operator change-window approval strictly for read-only GET probing; no write/restart/deployment actions; rollback = stop probe and unset ephemeral env vars.

## 7. CLI Usage
```bash
PYTHONPATH=src python3 -m proxmox_mon.cli inventory-audit \
  --config config/hosts.example.yaml \
  --inventory-json inventory/inventory.example.json \
  --exporters-registry exporters/registry.example.json \
  --staging-dir staging \
  --check-assets \
  --format text
```
Exit codes: `0` (PASS or non-strict WARN), `1` (FAIL, or WARN with `--strict`), `2` (config/input/execution error).

## 8. Risks & Deferred Work (Stage 4 Recommendation)
- **Live read-only API connectivity pilot** (separately approved, explicit opt-in CLI flag) against verified standalone Proxmox hosts from `192.168.10.23`.
- **Real exporter metric capture & verification** for `node_exporter`, `windows_exporter`, and `pve-exporter`.
- **Operator review** of `/opt/monitoring/automation/proxmox_monitor.py`.
- **Production Grafana datasource UID** confirmation (`prometheus-main` placeholder replacement).
