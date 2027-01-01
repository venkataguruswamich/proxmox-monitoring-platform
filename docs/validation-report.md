# Validation report

Run 2026-12-31 on the monitoring host `EXFSERGRAFANL1`, in throwaway containers, on the tree committed as `05d2804` (based on `b679d78`).
All data synthetic. No live Proxmox, Prometheus or Grafana was contacted.

| Test | Result | Evidence |
| --- | --- | --- |
| Unit and integration tests | PASS | 229 tests, `OK` |
| Staging tests | PASS | 7 tests, `OK` |
| Prometheus configuration | PASS | `promtool check config`: example and staging |
| Alert rules | PASS | `promtool check rules` on 9 files; `promtool test rules` `SUCCESS` |
| Dashboard JSON | PASS | `validated: 6` |
| Isolated end-to-end | PASS | 27/27 checks on pve-exporter 3.4.3 and on 3.12.0 |
| YAML / JSON syntax | PASS | `validate_all.sh` step 6 |
| Ruff 0.17.8, ShellCheck | PASS | no findings |
| Gitleaks 8.28.0 | PASS | history: 25 commits, no leaks; working tree: no leaks |
| Bandit (`-ll`) | PASS | 0 medium, 0 high; 9 low below the gate |
| pip-audit `-r requirements.txt` | PASS | no known vulnerabilities (resolves the newest allowed versions) |
| Installed `requests` 2.31.0 on this host | FAIL (environment) | advisories PYSEC-2026-1872, -1873, -2275; fixed by 2.33.0 |
| `git diff --check` | PASS | no output |
| GitHub Actions CI | PASS | [run 52988214311](https://github.com/venkataguruswamich/proxmox-monitoring-platform/actions/runs/52988214311) on `05d2804` |
| Staging Docker Compose | CONFIG ONLY | `docker compose config` valid; stack not started |
| Live infrastructure | BLOCKED | needs `APPROVE STAGE 8` |

The old stale-metric expression was temporarily restored in a scratch copy: the new rule tests
failed, confirming they detect that defect.

## Follow-up run 2027-01-01

After the deployment-guide fixes: `validate_all.sh` PASS (232 unit tests, 7 staging tests, promtool
config, rules and rule tests, 6 dashboards), Ruff 0.17.8, Bandit (`-ll`), `pip-audit -r
requirements.txt` and `git diff --check` PASS. A merge of the live `prometheus.yml`, written to a
temporary copy, passed `promtool check config`. The isolated end-to-end test, Gitleaks and
ShellCheck were not rerun. The deployment commands have still not been run end to end.

## Reproducing the isolated end-to-end test
Needs local images `prom/prometheus:v3.13.7`, `grafana/grafana:13.4.0`, `python:3.12-slim`,
`openssl`, and pve-exporter 3.4.3 in a Python 3.12 virtual environment:

```bash
python3 -m venv /tmp/pve-venv && /tmp/pve-venv/bin/pip install prometheus-pve-exporter==3.4.3
PVE_EXPORTER_SITE=/tmp/pve-venv/lib/python3.12/site-packages python3 tests/integration/run_isolated.py
```

It creates `pmp-it-*` containers sharing one `--network none` namespace and removes them.
`ALERTMANAGER_DIR=<unpacked Alertmanager 0.28.1 release>` enables the fault and routing scenarios;
`PVE_EXPORTER_IMAGE=<local image>` tests another exporter version.

Path tested: fake Proxmox API → pve-exporter → Prometheus (shipped example config) →
Grafana 13.4.0, plus mock node and Windows exporters, and Alertmanager → local webhook.

Results: all 6 jobs up; `pve_up` carries `host_id`; `cluster=0` removes `pve_up`; no duplicate
series; 19/19 rules healthy; all 59 panel queries return data through Grafana; all 19 alerts fire
and are delivered; `critical` and `warning` reach their receivers; host-down suppresses the node
exporter notification; a stopped VM raises no guest alert. Scenarios shorten every `for` to 4s;
the real durations are covered by the `promtool` tests.

## Not covered
Real exporters and hardware, browser rendering, real notification receivers, upgrade of an existing
Prometheus, and the deployment commands.
