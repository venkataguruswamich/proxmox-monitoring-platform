# Detailed runbook

Full reference behind the [README](../README.md): new-server setup, Linux and Windows guests,
rollback, extra troubleshooting and the CLI. None of the commands that change a server has been
run against real infrastructure; each needs the owner's approval and a change window.

## Contents

1. [Project overview](#1-project-overview)
2. [Architecture](#2-architecture)
3. [Requirements and prerequisites](#3-requirements-and-prerequisites)
4. [Repository structure](#4-repository-structure)
5. [Deployment guide](#5-deployment-guide)
6. [Access and verify](#6-access-and-verify)
7. [Troubleshooting](#7-troubleshooting)
8. [Reference](#8-reference)

---

## 1. Project overview

The platform gives one place to see the health of several standalone **Proxmox VE** hosts and what
runs on them, using **Prometheus** for collection and alert rules and **Grafana** for dashboards.

**Problem it solves:** each Proxmox host only shows itself, with no shared history or alerting.
Hand-built monitoring also drifts, leaks credentials and fails quietly: one wrong scrape parameter
can remove every Proxmox metric.

| What is monitored | How | Detail |
| --- | --- | --- |
| Proxmox VE hosts | PVE API, plus `node_exporter` | Availability, CPU, memory, storage |
| Guest VMs | PVE API | State, CPU, memory, disk and network as the hypervisor sees them |
| LXC containers | PVE API only | Reported by the hypervisor; no in-container exporter |
| Linux endpoints | `node_exporter` | OS-level CPU, memory, filesystem, network |
| Windows endpoints | `windows_exporter` | OS-level CPU, memory, disk, network |
| The monitoring itself | Prometheus self-scrape, exporter `/metrics` | Missing targets, failed or slow scrapes |

**Key features**

- Central metrics for all hosts, with 15 days / 20 GB retention.
- 19 alert rules (hosts, guests, storage, exporters). **Notifications need Alertmanager, which is
  not deployed.**
- 6 Grafana dashboards, generated from code and provisioned from files.
- `proxmox-mon` Python CLI: read-only discovery, target file generation, offline readiness and
  audit reports. Remote exporter installation is deliberately disabled.

**Out of scope:** log collection, clustered Proxmox, automated remote installation.

## 2. Architecture

```mermaid
flowchart LR
    subgraph PVE["Proxmox VE hosts"]
        H4["192.168.10.4<br/>API :8006"]
        H5["192.168.10.5<br/>API :8006"]
        H6["192.168.10.6 (test node)<br/>API :8006"]
        LXC["LXC containers"]
    end

    subgraph EXP["Exporters on hosts and guests"]
        NE["Node Exporter :9100<br/>Proxmox hosts and Linux VMs"]
        WE["Windows Exporter :9182<br/>Windows VMs"]
    end

    subgraph MON["EXFSERGRAFANL1 - 192.168.10.23 - Ubuntu 24.04.5"]
        PX["PVE Exporter :9221<br/>internal only"]
        PROM["Prometheus 3.13.7 :9090<br/>scrape, store, alert rules"]
        GRAF["Grafana 13.4.0 :3000<br/>6 dashboards"]
        CLI["proxmox-mon<br/>Python CLI"]
        AM["Alertmanager<br/>planned, not deployed"]
    end

    ADMIN(["Administrator"])

    PX -->|"HTTPS, read-only token"| H4
    PX -->|"HTTPS, read-only token"| H5
    PX -->|"HTTPS, read-only token"| H6
    H6 -.->|"API reports VMs and containers"| LXC
    PROM -->|"scrape /pve"| PX
    PROM -->|"scrape /metrics"| NE
    PROM -->|"scrape /metrics"| WE
    GRAF -->|"PromQL"| PROM
    PROM -.->|"alerts"| AM
    CLI -.->|"GET-only discovery"| PVE
    CLI -.->|"target files"| PROM
    ADMIN --> GRAF
    ADMIN --> PROM
```

| Flow | Path |
| --- | --- |
| Hypervisor, VM and LXC metrics | Proxmox API → PVE Exporter → Prometheus → Grafana |
| Linux metrics | Node Exporter → Prometheus → Grafana |
| Windows metrics | Windows Exporter → Prometheus → Grafana |
| Automation | CLI → Proxmox API (read) → target files → Prometheus |

Label model and alert design: [docs/architecture.md](architecture.md).

## 3. Requirements and prerequisites

### 3.1 Hardware and operating systems

| Machine | Supported / expected | Minimum | Recommended |
| --- | --- | --- | --- |
| Monitoring server | Ubuntu 24.04.5 LTS | 2 vCPU, 4 GB RAM, 40 GB disk | 4 vCPU, 8 GB RAM, 100 GB SSD |
| Proxmox VE hosts | 9.1.x expected, standalone | — | — |
| Linux guests | 64-bit distribution with systemd | — | — |
| Windows guests | A release supported by windows_exporter 0.29.2 | — | — |

Sizing figures are estimates, not load-tested. The current server has 8 vCPU, 31 GB RAM and a
98 GB disk (74 GB free). The Proxmox and guest versions have not been verified on live systems.

### 3.2 Software versions

| Software | Version | Notes |
| --- | --- | --- |
| Prometheus | 3.13.7 | Container |
| Grafana | 13.4.0 | Container |
| prometheus-pve-exporter | 3.4.3 for a new server | The running server uses a local image containing **3.12.0**; the guide leaves it in place |
| node_exporter | 1.10.2 | systemd service |
| windows_exporter | 0.29.2 | Windows service |
| Python | 3.11+ (CI uses 3.12) | With PyYAML and requests |
| Docker Engine + Compose v2 | any current release | Runs the server stack and local tests |
| Git | any current release | |

### 3.3 Proxmox read-only API token

Run **on each Proxmox node** as root. Skip this on a node where you use the script in
[5.3](#53-set-up-proxmox-hosts), which does it for you.

```bash
pveum user add pmp-monitor@pve --comment "monitoring (read-only)"
pveum acl modify / --users pmp-monitor@pve --roles PVEAuditor
pveum user token add pmp-monitor@pve exporter --privsep 1      # the secret is shown ONCE
pveum acl modify / --tokens 'pmp-monitor@pve!exporter' --roles PVEAuditor
pveum user token permissions pmp-monitor@pve exporter          # verify: VM.Audit, Sys.Audit, Datastore.Audit
```

`user add` and `token add` fail if the object already exists; that is harmless, but a lost secret
cannot be shown again (remove the token and add it again).

### 3.4 Network and firewall

| Source | Destination | Port | Protocol | Purpose |
| --- | --- | ---: | --- | --- |
| `192.168.10.23` | `192.168.10.4`, `.5`, `.6` | 8006 | TCP (HTTPS) | PVE API |
| `192.168.10.23` | `192.168.10.4`, `.5`, `.6` | 9100 | TCP (HTTP) | Host node_exporter |
| `192.168.10.23` | Linux guests | 9100 | TCP (HTTP) | node_exporter |
| `192.168.10.23` | Windows guests | 9182 | TCP (HTTP) | windows_exporter |
| Compose network | `192.168.10.23` | 9100 | TCP (HTTP) | The server's own node_exporter |
| Prometheus container | pve-exporter container | 9221 | TCP (HTTP) | Not published outside Docker |
| Admin workstations | `192.168.10.23` | 3000 | TCP (HTTP) | Grafana |
| Admin workstations | `192.168.10.23` | 9090 | TCP (HTTP) | Prometheus |
| Admin / monitoring | Nodes and guests | 22 | TCP (SSH) | Installation |

**UFW**

- On a Linux guest that already uses UFW:

  ```bash
  sudo ufw allow from 192.168.10.23 to any port 9100 proto tcp
  sudo ufw status numbered
  ```

- Never enable a firewall that is off without first allowing SSH.
- Ports published by Docker (3000, 9090) **bypass UFW**. Restrict them on the network.
  **Prometheus has no login.**

## 4. Repository structure

```text
proxmox-monitoring-platform/
├── src/proxmox_mon/          Python package and the proxmox-mon CLI
├── config/                   Example configs: hosts, Prometheus, pve-exporter, Alertmanager
├── prometheus/rules/         Alert rules (generated from alert_rules.py)
├── grafana/
│   ├── dashboards/           6 dashboard JSON files (generated)
│   └── provisioning/         Datasource and dashboard provisioning examples
├── deploy/                   Production files
│   ├── compose.override.yml  Adds rules, targets, dashboards to the stack
│   ├── new-server/           Base Compose stack, for a NEW server only
│   ├── merge_prometheus.py   Merges project jobs into an existing prometheus.yml
│   └── *.json                Target files and dashboard provider
├── scripts/                  validate_all.sh, secret_scan.py, stage8/ (node setup)
├── tests/                    Unit tests, promtool rule tests, isolated end-to-end test
├── staging/                  Localhost-only stack with mock exporters
├── inventory/, exporters/    Sanitised example data
├── docs/                     Design notes, guides, stage history
└── .env.example              Template for local CLI secrets
```

Rules and dashboards are generated: change the generator, not the output. Tests fail if they differ.

## 5. Deployment guide

Run the steps in order, from `192.168.10.23` unless stated. Keep one shell open so that variables
such as `REPO` stay set.

### 5.1 Clone and configure

```bash
sudo apt-get install -y git python3 python3-venv python3-yaml curl openssl openssh-client
git clone https://github.com/venkataguruswamich/proxmox-monitoring-platform.git
cd proxmox-monitoring-platform
git checkout feature/complete-defect-remediation   # until this branch is merged to master
REPO=$(git rev-parse --show-toplevel)

python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt && pip install -e .
```

Create local secret files (needed only for the CLI; both are gitignored):

```bash
[ -e .env ] || install -m 600 .env.example .env
[ -e config/hosts.yaml ] || install -m 600 config/hosts.example.yaml config/hosts.yaml
${EDITOR:-nano} .env config/hosts.yaml       # real addresses and token values
set -a; . ./.env; set +a                     # the CLI does not read .env by itself
```

**Verify:**

```bash
stat -c '%a %n' .env config/hosts.yaml       # 600 for both
proxmox-mon --config config/hosts.yaml health-check     # "status": "config_ok"
```

### 5.2 Validate locally

```bash
docker pull prom/prometheus:v3.13.7
bash scripts/validate_all.sh
pip install ruff bandit pip-audit
ruff check src tests staging scripts deploy && bandit -q -r src/proxmox_mon -ll && pip-audit -r requirements.txt
```

**Verify:** the script ends with `=== ALL OFFLINE VALIDATION CHECKS COMPLETED ===` and no
`SKIPPED:` line. (`WARNING` log lines from tests that abort a command on purpose are expected.)

**Isolated end-to-end test** (containers have no network and are removed afterwards):

```bash
docker pull grafana/grafana:13.4.0 && docker pull python:3.12-slim
python3 -m venv /tmp/pve-venv && /tmp/pve-venv/bin/pip install prometheus-pve-exporter==3.4.3
curl -fLO https://github.com/prometheus/alertmanager/releases/download/v0.28.1/alertmanager-0.28.1.linux-amd64.tar.gz
mkdir -p /tmp/am && tar xzf alertmanager-0.28.1.linux-amd64.tar.gz -C /tmp/am --strip-components=1
PVE_EXPORTER_SITE=$(echo /tmp/pve-venv/lib/python3.*/site-packages) ALERTMANAGER_DIR=/tmp/am \
  python3 tests/integration/run_isolated.py
rm alertmanager-0.28.1.linux-amd64.tar.gz
```

**Verify:** `27/27 checks passed`.

### 5.3 Set up Proxmox hosts

Do `192.168.10.6` (test) first, and continue to production only after it passes the exit criteria
in [docs/stage-8-plan.md](stage-8-plan.md). Then repeat this block with `NODE_IP` set to
`192.168.10.4`, then `192.168.10.5`. `scripts/stage8/pve_node.sh` creates the read-only user and
token and installs node_exporter; it never touches the PVE firewall, network or guests.

```bash
cd "$REPO"
NODE_IP=192.168.10.6                          # then .4, then .5
NODE=root@$NODE_IP; OPT="-i $HOME/.ssh/pmp_stage8 -o IdentitiesOnly=yes"
[ -e ~/.ssh/pmp_stage8 ] || ssh-keygen -t ed25519 -f ~/.ssh/pmp_stage8 -N '' -C pmp-stage8
ssh-copy-id -i ~/.ssh/pmp_stage8.pub $NODE    # asks for the node's root password

W=$(mktemp -d); V=1.10.2
curl -fL -o "$W/node_exporter.tar.gz" \
  https://github.com/prometheus/node_exporter/releases/download/v$V/node_exporter-$V.linux-amd64.tar.gz

ssh $OPT $NODE 'hostname; pveversion; free -m; ss -ltn "sport = :9100"'      # baseline
R=$(ssh $OPT $NODE 'mktemp -d /root/pmp.XXXXXX')
scp $OPT scripts/stage8/pve_node.sh "$W/node_exporter.tar.gz" $NODE:$R/
ssh $OPT $NODE "NODE_IP=$NODE_IP bash $R/pve_node.sh plan"                   # changes nothing
ssh $OPT $NODE "NODE_IP=$NODE_IP bash $R/pve_node.sh apply $R/node_exporter.tar.gz"
ssh $OPT $NODE "NODE_IP=$NODE_IP bash $R/pve_node.sh verify"
```

**Verify** from the monitoring server, using temporary containers:

```bash
scp $OPT $NODE:/var/lib/pmp-stage8/token.json "$W/token.json" && chmod 600 "$W/token.json"
scp $OPT $NODE:/etc/pve/pve-root-ca.pem "$W/ca.pem"
TARGET=$NODE_IP bash scripts/stage8/verify_live.sh "$W/token.json" "$W/ca.pem"   # every line PASS
```

`verify_live.sh` uses the local image `pve-exporter-python312:test`; on a new server prefix it with
`PVE_IMAGE=prompve/prometheus-pve-exporter:3.4.3`.

**Keep `$W` for `.4` and `.5`** until step 5.4 has added their tokens to the monitoring server.
Then remove the temporary files and key from each node:

```bash
ssh $OPT $NODE "rm -rf $R; sed -i --follow-symlinks '/ pmp-stage8\$/d' /root/.ssh/authorized_keys"
rm -rf "$W"          # delete ~/.ssh/pmp_stage8* after the last node
```

#### Linux guests

Run on each guest:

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

**Verify:** `systemctl is-active node_exporter` prints `active`, and from the monitoring server
`curl -s http://<GUEST_IP>:9100/metrics | grep -c '^node_'` prints a number above 0.
Add the UFW rule from [3.4](#34-network-and-firewall) if the guest uses UFW.

#### Windows guests

In an elevated PowerShell on each guest:

```powershell
$msi = "windows_exporter-0.29.2-amd64.msi"
Invoke-WebRequest -OutFile $msi https://github.com/prometheus-community/windows_exporter/releases/download/v0.29.2/$msi
if ((Get-FileHash $msi -Algorithm SHA256).Hash -ne "da0a779fc23619eb3663827edcbebd76f3685579c2f7e12df5736169fd2474fa") { throw "checksum mismatch" }
msiexec /i $msi /qn ENABLED_COLLECTORS="cpu,memory,logical_disk,net,os,cs,system" LISTEN_PORT=9182 REMOTE_ADDR=192.168.10.23
```

**Set `REMOTE_ADDR`**: without it the installer's firewall exception accepts any source.

**Verify:** `Get-Service windows_exporter` shows `Running`, and from the monitoring server
`curl -s http://<GUEST_IP>:9182/metrics | grep windows_memory_physical_total_bytes` returns a value.

### 5.4 Deploy the monitoring server (`192.168.10.23`)

This server **already runs a Compose stack** in `/opt/monitoring`. Update it; do not install a
second one. Start at step 1. **Only on a brand-new server**, first do step 0.

#### Step 0: new server only

```bash
[ -e /opt/monitoring/docker-compose.yml ] && echo "STOP: a stack exists, go to step 1"
```

If that printed nothing, install Docker Engine with the Compose plugin
([official instructions](https://docs.docker.com/engine/install/ubuntu/)), then:

```bash
sudo systemctl enable --now docker
sudo install -d -o $USER -g $USER /opt/monitoring /opt/monitoring/prometheus \
  /opt/monitoring/grafana/provisioning/datasources
sudo install -d -m 750 /opt/monitoring/proxmox-exporter /opt/monitoring/proxmox-exporter/certs
cp "$REPO/deploy/new-server/docker-compose.yml" /opt/monitoring/
cp "$REPO/config/prometheus.yml.example" /opt/monitoring/prometheus/prometheus.yml
cp "$REPO/grafana/provisioning/datasources/prometheus.example.yaml" \
   /opt/monitoring/grafana/provisioning/datasources/prometheus.yml
sudo install -m 600 -o 101 -g 101 /dev/null /opt/monitoring/proxmox-exporter/pve.yml
sudo install -m 644 /dev/null /opt/monitoring/proxmox-exporter/certs/pve-root-ca.pem
install -m 600 /dev/null /opt/monitoring/.env
${EDITOR:-nano} /opt/monitoring/.env      # MONITOR_IP=, GRAFANA_ADMIN_USER=, GRAFANA_ADMIN_PASSWORD=
```

Run step 3, then add the test node's token as module `default` (the step 4 script), then
`cd /opt/monitoring && sudo docker compose up -d`. Skip steps 1, 2 and the merge: a new server
already has the full Prometheus configuration.

#### Step 1: look first

```bash
cd /opt/monitoring
ls; sudo docker compose config --services; sudo docker compose ps -a
sudo docker logs --tail 50 prometheus
ls compose.override.yml docker-compose.override.yml 2>/dev/null   # if one exists, MERGE, do not copy over it
```

Prometheus was stopped deliberately or by an unknown actor on 2026-12-29 (clean `SIGTERM`).
**Confirm with whoever stopped it before starting it.**

#### Step 2: back up

The archive contains the API token, so keep it root-only.

```bash
B=/var/backups/pmp-$(date +%Y%m%dT%H%M%SZ); sudo install -d -m 700 $B
sudo tar czf $B/config.tgz -C /opt monitoring
sudo docker compose stop grafana
for v in prometheus_data grafana_data; do
  sudo docker run --rm --network none --user root -v monitoring_$v:/data:ro -v $B:/backup \
    --entrypoint tar prom/prometheus:v3.13.7 czf /backup/$v.tgz -C /data .
done
sudo docker compose start grafana
echo "$B"          # write this down for rollback
```

**Verify:** `sudo ls -l $B` shows three non-empty `.tgz` files.

#### Step 3: stage rules, targets and dashboards

```bash
P=/opt/monitoring/pmp
sudo install -d -m 755 $P $P/rules $P/targets $P/dashboards
sudo install -m 644 $REPO/prometheus/rules/*.yml $P/rules/
sudo install -m 644 $REPO/grafana/dashboards/*.json $P/dashboards/
sudo install -m 644 $REPO/deploy/grafana-dashboards.yml $P/
for f in $REPO/deploy/*.json; do                      # never overwrites your edited target files
  [ -e $P/targets/${f##*/} ] || sudo install -m 644 $f $P/targets/
done
sudo cp -n $REPO/deploy/compose.override.yml /opt/monitoring/compose.override.yml
```

The shipped target files contain only `192.168.10.6`. Set `node_name` in
`$P/targets/proxmox-nodes.json` to the node's real hostname.

#### Step 4: add tokens and targets for each node

Standalone nodes have separate tokens, so each needs its own module in `pve.yml`. The existing
module `default` serves `.6`. For `.4` and `.5` (here `pve-4`), with `$W` from step 5.3:

```bash
sudo python3 -I $REPO/deploy/add_pve_module.py "$W/token.json" "$W/ca.pem" pve-4
sudo docker compose up -d --force-recreate pve-exporter
```

Then list every prepared node in both target files (example after `.4` is ready):

```bash
sudo tee $P/targets/pve_hosts.json <<'EOF'
[
  {"targets": ["192.168.10.4"], "labels": {"host_id": "pve-4", "exporter_module": "pve-4"}},
  {"targets": ["192.168.10.6"], "labels": {"host_id": "pve-6", "exporter_module": "default"}}
]
EOF
sudo tee $P/targets/proxmox-nodes.json <<'EOF'
[
  {"targets": ["192.168.10.4:9100"], "labels": {"host_id": "pve-4", "node_name": "pve-4", "environment": "production"}},
  {"targets": ["192.168.10.6:9100"], "labels": {"host_id": "pve-6", "node_name": "pve-6", "environment": "production"}}
]
EOF
```

Guests go into `linux.json` or `windows.json`. `guest_id` must be `vm-<VMID>` so that a stopped VM
does not raise an alert:

```json
[{"targets": ["192.0.2.50:9100"], "labels": {"host_id": "pve-6", "guest_id": "vm-101", "vm_name": "web01", "environment": "production"}}]
```

Prometheus picks up target file changes within 60 seconds.

#### Step 5: merge the Prometheus configuration (existing server)

The script keeps existing jobs and global settings, adds the project's jobs and rule files, and
drops the old `proxmox` job, which `proxmox-pve` replaces. Comments are not preserved; the
original is in `$B`. Running it again is harmless.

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

**Verify:** the merge prints
`jobs: prometheus, ubuntu-servers, pve-exporter, proxmox-pve, proxmox-linux, proxmox-windows, proxmox-nodes`
and `promtool` prints `SUCCESS`. Do not continue otherwise.

The existing `ubuntu-servers` host is not covered by the Linux alerts or dashboard. To include it,
add it to `targets/linux.json` and rerun with `--drop ubuntu-servers` as well.

#### Step 6: start

```bash
sudo systemctl enable --now docker            # containers use restart: unless-stopped
sudo docker compose up -d
sudo docker compose ps                        # prometheus, grafana, pve-exporter all "Up"
```

Then run the checks in [section 6](#6-access-and-verify).

#### Step 7: node_exporter on the monitoring server itself

```bash
ss -H -ltn 'sport = :9100'        # must print nothing
```

Run the [Linux guest](#linux-guests) block on this server (`GUEST_IP` becomes `192.168.10.23`), then:

```bash
echo '[{"targets": ["192.168.10.23:9100"], "labels": {"host_id": "monitoring", "guest_id": "exfsergrafanl1", "vm_name": "EXFSERGRAFANL1", "environment": "production"}}]' \
  | sudo tee /opt/monitoring/pmp/targets/linux.json     # merge by hand if the file already has guests
# Only takes effect if UFW is enabled; Prometheus connects from the Compose network
SUBNET=$(sudo docker network inspect monitoring_monitoring --format '{{(index .IPAM.Config 0).Subnet}}')
sudo ufw allow from "$SUBNET" to 192.168.10.23 port 9100 proto tcp
```

### 5.5 Rollback

**Monitoring server** (existing stack):

```bash
cd /opt/monitoring
B=/var/backups/pmp-YYYYmmddTHHMMSSZ       # the directory printed in step 2
sudo rm compose.override.yml              # only if you created it in step 3
sudo tar xzf $B/config.tgz -C /opt        # restores the previous configuration
sudo docker compose up -d --force-recreate
sudo docker compose stop prometheus       # only if it was stopped before the change
```

**Verify:** `sudo docker compose config -q` is silent and `sudo docker compose ps -a` matches the
state from step 1. To restore data too, stop the service, empty its volume and unpack the matching
`*.tgz` into it.

**New server:** `cd /opt/monitoring && sudo docker compose down` (data volumes are kept).

**Proxmox node** (removes only what `apply` created):

```bash
scp $OPT "$REPO/scripts/stage8/pve_node.sh" $NODE:/root/
ssh $OPT $NODE "NODE_IP=$NODE_IP bash /root/pve_node.sh rollback && rm /root/pve_node.sh"
```

Also remove that node from both target files.

**node_exporter** on a Linux guest or the monitoring server:

```bash
sudo systemctl disable --now node_exporter
sudo rm /etc/systemd/system/node_exporter.service /usr/local/bin/node_exporter
sudo userdel node_exporter && sudo systemctl daemon-reload
```

Delete any UFW rule with `sudo ufw status numbered` and `sudo ufw delete <number>`.
**Windows:** uninstall `windows_exporter` from *Apps & features*.

## 6. Access and verify

### 6.1 URLs and ports

| Service | URL | Notes |
| --- | --- | --- |
| Prometheus UI | `http://192.168.10.23:9090` | No login |
| Prometheus targets | `http://192.168.10.23:9090/targets` | Every target should be `UP` |
| Prometheus alerts | `http://192.168.10.23:9090/alerts` | 19 rules; also `/rules` |
| Grafana UI | `http://192.168.10.23:3000` | Login required |
| PVE Exporter | `http://pve-exporter:9221/metrics` | Inside the Docker network only |
| Node Exporter | `http://<host-or-guest>:9100/metrics` | From the monitoring server |
| Windows Exporter | `http://<guest>:9182/metrics` | From the monitoring server |

Traffic is plain HTTP. Put TLS in front before using it across an untrusted network.

### 6.2 First login

The admin name and initial password come from `/opt/monitoring/.env`:

```bash
grep '^GRAFANA_ADMIN_USER=' /opt/monitoring/.env
grep '^GRAFANA_ADMIN_PASSWORD=' /opt/monitoring/.env    # prints the secret: check who can see your screen
```

That password applies only when Grafana first creates its database. Change it in the UI
(**profile icon → Change password**), or reset it without putting it in shell history:

```bash
read -rsp 'New password: ' NEW; echo
printf '%s\n' "$NEW" | sudo docker exec -i grafana grafana cli admin reset-admin-password --password-from-stdin
unset NEW
```

### 6.3 Dashboards

Open **Dashboards → Proxmox** and pick `Prometheus` in the **Data source** selector.

| Dashboard | Use it for |
| --- | --- |
| Proxmox Infrastructure Overview | Start here: all hosts |
| Proxmox Node Overview | One Proxmox host |
| Proxmox Linux VMs | Linux guest detail |
| Proxmox Windows VMs | Windows guest detail (empty until a guest is added) |
| Proxmox Prometheus Monitoring | Prometheus health |
| Proxmox Exporter Health | Which exporters are answering |

### 6.4 Health checks

Run in `/opt/monitoring` on `192.168.10.23`. Outputs for a deployed stack are **expected**, not
observed.

| Command | Expected |
| --- | --- |
| `systemctl is-active docker node_exporter` | `active` twice |
| `sudo docker compose ps` | three services `Up` |
| `curl -s http://192.168.10.23:9090/-/healthy` | `Prometheus Server is Healthy.` |
| `curl -s http://192.168.10.23:9090/-/ready` | `Prometheus Server is Ready.` |
| `curl -s http://192.168.10.23:3000/api/health` | `"database": "ok"`, `"version": "13.4.0"` |
| `sudo docker compose exec prometheus wget -qO- http://pve-exporter:9221/metrics \| head -3` | metric lines |
| `curl -s 'http://192.168.10.23:9090/api/v1/query?query=count(up==0)'` | `"result":[]` |
| `ssh $OPT $NODE systemctl is-active pmp-node-exporter` | `active` |

## 7. Troubleshooting

Run on `192.168.10.23` in `/opt/monitoring`. Read logs before restarting anything. More cases:
[docs/troubleshooting.md](troubleshooting.md).

### 7.1 Target `DOWN` or `context deadline exceeded`

**Cause:** exporter stopped, wrong address, firewall, or a scrape slower than `scrape_timeout`.

```bash
curl -s 'http://192.168.10.23:9090/api/v1/targets?state=active' | python3 -c 'import sys,json
for t in json.load(sys.stdin)["data"]["activeTargets"]:
    if t["health"]!="up": print(t["labels"]["job"], t["scrapeUrl"], t["lastError"])'
curl -sS -m 10 -o /dev/null -w '%{http_code} %{time_total}s\n' http://<TARGET_IP>:9100/metrics
```

| curl result | Fix |
| --- | --- |
| `Connection refused` | On the target: `sudo systemctl restart pmp-node-exporter` (Proxmox node) or `node_exporter` (guest); check `sudo ss -ltnp 'sport = :9100'` |
| Timeout | Guest: `sudo ufw allow from 192.168.10.23 to any port 9100 proto tcp`. Proxmox node: `pve-firewall status`, and `IPAddressAllow` in `systemctl cat pmp-node-exporter` |
| `200` but slower than 10s | Raise `scrape_timeout` for that job (not above `scrape_interval`), then `sudo docker compose restart prometheus` |

**Verify:** the first command prints nothing.

### 7.2 PVE Exporter `401 Unauthorized`, or VM/LXC metrics missing

**Cause:** wrong token or module, a privilege-separated token without its own ACL, or
`cluster: ["0"]`.

```bash
sudo docker compose logs --tail 50 pve-exporter
# on the Proxmox node
pveum user token list pmp-monitor@pve
pveum user token permissions pmp-monitor@pve exporter     # must list VM.Audit, Sys.Audit, Datastore.Audit
pveum acl modify / --tokens 'pmp-monitor@pve!exporter' --roles PVEAuditor
pveum acl modify / --users pmp-monitor@pve --roles PVEAuditor
```

- `pve.yml` values must be literal (`${VAR}` is not expanded), and each `exporter_module` in
  `pve_hosts.json` must name a module in that file.
- The scrape job needs `cluster: ["1"]` and `node: ["1"]`.
- A certificate error means the node's CA is missing: append it (step 4) and keep
  `verify_ssl: true`.

Then `sudo docker compose restart pve-exporter`.

**Verify:** `curl -s 'http://192.168.10.23:9090/api/v1/query?query=count(pve_up{id=~"(qemu|lxc)/.*"})' -g`
returns the number of VMs and containers.

### 7.3 Grafana shows `No Data`, or a datasource UID error

**Cause:** wrong datasource selected, Prometheus down, or labels that do not match the filters.

```bash
sudo docker compose ps prometheus
curl -s 'http://192.168.10.23:9090/api/v1/query?query=pve_up' | head -c 400; echo
curl -s -u "$(grep -oP '^GRAFANA_ADMIN_USER=\K.*' .env)" http://192.168.10.23:3000/api/datasources   # asks for the password
```

**Fix:** if Prometheus is not `Up`, run `sudo docker compose up -d prometheus`. Pick the datasource
in the dashboard's **Data source** selector; no fixed UID is needed. The datasource URL must be
`http://prometheus:9090`, not `localhost`. If `pve_up` has no `host_id`, add `labels` to
`pve_hosts.json`. A panel counting failures or LXC containers can correctly read `0`.

**Verify:** datasource **Save & test** succeeds and the Infrastructure Overview fills in.

### 7.4 A service fails to start

**Cause:** port already in use, unreadable file, or invalid configuration.

```bash
sudo journalctl -u pmp-node-exporter -n 50 --no-pager     # Proxmox node
sudo journalctl -u node_exporter -n 50 --no-pager         # monitoring server and guests
sudo journalctl -u docker -n 50 --no-pager                # Docker itself
sudo docker compose ps -a; sudo docker compose logs --tail 50 prometheus
```

| Message | Fix |
| --- | --- |
| `bind: address already in use` | `sudo ss -ltnp 'sport = :9100'`; stop the other listener or change the port |
| `permission denied` on a file | `sudo chmod 755 pmp pmp/*; sudo chmod 644 pmp/*/* pmp/*.yml`; `pve.yml` stays 0600, owner 101 |
| `error loading config` | `sudo docker compose run --rm --no-deps --entrypoint promtool prometheus check config /etc/prometheus/prometheus.yml` |

**Verify:** `systemctl status <unit>` shows `active (running)`, or `docker compose ps` shows `Up`.

### 7.5 High disk usage, retention or WAL corruption

**Cause:** retention too large for the disk, or an unclean stop damaged the write-ahead log.

```bash
df -h /; sudo docker system df -v | grep -E 'prometheus_data|grafana_data'
sudo docker inspect prometheus --format '{{json .Config.Cmd}}'     # current flags
```

**Fix (disk):** change the values of `--storage.tsdb.retention.time=15d` and
`--storage.tsdb.retention.size=20GB` in `docker-compose.yml` (do not add second copies), then
`sudo docker compose up -d prometheus`. Lowering either **deletes older data permanently**.

**Fix (WAL):** only if logs show `corruption` or `invalid record` and Prometheus will not start.
Moving the WAL **loses roughly the last 2 to 3 hours of samples**, so back up first (step 2).

```bash
sudo docker compose stop prometheus
sudo docker run --rm --network none --user root -v monitoring_prometheus_data:/data \
  --entrypoint sh prom/prometheus:v3.13.7 -c 'mv /data/wal /data/wal.corrupt.$(date +%s)'
sudo docker compose start prometheus
```

**Verify:** `curl -s http://192.168.10.23:9090/-/ready` and `df -h /`.

## 8. Reference

### 8.1 CLI commands

Global options (`--config`, `--dry-run`, `--yes`, `--log-level`) go **before** the command.
`proxmox-mon <command> --help` lists the arguments.

| Commands | Reach |
| --- | --- |
| `health-check`, `readiness`, `inventory-audit`, `api-pilot-preflight`, `exporter-coverage`, `prometheus-readiness` | Offline reports. Exit `0` pass, `1` fail, `2` input error; with the example config some fail by design |
| `validate-dashboards`, `list-managed-dashboards`, `list-managed-exporters` | Local files |
| `plan-exporter-install`, `validate-exporter-plan`, `rollback-exporter` | Plans only; nothing is executed |
| `add-proxmox`, `remove-proxmox`, `backup`, `rollback` | Local config files, with backups |
| `discover`, `report` | **Live Proxmox API** (read-only) |
| `sync-targets` | **Live Proxmox API**; `--dry-run` is local |
| `sync-dashboards` | **Live Grafana**; `--dry-run` is local |
| `install-exporters` | Disabled by policy |

### 8.2 Security

- Tokens are dedicated, per host and read-only; never put them in Git, chat or command lines.
- Keep TLS verification on.
- Exporters have no authentication: firewall them to the monitoring server.
- Keep anonymous Grafana access off.
- Before publishing the repository, review the internal addresses and hostnames in it.

Full guidance: [docs/security.md](security.md).

### 8.3 Status and pending work

| Area | State |
| --- | --- |
| CLI, generators, rules, dashboards | Done, tested offline and in isolated containers |
| Test node `192.168.10.6` (Stage 8) | Not run |
| Production deployment | Not started |
| Alertmanager with real receivers | Pending |
| Live verification of Proxmox, guest and exporter versions | Pending |

Details: [project status](project-status.md) · [roadmap](project-roadmap.md).

### 8.4 Contributing

Branch from `origin/master`, change generators rather than generated files, run
`bash scripts/validate_all.sh && git diff --check`, and open a pull request.

### Documentation

[Architecture](architecture.md) · [Installation](installation.md) ·
[Configuration](configuration.md) · [Deployment](deployment-guide.md) ·
[Troubleshooting](troubleshooting.md) · [Security](security.md) ·
[Rollback](rollback.md) · [Validation report](validation-report.md) ·
[Changelog](CHANGELOG.md) · [Metric compatibility](metric-compatibility-matrix.md) ·
[Staging](../staging/README.md)

## License

No `LICENSE` file is present. Ask the repository owner about usage and distribution rights.
