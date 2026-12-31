# Stage 1D — Staging-Only Target Generation and Mapping Validation

## Important Status Notice
**Synthetic target generation and validation do NOT prove live Proxmox or exporter compatibility.** All fixtures in Stage 1D use RFC 5737 documentation IPs (`192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`) and mocked discovery payloads only.

## End-to-End Architecture and Data Flow
`src/proxmox_mon/staging_readiness.py` orchestrates Stages 1A–1D offline:

```text
load_config (Stage 1A, require_secrets=False)
  -> validate_hosts_readiness (mode="offline", discovery alignment)
  -> mocked HostDiscoveryResult objects (RFC 5737 only)
  -> validate_exporter_metrics (Stage 1B, synthetic exposition fixtures)
  -> generate_targets (existing target_generator.py)
  -> validate_file_sd_payload + required labels + readiness/node/metric/IP gates
  -> StagingReadinessSummary (generated vs. approved vs. rejected targets)
```

Stage 1C (`api_readiness.py`) complements this flow independently by verifying mocked GET-only API readiness probes before any future live discovery run.

## Target Generation and Identity Mapping Rules
- Reuses `generate_targets()` (`linux.json`, `windows.json`, `proxmox-nodes.json`) and `validate_file_sd_payload()`.
- Every target must carry canonical `host_id` matching a configured host, plus `guest_type`, `os_family`, `exporter`, and `environment`.
- LXC containers remain summarized at host level and do **not** generate individual guest targets.
- Duplicate endpoints across all generated files are rejected.
- Targets are never silently discarded: every generated target is placed in either `approved_targets` or `rejected_targets` with explicit sorted reasons.

## Disabled, Failed, and Unexpected-Node Handling
- Disabled hosts (`enabled: false`) and hosts that fail offline readiness (`ready=False`) **cannot** produce approved targets.
- Unexpected additional discovery nodes emit `staging.discovery.unexpected_nodes` (`WARN`) and conservatively block target approval until standalone topology is confirmed.
- Failed metric compatibility checks block approval of the affected `(host_id, exporter)` targets.

## Staging Safety Guarantees
- Authoritative forbidden production IP list is loaded directly from `staging/scripts/check_staging_safety.py` (`FORBIDDEN_PRODUCTION_IPS`) — never duplicated or weakened.
- Any generated target matching a forbidden production IP sets `staging_safe=False` and `all_approved=False`.
- Zero writes occur to `prometheus/`, `grafana/`, `targets/`, or `/opt/monitoring`.

## Test Methodology
`tests/test_staging_readiness.py` tests the full workflow offline using RFC 5737 synthetic hosts, guests, and exposition fixtures, verifying approval, rejection, LXC exclusion, duplicate/invalid handling, deterministic JSON output, secret redaction, and production-IP rejection.

## Known Limitations & Unverified Items (`NOT VERIFIED`)
- Live Proxmox API reachability, TLS CA trust, versions, and node topologies for production hosts remain `NOT VERIFIED`.
- Live `node_exporter`, `windows_exporter`, and `pve-exporter` metric payloads and label cardinality remain `NOT VERIFIED`.
- No CLI subcommand or live discovery integration is wired in Stage 1D.
