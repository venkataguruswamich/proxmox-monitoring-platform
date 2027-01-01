# Configuration guide

Every `192.0.2.x` address is a **placeholder**. Copy examples to the gitignored real file names;
never edit credentials into a tracked file.

## Prometheus: `config/prometheus.yml.example`
**Purpose:** scrape jobs and rule files. **Merge** into an existing config; do not overwrite it.

| Field | Meaning | Safe default / change |
| --- | --- | --- |
| `global.scrape_interval` | how often to scrape | 30s |
| `rule_files` | 4 rule files | paths on your server |
| `pve-exporter` job | exporter self-health | set the exporter address |
| `proxmox-pve.params.cluster` | cluster-wide collectors | **must be `"1"`** |
| `proxmox-pve.params.node` | per-node collectors (onboot, replication) | `"1"` |
| `relabel_configs` last step | where the exporter listens | replace `pve-exporter:9221` (Docker name) |

Common mistakes: `cluster: ["0"]`; leaving `pve-exporter:9221` when Prometheus is not on the same
Docker network; loading both `config/alert_rules.yml.example` and `prometheus/rules/`.

Validate (paths must exist as written): `promtool check config prometheus.yml`

## Proxmox exporter: `config/pve.yml.example`
**Purpose:** one credential module per host.

| Field | Meaning |
| --- | --- |
| module name (`pve_...`) | must equal `exporter_module` in `pve_hosts.json` |
| `user`, `token_name`, `token_value` | read-only API token |
| `verify_ssl` | keep `true` |

Common mistakes: expecting `${VARIABLES}` to be expanded (pve-exporter reads plain YAML);
putting the `user@realm!name` form in `token_name` (only the name goes there).
Keep the real file `0600`, owned by the exporter user.

## Proxmox targets: `prometheus/pve_hosts.example.json`
**Purpose:** file discovery for `proxmox-pve`. Maintained by hand; `sync-targets` does not write it.
Change the address, `host_id` and `exporter_module`. `host_id` **must** match `hosts.yaml`.
Validate: `python3 -m json.tool pve_hosts.json`

## Generated discovery files
`linux.json`, `windows.json`, `proxmox-nodes.json` come from `proxmox-mon sync-targets`
(needs live API access). Existing targets are kept unless `--allow-remove` is given.
Validate: `proxmox-mon prometheus-readiness --prometheus-config <file> --targets-dir <dir>`

## Host registry: `config/hosts.example.yaml`
`monitoring.*` holds URLs and directories; each `proxmox_hosts[]` entry needs `host_id`,
`address`, `port`, `node_name`, token placeholders `${ENV}` (expanded by this CLI),
`exporter_module`, `tls_verify: true`, and `enabled` (leave `false` until verified).
Validate: `proxmox-mon --config config/hosts.yaml health-check`

## Scrape profiles: `config/profiles.example.yaml`
Ports, intervals and `environment` label per OS, with optional per-host and per-guest overrides
(for example `static_ip` when the guest agent cannot report an address).

## Linux and Windows exporters: `config/exporters.example.yaml`
Pinned versions, collectors and listen address used for **planning** only.

| Setting | Effect |
| --- | --- |
| `127.0.0.1` (default) | only the same machine can scrape. Right for an exporter co-located with Prometheus |
| the machine's management IP | a remote Prometheus can scrape; **requires** a firewall rule for its IP |
| `0.0.0.0` | all interfaces; the planner warns. Avoid |

Remote example: `config/exporters.remote-scrape.example.yaml`, or per machine
`plan-exporter-install ... --listen-address 192.0.2.101`.
These profiles do not configure anything by themselves; the real settings are the service flags in
the [deployment guide](deployment-guide.md).

## Alert rules
Edit thresholds in `AlertThresholds` (`src/proxmox_mon/alert_rules.py`), regenerate, and run:

```bash
PYTHONPATH=src python3 -c "from proxmox_mon.alert_rules import write_all_alert_rules as w; w('prometheus/rules')"
chmod 644 prometheus/rules/*.yml
promtool check rules prometheus/rules/*.yml
promtool test rules tests/prometheus/alerts_test.yml
```

Also update `staging/prometheus/alerts/` and `config/alert_rules.yml.example`; tests report drift.

## Grafana datasource
Dashboards use a `${datasource}` variable, so any Prometheus datasource UID works.
`grafana/provisioning/datasources/prometheus.example.yaml` shows provisioning; if a Prometheus
datasource already exists, use it instead of creating another.
To pin a UID instead: `proxmox-mon sync-dashboards --datasource-uid <uid>`.
Validate: `proxmox-mon validate-dashboards --dir grafana/dashboards`
