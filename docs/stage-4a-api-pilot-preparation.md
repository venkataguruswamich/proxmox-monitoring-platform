# Stage 4A — Controlled Read-Only Proxmox API Pilot Preparation

## 1. Purpose and Architecture
Stage 4A implements offline safety-gate preflight preparation for a future, separately approved single-host read-only Proxmox VE API pilot. **No live network calls or production Proxmox API requests are executed in Stage 4A.**

Modules added/updated:
- `src/proxmox_mon/api_pilot.py` — defines `APPROVED_PILOT_ENDPOINTS`, `ApiPilotPreflightReport`, `run_api_pilot_preflight()`, and gate-checked `execute_authorized_pilot()`. Reuses `config.load_config`, `readiness.validate_host_readiness`, `api_readiness.probe_proxmox_api_readiness`, and `validators.py` without creating another HTTP client.
- `src/proxmox_mon/cli.py` — adds `proxmox-mon api-pilot-preflight` (strictly offline only).
- `tests/test_api_pilot.py` — mocked offline tests verifying all safety gates, error paths, secret redaction, and zero network activity.

## 2. Offline Preflight Workflow
```bash
PYTHONPATH=src python3 -m proxmox_mon.cli api-pilot-preflight \
  --config config/hosts.yaml \
  --host-id <APPROVED_HOST_ID> \
  --format json
```
Exit codes:
- `0` — All safety gates reported `READY` (note: CLI preflight itself never performs live calls).
- `1` — Preflight `BLOCKED` (e.g., offline mode, missing operator authorization) or `FAIL` (missing credentials, missing CA bundle, invalid host, >1 host, insecure TLS, out-of-range limits, disallowed endpoint).
- `2` — Config/input/execution error (missing config file, invalid YAML, unsupported `--mode live`).

## 3. Mandatory Safety Gates
All of the following must pass before `live_execution_allowed=True`:
1. **Single-host scope:** Exactly one enabled `--host-id` present in configuration.
2. **Explicit operator authorization:** `operator_authorized=True` (`--authorize-pilot`).
3. **Explicit live mode:** `mode="live"` (CLI preflight strictly accepts `--mode offline` only in Stage 4A).
4. **TLS verification enforced:** `tls_verify=True` with **no** insecure fallback or bypass flag (even if `tls_insecure_reason` is set).
5. **Valid CA bundle:** When `tls_ca_bundle` is set, path must be absolute, contain no `..`, not be a symlink, and exist as a regular file.
6. **Dedicated read-only credentials:** Present via environment variables (never printed or logged).
7. **Endpoint allowlist:** Strictly restricted to:
   - `/api2/json/version`
   - `/api2/json/nodes`
   - `/api2/json/nodes/{node}/status`
   - `/api2/json/nodes/{node}/storage`
8. **No redirects:** `allow_redirects=False` enforced by `ProxmoxClient`.
9. **Strict timeout and retry bounds:** `1.0s <= timeout <= 30.0s` (default `10.0s`), `0 <= max_retries <= 3` (default `2`); no retry on HTTP `401`/`403`.
10. **Redacted logs & private output:** Raw token names/values and response bodies are never emitted; `--output` writes atomically with mode `0600`.

## 4. Required Environment-Variable Names (Never Values)
Example placeholder names (replace with host-specific names in gitignored `config/hosts.yaml`):
- `PVE_<HOST>_TOKEN_NAME`
- `PVE_<HOST>_TOKEN_VALUE`

Never pass raw tokens on the command line or commit them to Git.

## 5. Endpoint Accessibility vs. Least-Privilege Permissions
**HTTP `200` on the four approved GET endpoints does NOT prove full least-privilege Proxmox permissions.**
Every preflight report emits `pilot.permissions.scope` (`WARN`) requiring manual confirmation by the Proxmox administrator that `monitoring@pve` holds only the required read-only privileges (`Sys.Audit`, `Datastore.Audit`, and `VM.Audit`/`VM.Monitor` for future discovery) with no write/admin roles.

## 6. Future One-Host Pilot Procedure (Stage 4B — Requires Separate Approval)
1. Confirm change-window approval, source host (`EXFSERGRAFANL1` / `192.168.10.23`), and single target host.
2. Verify hostname, Proxmox version, node name, and CA bundle file permissions on the monitoring server.
3. Export ephemeral `PVE_<HOST>_TOKEN_NAME` and `PVE_<HOST>_TOKEN_VALUE` in the shell session only.
4. Run `api-pilot-preflight` offline and resolve every `FAIL` finding.
5. In a separately approved Stage 4B execution window, run the single-host GET-only probe and inspect the redacted report.
6. **Rollback / Stop Conditions:** Abort immediately on unexpected redirect (`3xx`), TLS failure, HTTP `401`/`403`, unexpected node name, or version mismatch. Rollback requires only stopping the probe and unsetting the ephemeral environment variables.

## 7. Production Prerequisites Status (`NOT VERIFIED`)
- Target Proxmox hosts (`192.168.10.4`, `192.168.10.5`, `192.168.10.6` — historical context only): **NOT VERIFIED**
- Exact hostnames, PVE versions, and node names: **NOT VERIFIED**
- Trusted CA bundle paths and TLS certificate chains: **NOT VERIFIED**
- Dedicated least-privilege `monitoring@pve` API tokens and role scopes: **NOT VERIFIED**
- Network ACLs restricting TCP `8006` access solely from `192.168.10.23`: **NOT VERIFIED**
- Change-window authorization for live probing: **NOT GRANTED**
