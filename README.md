# Enterprise Proxmox Centralized Monitoring Platform

## 1. About the Project

One place to see the health of several standalone **Proxmox VE** hosts and everything on them,
with shared history, alert rules and dashboards.

| Monitored | How |
| --- | --- |
| Proxmox VE hosts | PVE Exporter (API) and Node Exporter |
| VMs and LXC containers | PVE Exporter, as the hypervisor sees them |
| Linux nodes | Node Exporter |
| Windows nodes | Windows Exporter |

**Stack:** Prometheus 3.13.7, Grafana 13.4.0, PVE Exporter, Node Exporter 1.10.2,
Windows Exporter 0.29.2, and the `proxmox-mon` Python CLI.

> **Status:** validated offline and in isolated containers only. It is **not yet deployed**; the
> commands below that change a server need approval and a change window.

## 2. Architecture

![Proxmox Monitoring Architecture](docs/architecture.svg)

- **PVE Exporter** reads each Proxmox API with a read-only token and reports hosts, VMs and LXCs.
- **Node Exporter** (`:9100`) and **Windows Exporter** (`:9182`) report operating system metrics.
- **Prometheus** (`:9090`) scrapes the exporters every 30 seconds, stores the data and evaluates 19 alert rules.
- **Grafana** (`:3000`) queries Prometheus and shows 6 dashboards.
- **Python CLI** discovers guests and writes target files. Alert notifications need Alertmanager, which is not deployed.

## 3. Complete Repository Structure & File-by-File Explanation

<details>
<summary>Full directory tree (204 files, click to expand)</summary>

```text
proxmox-monitoring-platform/
├── .github/
│   └── workflows/
│       └── ci-security.yml
├── config/
│   ├── alert_rules.yml.example
│   ├── alertmanager.yml.example
│   ├── exporters.example.yaml
│   ├── exporters.remote-scrape.example.yaml
│   ├── hosts.example.yaml
│   ├── profiles.example.yaml
│   ├── prometheus.yml.example
│   └── pve.yml.example
├── deploy/
│   ├── new-server/
│   │   └── docker-compose.yml
│   ├── add_pve_module.py
│   ├── compose.override.yml
│   ├── grafana-dashboards.yml
│   ├── linux.json
│   ├── merge_prometheus.py
│   ├── proxmox-nodes.json
│   ├── pve_hosts.json
│   └── windows.json
├── docs/
│   ├── CHANGELOG.md
│   ├── architecture.md
│   ├── architecture.svg
│   ├── configuration.md
│   ├── deployment-guide.md
│   ├── exporter-installation.md
│   ├── exporter-integrity-design.md
│   ├── final-pre-push-security-and-git-review.md
│   ├── full-project-build-and-validation-report.md
│   ├── grafana-integration.md
│   ├── implementation-plan.md
│   ├── installation-guide.md
│   ├── installation.md
│   ├── local-staging-architecture.md
│   ├── local-staging-validation.md
│   ├── metric-compatibility-matrix.md
│   ├── pre-deployment-audit.md
│   ├── production-prerequisites.md
│   ├── production-readiness-gap-report.md
│   ├── production-rollout-approval-matrix.md
│   ├── project-roadmap.md
│   ├── project-status.md
│   ├── prometheus-integration.md
│   ├── repository-structure.md
│   ├── rollback-guide.md
│   ├── rollback.md
│   ├── runbook.md
│   ├── security-design.md
│   ├── security-guide.md
│   ├── security-review.md
│   ├── security.md
│   ├── stage-0-configuration-review.md
│   ├── stage-0-readiness-checklist.md
│   ├── stage-1-final-review.md
│   ├── stage-1a-offline-readiness.md
│   ├── stage-1b-metric-compatibility.md
│   ├── stage-1c-mocked-api-readiness.md
│   ├── stage-1d-staging-target-validation.md
│   ├── stage-2-unified-readiness.md
│   ├── stage-3-inventory-audit.md
│   ├── stage-4a-api-pilot-preparation.md
│   ├── stage-4b-admin-prerequisites.md
│   ├── stage-4b-readiness-audit.md
│   ├── stage-5-exporter-coverage.md
│   ├── stage-6-prometheus-integration.md
│   ├── stage-8-plan.md
│   ├── staged-rollout-plan.md
│   ├── staging-metric-results.md
│   ├── staging-runtime-validation.md
│   ├── staging-security-review.md
│   ├── test-strategy.md
│   ├── troubleshooting-guide.md
│   ├── troubleshooting.md
│   └── validation-report.md
├── exporters/
│   ├── README.md
│   ├── checksums.example.sha256
│   └── registry.example.json
├── grafana/
│   ├── dashboards/
│   │   ├── proxmox-exporter-health.json
│   │   ├── proxmox-infrastructure-overview.json
│   │   ├── proxmox-linux-vms.json
│   │   ├── proxmox-node-overview.json
│   │   ├── proxmox-prometheus-monitoring.json
│   │   └── proxmox-windows-vms.json
│   ├── provisioning/
│   │   ├── dashboards/
│   │   │   └── dashboards.example.yaml
│   │   └── datasources/
│   │       └── prometheus.example.yaml
│   └── README.md
├── inventory/
│   ├── README.md
│   └── inventory.example.json
├── prometheus/
│   ├── rules/
│   │   ├── linux-alerts.yml
│   │   ├── monitoring-alerts.yml
│   │   ├── proxmox-alerts.yml
│   │   └── windows-alerts.yml
│   ├── file_sd.example.yml
│   └── pve_hosts.example.json
├── scripts/
│   ├── stage8/
│   │   ├── pve_node.sh
│   │   └── verify_live.sh
│   ├── secret_scan.py
│   └── validate_all.sh
├── src/
│   └── proxmox_mon/
│       ├── __init__.py
│       ├── alert_rules.py
│       ├── api_pilot.py
│       ├── api_readiness.py
│       ├── artifact_integrity.py
│       ├── cli.py
│       ├── config.py
│       ├── dashboard_generator.py
│       ├── dashboard_models.py
│       ├── dashboard_registry.py
│       ├── dashboard_sync.py
│       ├── exporter_coverage.py
│       ├── exporter_executor.py
│       ├── exporter_models.py
│       ├── exporter_planner.py
│       ├── exporter_profiles.py
│       ├── exporter_registry.py
│       ├── exporter_rollback.py
│       ├── exporter_validator.py
│       ├── fs_utils.py
│       ├── grafana_client.py
│       ├── host_registry.py
│       ├── inventory_audit.py
│       ├── logging_utils.py
│       ├── metric_compatibility.py
│       ├── models.py
│       ├── profile_manager.py
│       ├── prometheus_readiness.py
│       ├── proxmox_client.py
│       ├── readiness.py
│       ├── readiness_models.py
│       ├── reports.py
│       ├── staging_readiness.py
│       ├── target_generator.py
│       ├── target_sync.py
│       ├── uid.py
│       ├── unified_readiness.py
│       └── validators.py
├── staging/
│   ├── fixtures/
│   │   └── inventory.json
│   ├── grafana/
│   │   └── provisioning/
│   │       ├── dashboards/
│   │       │   └── dashboards.yaml
│   │       └── datasources/
│   │           └── prometheus.yaml
│   ├── mock_exporters/
│   │   └── server.py
│   ├── prometheus/
│   │   ├── alerts/
│   │   │   ├── linux-alerts.yml
│   │   │   ├── monitoring-alerts.yml
│   │   │   ├── proxmox-alerts.yml
│   │   │   └── windows-alerts.yml
│   │   ├── file_sd/
│   │   │   ├── linux.json
│   │   │   ├── proxmox-nodes.json
│   │   │   ├── pve_hosts.json
│   │   │   └── windows.json
│   │   └── prometheus.yml
│   ├── scripts/
│   │   └── check_staging_safety.py
│   ├── tests/
│   │   └── test_staging.py
│   ├── README.md
│   ├── docker-compose.yml
│   └── image-inventory.md
├── tests/
│   ├── fixtures/
│   │   └── metrics/
│   │       ├── pve_exporter_3.4.3.prom
│   │       └── windows_exporter_0.29.2.prom
│   ├── integration/
│   │   ├── fake_pve_api.py
│   │   ├── run_isolated.py
│   │   └── webhook_sink.py
│   ├── prometheus/
│   │   └── alerts_test.yml
│   ├── __init__.py
│   ├── test_add_pve_module.py
│   ├── test_alert_rules.py
│   ├── test_api_pilot.py
│   ├── test_api_readiness.py
│   ├── test_artifact_integrity.py
│   ├── test_cli.py
│   ├── test_config.py
│   ├── test_config_consistency.py
│   ├── test_dashboard_generator.py
│   ├── test_dashboard_registry.py
│   ├── test_dashboard_sync.py
│   ├── test_defect_remediation.py
│   ├── test_deploy_files.py
│   ├── test_end_to_end_integration.py
│   ├── test_exporter_coverage.py
│   ├── test_exporter_executor_validator.py
│   ├── test_exporter_planner.py
│   ├── test_exporter_profiles.py
│   ├── test_exporter_registry_rollback.py
│   ├── test_fs_utils.py
│   ├── test_grafana_client.py
│   ├── test_host_registry.py
│   ├── test_inventory_audit.py
│   ├── test_logging_utils.py
│   ├── test_metric_compatibility.py
│   ├── test_permissions.py
│   ├── test_profile_manager.py
│   ├── test_prometheus_readiness.py
│   ├── test_proxmox_client.py
│   ├── test_readiness.py
│   ├── test_readme.py
│   ├── test_reports.py
│   ├── test_repository_hygiene.py
│   ├── test_stage8_script.py
│   ├── test_staging_readiness.py
│   ├── test_target_generator.py
│   ├── test_target_sync.py
│   ├── test_uid.py
│   ├── test_unified_readiness.py
│   └── test_validators.py
├── .env.example
├── .gitignore
├── README.md
├── pyproject.toml
└── requirements.txt
```

</details>

<details>

**Files marked "Generated"** are produced by code: change the generator, and tests fail if the
output differs.

#### Root

| File / Folder | Purpose | When to Edit |
| --- | --- | --- |
| `README.md` | This guide | Deployment steps or structure change |
| `pyproject.toml` | Package metadata, `proxmox-mon` entry point, lint rules | New dependency or release |
| `requirements.txt` | Runtime dependencies | Together with `pyproject.toml` |
| `.env.example` | Template for local CLI secrets | A new variable is needed; never add real values |
| `.gitignore` | Keeps secrets and runtime files out of Git | A new secret or output file appears |
| `.github/workflows/ci-security.yml` | CI: tests, promtool, lint, security scans | Changing what CI enforces |

#### `config/`: example configuration (copy, never put real values here)

| File / Folder | Purpose | When to Edit |
| --- | --- | --- |
| `hosts.example.yaml` | Proxmox host list for the CLI | Copy to `config/hosts.yaml` and set real hosts |
| `profiles.example.yaml` | Per-host and per-guest exporter module overrides | A guest needs non-default settings |
| `prometheus.yml.example` | Scrape jobs and rule files that get merged into production | Adding a job or changing intervals |
| `pve.yml.example` | PVE Exporter credential layout | Reference only; real `pve.yml` stays on the server |
| `alertmanager.yml.example` | Alert routing by severity | Deploying Alertmanager |
| `alert_rules.yml.example` | All 19 rules in one file (generated) | Never by hand; do not load with `rules/` as well |
| `exporters.example.yaml` | Exporter install profiles, local listen address | Planning exporter installs |
| `exporters.remote-scrape.example.yaml` | Profiles with a network listen address | Planning installs that Prometheus scrapes remotely |

#### `prometheus/`: alert rules and discovery examples

| File / Folder | Purpose | When to Edit |
| --- | --- | --- |
| `rules/proxmox-alerts.yml` | Host, storage and exporter alerts | Generated: edit `alert_rules.py` |
| `rules/linux-alerts.yml` | Linux guest alerts | Generated: edit `alert_rules.py` |
| `rules/windows-alerts.yml` | Windows guest alerts | Generated: edit `alert_rules.py` |
| `rules/monitoring-alerts.yml` | Missing, failing and slow scrapes | Generated: edit `alert_rules.py` |
| `file_sd.example.yml` | File discovery example | Reference only |
| `pve_hosts.example.json` | Proxmox target file example | Reference only |

#### `grafana/`: dashboards and provisioning

| File / Folder | Purpose | When to Edit |
| --- | --- | --- |
| `proxmox-infrastructure-overview.json` | All hosts at a glance | Generated: edit `dashboard_generator.py` |
| `proxmox-node-overview.json` | One Proxmox host | Generated: edit `dashboard_generator.py` |
| `proxmox-linux-vms.json` | Linux guests | Generated: edit `dashboard_generator.py` |
| `proxmox-windows-vms.json` | Windows guests | Generated: edit `dashboard_generator.py` |
| `proxmox-prometheus-monitoring.json` | Prometheus health | Generated: edit `dashboard_generator.py` |
| `proxmox-exporter-health.json` | Which exporters answer | Generated: edit `dashboard_generator.py` |
| `provisioning/datasources/prometheus.example.yaml` | Datasource, UID `prometheus` | Setting up a new server |
| `provisioning/dashboards/dashboards.example.yaml` | Dashboard provider example | Reference only |
| `README.md` | Grafana notes | Provisioning changes |

#### `deploy/`: what goes onto the monitoring server

| File / Folder | Purpose | When to Edit |
| --- | --- | --- |
| `compose.override.yml` | Mounts rules, targets and dashboards into the existing stack | Server paths change |
| `new-server/docker-compose.yml` | Base stack for a new server only | Image versions or ports change |
| `merge_prometheus.py` | Merges project jobs into the live `prometheus.yml` | Merge behaviour changes |
| `add_pve_module.py` | Adds a node token and CA to PVE Exporter | Token or CA handling changes |
| `grafana-dashboards.yml` | Grafana provider for the Proxmox folder | Folder name or path changes |
| `pve_hosts.json` | API targets (ships with `.6` only) | Edit the server copy in `/opt/monitoring/pmp/targets` |
| `proxmox-nodes.json` | Node Exporter targets for hosts | Edit the server copy |
| `linux.json` | Linux guest targets (empty) | Edit the server copy |
| `windows.json` | Windows guest targets (empty) | Edit the server copy |

#### `scripts/`: tooling and node setup

| File / Folder | Purpose | When to Edit |
| --- | --- | --- |
| `validate_all.sh` | Every offline check in one command | Adding a check |
| `secret_scan.py` | Finds secrets and unsafe example values | Tuning the scan |
| `stage8/pve_node.sh` | Creates the read-only token and installs Node Exporter on one Proxmox node; can roll back | Exporter version or unit settings |
| `stage8/verify_live.sh` | Checks one node with temporary containers | Adding a live check |

#### `src/proxmox_mon/`: Core

| File / Folder | Purpose | When to Edit |
| --- | --- | --- |
| `__init__.py` | Package and version | Release |
| `cli.py` | All `proxmox-mon` commands | Adding or changing a command |
| `config.py` | Loads YAML, substitutes environment variables, validates | New configuration field |
| `models.py` | Hosts, guests, settings and targets | Data model changes |
| `validators.py` | Address, port and path checks | Input rules change |
| `fs_utils.py` | Atomic writes, backups, restore, permissions | File handling changes |
| `logging_utils.py` | Logging with secret redaction | Log format or new secret field |
| `uid.py` | Stable dashboard UIDs | Rarely; changing it renames dashboards |

#### `src/proxmox_mon/`: Proxmox, hosts and targets

| File / Folder | Purpose | When to Edit |
| --- | --- | --- |
| `proxmox_client.py` | Read-only API client and discovery | Proxmox API changes |
| `host_registry.py` | Add and remove hosts safely | Host list handling |
| `target_generator.py` | Builds file discovery targets | Target labels change |
| `target_sync.py` | Writes target files idempotently | Sync behaviour |
| `profile_manager.py` | Exporter modules and overrides | New override type |
| `reports.py` | CSV and JSON inventory | Report columns |

#### `src/proxmox_mon/`: Alerts and dashboards

| File / Folder | Purpose | When to Edit |
| --- | --- | --- |
| `alert_rules.py` | Generates and validates alert rules | Thresholds or new alerts |
| `dashboard_generator.py` | Generates dashboard JSON | Panels or queries |
| `dashboard_models.py` | Dashboard schema checks | Validation rules |
| `dashboard_registry.py` | Tracks dashboards the tool owns | Ownership logic |
| `dashboard_sync.py` | Publishes dashboards to Grafana | Sync behaviour |
| `grafana_client.py` | Grafana HTTP client | Grafana API changes |

#### `src/proxmox_mon/`: Readiness and audit (offline)

| File / Folder | Purpose | When to Edit |
| --- | --- | --- |
| `readiness.py` | Host configuration checks | New readiness rule |
| `readiness_models.py` | Result models | With the readiness rules |
| `api_readiness.py` | Read-only API probe | New API check |
| `api_pilot.py` | One-host pilot preflight | Pilot gates |
| `unified_readiness.py` | Runs the readiness stages together | Workflow changes |
| `staging_readiness.py` | Staging end-to-end mapping checks | Staging changes |
| `prometheus_readiness.py` | Checks Prometheus config and targets | Scrape design changes |
| `metric_compatibility.py` | Checks exporter metric names | Exporter version upgrade |
| `inventory_audit.py` | Audits an inventory file | Audit rules |
| `exporter_coverage.py` | Finds hosts and guests without exporters | Coverage rules |

#### `src/proxmox_mon/`: Exporter planning (never installs remotely)

| File / Folder | Purpose | When to Edit |
| --- | --- | --- |
| `exporter_models.py` | Plan and result models | Plan format |
| `exporter_profiles.py` | Pinned exporter profiles | Exporter version upgrade |
| `exporter_planner.py` | Install and upgrade plans | Planning rules |
| `exporter_executor.py` | Mock executor only | Test behaviour |
| `exporter_validator.py` | Validates plans | Plan format |
| `exporter_registry.py` | Tracks managed exporters | Registry format |
| `exporter_rollback.py` | Rollback plans | Rollback rules |
| `artifact_integrity.py` | SHA-256 verification of downloads | Integrity policy |

#### Tests, fixtures and staging

| File / Folder | Purpose | When to Edit |
| --- | --- | --- |
| `tests/test_*.py` | Unit tests, one file per area | With every code change |
| `tests/prometheus/alerts_test.yml` | `promtool` tests for alert behaviour | A rule changes |
| `pve_exporter_3.4.3.prom` | Sample PVE Exporter output (`tests/fixtures/metrics/`) | Exporter upgrade |
| `windows_exporter_0.29.2.prom` | Sample Windows Exporter output | Exporter upgrade |
| `tests/integration/run_isolated.py` | End-to-end test in containers with no network | Adding a scenario |
| `tests/integration/fake_pve_api.py` | Fake Proxmox API | New API data needed |
| `tests/integration/webhook_sink.py` | Catches test alerts | Rarely |
| `staging/docker-compose.yml` | Localhost-only stack | Staging changes |
| `staging/mock_exporters/server.py` | Mock exporters | New mock metrics |
| `staging/prometheus/` | Staging config, targets and generated rules | Staging changes; rules are generated |
| `staging/scripts/check_staging_safety.py` | Blocks production addresses in staging | Safety rules |
| `staging/tests/test_staging.py` | Staging tests | With staging changes |

#### Sample data and documents

| File / Folder | Purpose | When to Edit |
| --- | --- | --- |
| `inventory/` | Sanitised example inventory | Report format changes |
| `exporters/` | Example registry and checksum format | Registry format changes |
| `docs/architecture.svg` | Diagram above | Topology changes |
| `docs/runbook.md` | New server, guest exporters, rollback, CLI reference | Operations change |
| `docs/*.md` | Design, security, rollback guides and stage history | The subject changes |

</details>


## 4. How to Deploy (Step-by-Step)

Run from `192.168.10.23` unless stated, in one shell.

### Step 1: Prerequisites, API token and firewall

You need: Ubuntu 24.04.5 (4 vCPU, 8 GB RAM recommended), Docker Engine with Compose v2, root SSH
to the Proxmox nodes, and the existing stack in `/opt/monitoring`. For a **new** server, follow
[the new-server steps](docs/runbook.md#step-0-new-server-only) first.

```bash
sudo apt-get install -y git python3 python3-venv python3-yaml curl openssh-client
docker compose version
```

**Read-only API token**, on each Proxmox node as root. The script in Step 3 runs these for you, so
type them only if you are not using it:

```bash
pveum user add pmp-monitor@pve --comment "monitoring (read-only)"
pveum acl modify / --users pmp-monitor@pve --roles PVEAuditor
pveum user token add pmp-monitor@pve exporter --privsep 1      # the secret is shown ONCE
pveum acl modify / --tokens 'pmp-monitor@pve!exporter' --roles PVEAuditor
```

**Ports**

| From | To | TCP port |
| --- | --- | ---: |
| `192.168.10.23` | Proxmox nodes | 8006 |
| `192.168.10.23` | Proxmox nodes, Linux guests | 9100 |
| `192.168.10.23` | Windows guests | 9182 |
| Admin workstations | `192.168.10.23` | 3000, 9090 |

On a Linux guest that uses UFW (rules apply only while `sudo ufw status` says `active`):

```bash
sudo ufw allow from 192.168.10.23 to any port 9100 proto tcp
```

Never enable a firewall without first allowing SSH. Docker-published ports (3000, 9090) bypass
UFW, and Prometheus has no login, so restrict them on the network.

### Step 2: Clone and configure secrets

```bash
git clone https://github.com/venkataguruswamich/proxmox-monitoring-platform.git
cd proxmox-monitoring-platform
REPO=$(pwd)
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt && pip install -e .

[ -e .env ] || install -m 600 .env.example .env
[ -e config/hosts.yaml ] || install -m 600 config/hosts.example.yaml config/hosts.yaml
${EDITOR:-nano} .env config/hosts.yaml               # real addresses and token values
set -a; . ./.env; set +a
proxmox-mon --config config/hosts.yaml health-check  # "status": "config_ok"

docker pull prom/prometheus:v3.13.7
bash scripts/validate_all.sh                         # ends with ALL OFFLINE VALIDATION CHECKS COMPLETED
```

### Step 3: Deploy exporters to the Proxmox hosts

Start with `192.168.10.6` (test). Continue to `192.168.10.4` and `192.168.10.5` only after it
meets the [exit criteria](docs/stage-8-plan.md), changing `NODE_IP` each time.

```bash
cd "$REPO"
NODE_IP=192.168.10.6
NODE=root@$NODE_IP; OPT="-i $HOME/.ssh/pmp_stage8 -o IdentitiesOnly=yes"
[ -e ~/.ssh/pmp_stage8 ] || ssh-keygen -t ed25519 -f ~/.ssh/pmp_stage8 -N '' -C pmp-stage8
ssh-copy-id -i ~/.ssh/pmp_stage8.pub $NODE

W=$HOME/pmp-work/$NODE_IP; mkdir -p "$W"; chmod 700 "$HOME/pmp-work" "$W"; V=1.10.2
curl -fL -o "$W/node_exporter.tar.gz" \
  https://github.com/prometheus/node_exporter/releases/download/v$V/node_exporter-$V.linux-amd64.tar.gz
R=$(ssh $OPT $NODE 'mktemp -d /root/pmp.XXXXXX')
scp $OPT scripts/stage8/pve_node.sh "$W/node_exporter.tar.gz" $NODE:$R/
ssh $OPT $NODE "NODE_IP=$NODE_IP bash $R/pve_node.sh plan"      # changes nothing
ssh $OPT $NODE "NODE_IP=$NODE_IP bash $R/pve_node.sh apply $R/node_exporter.tar.gz"
ssh $OPT $NODE "NODE_IP=$NODE_IP bash $R/pve_node.sh verify"

scp $OPT $NODE:/var/lib/pmp-stage8/token.json "$W/token.json" && chmod 600 "$W/token.json"
scp $OPT $NODE:/etc/pve/pve-root-ca.pem "$W/ca.pem"
TARGET=$NODE_IP bash scripts/stage8/verify_live.sh "$W/token.json" "$W/ca.pem"   # every line PASS
ssh $OPT $NODE "rm -rf $R"
```

When all three nodes are finished, remove the temporary SSH key:

```bash
for n in 4 5 6; do
  ssh $OPT root@192.168.10.$n "sed -i --follow-symlinks '/ pmp-stage8\$/d' /root/.ssh/authorized_keys"
done
rm ~/.ssh/pmp_stage8 ~/.ssh/pmp_stage8.pub
```

For Linux and Windows guests, see [guest exporters](docs/runbook.md#linux-guests).

### Step 4: Deploy Prometheus, Grafana and services to `192.168.10.23`

Prometheus and Grafana run in Docker Compose; Docker and Node Exporter run as systemd services.
If Prometheus is already stopped, **find out why before starting it**.

**4.1 Back up** (the archive holds the API token)

```bash
cd /opt/monitoring
sudo docker compose ps -a
ls compose.override.yml 2>/dev/null          # if it exists, merge by hand; do not replace it
B=/var/backups/pmp-$(date +%Y%m%dT%H%M%SZ); sudo install -d -m 700 $B
sudo tar czf $B/config.tgz -C /opt monitoring
sudo docker compose stop grafana
for v in prometheus_data grafana_data; do
  sudo docker run --rm --network none --user root -v monitoring_$v:/data:ro -v $B:/backup \
    --entrypoint tar prom/prometheus:v3.13.7 czf /backup/$v.tgz -C /data .
done
sudo docker compose start grafana
echo "$B"                                    # write this down
```

**4.2 Copy rules, targets and dashboards**

```bash
P=/opt/monitoring/pmp
sudo install -d -m 755 $P $P/rules $P/targets $P/dashboards
sudo install -m 644 $REPO/prometheus/rules/*.yml $P/rules/
sudo install -m 644 $REPO/grafana/dashboards/*.json $P/dashboards/
sudo install -m 644 $REPO/deploy/grafana-dashboards.yml $P/
for f in $REPO/deploy/*.json; do [ -e $P/targets/${f##*/} ] || sudo install -m 644 $f $P/targets/; done
sudo cp -n $REPO/deploy/compose.override.yml /opt/monitoring/
```

The shipped targets contain only `.6`. Set its `node_name` in `$P/targets/proxmox-nodes.json` to
the real hostname.

**4.3 Add `.4` and `.5`** (only those finished in Step 3; `.6` already uses module `default`)

```bash
for n in 4 5; do
  W=$HOME/pmp-work/192.168.10.$n
  [ -f $W/token.json ] && sudo python3 -I $REPO/deploy/add_pve_module.py $W/token.json $W/ca.pem pve-$n
done
sudo nano $P/targets/pve_hosts.json          # one entry per node
sudo nano $P/targets/proxmox-nodes.json      # one entry per node
sudo docker compose up -d --force-recreate pve-exporter
```

Entry formats, for `.4`:

```text
pve_hosts.json:     {"targets": ["192.168.10.4"], "labels": {"host_id": "pve-4", "exporter_module": "pve-4"}}
proxmox-nodes.json: {"targets": ["192.168.10.4:9100"], "labels": {"host_id": "pve-4", "node_name": "pve-4", "environment": "production"}}
```

**4.4 Merge the configuration and start**

```bash
M=$(mktemp -u)
python3 $REPO/deploy/merge_prometheus.py prometheus/prometheus.yml \
  $REPO/config/prometheus.yml.example "$M" --drop proxmox
diff prometheus/prometheus.yml "$M"          # review
cp "$M" prometheus/prometheus.yml && rm "$M"
sudo docker compose run --rm --no-deps --entrypoint promtool prometheus check config /etc/prometheus/prometheus.yml
```

Continue only if `promtool` prints `SUCCESS`:

```bash
sudo systemctl enable --now docker
sudo docker compose up -d
rm -rf $HOME/pmp-work                        # tokens are now in pve.yml
```

**4.5 Node Exporter as a systemd service on the monitoring server**

```bash
ss -H -ltn 'sport = :9100'          # must print nothing
```

```bash
V=1.10.2; cd "$(mktemp -d)"
curl -fLO https://github.com/prometheus/node_exporter/releases/download/v$V/node_exporter-$V.linux-amd64.tar.gz
echo "c46e5b6f53948477ff3a19d97c58307394a29fe64a01905646f026ddc32cb65b  node_exporter-$V.linux-amd64.tar.gz" | sha256sum -c
tar xzf node_exporter-$V.linux-amd64.tar.gz
sudo install -m 755 node_exporter-$V.linux-amd64/node_exporter /usr/local/bin/node_exporter
id node_exporter >/dev/null 2>&1 || sudo useradd --system --no-create-home --shell /usr/sbin/nologin node_exporter
GUEST_IP=$(ip -4 route get 192.168.10.23 | awk '{for (i=1;i<NF;i++) if ($i=="src") print $(i+1)}')
printf '%s\n' '[Unit]' 'Description=Prometheus node_exporter' \
  'After=network-online.target' 'Wants=network-online.target' '' \
  '[Service]' 'User=node_exporter' \
  "ExecStart=/usr/local/bin/node_exporter --web.listen-address=$GUEST_IP:9100" \
  'Restart=on-failure' 'NoNewPrivileges=true' 'ProtectSystem=strict' 'ProtectHome=read-only' '' \
  '[Install]' 'WantedBy=multi-user.target' | sudo tee /etc/systemd/system/node_exporter.service
sudo systemctl daemon-reload && sudo systemctl enable --now node_exporter
```

Register it, and allow Prometheus in case UFW is enabled:

```bash
echo '[{"targets": ["192.168.10.23:9100"], "labels": {"host_id": "monitoring", "guest_id": "exfsergrafanl1", "vm_name": "EXFSERGRAFANL1", "environment": "production"}}]' \
  | sudo tee /opt/monitoring/pmp/targets/linux.json     # merge by hand if it already lists guests
SUBNET=$(sudo docker network inspect monitoring_monitoring --format '{{(index .IPAM.Config 0).Subnet}}')
sudo ufw allow from "$SUBNET" to 192.168.10.23 port 9100 proto tcp
```

**Rollback**

```bash
cd /opt/monitoring
B=/var/backups/pmp-YYYYmmddTHHMMSSZ          # from 4.1
sudo rm compose.override.yml                 # only if you created it in 4.2
sudo tar xzf $B/config.tgz -C /opt
sudo docker compose up -d --force-recreate
sudo docker compose stop prometheus          # only if it was stopped before
```

To remove exporters from nodes, see [rollback](docs/runbook.md#55-rollback).

### Step 5: Access and verify

| Service | URL |
| --- | --- |
| Prometheus | `http://192.168.10.23:9090` (targets: `/targets`, alerts: `/alerts`) |
| Grafana | `http://192.168.10.23:3000` (dashboards in the **Proxmox** folder) |

Grafana's admin name and initial password are in `/opt/monitoring/.env`. Change the password after
first login.

```bash
cd /opt/monitoring
systemctl is-active docker node_exporter                  # active, active
sudo docker compose ps                                    # prometheus, grafana, pve-exporter: Up
curl -s http://192.168.10.23:9090/-/healthy               # Prometheus Server is Healthy.
curl -s http://192.168.10.23:3000/api/health              # "database": "ok"
curl -s 'http://192.168.10.23:9090/api/v1/query?query=count(up==0)'   # "result":[]
```

## 5. Troubleshooting Process (Step-by-Step)

Run on `192.168.10.23` in `/opt/monitoring`. Check first, change second.

### 1. Prometheus target `DOWN` or timeout

**Check**

```bash
curl -s 'http://192.168.10.23:9090/api/v1/targets?state=active' | python3 -c 'import sys,json
for t in json.load(sys.stdin)["data"]["activeTargets"]:
    if t["health"]!="up": print(t["labels"]["job"], t["scrapeUrl"], t["lastError"])'
curl -sS -m 10 -o /dev/null -w '%{http_code} %{time_total}s\n' http://<TARGET_IP>:9100/metrics
```

**Fix**

- `Connection refused`: on the target, `sudo systemctl restart pmp-node-exporter` (Proxmox node) or `node_exporter` (guest).
- Timeout: on a guest, `sudo ufw allow from 192.168.10.23 to any port 9100 proto tcp`; on a Proxmox node, check `pve-firewall status` and `IPAddressAllow` in `systemctl cat pmp-node-exporter`.
- `200` but over 10 seconds: raise that job's `scrape_timeout`, then `sudo docker compose restart prometheus`.

### 2. PVE Exporter `401 Unauthorized` or missing VM metrics

**Check**

```bash
sudo docker compose logs --tail 50 pve-exporter
# on the Proxmox node:
pveum user token permissions pmp-monitor@pve exporter   # needs VM.Audit, Sys.Audit, Datastore.Audit
```

**Fix**

```bash
# on the Proxmox node
pveum acl modify / --users pmp-monitor@pve --roles PVEAuditor
pveum acl modify / --tokens 'pmp-monitor@pve!exporter' --roles PVEAuditor
```

Each `exporter_module` in `pve_hosts.json` must name a module in `pve.yml`, with literal values,
and the scrape job needs `cluster: ["1"]`. Then `sudo docker compose restart pve-exporter`.

### 3. Grafana `No Data` or datasource UID mismatch

**Check**

```bash
sudo docker compose ps prometheus
curl -s 'http://192.168.10.23:9090/api/v1/query?query=pve_up' | head -c 400; echo
cat grafana/provisioning/datasources/*.yml                # uid: prometheus, url: http://prometheus:9090
```

**Fix**

- Prometheus not `Up`: `sudo docker compose up -d prometheus`.
- Pick the datasource in the dashboard's **Data source** selector; the dashboards need no fixed UID.
- Wrong URL: set `http://prometheus:9090`, then `sudo docker compose restart grafana`.

### 4. Systemd service fails to start

**Check**

```bash
sudo journalctl -u <service> -n 50 --no-pager    # docker, node_exporter or pmp-node-exporter
sudo docker compose logs --tail 50 prometheus
```

**Fix**

- `address already in use`: find the other listener with `sudo ss -ltnp 'sport = :9100'`.
- `permission denied`: files under `pmp/` must be `644`, directories `755`.
- Configuration error: run the `promtool check config` command from step 4.4.

Then `sudo systemctl restart <service>`. More cases: [runbook](docs/runbook.md#7-troubleshooting).

## 6. Further Learning

**Prometheus and PromQL**
- [Overview](https://prometheus.io/docs/introduction/overview/) · [PromQL basics](https://prometheus.io/docs/prometheus/latest/querying/basics/) · [Query examples](https://prometheus.io/docs/prometheus/latest/querying/examples/) · [Configuration](https://prometheus.io/docs/prometheus/latest/configuration/configuration/)
- Try in `/graph`: `up`, then `pve_up{id=~"qemu/.*"}`, then `rate(node_cpu_seconds_total{mode="idle"}[5m])`.

**Grafana**
- [Provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/) · [Dashboard JSON model](https://grafana.com/docs/grafana/latest/dashboards/build-dashboards/view-dashboard-json-model/)

**Proxmox and exporters**
- [Proxmox VE API](https://pve.proxmox.com/wiki/Proxmox_VE_API) · [API viewer](https://pve.proxmox.com/pve-docs/api-viewer/)
- [PVE Exporter](https://github.com/prometheus-pve/prometheus-pve-exporter) · [Node Exporter](https://github.com/prometheus/node_exporter) · [Windows Exporter](https://github.com/prometheus-community/windows_exporter)

**Ideas for extending this platform**

| Next step | What to do | Start here |
| --- | --- | --- |
| Alerts to Slack or email | Add Alertmanager to the Compose stack, adapt `config/alertmanager.yml.example`, keep webhook URLs and SMTP passwords in files | [Alertmanager configuration](https://prometheus.io/docs/alerting/latest/configuration/) |
| Central logs | Add Loki, ship logs with Grafana Alloy | [Loki](https://grafana.com/docs/loki/latest/) · [Alloy](https://grafana.com/docs/alloy/latest/) |
| HTTPS and login in front | Put Nginx or Caddy before Grafana and Prometheus, then stop publishing 9090 directly | [Nginx HTTPS](https://nginx.org/en/docs/http/configuring_https_servers.html) · [Caddy reverse proxy](https://caddyserver.com/docs/quick-starts/reverse-proxy) |
