# Stage 0 Readiness Checklist (Offline Preparation)

**Baseline commit:** `3ffb1b2`  
**Status:** **READY FOR STAGE 0 READ-ONLY ASSESSMENT** *(after user supplies the blocked items below; NOT production ready).*

---

## 1. Legacy Monitoring Script
- **Target path:** `/opt/monitoring/automation/proxmox_monitor.py`
- **Status:** **BLOCKED — USER INPUT REQUIRED**
- No local copy exists in the repository or workspace. Supply a reviewed local copy (never retrieved from production automatically) before migration planning.

## 2. Offline Toolchain Prerequisites (None Installed Locally)

| Tool | Local Status | Required Check | Approved Install / Execution Prerequisite |
| --- | --- | --- | --- |
| `promtool` | **NOT INSTALLED** | `promtool check config` & `promtool check rules` | Run on `EXFSERGRAFANL1` (already bundled with Prometheus) or install approved matching `v3.13.7` binary in CI. |
| `pip-audit` | **NOT INSTALLED** | Dependency CVE scan on `PyYAML` / `requests` / `urllib3` | Approve installing `pip-audit` in an isolated CI/dev venv and run `pip-audit`. |
| `bandit` | **NOT INSTALLED** | Static Python security scan on `src/proxmox_mon` | Approve installing `bandit` in an isolated CI/dev venv and run `bandit -r src/proxmox_mon`. |

## 3. Proxmox Read-Only Access Checklist (`192.168.10.4` & `192.168.10.5`)

Complete every item below independently for **both** hosts (do not reuse tokens across standalone hosts):

- [ ] Approved Proxmox hostname verified (`<VERIFY_HOSTNAME>`)
- [ ] Proxmox VE version verified (`<VERIFY_PVE_VERSION>`)
- [ ] API endpoint (`https://<IP>:8006/api2/json`) and TLS certificate chain verified
- [ ] Trusted CA bundle path recorded (do **not** disable TLS verification unless formally documented)
- [ ] Dedicated read-only user (`monitoring@pve`) and separate API token (`PVEAuditor` or minimal RO role)
- [ ] Token scope, expiration, and rotation schedule documented
- [ ] Network ACL allows read-only HTTPS from `192.168.10.23` only
- [ ] Timeout/retry policy confirmed (default `10s` timeout, `2` retries, no retry on `401`/`403`)

Placeholder config (do **not** put real secrets in Git):
```yaml
- host_id: "<REPLACE_HOST_ID>"
  hostname: "<VERIFY_HOSTNAME>"
  address: "192.168.10.4" # or 192.168.10.5
  port: 8006
  node_name: "<VERIFY_NODE_NAME>"
  api_user: "monitoring@pve"
  token_name: "${PVE_HOST_TOKEN_NAME}"
  token_value: "${PVE_HOST_TOKEN_VALUE}"
  exporter_module: "<REPLACE_MODULE>"
  tls_verify: true
  tls_ca_bundle: "/etc/ssl/certs/<REPLACE_CA>.pem"
  enabled: false
```

## 4. Exporter Compatibility Readiness

| Exporter | Expected Version | Arch | Service User | Bind / Port | TLS / Auth | Key Collectors / Notes |
| --- | --- | --- | --- | --- | --- | --- |
| Linux `node_exporter` | `1.10.2` | `amd64` / `arm64` | `node_exporter` (non-root) | `127.0.0.1:9100` (FW restricted to `.23` if remote) | HTTP / FW-scoped | `cpu`, `meminfo`, `filesystem`, `diskstats`, `netdev`, `loadavg`, `uname` — **live check required** |
| Windows `windows_exporter` | `0.29.2` | `amd64` | `NT SERVICE\windows_exporter` | `127.0.0.1:9182` (FW restricted to `.23` if remote) | HTTP / FW-scoped | `cpu`, `memory`, `logical_disk`, `net`, `os`, `cs`, `system` — verify v0.29+ `windows_memory_*` aliases live |
| Proxmox `pve-exporter` | **NOT VERIFIED** | `amd64` | `pve_exporter` (non-root where supported) | `127.0.0.1:9221` (internal Docker net) | RO API token per host | Verify `host_id` relabeling & `pve_up` / `pve_disk_*` semantics live |

## 5. Remaining `for: 10m` Alert Verification Plan
- **Already verified (`inactive -> pending -> firing -> inactive`):** `ProxmoxMonitoringTargetDown` (`for: 2m`, Milestone 7.2).
- **Remaining (`NOT VERIFIED` for firing):** `LinuxHighCPUUsage`, `LinuxHighMemoryUsage`, `LinuxLowFilesystemSpace`, `WindowsHighCPUUsage`, `WindowsHighMemoryUsage`, `WindowsLowDiskSpace` (all `for: 10m`, unmodified).
- **Repeatable local test procedure (Stage 1 / dedicated test window):**
  1. Start isolated staging Compose stack (`docker compose -f staging/docker-compose.yml up -d`).
  2. Switch mock exporter mode (`high_cpu`, `high_mem`, `low_disk`) without changing rule `for:` durations.
  3. Record `T0` (`inactive`), `T1` (`pending` within 30s), hold > `10m30s`, record `T2` (`firing`).
  4. Restore `normal` mode, wait 30s, record `T3` (`inactive`).
  5. Stop staging stack cleanly (`docker compose -f staging/docker-compose.yml down`).
