# Security Design

## 1. Secrets Management
- **Zero hardcoded secrets** in code, YAML templates, dashboards, or reports.
- Real credentials live only in `.env` or secret files outside Git (mode `0600`, owner-only).
- `.env.example` documents required variable names without real values.
- `.gitignore` excludes `.env`, `*.secret*`, `config/hosts.yaml`, `config/pve.yml`, `backups/`, and `reports/`.
- Configuration references secrets via `${ENV_VAR}` placeholders resolved at runtime.

## 2. Log and Report Redaction
- A centralized `RedactingFilter` strips or masks values matching sensitive keys (`token`, `secret`, `password`, `api_key`, `authorization`, `bearer`) and any registered runtime secret strings before logs hit stdout or disk.
- CLI never accepts passwords or API token secrets as command-line arguments (preventing exposure via `ps` or shell history).
- CSV/JSON inventory reports omit credential fields by construction.

## 3. Least-Privilege Proxmox Access
- Each standalone Proxmox host uses its **own** dedicated monitoring account (e.g., `monitoring@pve`) with a read-only role (`PVEAuditor` or custom minimal RO privileges) and a separate API token.
- No shared token assumptions across the three hosts.
- Discovery and exporter calls only perform read-only `GET` requests.

## 4. Transport Security (TLS)
- TLS certificate verification is **enabled by default** (`tls_verify: true`) for every Proxmox host and Grafana API connection.
- Optional per-host `tls_ca_bundle` supports internal/private CAs.
- Setting `tls_verify: false` requires an explicit `tls_insecure_reason` documented in config, and emits a startup warning.

## 5. Network and Firewall Controls
- Guest exporters must listen only on the required port (`9100` for `node_exporter`, `9182` for `windows_exporter`).
- Firewall rules restrict inbound exporter traffic **solely to the monitoring server IP `192.168.10.23`**.
- Automation never disables Linux firewalls (`ufw`/`nftables`/`iptables`) or Windows Firewall globally.
- `pve_exporter` container should run as a non-root user where supported by the image.

## 6. Operational Safety Guards
- Protected Grafana dashboard UIDs (explicitly including `10347`) cannot be overwritten or deleted without explicit override approval.
- All mutating commands support `--dry-run` and prompt for confirmation unless `--yes` is passed.
- Atomic writes + timestamped backups allow deterministic rollback via `proxmox-mon rollback`.
- Stopped VMs and LXCs are never started automatically; `pct mount` is never run periodically.
