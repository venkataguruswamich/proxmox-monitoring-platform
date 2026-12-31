# Stage 1 Final Review — Offline Proxmox Integration Readiness (Stages 1A–1E)

## Overall Verdict
**READY FOR CONTROLLED COMMIT & PR REVIEW (OFFLINE STAGE 1 COMPLETE)**
**Production Deployment Decision: NOT PRODUCTION-READY** — Live Proxmox connectivity, TLS trust, token roles, and real exporter metrics remain `NOT VERIFIED`.

## Stage 1A–1D Architecture Overview
```text
Stage 1A (readiness_models.py, readiness.py)
  load_config (require_secrets=False) -> validate_hosts_readiness (offline / live)
        |
Stage 1C (api_readiness.py -> reuses proxmox_client.py)
  mocked GET-only probes: /version, /nodes, /nodes/{node}/status, /nodes/{node}/storage
        |
Stage 1B (metric_compatibility.py -> reuses MetricCompatibilityResult)
  safe Prometheus text exposition parser + node_exporter / windows_exporter / pve-exporter rules
        |
Stage 1D (staging_readiness.py -> reuses target_generator.py, target_sync.py, check_staging_safety.py)
  generated_targets vs. approved_targets vs. rejected_targets (RFC 5737 only)
```

## Completed Functionality
- **Stage 1A — Offline Readiness Engine:** `ReadinessFinding`, `HostReadinessReport`, `MetricCompatibilityResult`; per-host config, `${ENV_VAR}` placeholder, TLS/CA bundle, expected version, node name, disabled-host, and cross-host uniqueness checks (`host_id`, `address`, `address:port`, `node_name`, `exporter_module`).
- **Stage 1B — Offline Metric Compatibility:** Strict text exposition parser (comments, `# HELP`/`# TYPE`, escaped labels, timestamps, `NaN`/`+Inf`/`-Inf`, rejects `_` float literals and `--123` timestamps, flags duplicate series). Aligned with `docs/metric-compatibility-matrix.md` and `prometheus/rules/*.yml`.
- **Stage 1C — Mocked Read-Only API Probe:** Strictly `GET`-only across 4 approved endpoints via `ProxmoxClient` (`allow_redirects=False`, TLS default on, no retry on `401/403`, conservative `api.permissions.scope` warning).
- **Stage 1D — Staging-Only Target Validation:** End-to-end offline orchestration separating `generated_targets`, `approved_targets`, and `rejected_targets`; enforces canonical `host_id`, LXC exclusion, duplicate rejection, metric compatibility gate, unexpected-node conservative blocking, and authoritative `FORBIDDEN_PRODUCTION_IPS` loading from `staging/scripts/check_staging_safety.py`.

## Test Coverage (Offline, Synthetic Only)
- `tests/test_readiness.py` — 19 tests
- `tests/test_metric_compatibility.py` — 15 tests
- `tests/test_api_readiness.py` — 10 tests
- `tests/test_staging_readiness.py` — 11 tests
- Total Stage 1 unit tests: **55 tests**
- Total repository main suite (`tests/`): **155 tests**
- Total staging suite (`staging/tests/`): **7 tests**

## Stage 1E Low Findings Resolved
- **Exact forbidden-IP matching (`staging_readiness.py`):** Replaced substring matching (`ip in text`) with `_extract_endpoint_host()` + `_check_forbidden_ip()` using `ipaddress.ip_address` comparison (including IPv4-mapped IPv6). Avoids prefix false positives (e.g., `192.168.10.4` vs. `192.168.10.40:9100`) while failing closed on malformed/ambiguous endpoints. Authoritative `FORBIDDEN_PRODUCTION_IPS` remains loaded directly from `staging/scripts/check_staging_safety.py`.
- **Host-level `pve-exporter` compatibility gating (`staging_readiness.py`):** Added `_required_compatibility_exporters_for_target()` so Proxmox node targets (`proxmox-nodes.json` / `guest_type=pve_node`) check both their target exporter label (`node_exporter`) and the host's `pve-exporter` compatibility result keyed by canonical `host_id`, blocking only the affected host target without rejecting unrelated healthy hosts or guests.

## Security Controls Verified
- Zero `requests.get`/`requests.post`, `subprocess`, `os.system`, `shell=True`, `verify=False`, or direct production file writes in Stage 1 code.
- Zero hardcoded production IPs in Stage 1 code or fixtures (RFC 5737 only: `192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`).
- Token names, token values, and raw API response bodies are never emitted in findings, logs, or serialized reports.
- `api_readiness.py` enforces GET-only access via `ProxmoxClient`, rejects `3xx` redirects, never retries `401/403`, and never overstates least-privilege token scope.
- `staging_readiness.py` reuses `staging/scripts/check_staging_safety.py` directly without weakening or duplicating `FORBIDDEN_PRODUCTION_IPS`.
- Bandit (`-ll`): 0 High, 0 Medium (2 pre-existing Low `B101` outside `-ll` in `target_sync.py:50` and `uid.py:38`; 1 justified `# nosec B104` in `exporter_planner.py:59`).
- `pip-audit -r requirements.txt`: 0 known vulnerabilities.

## Consistency Across Stage 1 Docs
Verified agreement across `stage-1a-offline-readiness.md`, `stage-1b-metric-compatibility.md`, `stage-1c-mocked-api-readiness.md`, and `stage-1d-staging-target-validation.md` on:
- Status classification (`PASS` / `WARN` / `FAIL`)
- Exporter version families (`node_exporter 1.10.x`, `windows_exporter 0.29.x`, `pve-exporter` unpinned live)
- Required metrics, Windows memory aliases (`windows_memory_available_bytes`, `windows_memory_physical_total_bytes`), and Proxmox `host_id` label
- Four approved GET endpoints (`/version`, `/nodes`, `/nodes/{node}/status`, `/nodes/{node}/storage`)
- TLS, auth, redirect, and staging safety restrictions
- Explicit separation of offline-verified vs. live `NOT VERIFIED`

## Known Limitations & Production-Readiness Gaps
1. **Live Proxmox hosts (`192.168.10.4`, `192.168.10.5`):** Connectivity, TLS CA chains, exact PVE versions, node names, and standalone vs. clustered topology are `NOT VERIFIED`.
2. **Least-privilege API tokens:** `monitoring@pve` roles (`Sys.Audit`, `Datastore.Audit`, `VM.Audit`, `VM.Monitor`) are `NOT VERIFIED` live.
3. **Real exporter payloads:** Live `node_exporter`, `windows_exporter`, and `pve-exporter` metrics and label cardinality are `NOT VERIFIED`.
4. **Legacy script audit:** `/opt/monitoring/automation/proxmox_monitor.py` remains pending local operator-supplied review.
5. **CLI wiring:** No read-only CLI subcommand (`check-readiness`) is wired yet.
6. **Long-duration alert firing:** `for: 10m` CPU/memory/disk alert transitions remain `NOT VERIFIED` live.

## Approval Requirements Before Live Testing
1. Review, commit, push, and merge Stage 1A–1E via pull request with passing CI.
2. Operator supplies verified hostnames, PVE versions, trusted CA bundles, and dedicated read-only `monitoring@pve` API tokens via environment variables only (never in Git).
3. Explicit change-window approval for read-only probing strictly from `192.168.10.23`.
4. Manual confirmation of least-privilege token roles on each standalone Proxmox host.

## Recommended Next Phase
Commit and open a PR for Stage 1A–1E (`feature/stage-1-proxmox-readiness` → `master`), verify GitHub Actions CI passes, and await explicit operator approval before any Stage 2 read-only live discovery pilot.
