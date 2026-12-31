# Stage 1C — Mocked Read-Only Proxmox API Readiness Probe

## Important Status Notice
**Stage 1C has NOT verified live Proxmox connectivity, TLS certificates, or API token permissions.** All validation to date uses synthetic HTTP responses and mocked `requests.Session` objects strictly offline.

## Architecture and Module Responsibilities
- `src/proxmox_mon/api_readiness.py` — Implements `probe_proxmox_api_readiness(...)`, orchestrating pre-flight live config validation (`readiness.validate_host_readiness(host, mode="live")`) and four read-only GET probes through the existing `ProxmoxClient`.
- `src/proxmox_mon/proxmox_client.py` — Reused unchanged; enforces GET-only requests, `allow_redirects=False`, endpoint/node validation, TLS verification by default, timeout, retry/backoff, and secret-free exceptions.
- `src/proxmox_mon/readiness_models.py` — Reused unchanged (`HostReadinessReport`, `ReadinessFinding`).
- `tests/test_api_readiness.py` — Offline mocked `unittest` suite using synthetic RFC 5737 (`192.0.2.11`) fixtures only.

## Approved GET Endpoints
Only these four read-only `GET` endpoints are requested:
1. `/api2/json/version` (required — verifies auth, TLS, connectivity, and version format/match)
2. `/api2/json/nodes` (required — verifies expected `node_name` and flags unexpected extra nodes)
3. `/api2/json/nodes/{node}/status` (optional — `WARN` if unavailable or `403`)
4. `/api2/json/nodes/{node}/storage` (optional — `WARN` if unavailable or `403`)

No `POST`, `PUT`, `PATCH`, or `DELETE` methods exist. VM configs, guest-agent interfaces, and storage contents are never queried.

## Authentication and TLS Behavior
- Uses per-host `PVEAPIToken` headers constructed inside `ProxmoxClient` (never logged or serialized).
- Pre-flight check aborts before creating a client if `host_id`, `address`, `port`, `node_name`, TLS settings, or credentials fail live validation.
- TLS certificate verification is enabled by default (`tls_verify: true`) with optional `tls_ca_bundle`.
- No insecure TLS fallback exists; `tls_verify: false` is never applied silently and requires a documented `tls_insecure_reason`.
- HTTP `401` is treated as `FAIL` on any endpoint. HTTP `403` is `FAIL` on required endpoints (`/version`, `/nodes`) and `WARN` on optional endpoints (`/nodes/{node}/status`, `/nodes/{node}/storage`).

## Timeout, Retry, and Redirect Handling
Delegated directly to `ProxmoxClient`:
- Default timeout: `10.0s`, default retries: `2`, exponential backoff (`0.5s` base).
- Retries occur only on transient errors (`Timeout`, `ConnectionError`, HTTP `429/500/502/503/504`).
- HTTP `401` and `403` are **never** retried.
- HTTP redirects (`3xx`) are disabled (`allow_redirects=False`) and rejected as errors to prevent `PVEAPIToken` leakage.

## PASS / WARN / FAIL Semantics
- `PASS` — Check succeeded with expected data.
- `WARN` — Optional endpoint unavailable/forbidden (`api.node_status`, `api.storage`), unexpected extra nodes (`api.nodes.unexpected`), documented `tls_verify: false`, or conservative permission scope notice (`api.permissions.scope`).
- `FAIL` — Invalid config, missing/unresolved credentials, auth failure (`401`), required permission denied (`403` on `/version` or `/nodes`), TLS failure, redirect rejection, timeout/unreachable on required endpoints, invalid JSON, missing/invalid/mismatched version, or missing expected node.

`ready=True` only when `host.enabled` is `True` and zero findings have status `FAIL`.

## Node and Version Validation
- `pve_version` returned by `/version` is validated against `MAJOR.MINOR[.PATCH]` and compared to `expected_version` when configured; mismatches fail (`api.version`) while recording the discovered version string in `HostReadinessReport.pve_version`.
- `nodes` returned by `/nodes` must contain the configured `node_name` (case-insensitive match); missing expected nodes fail (`api.nodes`). Additional unexpected nodes emit `WARN` (`api.nodes.unexpected`) and are never silently approved.

## Permission Verification Limitations
HTTP `200` on the four readiness GET endpoints does **not** prove least-privilege token scope or verify guest-level permissions (`VM.Audit`, `VM.Monitor`). Every completed probe explicitly emits `api.permissions.scope` (`WARN`) requiring manual confirmation of `monitoring@pve` role privileges on each standalone Proxmox host.

## Mocked Test Methodology
`tests/test_api_readiness.py` injects a mocked `requests.Session` into `probe_proxmox_api_readiness(...)`. Every mutating method (`post`, `put`, `patch`, `delete`) raises `AssertionError` if called, and `allow_redirects=False` is asserted on every `get`.

## Security Restrictions
- Strictly offline during Stage 1C.
- No live Proxmox API calls or connections to `192.168.10.4` / `192.168.10.5`.
- No exporter installation, production Prometheus/Grafana changes, or Docker restarts.
- Raw token names, token values, and API response bodies are never emitted in findings or reports.

## What Remains Unverified (`NOT VERIFIED`)
- Live reachability, TLS certificate chain, and CA bundle trust for `192.168.10.4` and `192.168.10.5`.
- Real Proxmox VE versions, exact node names, and standalone vs. clustered topology.
- Actual least-privilege API token roles (`Sys.Audit`, `Datastore.Audit`, `VM.Audit`, `VM.Monitor`).
- Real `pve-exporter`, `node_exporter`, and `windows_exporter` metric payloads and label cardinality.

## Requirements for Future Separately Approved Live Connectivity Test
1. Explicit operator approval and change window for read-only probing from the monitoring server (`192.168.10.23`).
2. Verified hostnames, expected PVE versions, and trusted CA bundles configured in gitignored `config/hosts.yaml` (`0600`).
3. Independent dedicated `monitoring@pve` read-only API tokens injected solely via environment variables (never in Git or CLI args).
4. Documented network ACLs restricting API access to `192.168.10.23`.
5. Manual inspection of live `monitoring@pve` role privileges after the probe succeeds.
