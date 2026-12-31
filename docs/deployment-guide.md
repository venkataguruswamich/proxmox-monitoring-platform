# Deployment guide

> For the production server, which already runs a Docker Compose stack, follow section 2.4 of the
> [README](../README.md#2-step-by-step-deployment-guide). This guide is the generic reference.

> **Every command here is an example that requires an approved change window.** This project has
> never run them against real infrastructure. The repository has **no supported installer**
> (`install-exporters` is disabled); installation steps follow the upstream projects and must be
> checked against their documentation. Replace all `<PLACEHOLDERS>`.

## Phase A — Preparation
1. Verify Proxmox version and host identity (on the host): `pveversion`, `hostname -f`.
2. Confirm which monitoring server is approved and who owns it.
3. Confirm reachability from it: `nc -vz <PVE_HOST> 8006`.
4. Review firewall rules: 8006, 9221, 9100, 9182 ([port table](../README.md#1-architecture--host-inventory)).
5. Review DNS and TLS: the name or IP you connect to must appear in the certificate.
6. Obtain the Proxmox CA certificate (`/etc/pve/pve-root-ca.pem`) through a trusted channel.
7. Prepare a dedicated API user and token (Phase B).
8. Confirm least privilege: `PVEAuditor` only; review with `pveum user permissions monitoring@pve`.
9. Record change approval, window and contacts.
10. Write the [rollback plan](rollback.md) and take backups **before** changing anything.

## Phase B — Proxmox exporter
Dependencies: Python 3 with `venv` on the monitoring server.

Token (on the Proxmox host; the secret is shown once, store it in your secret manager):

```bash
pveum user add monitoring@pve --comment "read-only monitoring"
pveum acl modify / --users monitoring@pve --roles PVEAuditor
pveum user token add monitoring@pve prometheus --privsep 1
pveum acl modify / --tokens 'monitoring@pve!prometheus' --roles PVEAuditor
```

Exporter (on the monitoring server). If a pve-exporter already runs there, **reuse it** and only
add a module; do not start a second one on the same port.

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin pve_exporter
sudo python3 -m venv /opt/monitoring/pve-exporter
sudo /opt/monitoring/pve-exporter/bin/pip install prometheus-pve-exporter==3.4.3
sudo install -m 600 -o pve_exporter -g pve_exporter /dev/null /etc/prometheus/pve.yml
sudoedit /etc/prometheus/pve.yml      # structure: config/pve.yml.example, with real values
```

TLS: keep `verify_ssl: true`. Add the Proxmox CA to the system trust store
(`/usr/local/share/ca-certificates/<name>.crt`, then `sudo update-ca-certificates`). The Python
HTTP library may use its own bundle; setting
`Environment=REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt` in the unit is the usual fix
(not verified by this project).

`/etc/systemd/system/pve-exporter.service`:

```ini
[Unit]
Description=Prometheus Proxmox VE exporter
After=network-online.target

[Service]
User=pve_exporter
Environment=REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
ExecStart=/opt/monitoring/pve-exporter/bin/pve_exporter --config.file /etc/prometheus/pve.yml --web.listen-address 127.0.0.1:9221
Restart=on-failure
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now pve-exporter
```

Listener: `127.0.0.1` if Prometheus runs on the same machine without container isolation.
Otherwise bind the server's management IP and allow 9221 from Prometheus only. `/pve` lets the
caller choose the target host, so never leave it open.

Local validation (must show `pve_up`):

```bash
curl -s 'http://127.0.0.1:9221/pve?module=<MODULE>&target=<PVE_HOST>&cluster=1&node=1' | grep '^pve_up'
```

Prometheus scrape verification follows in Phase E.

## Phase C — Linux exporters
On each approved Linux VM (and Proxmox host, if wanted):

```bash
V=1.10.2
curl -LO https://github.com/prometheus/node_exporter/releases/download/v$V/node_exporter-$V.linux-amd64.tar.gz
curl -LO https://github.com/prometheus/node_exporter/releases/download/v$V/sha256sums.txt
sha256sum -c --ignore-missing sha256sums.txt
tar xzf node_exporter-$V.linux-amd64.tar.gz
sudo install -m 755 node_exporter-$V.linux-amd64/node_exporter /usr/local/bin/
sudo useradd --system --no-create-home --shell /usr/sbin/nologin node_exporter
```

`/etc/systemd/system/node_exporter.service`:

```ini
[Unit]
Description=Prometheus node_exporter
After=network-online.target

[Service]
User=node_exporter
ExecStart=/usr/local/bin/node_exporter --web.listen-address=<VM_IP>:9100
Restart=on-failure
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now node_exporter
```

Restrict access with the firewall the machine already uses, for example
`sudo ufw allow from <PROMETHEUS_IP> to any port 9100 proto tcp`. Do not enable a firewall that
is currently off without reviewing SSH and application rules first.

Validate from the Prometheus server: `curl -s http://<VM_IP>:9100/metrics | grep -c '^node_'`.
Register targets with `sync-targets` (Phase E).

## Phase D — Windows exporters
Windows release: one supported by windows_exporter 0.29.2 (not verified by this project).
Download `windows_exporter-0.29.2-amd64.msi` from the upstream release page and verify its
checksum. In an elevated PowerShell:

```powershell
msiexec /i windows_exporter-0.29.2-amd64.msi --% ENABLED_COLLECTORS=cpu,memory,logical_disk,net,os,cs,system LISTEN_ADDR=<VM_IP> LISTEN_PORT=9182 REMOTE_ADDR=<PROMETHEUS_IP>
```

**Set `REMOTE_ADDR`.** The installer creates a Windows Firewall exception that by default accepts
**any** remote address. Do not disable Windows Firewall or Defender.

The `memory` collector is required: alerts and dashboards use `windows_memory_available_bytes` and
`windows_memory_physical_total_bytes`.

Validate: `Get-Service windows_exporter`, and from the Prometheus server
`curl -s http://<VM_IP>:9182/metrics | grep windows_memory_physical_total_bytes`.
Register targets with `sync-targets`.

## Phase E — Prometheus
### Prepare (no effect on the running service)
1. Copy the current configuration, rules and targets to a dated backup directory.
2. Merge the jobs from `config/prometheus.yml.example` into a **copy** of the live config.
3. Register targets: create `pve_hosts.json` by hand. Generate the others into a review directory,
   not the live one: `proxmox-mon --config config/hosts.yaml sync-targets --output-dir ./targets-review`
   (reads the live API). `--dry-run` makes no calls and does not show targets.
4. `refresh_interval: 60s` picks up target file changes without a reload; scrape interval 30s.
5. Copy `prometheus/rules/*.yml` (**not** the all-in-one example as well).
6. Validate: `promtool check config <copy>` and `promtool check rules <rules>/*.yml`.

> **File permissions.** `sync-targets` writes target files as `0644` so Prometheus can read them
> (`--file-mode 640` or `600` to restrict; with `640` give the directory the Prometheus group and
> the setgid bit). Existing directories keep their permissions. Target files contain internal
> addresses and VM names, but no credentials.

### Deploy (change window)
7. Install the validated files, then reload: `kill -HUP <prometheus_pid>`,
   `docker kill --signal=HUP <container>`, or `curl -X POST http://127.0.0.1:9090/-/reload`
   (only with `--web.enable-lifecycle`). A restart is not needed for config or rule changes.
8. Target health: **Status → Targets**, or query `up == 0`.
9. Metrics: `count by (job) (up)`, `pve_up`, `node_uname_info`, `windows_os_info`.

## Phase F — Grafana
1. Use the existing Prometheus datasource; create one only if none exists (URL of your Prometheus).
2. No particular UID is needed: each dashboard has a **Data source** selector.
3. Import the six files in `grafana/dashboards/` (**Dashboards → New → Import**), or use file
   provisioning as in `grafana/provisioning/`. Export existing dashboards first; a dashboard with
   the same UID is replaced on import.
4. Choose the correct datasource in the selector and save.
5. Check every panel; "No data" is normal for LXC without containers and for the
   "failed collectors" panels when nothing fails.
6. Alert visibility: Grafana **Alerting** lists Prometheus rules for the datasource. Notifications
   need Alertmanager or Grafana contact points, which this project does not configure.
7. Compare several values with the Proxmox UI and the guest OS.

## Phase G — Post-deployment validation
- [ ] `pve_up{id=~"node/.*"}` is 1 for every host
- [ ] Host CPU and memory match the Proxmox UI
- [ ] Storage usage matches (`pve_disk_usage_bytes{id=~"storage/.*"}`)
- [ ] Running and stopped VMs match `pve_up{id=~"qemu/.*"}`
- [ ] Linux VMs report CPU, memory, filesystem, network
- [ ] Windows VMs report CPU, memory, disk, network
- [ ] `up{job="pve-exporter"}` and all exporters are 1
- [ ] No unexpected target is `DOWN` or missing
- [ ] No unexpected alert is pending or firing
- [ ] A test condition on a non-critical guest (stop its exporter) fires and resolves as expected
- [ ] Stopping a test VM does **not** raise a guest alert
- [ ] All six dashboards show data from the right datasource
- [ ] Prometheus, pve-exporter and Grafana logs are free of repeated errors and contain no secrets
- [ ] Exporter ports are unreachable from a host that is not the Prometheus server

## Phase H — Rollback
See [rollback.md](rollback.md).
