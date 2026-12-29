# Security & Threat-Model Review (Milestone 6)

Reviewed across Milestones 1–5 (`b530e25`). No security controls were silently modified during this review.

| Severity | Finding | Module | Evidence | Risk | Recommended Remediation | Blocks Prod? |
| --- | --- | --- | --- | --- | --- | --- |
| **HIGH** | Real installer checksum & signature verification not yet implemented | `exporter_executor.py` | Only `MockExporterExecutor` exists | Future real executor without SHA256 verification could execute tampered binaries | Require trusted SHA256 checksum verification before implementing any real executor | **Yes** (for real installs) |
| **MEDIUM** | `pve_hosts.json` generation not wired in `target_sync.py` | `target_sync.py` / `config/prometheus.yml.example` | `target_sync.py` emits `linux.json`, `windows.json`, `proxmox-nodes.json` only | Manual drift between example Prometheus config and generated files | Add `pve_hosts.json` generation or document manual management in Stage 0 | **Yes** (Stage 0) |
| **MEDIUM** | Label mismatch (`pve_host_id` vs `host_id`) on `pve-exporter` queries | `dashboard_generator.py` | Uses `pve_host_id` on `pve_*` and `host_id` on `up{job="proxmox-pve"}` | Empty overview panels until relabeling matches | Standardize relabeling and verify against live `pve-exporter` metrics in Stage 1 | **Yes** (Stage 1) |
| **MEDIUM** | `sync-dashboards` CLI ignores `--include-individual-vms` | `cli.py` | Passes `include_individual_vms=False` | Operators may expect CLI to generate per-VM dashboards | Wire discovery fixture/input into `_cmd_sync_dashboards` | No |
| **MEDIUM** | No local `pip-audit`/`bandit`/`promtool` execution | Toolchain | Tools not installed locally | Unknown CVEs or PromQL syntax errors undetected locally | Run `pip-audit`, `bandit`, and `promtool` in CI or Stage 0 | **Yes** (Stage 0) |
| **LOW** | DNS rebinding not pinned at socket level | `proxmox_client.py` / `grafana_client.py` | Standard `urllib3` resolution | Low in trusted internal LAN | Optional IP pinning if threat model expands | No |
| **LOW** | Inline YAML comments dropped by `yaml.safe_dump` | `host_registry.py` | Uses stdlib PyYAML `safe_dump` | Loss of operator comments on edit | Consider comment-preserving parser only if approved | No |
| **INFO** | `allow_redirects=False`, GET-only Proxmox boundary, TLS verify default, `0600`/`0700` perms, symlink rejection, `fcntl.flock`, traceback redaction, CSV formula sanitization, protected UID `10347` | Multiple | Verified by 85+ passing unit/integration tests | Strong baseline posture | Maintain regression tests on every change | No |
