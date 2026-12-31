# Stage 2 — Unified Offline Readiness CLI

## Purpose
Stage 2 integrates the Stage 1 readiness modules into a single, safe, offline CLI command (`proxmox-mon readiness`) without duplicating validation logic or introducing live infrastructure access.

Modules added/updated:
- `src/proxmox_mon/unified_readiness.py` — Orchestrates `config.load_config`, `readiness.validate_hosts_readiness`, `metric_compatibility.validate_exporter_metrics`, and `staging_readiness.run_staging_readiness_workflow`.
- `src/proxmox_mon/cli.py` — Adds the `readiness` subcommand.
- `tests/test_unified_readiness.py` — Automated unit and CLI tests covering parsing, validation, exit codes, determinism, secret redaction, symlink rejection, and zero-network guarantees.

## Invocation
Run from the repository root with `PYTHONPATH=src` (or via `proxmox-mon` after installing the package):

```bash
PYTHONPATH=src python3 -m proxmox_mon.cli readiness --config config/hosts.example.yaml --mode offline
```

Both global and subcommand `--config` placement are supported:
- `proxmox-mon readiness --config config/hosts.example.yaml --mode offline`
- `proxmox-mon --config config/hosts.example.yaml readiness --mode offline`

## Supported Arguments
| Argument | Default | Description |
| --- | --- | --- |
| `--config PATH` | `config/hosts.yaml` | Path to Proxmox hosts YAML configuration (loaded with `require_secrets=False`). |
| `--mode offline` | `offline` | Execution mode. Only `offline` is accepted in Stage 2; live probing is intentionally deferred. |
| `--discovery-json PATH` | *(none)* | Optional local JSON discovery fixture for offline staging target validation. |
| `--metric-fixture HOST_ID:EXPORTER=PATH` | *(none)* | Repeatable local Prometheus exposition fixture for metric compatibility validation. |
| `--exporter-version EXPORTER=VERSION` | *(none)* | Repeatable expected exporter version pin (e.g., `node_exporter=1.10.2`). |
| `--check-ca-bundle-exists` | `false` | Verify configured `tls_ca_bundle` paths exist as regular non-symlink files. |
| `--strict` | `false` | Treat `WARN` status (e.g., missing metric fixtures, skipped staging, disabled hosts) as failure (exit `1`). |
| `--format {text,json}` | `text` | Human-readable summary (`text`) or deterministic machine-readable JSON (`json`). |
| `--output PATH` | *(stdout)* | Optional path to save the rendered report atomically with mode `0600`. |

## Example Offline Execution

### Human-Readable Output (`--format text`)
```bash
PYTHONPATH=src python3 -m proxmox_mon.cli readiness \
  --config config/hosts.example.yaml \
  --mode offline
```
```text
Proxmox Unified Readiness Report (mode=offline)
Config: config/hosts.example.yaml
Overall Status: FAIL (passed=False, strict=False)
Metrics Validation: NOT_PROVIDED
Staging Validation: SKIPPED
Findings Summary: PASS=24 WARN=10 FAIL=4

Hosts:
  - exfservps1 (192.0.2.11): ready=True [PASS=10 WARN=2 FAIL=0]
  - pve-host2 (192.0.2.12): ready=False [PASS=7 WARN=3 FAIL=2]
  - pve-host3 (192.0.2.13): ready=False [PASS=7 WARN=3 FAIL=2]
```
*(Exit code `1`: `config/hosts.example.yaml` intentionally includes placeholder values `VERIFY_HOSTNAME_HOST2`/`VERIFY_HOSTNAME_HOST3` and duplicate `VERIFY_NODE_NAME` for operator replacement.)*

### Machine-Readable Output (`--format json`)
```bash
PYTHONPATH=src python3 -m proxmox_mon.cli readiness \
  --config config/hosts.example.yaml \
  --mode offline \
  --format json
```
Abbreviated output:

```text
{
  "config_path": "config/hosts.example.yaml",
  "findings": [...],
  "host_reports": [...],
  "metric_reports": [],
  "metrics_status": "NOT_PROVIDED",
  "mode": "offline",
  "overall_status": "FAIL",
  "passed": false,
  "staging_status": "SKIPPED",
  "staging_summary": null,
  "strict": false,
  "summary": {
    "findings_fail": 4,
    "findings_pass": 24,
    "findings_warn": 10,
    "hosts_failed": 2,
    "hosts_ready": 1,
    "hosts_total": 3,
    "metric_checks_failed": 0,
    "metric_checks_total": 0
  }
}
```

## Exit Codes
| Code | Meaning |
| --- | --- |
| `0` | Success (`PASS`, or `WARN` when `--strict` is not set). |
| `1` | Validation failure (`FAIL` in host readiness, metric compatibility, or staging safety; or `WARN` when `--strict` is set). |
| `2` | Execution/configuration/input error (missing config, invalid YAML/JSON, malformed CLI option, symlink fixture path, unsupported `--mode`). |

## Safety Boundaries
- Strictly offline (`--mode offline` only); zero live Proxmox API calls or network sockets.
- Missing metric fixtures produce `metrics_status: "NOT_PROVIDED"` and a `WARN` finding — never silently treated as `PASS`.
- Missing discovery JSON produces `staging_status: "SKIPPED"` and a `WARN` finding — never silently treated as `PASS`.
- Symlink fixture paths are rejected via `ensure_not_symlink`.
- Secret values are never logged or embedded in JSON/text reports; any `--output` file is written with mode `0600`.
- Reuses `staging/scripts/check_staging_safety.py` (`FORBIDDEN_PRODUCTION_IPS`) unchanged.
- Never modifies Prometheus, Grafana, targets, Docker services, or remote hosts.

## Known Limitations & Deferred Features
- Live Proxmox API readiness probing (`api_readiness.py`) is intentionally **not** exposed on the CLI in Stage 2 and requires a future separately approved stage with explicit opt-in controls.
- Live Proxmox connectivity, TLS CA trust, least-privilege token roles, real exporter metric payloads, and alert firing remain `NOT VERIFIED`.
