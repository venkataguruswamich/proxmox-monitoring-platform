# Troubleshooting

Check first, change second. Restarting or reloading a service is never the first step.
`PQL:` marks a query to run in the Prometheus UI.

| Symptom | Likely cause | Safe check | Correction |
| --- | --- | --- | --- |
| Target `DOWN` | service stopped, firewall, wrong address | **Status → Targets** error text; `curl -m 5 http://<IP>:<PORT>/metrics` from the Prometheus server | fix the failing layer |
| Proxmox exporter unavailable (`PveExporterDown`) | service down or wrong address in relabel/static target | `systemctl status pve-exporter`; `curl -s 127.0.0.1:9221/metrics \| head` | fix unit or address |
| API authentication failure (401/403) | wrong token name/secret, expired, missing ACL | `journalctl -u pve-exporter -n 50`; `pveum user permissions monitoring@pve` | correct `pve.yml`; with privilege separation the **token** needs the ACL too |
| TLS certificate error | CA not trusted, or name/IP not in certificate | `openssl s_client -connect <PVE>:8006 -CAfile <CA> </dev/null` | trust the CA or use the certificate's name. Do not set `verify_ssl: false` |
| All Proxmox metrics missing | `cluster=0` | config `params`; `curl` `/pve?...&cluster=1` | set `cluster: ["1"]` |
| Metrics present, no `host_id` | label missing in `pve_hosts.json` | PQL: `pve_up` | add `host_id` |
| VM metrics missing from `pve_up` | token lacks access to that VM | PQL: `count(pve_up{id=~"qemu/.*"})` versus the Proxmox UI | extend the read-only ACL |
| VM exporter metrics missing | no target (no guest IP) | output of `sync-targets --output-dir ./targets-review` lists unresolved guests (reads the live API) | install guest agent or set `static_ip` override |
| Linux exporter unavailable | service or firewall | `systemctl status node_exporter`; `ss -ltnp \| grep 9100` | fix listen address (loopback is not reachable remotely) |
| Windows exporter unavailable | service, firewall, `REMOTE_ADDR` | `Get-Service windows_exporter`; `Test-NetConnection <IP> -Port 9182` | fix firewall scope |
| Windows dashboard "No data" | `memory` collector off, or other exporter version | `curl .../metrics \| grep windows_memory_` | enable the collector; match 0.29.2 |
| Grafana datasource failure | wrong URL or network | datasource **Save & test** | fix URL |
| Panels show N/A | wrong datasource selected, filter excludes all, query empty | selector; variables set to *All*; run the query in Prometheus | select the right datasource |
| Alert not firing | rule not loaded, `for` not elapsed, suppressed | **Alerts** page; PQL: the rule expression | load rules; see [alert limits](architecture.md#alerts) |
| Alert fires but nobody is told | no Alertmanager | **Status → Runtime** | configure routing |
| `GuestExporterStaleMetrics` unexpected | target removed while VM runs, or CPU collector off | PQL: `up{guest_id="vm-<ID>"}` | restore target or collector; clears within 24h |
| `PrometheusTargetMissing` after planned removal | expected | PQL: `up` | clears within 1h |
| Alerts firing twice | all-in-one example loaded with `rules/` | `rule_files` | load only one |
| File discovery not loading | unreadable permissions, bad path, bad JSON | `ls -l`; `python3 -m json.tool <file>`; Prometheus log | fix ownership or JSON |
| YAML validation failure | indentation, duplicate key or job | `promtool check config` | fix the reported line |
| PromQL error | syntax, unsupported function | `promtool check rules` | fix the expression |
| Permission error / exit `2` from CLI | symlinked or unwritable path | `ls -la <path>` | use a regular file; do not bypass the check |
| Service startup failure | bad flag, port in use, unreadable config | `journalctl -u <unit> -n 50`; `ss -ltnp` | fix the cause |

## Repository and Python
| Symptom | Fix |
| --- | --- |
| Dirty tree before switching branch | commit or stash; never `git clean -fd` blindly |
| `ModuleNotFoundError` | activate `.venv` or set `PYTHONPATH=src` |
| Test "is stale" for rules or dashboards | regenerate from the generators |
