# Stage 4B — Administrator Prerequisites Handover Package

## Purpose
This handover package requests the six outstanding production prerequisites required before a future, separately approved **single-host, read-only Proxmox VE API pilot**.

- **Current Stage 4B Status:** **`BLOCKED`**
- **Related Audit:** [stage-4b-readiness-audit.md](stage-4b-readiness-audit.md)
- **Important:** Do **not** include passwords, API token secrets, private keys, or raw credential values in this document, chat messages, tickets, or Git.

## Prerequisite Tracking Table

| # | Requirement | Current Status | Evidence Required | Responsible Team / Person | Approval Status | Completion Date |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Pilot host identity (single host, hostname, IP, PVE version, node name) | `NOT VERIFIED` | Written confirmation of exact hostname, IPv4/IPv6, `MAJOR.MINOR.PATCH` PVE version, and node name matching `GET /api2/json/nodes` | TBD | Pending | TBD |
| 2 | TLS CA trust (CA bundle path, permissions, non-symlink, certificate trust) | `NOT VERIFIED` | Approved absolute CA bundle path on monitoring server (`0644` or stricter, regular file, not a symlink) and confirmation it signs the pilot host TLS cert | TBD | Pending | TBD |
| 3 | Dedicated read-only API token (`monitoring@pve`) | `NOT VERIFIED` | Confirmation that an isolated per-host API token is provisioned (token **secret never recorded**); confirm env-var names to use at runtime | TBD | Pending | TBD |
| 4 | Least-privilege permissions (`Sys.Audit`, `Datastore.Audit`, VM audit/monitor) | `NOT VERIFIED` | Proxmox admin export/confirmation of exact role and ACL bindings showing read-only privileges only (no write or admin rights) | TBD | Pending | TBD |
| 5 | Network ACL (TCP `8006` restricted) | `NOT VERIFIED` | Firewall/ACL confirmation showing TCP `8006` allowed solely between monitoring server (`192.168.10.23`, to verify) and the single pilot host | TBD | Pending | TBD |
| 6 | Change-window approval & live-session unlock approval | `NOT VERIFIED` | Approved maintenance/change window (start/end time, rollback contact) plus explicit approval for the separately reviewed Stage 4B live-session unlock | TBD | Pending | TBD |

## Detailed Administrator Requests

### 1. Pilot Host Identity
- Select **exactly one** standalone Proxmox VE host for the pilot.
- Confirm:
  - Logical `host_id` (lowercase, max 48 chars).
  - Exact RFC-1123 hostname.
  - Management IP address (historical references `192.168.10.4`, `192.168.10.5`, `192.168.10.6` are unverified).
  - Exact Proxmox VE version (`MAJOR.MINOR.PATCH`).
  - Exact Proxmox node name.

### 2. TLS CA Trust
- Provide the absolute path to the trusted CA bundle PEM file on the monitoring server (e.g., `/etc/ssl/certs/proxmox-ca.pem`).
- Confirm the file is a regular file (not a symlink), contains no `..` path segments, and is readable only as required.
- Confirm the CA bundle validates the pilot host's Proxmox API certificate (`tls_verify: true` is mandatory; no insecure TLS fallback is permitted).

### 3. Dedicated API Token
- Provision a dedicated, independent `monitoring@pve` API token for the single pilot host.
- Confirm token expiration date and rotation owner.
- **Never** send, paste, commit, or record the token secret. During the approved window, supply credentials solely via ephemeral environment variables (`PVE_<HOST>_TOKEN_NAME`, `PVE_<HOST>_TOKEN_VALUE`).

### 4. Least-Privilege Permissions
- Confirm the exact Proxmox role and ACL bindings attached to `monitoring@pve`.
- Verify read-only privileges required for the intended scope:
  - `Sys.Audit`
  - `Datastore.Audit`
  - `VM.Audit` / `VM.Monitor` (for future discovery scope)
- Confirm **no** write, modify, delete, or administrator permissions exist on the token or user.
- Note: HTTP `200` on readiness endpoints does **not** prove least-privilege scope; administrator confirmation is required.

### 5. Network ACL
- Confirm firewall rules/ACLs permit TCP `8006` strictly from the monitoring server (`192.168.10.23`, to verify) to the single approved pilot host only.
- Confirm no broad/unrestricted `0.0.0.0/0` access was opened.

### 6. Change-Window Approval & Live-Session Unlock
- Record the approved maintenance/change window (date, start/end time, timezone, operator contact, rollback contact).
- Provide explicit approval for:
  1. The single-host read-only GET pilot against `/api2/json/version`, `/api2/json/nodes`, `/api2/json/nodes/{node}/status`, and `/api2/json/nodes/{node}/storage`.
  2. The separate, minimal Stage 4B code unlock allowing a real `requests.Session` strictly during that approved window.

## Go / No-Go Criteria
The Stage 4B live pilot may proceed **only** when **all** criteria below are satisfied:
- [ ] All six prerequisites in the tracking table are `VERIFIED`.
- [ ] Exactly one pilot host is explicitly selected and documented in gitignored `config/hosts.yaml` (`0600`).
- [ ] The approved TLS CA bundle is trusted and passes offline `api-pilot-preflight` (`tls_verify: true`).
- [ ] The dedicated `monitoring@pve` token is confirmed read-only with no write/admin roles.
- [ ] Network ACL restrictions for TCP `8006` are confirmed.
- [ ] The operator explicitly approves the change window.
- [ ] The minimal Stage 4B live-session unlock is separately reviewed and explicitly approved.

If **any** criterion is missing or unverified, the decision is **NO-GO**.

## Stop Conditions & Rollback
Abort immediately on TLS errors, HTTP redirects (`3xx`), HTTP `401`/`403` on required endpoints, version mismatch, node mismatch, unexpected cluster nodes, or repeated timeouts. Rollback consists of stopping the probe and unsetting the ephemeral token environment variables (zero Proxmox mutations occur).
