# Production Readiness Gap Report (Updated — Milestone 8 Stage 0A)

**Stage 0A Readiness Decision:** **READY FOR STAGE 0 READ-ONLY ASSESSMENT**  
**Production Deployment Decision:** **NOT READY — REMAINING BLOCKERS**  
*(Do not use the label `PRODUCTION READY` until live Stage 0–3 validations pass.)*

---

## 1. Status Breakdown

### A. Verified Locally
- Full Python codebase syntax (`compileall`) and 91 unit/integration tests + 7 staging tests (**98 total passing**).
- Security controls: read-only `GET`-only `ProxmoxClient`, `allow_redirects=False`, endpoint/node path validation, RFC-1123 & strict port validation, `fcntl.flock` registry locking, `0600` files / `0700` backup dirs, symlink rejection, traceback & short-secret redaction, CSV formula-injection defense, protected Grafana UID `10347`, SHA-256 `artifact_integrity.py` verifier.
- Digest-pinned Docker Compose stack (`prom/prometheus@sha256:...`, `grafana/grafana@sha256:...`, `python@sha256:...`) with localhost-only bindings and zero published mock exporter ports.
- Real local Prometheus `v3.13.7` + Grafana `13.4.0` runtime startup, healthchecks, datasource provisioning (`prometheus-main`), 4 dashboard provisioning, and `up` metric evaluation.
- Secret scan across `src/`, `config/`, `prometheus/`, `grafana/`, `staging/`, `docs/`, `tests/`: zero hardcoded secrets found.

### B. Verified Using Mock Data Only (`MOCK-VERIFIED`)
- Multi-host standalone Proxmox discovery, QEMU Guest Agent IP extraction, target sync, Grafana sync & ownership conflict handling, mock exporter execution & rollback planning.
- Prometheus queries & dashboard PromQL over `staging/mock_exporters/server.py` fixtures.
- Alert failure/recovery transitions against stopped/restarted `mock-exporters` container.

### C. Assumed From Documentation (`ASSUMED`)
- `windows_exporter` v0.29+ memory metric aliases (`windows_memory_*` vs `windows_os_physical_memory_free_bytes` / `windows_cs_physical_memory_bytes`).
- `pve-exporter` label schema (`host_id`, `id=~"node/.*"`, `qemu/.*`, `lxc/.*`, `storage/.*`).
- `node_load1` and `node_uname_info` availability across target Linux/Kali distros.

### D. Not Verified (`NOT VERIFIED`)
- Live metric compatibility against real `EXFSERVPS1` (`pve-exporter`), pilot `test-vl-linux` (`node_exporter 1.10.2`), and real Windows guests (`windows_exporter`).
- Long-duration (`for: 10m`) `pending → firing` transitions for CPU, memory, and disk alert rules (impractical in a single interactive session without altering rule durations).
- Alert notification delivery (email/Slack/Alertmanager).
- `promtool`, `pip-audit`, and `bandit` scans (not installed locally).

### E. Blocked Pending User Input
- Legacy script `/opt/monitoring/automation/proxmox_monitor.py`: **NOT VERIFIED** — no local copy exists in workspace/repository. Operator must supply a reviewed local copy prior to Stage 0.
- Verified hostnames, PVE versions, and dedicated read-only API tokens for `192.168.10.4` and `192.168.10.5`.
- Exact existing production Prometheus datasource UID on `192.168.10.23`.

### F. Requires Separate Production Approval
- Stage 0 audit on `EXFSERGRAFANL1` (`192.168.10.23`) and existing `/opt/monitoring`.
- Any real remote exporter installation (SSH/WinRM/Ansible) with trusted out-of-band SHA-256 checksums.
- Merging `file_sd` target configs and alert rules into production Prometheus.
- Syncing dashboards to production Grafana (while protecting UID `10347`).

---

## 2. Prioritized Remediation List
1. **[P0 — Blocker]** Supply reviewed local copy of `/opt/monitoring/automation/proxmox_monitor.py` for migration audit.
2. **[P0 — Blocker]** Verify hostnames, PVE versions, TLS CA bundles, and dedicated RO tokens for `192.168.10.4` and `192.168.10.5`.
3. **[P0 — Blocker]** Run `promtool`, `pip-audit`, and `bandit` on CI or `EXFSERGRAFANL1` during Stage 0.
4. **[P1 — High]** Verify real `pve-exporter` (`host_id` relabeling) and `windows_exporter` metric names in Stage 1 lab.
5. **[P1 — High]** Require trusted out-of-band SHA-256 checksums before implementing any real remote exporter executor.
6. **[P2 — Medium]** Test full `for: 10m` CPU/memory/disk alert firing & Alertmanager routing in Stage 1 lab.
