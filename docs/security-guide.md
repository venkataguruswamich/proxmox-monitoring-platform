# Security Guide

## Core Security Controls
1. **Least-privilege Proxmox access:** Dedicated per-host `monitoring@pve` read-only API tokens (`Sys.Audit`, `Datastore.Audit`, and `VM.Audit`/`VM.Monitor` for future discovery). HTTP `200` does not prove least-privilege scope — admin verification is required.
2. **Read-only API enforcement:** `ProxmoxClient` enforces `GET`-only requests, `allow_redirects=False`, default TLS verification, bounded timeouts (`1–30s` in pilot), bounded retries (`0–3`), and no retry on HTTP `401`/`403`.
3. **Secret management & redaction:** Credentials belong exclusively in gitignored `.env` (`0600`) or ephemeral shell env vars. `SecretRedactingFilter` masks tokens, passwords, and `PVEAPIToken` headers across logs and reports.
4. **File & symlink safety:** Atomic writes (`0600`), private backup dirs (`0700`), `fcntl.flock` registry locking, and `ensure_not_symlink()` on sensitive inputs and outputs.
5. **Staging isolation:** `staging/scripts/check_staging_safety.py` blocks production IPs via exact `ipaddress` comparison (including IPv4-mapped IPv6).
6. **Network & firewall:** Restrict TCP `8006`, `9100`, `9182`, and `9221` strictly to approved source IPs. Never expose exporters publicly or disable Windows Defender/Firewall.

## Security Validation Tools
- `python3 scripts/secret_scan.py` — portable stdlib secret & hygiene scan (passes on 158 files).
- `bandit -r src/proxmox_mon -ll` — static security analysis (0 High, 0 Medium).
- `pip-audit -r requirements.txt` — dependency vulnerability audit (0 known vulnerabilities).
- **Gitleaks:** recommended when installed locally (currently `NOT INSTALLED` / `NOT RUN` in this environment).

## Change Approval Rule
Never modify production ACLs, firewall rules, API tokens, TLS settings, or monitoring services without explicit operator approval and a verified backup/rollback plan.
