# Stage 1A — Offline Readiness Engine

## Purpose and Architecture
Stage 1A adds a deterministic, side-effect-free readiness validation layer for standalone Proxmox VE host configurations. It operates completely offline with zero network calls, zero shell execution, and zero writes to production files.

Modules added:
- `src/proxmox_mon/readiness_models.py` — immutable dataclasses (`ReadinessFinding`, `HostReadinessReport`, `MetricCompatibilityResult`) with deterministic `to_dict()` serialization and no credential fields.
- `src/proxmox_mon/readiness.py` — pure validation functions (`validate_pve_version_format`, `validate_host_readiness`, `validate_hosts_readiness`, `validate_platform_readiness`) that reuse existing validators (`validators.py`, `uid.py`) and core models (`models.py`).
- `tests/test_readiness.py` — offline `unittest` suite using synthetic RFC 5737 fixtures.

## Validation Rules
Per-host checks:
- `config.host_id` — required, valid lowercase identifier (`normalize_host_id`).
- `config.hostname` — required, valid RFC-1123 hostname (`validate_address`).
- `config.address` — required, valid IPv4/IPv6 or DNS hostname (`validate_address`).
- `config.port` — integer TCP port `1–65535` (`validate_port`).
- `config.node_name` — required, valid Proxmox node name (`validate_node_name`).
- `config.exporter_module` — required non-empty module identifier.
- `config.expected_version` — optional; if present, must match `MAJOR.MINOR[.PATCH]`.
- `config.enabled` — disabled hosts (`enabled: false`) emit `WARN` and are **never** marked `ready=True`.
- `credential.api_user`, `credential.token_name`, `credential.token_value` — validated without emitting raw values.
- `tls.verify` & `tls.ca_bundle` — TLS verification, documented insecure reason, absolute path / traversal / symlink checks (optional filesystem check via `check_ca_bundle_exists=True`).

Cross-host checks (`validate_hosts_readiness`):
- `uniqueness.host_id`, `uniqueness.address`, `uniqueness.address_port`, `uniqueness.node_name`, `uniqueness.exporter_module`.

Optional discovery alignment checks (when a `HostDiscoveryResult` snapshot is supplied):
- `discovery.reachable` — fails if host was unreachable.
- `discovery.version` — validates format and checks match against `expected_version`.
- `discovery.node_name` — verifies configured `node_name` exists in discovered nodes.

## Readiness Status Meanings
- `PASS` — check satisfies readiness requirements.
- `WARN` — non-blocking caveat in offline mode (e.g., disabled host, omitted offline credentials, documented `tls_verify: false`).
- `FAIL` — blocking defect; prevents `ready=True`.

A host report has `ready=True` **only** when `host.enabled` is `True` and zero findings have status `FAIL`.

## Offline vs. Live Readiness
- `mode="offline"` (default): validates config structure and `${ENV_VAR}` placeholder syntax without requiring live secret values. Omitted credentials emit `WARN`.
- `mode="live"`: treats missing credentials or unresolved `${ENV_VAR}` placeholders as `FAIL`.

## TLS Requirements
- `tls_verify: true` is the default and expected setting.
- Custom internal CAs should use `tls_ca_bundle` with an absolute path and no `..` segments or symlinks.
- `tls_verify: false` without `tls_insecure_reason` is a `FAIL`; with a documented reason it is a `WARN`.

## Credential Reference Format
Configuration files must use exact uppercase POSIX environment-variable placeholders:
```yaml
token_name: "${PVE_HOST_TOKEN_NAME}"
token_value: "${PVE_HOST_TOKEN_VALUE}"
```
Raw token names and values are never echoed in findings, errors, or serialized reports.

## Example Readiness Report
```json
{
  "address": "192.0.2.11",
  "expected_version": "9.1.0",
  "findings": [
    {
      "check": "config.enabled",
      "host_id": "pve-lab-01",
      "message": "Host is enabled.",
      "remediation": "",
      "status": "PASS"
    }
  ],
  "host_id": "pve-lab-01",
  "hostname": "pve-lab-01.example.test",
  "mode": "offline",
  "pve_version": null,
  "ready": true,
  "summary": {
    "fail": 0,
    "pass": 1,
    "warn": 0
  }
}
```

## Known Limitations
- Does not contact Proxmox hosts, verify TLS certificate chains over the network, or test API token permissions live.
- Metric compatibility checks (`MetricCompatibilityResult` model is defined here) will be implemented in Stage 1B.
- CLI integration (e.g., `proxmox-mon check-readiness`) is not yet wired.

## Next Implementation Milestone (Stage 1B)
- Implement offline exporter metric compatibility parser/validator returning `MetricCompatibilityResult` records (covering Linux `node_exporter`, Windows `windows_exporter` v0.29+ memory aliases, and Proxmox `pve-exporter` `host_id` labeling).
- Add staging-only target generation guard tests and optional read-only CLI subcommand for offline readiness reporting.
