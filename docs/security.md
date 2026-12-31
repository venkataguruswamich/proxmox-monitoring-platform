# Security

## API tokens and least privilege
- One dedicated `monitoring@pve` token per host, role `PVEAuditor`, privilege separation on.
- A successful request does not prove the scope is minimal: review `pveum user permissions`.
- Set an expiry and a rotation owner. Revoke on suspicion.

## Secret management
- Real values live only in gitignored files (`.env`, `config/pve.yml`, `config/hosts.yaml`), mode `0600`.
- Do not pass secrets as command-line arguments. The CLI redacts tokens in logs and reports.
- Synthetic values only in tests and fixtures.

## TLS
Verification stays on. The CLI rejects redirects and uses GET only, with bounded timeouts and no
retry on 401/403. The isolated test uses `verify_ssl: false` solely against its own throwaway
certificate inside a container with no network; never copy that setting.

## Network
| Port | Allow from |
| ---: | --- |
| 8006 | monitoring server |
| 9221 | Prometheus (keep on loopback or a private container network if possible) |
| 9100, 9182 | Prometheus server IP only |
| 3000, 9090 | administrators |

- Exporters have no authentication by default. Never expose them to untrusted networks.
- node_exporter's default is all interfaces: set `--web.listen-address`.
- The windows_exporter installer opens a firewall exception to any address unless `REMOTE_ADDR` is set.
- `--web.enable-lifecycle` lets anyone who reaches 9090 reload or stop Prometheus.

## Access control
Use Grafana roles (Viewer by default); no anonymous access in real deployments. Prometheus has no
built-in roles: restrict it at the network or proxy.

## Scanning
```bash
python3 scripts/secret_scan.py
gitleaks git . && gitleaks dir .
bandit -r src/proxmox_mon -ll
pip-audit -r requirements.txt
```
`requirements.txt` requires `requests>=2.33.0` because older releases have published advisories.
System-packaged copies can be older: check the installed version.

## File permissions
Credentials, registries, reports and backups are `0600`. Target, rule and dashboard files hold no
secrets and are `0644` so Prometheus and Grafana can read them.

## Public repository hygiene
Older stage documents and some tests contain real-looking internal IP addresses and hostnames, and
Git history retains them. Decide whether to replace them with placeholders before publishing or
sharing. Examples added by this work use documentation addresses (`192.0.2.x`).

## Backup, rollback and approval
Back up before every change ([rollback.md](rollback.md)). No change to ACLs, firewalls, tokens, TLS
or monitoring services without the infrastructure owner's approval and a change window.
