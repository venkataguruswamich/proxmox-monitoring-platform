# Security & Threat-Model Review (Milestone 6)

Reviewed across Milestones 1–5 (`b530e25`). No security controls were silently modified during this review.

| Severity | Finding | Module | Evidence | Risk | Recommended Remediation | Blocks Prod? |
| --- | --- | --- | --- | --- | --- | --- |
| **HIGH** | Real installer checksum provenance & remote executor not yet implemented | `exporter_executor.py`, `artifact_integrity.py` | Local SHA-256 verification helper added in M6.1 (`verify_artifact_sha256`); only `MockExporterExecutor` exists | Future real executor must enforce trusted out-of-band SHA-256 before extraction/execution | Obtain trusted checksums independently from official release sources before any future real install | **Yes** (for real installs) |
| **LOW** | `pve_hosts.json` managed externally (Stage 0) | `config/prometheus.yml.example` | Ownership boundary explicitly documented in M6.1; verified by `test_config_consistency.py` | Manual drift possible if not reviewed in Stage 0 | Confirm `pve_hosts.json` ownership during Stage 0 | No |
| **LOW** | Canonical `host_id` label standardized across codebase | `dashboard_generator.py`, `config/alert_rules.yml.example` | Updated & regenerated in M6.1; verified by `test_config_consistency.py` | Live `pve-exporter` relabeling must still be verified | Verify live `host_id` label during Stage 1 | Yes (Stage 1 live check) |
| **LOW** | `sync-dashboards` CLI wired to `--inventory-json` | `cli.py` | Updated in M6.1; fails cleanly with exit code 2 if `--include-individual-vms` lacks `--inventory-json` | None locally | None | No |
| **MEDIUM** | No local `pip-audit`/`bandit`/`promtool` execution | Toolchain | Confirmed unavailable locally in M6.1 | Unknown CVEs or PromQL syntax errors undetected locally | Run `pip-audit`, `bandit`, and `promtool` in CI or Stage 0 | **Yes** (Stage 0) |
| **LOW** | DNS rebinding not pinned at socket level | `proxmox_client.py` / `grafana_client.py` | Standard `urllib3` resolution | Low in trusted internal LAN | Optional IP pinning if threat model expands | No |
| **LOW** | Inline YAML comments dropped by `yaml.safe_dump` | `host_registry.py` | Uses stdlib PyYAML `safe_dump` | Loss of operator comments on edit | Consider comment-preserving parser only if approved | No |
| **INFO** | `allow_redirects=False`, GET-only Proxmox boundary, TLS verify default, `0600`/`0700` perms, symlink rejection, `fcntl.flock`, traceback redaction, CSV formula sanitization, protected UID `10347` | Multiple | Verified by 85+ passing unit/integration tests | Strong baseline posture | Maintain regression tests on every change | No |
