# Troubleshooting Guide

Use safe, read-only diagnostics first. Never delete data, reset repositories, or restart production services without explicit authorization.

## Git & Repository
| Symptom | Likely Cause | Safe Diagnostic | Action |
| --- | --- | --- | --- |
| Clone / auth failure | Invalid credentials or network | `git remote -v` | Verify GitHub access/token |
| Wrong branch / dirty tree | Uncommitted local edits | `git status -sb && git branch -a` | Preserve edits before switching branches |
| Merge conflict | Divergent branch history | `git diff --name-only --diff-filter=U` | Resolve manually; rerun tests |

## Python & CLI
| Symptom | Likely Cause | Safe Diagnostic | Action |
| --- | --- | --- | --- |
| `proxmox-mon: command not found` | `.venv` inactive or not installed | `which proxmox-mon` | Activate `.venv` or use `PYTHONPATH=src python3 -m proxmox_mon.cli` |
| `ModuleNotFoundError` | Missing deps | `pip list` | Run `pip install -r requirements.txt` |
| Symlink / permission error (exit `2`) | Symlinked input/output path | `ls -la <path>` | Point to a regular file; never bypass `ensure_not_symlink` |

## Proxmox API & Authentication
| Symptom | Likely Cause | Safe Diagnostic | Action |
| --- | --- | --- | --- |
| TLS verification failed | Missing/untrusted CA bundle | `proxmox-mon api-pilot-preflight --config config/hosts.yaml --host-id <id>` | Install valid CA bundle; keep `tls_verify: true` |
| HTTP `401` / `403` | Expired token or missing RO privilege | Check preflight & admin role bindings | Rotate token / confirm `Sys.Audit` & `Datastore.Audit` (admin approval required) |
| HTTP `302` redirect rejected | Proxy/HTTP redirect | Inspect endpoint URL & port `8006` | Connect directly to HTTPS `:8006` |

## Exporters, Prometheus & Grafana
| Symptom | Likely Cause | Safe Diagnostic | Action |
| --- | --- | --- | --- |
| Exporter connection refused | Service stopped or firewall blocking | Check service status & ACLs (approved window) | Restrict port (`9100`/`9182`/`9221`) to monitoring server |
| Invalid Prometheus YAML | Syntax or duplicate job | `proxmox-mon prometheus-readiness` & `promtool check config` | Fix YAML before reloading |
| Target `DOWN` / scrape timeout | Network/ACL or slow host | Prometheus `/targets` UI | Verify connectivity and timeout bounds |
| Missing metrics / `No data` | Exporter version mismatch (e.g., Windows v0.29+ memory aliases) | `metric_compatibility.py` | Confirm metric names in [metric-compatibility-matrix.md](metric-compatibility-matrix.md) |
| Grafana panel error | Wrong datasource UID | `proxmox-mon validate-dashboards` | Map to real Prometheus datasource UID |
| Secret scan / Bandit / `pip-audit` failure | Inline secret, unsafe call, or vulnerable dep | Review exact file/line in tool output | Move secrets to env vars; upgrade affected package |
