# Stage 4B — Single-Host Proxmox API Pilot Readiness Audit

## 1. Executive Summary
- **Overall Stage 4B Readiness Verdict:** **`BLOCKED`**
- **Reason:** All **6** production prerequisites for a live read-only single-host Proxmox API pilot are either `MISSING` or `REQUIRES ADMIN CONFIRMATION`. No live API calls, SSH connections, network scans, or credential accesses were performed during this audit.
- **Offline Code Readiness:** Stage 4A safety gates, mocked tests, Bandit, `pip-audit`, and GitHub Actions CI are all `VERIFIED` and passing on `origin/master`.

## 2. Repository and Merge Verification
- **Current local branch:** `feature/stage-4a-api-pilot-preparation` (clean working tree)
- **PR #6 status:** `MERGED` at `2026-12-31T11:46:44Z`
- **Stage 4A commit:** `e50913f0dcf00d39376225374a7ceb5242d84f5b` (`e50913f`)
- **Merge commit on `origin/master`:** `c2e1ff5efce826af0f129caff35e9543d702a862` (`c2e1ff5`)
- **GitHub Actions CI (PR #6):** 4 / 4 checks `COMPLETED — SUCCESS` (`Prometheus Configuration Validation` and `Python Tests and Repository Validation`).
- **Local `config/` directory:** Contains only `*.example.*` templates; gitignored `config/hosts.yaml` is **not present**.

## 3. Six-Prerequisite Status Table

| # | Prerequisite | Status | Evidence / Audit Finding |
| --- | --- | --- | --- |
| 1 | **Pilot host identity** (hostname, IP, PVE version, node name, single-host selection) | **`MISSING`** | No gitignored `config/hosts.yaml` exists. Historical references (`192.168.10.4`, `192.168.10.5`, `EXFSERVPS1`/`192.168.10.6`) are **unverified** and must not be used without confirmation. |
| 2 | **TLS certificate trust** (approved CA bundle metadata/perms/non-symlink) | **`MISSING`** | No approved Proxmox CA bundle path is configured in `config/hosts.yaml` or verified on the monitoring server. |
| 3 | **Dedicated API token** (`monitoring@pve`, ephemeral env vars only) | **`MISSING`** | No confirmation that a dedicated read-only API token has been provisioned for the single approved pilot host. No credentials were read, requested, or accessed. |
| 4 | **Least-privilege permissions** (`Sys.Audit`, `Datastore.Audit`, `VM.Audit`/`VM.Monitor`) | **`REQUIRES ADMIN CONFIRMATION`** | Requires direct Proxmox administrator confirmation of the role/ACL bindings on the approved host. HTTP `200` on readiness endpoints does not prove least-privilege scope. |
| 5 | **Network ACL** (TCP `8006` restricted to `192.168.10.23` ↔ pilot host) | **`REQUIRES ADMIN CONFIRMATION`** | No verified firewall/ACL evidence provided. No network scans or port probes were performed. |
| 6 | **Change-window approval** (explicit operator authorization for read-only pilot) | **`MISSING`** | No explicit operator-approved change window exists for executing a live read-only pilot. Prior discussion does not constitute approval. |

## 4. Existing Stage 4A Implementation Safety Review
Verified against `src/proxmox_mon/api_pilot.py`, `src/proxmox_mon/api_readiness.py`, `src/proxmox_mon/proxmox_client.py`, `src/proxmox_mon/cli.py`, and `tests/test_api_pilot.py`:

| Safety Control | Status | Details |
| --- | --- | --- |
| Single-host scope | **VERIFIED** | Rejects `0` or `>1` hosts, unknown host IDs, and disabled (`enabled: false`) hosts. |
| GET-only API requests | **VERIFIED** | `ProxmoxClient._request()` rejects all non-`GET` methods. |
| Exact four-endpoint allowlist | **VERIFIED** | Locked to `/version`, `/nodes`, `/nodes/{node}/status`, `/nodes/{node}/storage`; subset probing is rejected in `execute_authorized_pilot()`. |
| TLS verification enabled | **VERIFIED** | `tls_verify=True` required; no insecure fallback or bypass flag (even with `tls_insecure_reason`). |
| CA bundle validation | **VERIFIED** | Absolute path, no `..`, non-symlink, regular file existence checked via `validate_host_readiness(..., check_ca_bundle_exists=True)`. |
| Redirects disabled | **VERIFIED** | `allow_redirects=False` on every request; `3xx` responses raise `ProxmoxAPIError`. |
| Bounded timeout & retries | **VERIFIED** | `1.0s <= timeout <= 30.0s`, `0 <= max_retries <= 3`. |
| No retry on `401`/`403` | **VERIFIED** | `ProxmoxClient` raises `ProxmoxAuthError` immediately without retrying. |
| Secret redaction | **VERIFIED** | Raw token names, token values, and API response bodies never appear in text/JSON/logs; `--output` writes with mode `0600` and rejects symlinks. |
| Explicit authorization gate | **VERIFIED** | Requires `operator_authorized=True` and `mode="live"` for `live_execution_allowed=True`. |
| No accidental multi-host execution | **VERIFIED** | `api_pilot` strictly selects a single configured host by exact `host_id`. |

### Code Change Required Before Future Live Stage 4B Execution (Not Implemented Yet)
- `execute_authorized_pilot()` currently rejects `session=None` and real `requests.Session` instances in Stage 4A, and `proxmox-mon api-pilot-preflight` strictly accepts `--mode offline`.
- A separately reviewed and approved minimal change will be required to permit an explicitly authorized live `requests.Session` strictly during an approved Stage 4B change window, while keeping `offline` as the default.

## 5. Missing Administrator Confirmations
1. Confirm exact single pilot host identity (hostname, IP, PVE version, node name).
2. Install/confirm the trusted CA bundle file path, ownership, permissions, and non-symlink status on `192.168.10.23`.
3. Provision a dedicated read-only `monitoring@pve` API token (do not send secret values in chat/tickets/Git).
4. Confirm exact ACL/role privileges (`Sys.Audit`, `Datastore.Audit`, and `VM.Audit`/`VM.Monitor` if required later) with no write/admin permissions.
5. Confirm firewall/network ACLs restrict TCP `8006` solely between `192.168.10.23` and the pilot host.
6. Issue explicit change-window approval stating start/end time, target host, and rollback contact.

## 6. Required Remediation Steps (Offline First)
1. Operator creates gitignored `config/hosts.yaml` (`chmod 0600`) with the verified single pilot host entry and CA bundle path.
2. Operator exports ephemeral `PVE_<HOST>_TOKEN_NAME` and `PVE_<HOST>_TOKEN_VALUE` environment variables in the approved shell session only.
3. Run offline preflight: `PYTHONPATH=src python3 -m proxmox_mon.cli api-pilot-preflight --config config/hosts.yaml --host-id <HOST_ID> --format json`.
4. Resolve every `FAIL` finding until only `pilot.mode` / `pilot.authorization` / `pilot.permissions.scope` remain.
5. Separately approve the minimal code unlock for live Stage 4B single-host GET-only execution.

## 7. Exact Go / No-Go Criteria for Future Pilot
**GO** only when **all** six prerequisites are `VERIFIED`, `config/hosts.yaml` passes offline `api-pilot-preflight` with zero `FAIL`s, administrator role/ACL confirmations are recorded, and explicit change-window approval is granted.
**NO-GO** if any prerequisite is `MISSING` or `REQUIRES ADMIN CONFIRMATION`, TLS verification fails, a symlinked/missing CA bundle is detected, or more than one host is selected.

## 8. Proposed One-Host Read-Only Pilot Procedure (After GO)
1. Confirm active change window and source host (`192.168.10.23`).
2. Confirm ephemeral env vars are set in the current shell only (never print values).
3. Execute the single-host GET-only probe against `/version`, `/nodes`, `/nodes/{node}/status`, `/nodes/{node}/storage`.
4. Capture redacted JSON output to a `0600` file.
5. Review discovered version, node name, unexpected-node warnings, and endpoint statuses.
6. Unset ephemeral env vars immediately after the probe finishes.

## 9. Rollback / Abort Conditions
Abort immediately on:
- Any TLS verification error or unexpected certificate chain.
- Any HTTP redirect (`3xx`).
- Any HTTP `401` or `403` on required endpoints (`/version`, `/nodes`).
- Node name mismatch, unexpected extra cluster nodes, or version mismatch.
- Any timeout/connection failure exceeding bounded retries.

Rollback requires **only** stopping the probe process and unsetting ephemeral token environment variables (zero Proxmox mutations occur).

## 10. Remaining Risks
- Historical IPs/hostnames (`192.168.10.4`, `192.168.10.5`, `EXFSERVPS1`/`192.168.10.6`, `EXFSERGRAFANL1`/`192.168.10.23`) remain unverified.
- External legacy script `/opt/monitoring/automation/proxmox_monitor.py` remains inaccessible (`Permission denied`) and unreviewed.
- HTTP `200` on readiness endpoints does not verify least-privilege token scope or guest-level metrics.
- Live exporter payloads (`node_exporter`, `windows_exporter`, `pve-exporter`) and alert firing remain `NOT VERIFIED`.
