# Enterprise Proxmox Centralized Monitoring Platform

## About the Project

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

## Architecture

![Proxmox Monitoring Architecture](docs/architecture.svg)

- **PVE Exporter** reads each Proxmox API with a read-only token and reports hosts, VMs and LXCs.
- **Node Exporter** (`:9100`) and **Windows Exporter** (`:9182`) report operating system metrics.
- **Prometheus** (`:9090`) scrapes the exporters every 30 seconds, stores the data and evaluates 19 alert rules.
- **Grafana** (`:3000`) queries Prometheus and shows 6 dashboards.
- **Python CLI** discovers guests and writes target files. Alert notifications need Alertmanager, which is not deployed.

## How to Deploy (Step-by-Step)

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
git checkout feature/complete-defect-remediation     # until merged to master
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

**4.5 Node Exporter on the monitoring server:** run the
[Linux guest block](docs/runbook.md#linux-guests) here, then
[register it](docs/runbook.md#step-7-node_exporter-on-the-monitoring-server-itself).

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

## Troubleshooting Process (Step-by-Step)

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
