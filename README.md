# Proxmox Monitoring Platform

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Status](https://img.shields.io/badge/Status-Locally%20Validated%20%7C%20Not%20Deployed-orange)

Offline tooling, configuration templates, alert rules and Grafana dashboards for monitoring
standalone **Proxmox VE** hosts and their **Linux** and **Windows** virtual machines with
**Prometheus** and **Grafana**.

> [!WARNING]
> **Important safety notice.** This repository contains deployment examples and configuration
> templates. Passing local validation does not establish production readiness. Deployment requires
> infrastructure-owner approval, verified credentials, firewall review, TLS validation, and an
> approved change window.

## Contents

1. [Architecture & Host Inventory](#1-architecture--host-inventory)
2. [Step-by-Step Deployment Guide](#2-step-by-step-deployment-guide)
3. [Step-by-Step Troubleshooting Guide](#3-step-by-step-troubleshooting-guide)
4. [Expected Verification Outputs & Screenshot Checkpoints](#4-expected-verification-outputs--screenshot-checkpoints)
5. [Project overview](#5-project-overview)
6. [Repository structure](#6-repository-structure)
7. [Project completion status](#7-project-completion-status)
8. [System requirements](#8-system-requirements)
9. [Development setup](#9-development-setup)
10. [Configuration](#10-configuration)
11. [Security](#11-security)
12. [CLI reference](#12-cli-reference)
13. [Development and contribution](#13-development-and-contribution)
14. [Roadmap and pending work](#14-roadmap-and-pending-work)

---

## 1. Architecture & Host Inventory

| Host | Address | Role |
| --- | --- | --- |
| `EXFSERGRAFANL1` (Ubuntu 24.04.5) | `192.168.10.23` | Production monitoring server |
| Proxmox VE | `192.168.10.6` | Test node (also a production node) |
| Proxmox VE | `192.168.10.4` | Production node |
| Proxmox VE | `192.168.10.5` | Production node |

| Component | Version | Runs as |
| --- | --- | --- |
| Prometheus | 3.13.7 | Docker Compose on the monitoring server |
| Grafana | 13.4.0 | Docker Compose on the monitoring server |
| prometheus-pve-exporter | 3.4.3 planned; this server runs a local `pve-exporter-python312:test` image (3.12.0) | Docker Compose |
| node_exporter | 1.10.2 | systemd on Proxmox nodes and Linux guests |
| windows_exporter | 0.29.2 | Windows service on Windows guests |
| Python CLI `proxmox-mon` | this repository | On demand |

**State on 2027-01-01:** Grafana and pve-exporter were running; **Prometheus had been stopped since
2026-12-29 15:26 UTC**; no node has this project's exporters. Nothing from this repository is deployed.

```mermaid
flowchart LR
    subgraph PVE["Proxmox VE host"]
        API["Proxmox API :8006"]
        HNE["node_exporter :9100<br/>(host, optional)"]
        LVM["Linux VM<br/>node_exporter :9100"]
        WVM["Windows VM<br/>windows_exporter :9182"]
    end
    subgraph MON["Monitoring server"]
        PX["pve-exporter :9221"]
        PROM["Prometheus :9090<br/>file_sd + alert rules"]
        GRAF["Grafana :3000<br/>6 dashboards"]
        CLI["proxmox-mon CLI"]
    end
    PX -->|"HTTPS, read-only token"| API
    PROM -->|"/pve?module=&target="| PX
    PROM -->|"/metrics (exporter health)"| PX
    PROM --> HNE
    PROM --> LVM
    PROM --> WVM
    GRAF -->|PromQL| PROM
    CLI -.->|"GET-only discovery"| API
    CLI -.->|"target files"| PROM
```

| Flow | Path |
| --- | --- |
| Hypervisor metrics | Proxmox API → pve-exporter → Prometheus → Grafana |
| Linux metrics | node_exporter → Prometheus → Grafana |
| Windows metrics | windows_exporter → Prometheus → Grafana |

| Source | Destination | Port | Purpose |
| --- | --- | ---: | --- |
| Prometheus | pve-exporter | 9221 | Proxmox metrics and exporter health |
| pve-exporter, CLI | Proxmox API | 8006 | Read-only API (HTTPS) |
| Prometheus | Linux VMs, Proxmox hosts | 9100 | OS metrics |
| Prometheus | Windows VMs | 9182 | OS metrics |
| Administrator | Grafana / Prometheus | 3000 / 9090 | UI |

**Security boundaries:** API tokens exist only on the monitoring server; exporter ports accept
connections from the Prometheus server only. Details, label model and alert design:
[docs/architecture.md](docs/architecture.md).

## 2. Step-by-Step Deployment Guide

> None of the remote commands below has been run by this project. Each needs a change window.

### 2.1 Prerequisites

On the machine you work from:

```bash
sudo apt-get install -y git python3 python3-venv curl openssl openssh-client
docker version && docker compose version
```

**Proxmox read-only API token** (on each node, as root). Stage 8 does this with a script on
`192.168.10.6`; for other nodes:

```bash
pveum user add pmp-monitor@pve --comment "monitoring (read-only)"
pveum acl modify / --users pmp-monitor@pve --roles PVEAuditor
pveum user token add pmp-monitor@pve exporter --privsep 1      # the secret is shown ONCE
pveum acl modify / --tokens 'pmp-monitor@pve!exporter' --roles PVEAuditor
```

**Ports**

| From | To | TCP port | Purpose |
| --- | --- | --- | --- |
| `192.168.10.23` | each Proxmox node | 8006 | PVE API |
| `192.168.10.23` | Proxmox nodes, Linux guests | 9100 | node_exporter |
| `192.168.10.23` | Windows guests | 9182 | windows_exporter |
| Admin workstations | `192.168.10.23` | 3000, 9090 | Grafana, Prometheus |
| Admin / monitoring | nodes and guests | 22 | SSH for installation |

On a Linux guest that already uses UFW:

```bash
sudo ufw allow from 192.168.10.23 to any port 9100 proto tcp
sudo ufw status numbered
```

`EXFSERGRAFANL1` itself **runs UFW**. Its own node_exporter needs the extra rule in step 7 of 2.4,
because Prometheus connects from the Docker network, not from `192.168.10.23`.

Do not enable a firewall that is currently off without first allowing SSH. Ports published by
Docker (3000, 9090) **bypass UFW**: restrict who can reach them on the network, or keep them bound
to a management address. Prometheus has no login.

### 2.2 Local Validation & Isolated Testing

```bash
git clone https://github.com/venkataguruswamich/proxmox-monitoring-platform.git
cd proxmox-monitoring-platform
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pip install -e . && pip install ruff bandit pip-audit
bash scripts/validate_all.sh      # promtool config/rules/tests, JSON, YAML, unit tests
ruff check src tests staging scripts
```

`validate_all.sh` needs `promtool` or a local `prom/prometheus:v3.13.7` image; otherwise it says
that it skipped those checks.

Isolated test stack (containers with no network; removes itself):

```bash
docker pull prom/prometheus:v3.13.7 && docker pull grafana/grafana:13.4.0 && docker pull python:3.12-slim
python3 -m venv /tmp/pve-venv && /tmp/pve-venv/bin/pip install prometheus-pve-exporter==3.4.3
curl -fLO https://github.com/prometheus/alertmanager/releases/download/v0.28.1/alertmanager-0.28.1.linux-amd64.tar.gz
mkdir -p /tmp/am && tar xzf alertmanager-0.28.1.linux-amd64.tar.gz -C /tmp/am --strip-components=1
PVE_EXPORTER_SITE=/tmp/pve-venv/lib/python3.12/site-packages ALERTMANAGER_DIR=/tmp/am \
  python3 tests/integration/run_isolated.py        # ends with: 27/27 checks passed
```

### 2.3 Stage 8 — Test Deployment (`192.168.10.6`)

Full plan and exit criteria: [docs/stage-8-plan.md](docs/stage-8-plan.md). Run from the repository
root on `192.168.10.23`.

```bash
# One-time: a dedicated key (remove it from the node and delete it after Stage 8)
ssh-keygen -t ed25519 -f ~/.ssh/pmp_stage8 -N '' -C pmp-stage8
ssh-copy-id -i ~/.ssh/pmp_stage8.pub root@192.168.10.6     # asks for the node's root password

NODE=root@192.168.10.6; OPT="-i $HOME/.ssh/pmp_stage8 -o IdentitiesOnly=yes"
W=$(mktemp -d); V=1.10.2
curl -fL -o "$W/node_exporter.tar.gz" \
  https://github.com/prometheus/node_exporter/releases/download/v$V/node_exporter-$V.linux-amd64.tar.gz

ssh $OPT $NODE 'pveversion; cat /proc/loadavg; free -m; ss -ltn "sport = :9100"'   # baseline
R=$(ssh $OPT $NODE 'mktemp -d /root/pmp.XXXXXX')
scp $OPT scripts/stage8/pve_node.sh "$W/node_exporter.tar.gz" $NODE:$R/
ssh $OPT $NODE "bash $R/pve_node.sh plan"                       # changes nothing
ssh $OPT $NODE "bash $R/pve_node.sh apply $R/node_exporter.tar.gz"
ssh $OPT $NODE "bash $R/pve_node.sh verify"

scp $OPT $NODE:/var/lib/pmp-stage8/token.json "$W/token.json" && chmod 600 "$W/token.json"
scp $OPT $NODE:/etc/pve/pve-root-ca.pem "$W/ca.pem"
bash scripts/stage8/verify_live.sh "$W/token.json" "$W/ca.pem"  # temporary containers
```

Roll back:

```bash
ssh $OPT $NODE "bash $R/pve_node.sh rollback && rm -rf $R"
ssh $OPT $NODE "sed -i --follow-symlinks '/ pmp-stage8$/d' /root/.ssh/authorized_keys"   # remove the temporary key
rm -rf "$W" ~/.ssh/pmp_stage8 ~/.ssh/pmp_stage8.pub
```

### 2.4 Stage 10 — Production Deployment (`192.168.10.23`)

This **updates the existing Compose stack** in `/opt/monitoring`; it does not install a second one.
Run the steps in one shell, one block at a time; `sudo` asks for your password. Read-only
inspection on 2027-01-01 found:

- Services `prometheus`, `grafana`, `pve-exporter` in `docker-compose.yml`, with no override file.
- `prometheus.yml` has the jobs `prometheus`, `ubuntu-servers` and `proxmox`, and no rule files.
- Retention is already `15d` / `20GB`.
- The Grafana datasource is `Prometheus` (`http://prometheus:9090`).
- Prometheus exited cleanly after a stop signal (`SIGTERM`) on 2026-12-29 15:26 UTC; the last log
  lines show no error. Confirm with whoever stopped it before starting it.

**Step 1: look first.** Check that nothing has changed since the inspection above.

```bash
cd /opt/monitoring
ls; sudo docker compose config --services; sudo docker compose ps -a
sudo docker logs --tail 50 prometheus
ls compose.override.yml docker-compose.override.yml 2>/dev/null   # if one exists, MERGE, do not copy over it
```

**Step 2: back up** (configuration contains the API token, so keep it root-only).

```bash
B=/var/backups/pmp-$(date +%Y%m%dT%H%M%SZ); sudo install -d -m 700 $B
sudo tar czf $B/config.tgz -C /opt monitoring
sudo docker compose stop grafana
for v in prometheus_data grafana_data; do
  sudo docker run --rm --network none --user root -v monitoring_$v:/data:ro -v $B:/backup \
    --entrypoint tar prom/prometheus:v3.13.7 czf /backup/$v.tgz -C /data .
done
sudo docker compose start grafana
echo "$B"
```

**Step 3: stage the files.** `REPO` is your checkout.

```bash
REPO=$HOME/proxmox-monitoring-platform; P=/opt/monitoring/pmp
sudo install -d -m 755 $P $P/rules $P/targets $P/dashboards
sudo install -m 644 $REPO/prometheus/rules/*.yml $P/rules/
sudo install -m 644 $REPO/grafana/dashboards/*.json $P/dashboards/
sudo install -m 644 $REPO/deploy/grafana-dashboards.yml $P/
sudo install -m 644 $REPO/deploy/*.json $P/targets/
sudo cp -n $REPO/deploy/compose.override.yml /opt/monitoring/compose.override.yml
```

The shipped target files list all three nodes. **Replace them** so that only prepared nodes are
scraped; here that is the Stage 8 node. `node_name` is what the Node Overview dashboard shows: set it
to the node's hostname.

```bash
echo '[{"targets": ["192.168.10.6"], "labels": {"host_id": "pve-6", "exporter_module": "default"}}]' \
  | sudo tee $P/targets/pve_hosts.json
echo '[{"targets": ["192.168.10.6:9100"], "labels": {"host_id": "pve-6", "node_name": "pve-6", "environment": "production"}}]' \
  | sudo tee $P/targets/proxmox-nodes.json
```

`exporter_module` must name a module in `/opt/monitoring/proxmox-exporter/pve.yml`. Standalone nodes
have separate tokens, so `.4` and `.5` each need their own module (for example `pve-4`, `pve-5`) and
their CA appended to `proxmox-exporter/certs/pve-root-ca.pem`, followed by
`sudo docker compose up -d --force-recreate pve-exporter`. Keep `pve.yml` at mode 0600, owned by
UID 101. Guest targets go into `linux.json` / `windows.json`.

**Step 4: merge the Prometheus configuration.** The script keeps existing jobs and global settings,
adds the project's jobs and rule files, and drops the old `proxmox` job, which `proxmox-pve`
replaces (otherwise `.6` is scraped twice). Comments are not preserved; the original is in `$B`.

```bash
cd /opt/monitoring
M=$(mktemp -u)
python3 $REPO/deploy/merge_prometheus.py prometheus/prometheus.yml \
  $REPO/config/prometheus.yml.example "$M" --drop proxmox
diff prometheus/prometheus.yml "$M"           # review
cp "$M" prometheus/prometheus.yml && rm "$M"  # cp keeps the file the container mounts
sudo docker compose config -q
sudo docker compose run --rm --no-deps --entrypoint promtool prometheus check config /etc/prometheus/prometheus.yml
```

The merge prints:

```text
jobs: prometheus, ubuntu-servers, pve-exporter, proxmox-pve, proxmox-linux, proxmox-windows, proxmox-nodes
```

Do not continue unless `promtool` prints `SUCCESS`. The Linux alerts and dashboard cover only the
`proxmox-linux` job. To include the existing `ubuntu-servers` host, add its address to
`targets/linux.json` (with the labels shown in step 7) and rerun the merge with
`--drop ubuntu-servers` as well.

**Step 5: start and check.**

```bash
sudo docker compose up -d
sudo docker compose ps
curl -s http://192.168.10.23:9090/-/healthy
curl -s http://192.168.10.23:3000/api/health
curl -s 'http://192.168.10.23:9090/api/v1/query?query=up' | python3 -m json.tool
```

**Step 6: node exporters on other nodes and guests.** For a Proxmox node, repeat 2.3 with
`NODE=root@` set to its address, prefix each remote `pve_node.sh` command with `NODE_IP=` and that
address, and set `TARGET=` to it for `verify_live.sh`. Then add the node to the two target files.
For Linux guests and Windows, see
[docs/deployment-guide.md](docs/deployment-guide.md#phase-c--linux-exporters).

**Step 7: node_exporter on `EXFSERGRAFANL1` (systemd).**

```bash
ss -H -ltn 'sport = :9100'        # must print nothing
V=1.10.2; cd "$(mktemp -d)"
curl -fLO https://github.com/prometheus/node_exporter/releases/download/v$V/node_exporter-$V.linux-amd64.tar.gz
echo "c46e5b6f53948477ff3a19d97c58307394a29fe64a01905646f026ddc32cb65b  node_exporter-$V.linux-amd64.tar.gz" | sha256sum -c
tar xzf node_exporter-$V.linux-amd64.tar.gz
sudo install -m 755 node_exporter-$V.linux-amd64/node_exporter /usr/local/bin/node_exporter
sudo useradd --system --no-create-home --shell /usr/sbin/nologin node_exporter
printf '%s\n' '[Unit]' 'Description=Prometheus node_exporter' \
  'After=network-online.target docker.service' 'Wants=network-online.target' '' \
  '[Service]' 'User=node_exporter' \
  'ExecStart=/usr/local/bin/node_exporter --web.listen-address=192.168.10.23:9100' \
  'Restart=on-failure' 'NoNewPrivileges=true' 'ProtectSystem=strict' 'ProtectHome=read-only' '' \
  '[Install]' 'WantedBy=multi-user.target' | sudo tee /etc/systemd/system/node_exporter.service
sudo systemctl daemon-reload && sudo systemctl enable --now node_exporter
systemctl status node_exporter --no-pager

# allow Prometheus, which connects from the Compose network
SUBNET=$(sudo docker network inspect monitoring_monitoring --format '{{(index .IPAM.Config 0).Subnet}}')
sudo ufw allow from "$SUBNET" to 192.168.10.23 port 9100 proto tcp

echo '[{"targets": ["192.168.10.23:9100"], "labels": {"host_id": "monitoring", "guest_id": "exfsergrafanl1", "vm_name": "EXFSERGRAFANL1", "environment": "production"}}]' \
  | sudo tee /opt/monitoring/pmp/targets/linux.json
```

Prometheus picks up target files within 60 seconds. To remove this exporter:

```bash
sudo systemctl disable --now node_exporter
sudo rm /etc/systemd/system/node_exporter.service /usr/local/bin/node_exporter
sudo userdel node_exporter && sudo systemctl daemon-reload
sudo ufw status numbered          # then run: sudo ufw delete, with the number of the 9100 rule
echo '[]' | sudo tee /opt/monitoring/pmp/targets/linux.json
```

**Step 8: Python CLI (optional, no service).**

```bash
cd $REPO
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/pip install -e .
.venv/bin/proxmox-mon --config config/hosts.example.yaml health-check
```

**Rollback**

```bash
cd /opt/monitoring
B=/var/backups/pmp-YYYYmmddTHHMMSSZ       # set to the directory printed in step 2
sudo rm compose.override.yml             # only if you created it in step 3
sudo tar xzf $B/config.tgz -C /opt        # restores the previous configuration
sudo docker compose up -d --force-recreate
sudo docker compose stop prometheus       # only if you want it stopped, as before the change
```

To restore data as well, stop the service, empty its volume and unpack the matching `*.tgz` into it.

## 3. Step-by-Step Troubleshooting Guide

Run on `192.168.10.23` in `/opt/monitoring`. Read before restarting anything. More cases:
[docs/troubleshooting.md](docs/troubleshooting.md).

### Target `DOWN` or `context deadline exceeded`

**Root cause:** exporter stopped, wrong address, firewall, or a scrape slower than `scrape_timeout`.

```bash
curl -s 'http://192.168.10.23:9090/api/v1/targets?state=active' | python3 -c 'import sys,json
for t in json.load(sys.stdin)["data"]["activeTargets"]:
    if t["health"]!="up": print(t["labels"]["job"], t["scrapeUrl"], t["lastError"])'
curl -sS -m 10 -o /dev/null -w '%{http_code} %{time_total}s\n' http://<TARGET_IP>:9100/metrics
```

| curl result | Fix |
| --- | --- |
| `Connection refused` | On the target: `sudo systemctl status pmp-node-exporter` (guests: `node_exporter`), then `sudo ss -ltnp 'sport = :9100'` |
| Timeout | Firewall: `sudo ufw status` or `pve-firewall status`; allow `192.168.10.23`. For the node unit check `IPAddressAllow` with `systemctl cat pmp-node-exporter` |
| `200` but slower than 10s | Raise `scrape_timeout` for that job (not above `scrape_interval`), then reload |

### PVE Exporter `401 Unauthorized` or missing VM/LXC metrics

**Root cause:** wrong token, privilege-separated token without its own ACL, or `cluster: ["0"]`.

```bash
sudo docker logs --tail 50 pve-exporter
# on the Proxmox node
pveum user token list pmp-monitor@pve
pveum user token permissions pmp-monitor@pve exporter     # must list VM.Audit, Sys.Audit, Datastore.Audit
pveum acl modify / --tokens 'pmp-monitor@pve!exporter' --roles PVEAuditor
pveum acl modify / --users pmp-monitor@pve --roles PVEAuditor
```

In `pve.yml`, `user`, `token_name` and `token_value` must be literal values (`${VAR}` is not
expanded). In the scrape job use `cluster: ["1"]` and `node: ["1"]`; `cluster: ["0"]` removes
`pve_up`, CPU, memory and storage. A certificate error means the CA file is missing: keep
`verify_ssl: true` and mount the node's `pve-root-ca.pem`. Then
`sudo docker compose restart pve-exporter`. VMs have guest-level metrics only if their own exporter
is installed; LXC containers are reported through the PVE API only.

### Grafana shows `No Data`, or datasource UID mismatch

**Root cause:** wrong datasource selected, Prometheus down, or the labels do not match the filters.

```bash
sudo docker compose ps prometheus
curl -s 'http://192.168.10.23:9090/api/v1/query?query=pve_up' | head -c 400; echo
curl -s -u admin http://192.168.10.23:3000/api/datasources      # asks for the password
```

Fix: pick the Prometheus datasource in the dashboard's **Data source** selector (no fixed UID is
needed). If the datasource test fails, its URL must be `http://prometheus:9090`, not `localhost`.
If `pve_up` has no `host_id` label, add `labels` to `pve_hosts.json`. A panel on LXC or failures
can legitimately read `0`.

### A service fails to start

```bash
sudo journalctl -u pmp-node-exporter -n 50 --no-pager     # any unit: -u <service>; this one is a Proxmox node
sudo journalctl -u node_exporter -n 50 --no-pager         # monitoring server and guests
sudo journalctl -u docker -n 50 --no-pager                # Docker itself
sudo docker compose ps -a; sudo docker compose logs --tail 50 prometheus
```

| Message | Fix |
| --- | --- |
| `bind: address already in use` | `sudo ss -ltnp 'sport = :9100'`; stop the other listener or change the port |
| `permission denied` on a file | Files under `pmp/` must be `0644`, directories `0755` |
| `error loading config` | Run the `promtool check config` command from step 4 |

### High disk usage, retention or WAL corruption

```bash
df -h /; sudo docker system df -v | grep -E 'prometheus_data|grafana_data'
sudo docker inspect prometheus --format '{{json .Config.Cmd}}'     # current flags
```

**Retention:** the Compose file already sets `--storage.tsdb.retention.time=15d` and
`--storage.tsdb.retention.size=20GB`. To free space or keep more history, **change those two values**
(do not add a second copy), then `sudo docker compose up -d prometheus`. Lowering either one deletes
older data permanently.

**WAL corruption** (logs show `corruption` or `invalid record` and Prometheus will not start). Moving
the WAL **loses the most recent samples (roughly the last 2 to 3 hours)**, so back up first:

```bash
sudo docker compose stop prometheus
sudo docker run --rm --network none --user root -v monitoring_prometheus_data:/data \
  --entrypoint sh prom/prometheus:v3.13.7 -c 'mv /data/wal /data/wal.corrupt.$(date +%s)'
sudo docker compose start prometheus
```

## 4. Expected Verification Outputs & Screenshot Checkpoints

`promtool check config` (captured from the shipped example):

```text
$ promtool check config prometheus.yml
Checking /etc/prometheus/prometheus.yml
  SUCCESS: 4 rule files found
 SUCCESS: /etc/prometheus/prometheus.yml is valid prometheus config file syntax

Checking /etc/prometheus/rules/linux-alerts.yml
  SUCCESS: 4 rules found

Checking /etc/prometheus/rules/windows-alerts.yml
  SUCCESS: 4 rules found

Checking /etc/prometheus/rules/proxmox-alerts.yml
  SUCCESS: 8 rules found

Checking /etc/prometheus/rules/monitoring-alerts.yml
  SUCCESS: 3 rules found
```

Health endpoints:

```text
$ curl -s http://192.168.10.23:9090/-/healthy
Prometheus Server is Healthy.
$ curl -s http://192.168.10.23:3000/api/health
{ "database": "ok", "version": "13.4.0", ... }
```

`localhost:9090` works only inside the container, because the port is published on `192.168.10.23`:

```text
$ sudo docker compose exec prometheus wget -qO- http://localhost:9090/-/healthy
Prometheus Server is Healthy.
```

`systemctl status` (illustrative; PID, memory and times will differ):

```text
$ systemctl status pmp-node-exporter
● pmp-node-exporter.service - Proxmox monitoring platform node_exporter 1.10.2
     Loaded: loaded (/etc/systemd/system/pmp-node-exporter.service; enabled; ...)
     Active: active (running) since ...
```

Stage 8 script output (from the offline test; live counts will differ):

```text
PASS pve scrape up
PASS node scrape up
PASS host metrics
PASS node seen by PVE API
PASS VM metrics
```

### Screenshots to capture as proof

- [ ] Prometheus `http://192.168.10.23:9090/targets`: every target `UP`. After steps 1 to 7 these are
      `prometheus`, `ubuntu-servers`, `pve-exporter`, `proxmox-pve` (`.6`), `proxmox-nodes` (`.6`)
      and `proxmox-linux` (this server); `proxmox-windows` is empty
- [ ] Prometheus `/rules`: 19 rules in healthy state
- [ ] Prometheus `/alerts`: rules listed; any firing alert explained
- [ ] Grafana **Connections → Data sources → Test**: success
- [ ] Grafana **Proxmox Infrastructure Overview**: panels populated for every node
- [ ] Grafana **Node Overview**, **Linux VMs**, **Windows VMs** with a real host selected (Windows stays empty until a guest is added)
- [ ] Grafana **Prometheus Monitoring** and **Exporter Health**

Alerts notify nobody until Alertmanager is deployed
([example routing](config/alertmanager.yml.example)).

## 5. Project overview

**What it does.** Helps you plan and check a monitoring stack before touching infrastructure:
validates configuration, generates Prometheus target files and Grafana dashboards, ships alert
rules, and checks exporter metric compatibility.

**Why.** Hand-built monitoring drifts, leaks credentials, and fails quietly (for example a
single wrong scrape parameter can remove every Proxmox metric). The checks here catch that offline.

**Capabilities**

- Read-only (GET-only) Proxmox API client and guest discovery.
- File-based service discovery generation (`sync-targets`).
- 19 alert rules and 6 dashboards, generated from code and tested.
- Offline readiness, audit, coverage and pilot-preflight reports.
- Exporter install and rollback **planning** (remote installation is deliberately disabled).

**Technology:** Python 3.11+, PyYAML, requests, Prometheus, Grafana, pve-exporter, node_exporter,
windows_exporter.

**Scope:** standalone (non-clustered) Proxmox VE hosts, QEMU VMs with per-guest monitoring, LXC
containers summarised at host level only. Out of scope: log collection,
clustered Proxmox, automated remote installation.

**Feature states**

| State | What is in it |
| --- | --- |
| Implemented and tested locally | CLI, generators, alert rules, dashboards, validators, isolated end-to-end test |
| Implemented, never run against live systems | `discover`, `report`, `sync-targets`, `sync-dashboards` |
| Planned | Live read-only pilot, staging with real exporters, production integration |
| **Deployed** | **Nothing** |

## 6. Repository structure

| Path | Purpose | Notable contents |
| --- | --- | --- |
| `src/proxmox_mon/` | Python package | `cli.py`, `proxmox_client.py`, `target_generator.py`, `alert_rules.py`, `dashboard_generator.py`, `metric_compatibility.py` |
| `config/` | Example configuration | hosts, profiles, pve-exporter, Prometheus, exporter profiles, all-in-one alert file |
| `prometheus/` | Prometheus assets | `rules/` (generated, 4 files), `file_sd.example.yml`, `pve_hosts.example.json` |
| `grafana/` | Grafana assets | `dashboards/` (generated, 6 files), `provisioning/` examples |
| `staging/` | Localhost-only Compose stack | mock exporters, safety guard, its own tests |
| `tests/` | Tests | unit tests, `fixtures/metrics/`, `prometheus/alerts_test.yml`, `integration/` |
| `deploy/` | Production deployment files | Compose override, target files, `merge_prometheus.py` |
| `scripts/` | Tooling | `validate_all.sh`, `secret_scan.py` |
| `inventory/`, `exporters/` | Sanitised example data | inventory JSON, exporter registry, checksum format |
| `docs/` | Guides and stage history | see [links](#documentation) |

**Generated outputs** (gitignored): `targets/`, `backups/`, `reports/`, `*/registry.json`.
**Generated and committed:** `prometheus/rules/`, `staging/prometheus/alerts/`,
`config/alert_rules.yml.example`, `grafana/dashboards/`. Tests fail if they differ from the generators.

## 7. Project completion status

Calculated 2026-12-31 on branch `feature/complete-defect-remediation` (pushed, not merged).

| Area | Status | Evidence | Remaining work |
| --- | --- | --- | --- |
| Foundation | Done | Stage 0, CI workflow | — |
| Readiness CLI | Done (offline) | Stages 1–2, unit tests | Live checks |
| Inventory audit | Done (offline) | Stage 3 | Real inventory |
| API pilot preflight | Offline only | Stage 4A | Live pilot (Stage 4B blocked) |
| Exporter coverage | Done (offline) | Stage 5 | Real exporter data |
| Prometheus readiness | Done (offline) | Stage 6 | Existing production config review |
| Defect remediation | Done locally | 3 defects, 5 gaps, regression tests | Review and merge |
| Alert rules | Done locally | 19 rules, `promtool` unit tests | Deploy Alertmanager with real receivers; live tuning |
| Grafana dashboards | Done locally | 6 load in an isolated Grafana 13.4.0 | Visual check against real data |
| Documentation | Written | This README and `docs/` | Verify deployment steps on hardware |
| Local integration | Done | [27/27 isolated checks](docs/validation-report.md) | Mock guest exporters only |
| Test Proxmox deployment | **Blocked** | [Plan](docs/stage-8-plan.md), approved | SSH access to the node |
| Production deployment | **Not started** | — | All of the above |

| Dimension | Weight | Done / total | Completion |
| --- | ---: | ---: | ---: |
| Development | 35% | 22 / 23 | 95.7% |
| Testing | 20% | 12 / 17 | 70.6% |
| Documentation | 15% | 25 / 26 | 96.2% |
| Deployment readiness | 30% | 0 / 10 | 0.0% |
| **Overall** | 100% | weighted sum | **62.0%** |

The item lists behind each denominator are in [docs/project-status.md](docs/project-status.md).
The weights are a project judgement, not a standard.

## 8. System requirements

"Tested" means exercised locally with synthetic data. **Nothing is verified on live systems.**

| Component | Version | Basis |
| --- | --- | --- |
| Development OS | Ubuntu/Linux (the CLI uses `fcntl`; Windows is not supported) | Tested on Linux |
| Python | 3.11+ (CI uses 3.12) | `pyproject.toml`; tested on 3.12.3 |
| Prometheus | 3.13.7 | Tested (container) |
| Grafana | 13.4.0 | Dashboard import tested (container) |
| Proxmox VE | 9.1.x expected | **Unverified** |
| prometheus-pve-exporter | 3.4.3 pinned | Tested against a fake API. A 3.12.0 image also exists on the development host; which one production runs is **unverified** |
| node_exporter | 1.10.2 pinned | Metric names only; **unverified** |
| windows_exporter | 0.29.2 pinned | Metric names checked against its source; **unverified** on Windows |
| Windows guests | A release supported by windows_exporter 0.29.2 | **Unverified** |

**Ports:** see [Prerequisites](#21-prerequisites).
**Permissions:** a Proxmox token with the `PVEAuditor` role (or equivalent read-only set); local
root only for installing services.
**Hardware (planning estimate, unmeasured):** development 2 GB RAM; monitoring server 4 vCPU,
8 GB RAM, SSD sized to your retention.

## 9. Development setup

```bash
python3 --version                      # 1. must be 3.11 or newer
python3 -m venv .venv                  # 2. create a virtual environment
source .venv/bin/activate              # 3. activate it
pip install -r requirements.txt        # 4. runtime dependencies
pip install -e .                       #    and the proxmox-mon command
pip install bandit pip-audit           # 5. development tools (as CI does)

# 6. check example configuration
proxmox-mon --config config/hosts.example.yaml health-check
proxmox-mon prometheus-readiness --prometheus-config config/prometheus.yml.example

# 7. unit and integration tests
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m unittest discover -s staging/tests -v

bash scripts/validate_all.sh           # 8-9. full offline validation
proxmox-mon --help                     # 10. CLI help

# 11. readiness checks against local fixtures
proxmox-mon prometheus-readiness --prometheus-config config/prometheus.yml.example \
  --metric-fixture pve-lab-01:pve-exporter=tests/fixtures/metrics/pve_exporter_3.4.3.prom
```

`validate_all.sh` uses a local `promtool`, or a locally present `prom/prometheus:v3.13.7` image
with `--network none`. It **skips** the Prometheus checks, and says so, if neither exists.

The isolated end-to-end test (containers with no network, no pulls) is described in
[docs/validation-report.md](docs/validation-report.md#reproducing-the-isolated-end-to-end-test).

## 10. Configuration

All IP addresses in this repository's examples (`192.0.2.x`) are **placeholders**.

| File | Purpose | You must change | Validate with |
| --- | --- | --- | --- |
| `config/hosts.example.yaml` | Proxmox host registry | addresses, host IDs, token env names | `proxmox-mon --config config/hosts.yaml health-check` |
| `config/prometheus.yml.example` | Scrape jobs and rule files | exporter address, paths | `promtool check config` |
| `config/pve.yml.example` | pve-exporter credentials | token name and value | start exporter and scrape once |
| `config/exporters.example.yaml` | Exporter install profiles | listen address for remote scraping | `proxmox-mon plan-exporter-install ...` |
| `prometheus/pve_hosts.example.json` | File discovery for Proxmox hosts | address, `host_id`, `exporter_module` | `prometheus-readiness --targets-dir` |
| `prometheus/rules/*.yml` | Alert rules | thresholds (in `alert_rules.py`) | `promtool check rules`, `promtool test rules` |
| `grafana/provisioning/*` | Datasource and dashboard provisioning | datasource URL and UID | `proxmox-mon validate-dashboards` |

Two mistakes worth knowing before you start:

- The Proxmox scrape job needs `cluster: ["1"]`. With `cluster: ["0"]` pve-exporter returns no
  status, CPU, memory or storage metrics.
- pve-exporter does **not** expand `${VARIABLES}` in `pve.yml`; the real file must contain the
  values and be readable only by the exporter's user.

Field-by-field guide, safe defaults and Windows/Linux exporter settings:
[docs/configuration.md](docs/configuration.md).

## 11. Security

- API tokens: dedicated, per host, read-only; never in Git, chat, or command lines.
- TLS verification stays on (`verify_ssl: true`, `tls_verify: true`).
- Exporters have no authentication by default: firewall them to the Prometheus server.
- Scan before committing: `secret_scan.py`, Gitleaks, Bandit, `pip-audit`.
- Grafana access should use role-based accounts; do not enable anonymous access.
- Before publishing or sharing the repository, review the internal IP addresses and hostnames
  still present in older stage documents and test files.

Full guidance: [docs/security.md](docs/security.md).

## 12. CLI reference

Run as `proxmox-mon <command>` (or `PYTHONPATH=src python3 -m proxmox_mon.cli <command>`).
Global options (`--config`, `--dry-run`, `--yes`, `--log-level`, `--log-format`) go **before**
the command. **Local** = no network access.

| Command | Purpose and example | Expected output | Scope |
| --- | --- | --- | --- |
| `health-check` | `--config config/hosts.example.yaml health-check` | `config_ok` summary | Local |
| `readiness` | `readiness --config config/hosts.example.yaml --mode offline` | PASS/WARN/FAIL report; example config gives FAIL (placeholder hosts) | Local |
| `inventory-audit` | `inventory-audit --config config/hosts.example.yaml --inventory-json inventory/inventory.example.json` | Audit report; example gives FAIL | Local |
| `api-pilot-preflight` | `api-pilot-preflight --config config/hosts.example.yaml --host-id exfservps1` | Gate report; FAIL without token variables | Local |
| `exporter-coverage` | `exporter-coverage --inventory-json inventory/inventory.example.json` | Coverage report | Local |
| `prometheus-readiness` | `prometheus-readiness --prometheus-config config/prometheus.yml.example` | Config report | Local |
| `validate-dashboards` | `validate-dashboards --dir grafana/dashboards` | `"validated": 6` | Local |
| `list-managed-dashboards` | `list-managed-dashboards` | Registry JSON | Local |
| `list-managed-exporters` | `list-managed-exporters --registry exporters/registry.example.json` | Registry JSON | Local |
| `plan-exporter-install` | `plan-exporter-install --target-id vm-101 --os linux --arch amd64 --profile linux_node_exporter --format json --output plan.json` | Plan, `status: install` | Local |
| `validate-exporter-plan` | `validate-exporter-plan --plan plan.json` | `"valid": true` | Local |
| `rollback-exporter` | `rollback-exporter --target-id example-vm-101 --registry exporters/registry.example.json --to-version 1.9.0` | Rollback plan (never executed) | Local |
| `add-proxmox` | `--config config/hosts.yaml add-proxmox --host-id lab --address 192.0.2.10` | Updated config plus backup | Local file |
| `remove-proxmox` | `--config config/hosts.yaml remove-proxmox --host-id lab` | Updated config plus backup | Local file |
| `backup` | `backup --file config/hosts.yaml` | Timestamped copy in `backups/` | Local file |
| `rollback` | `rollback --target config/hosts.yaml` | File restored from newest backup | Local file |
| `install-exporters` | Disabled by policy | Error, exit `2` | — |
| `discover` | `--config config/hosts.yaml discover` | Guests and storage | **Live API** |
| `report` | `--config config/hosts.yaml report --format csv` | Inventory report | **Live API** |
| `sync-targets` | `--config config/hosts.yaml sync-targets --output-dir targets` | Target files and unresolved guests | **Live API**; with `--dry-run` it is local and only lists the hosts it would query |
| `sync-dashboards` | `--dry-run sync-dashboards` | Planned dashboards | Dry run local; otherwise **live Grafana** |

Exit codes for report commands: `0` pass, `1` fail (or warnings with `--strict`), `2` input error.

## 13. Development and contribution

1. Branch from current `origin/master`: `feature/<short-name>`.
2. Change generators, not generated files. Regenerate rules and dashboards, then run the tests.
3. Style: match surrounding code (type hints, `unittest`); no formatter is enforced.
4. `bash scripts/validate_all.sh && git diff --check`
5. Security: `bandit -r src/proxmox_mon -ll`, `pip-audit`, `gitleaks git .`
6. Open a pull request to `master`; wait for CI and review. Branch protection settings have not
   been verified, so do not rely on them to block a merge.

## 14. Roadmap and pending work

| Stage | State |
| --- | --- |
| 0, 1, 2, 3, 4A, 5, 6 | Merged |
| Defect remediation, extra alerts and dashboards (7C) | Done locally, awaiting review |
| **4B — live pilot prerequisites** | **Blocked** |
| Test environment deployment | Not started |
| Production deployment | Not started |

**Stage 4B prerequisites, all unverified:** (1) Proxmox host identity and version, (2) trusted CA
bundle, (3) dedicated `monitoring@pve` token, (4) least-privilege permissions, (5) TCP 8006 access
from the monitoring server, (6) approved change window.

**Other remaining work:** deploying Alertmanager with real receivers; confirming the production
pve-exporter version.

## Documentation

[Architecture](docs/architecture.md) · [Installation](docs/installation.md) ·
[Configuration](docs/configuration.md) · [Deployment](docs/deployment-guide.md) ·
[Troubleshooting](docs/troubleshooting.md) · [Security](docs/security.md) ·
[Rollback](docs/rollback.md) · [Project status](docs/project-status.md) ·
[Validation report](docs/validation-report.md) · [Changelog](docs/CHANGELOG.md) ·
[Metric compatibility](docs/metric-compatibility-matrix.md) · [Staging](staging/README.md) ·
[Roadmap](docs/project-roadmap.md)

## License

No `LICENSE` file is present. Ask the repository owner about usage and distribution rights.
