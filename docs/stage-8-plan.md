# Stage 8 plan: test node `192.168.10.6`

**Status: approved, not run. Blocked until SSH key access to the node is set up.
Nothing below has changed any real system.**

## Scope
- On `192.168.10.6`: one read-only PVE user and API token, and node_exporter 1.10.2.
- On `192.168.10.23`: a temporary verification run in throwaway containers. No existing service,
  configuration file or volume is changed. A temporary Docker network is created and removed
  (Docker adds and removes its own firewall rules for it).
- Not included: exporters inside guest VMs/LXCs (needs the guest list and their addresses),
  the PVE firewall, certificates, and the production Prometheus and Grafana.

## Permissions
- User `pmp-monitor@pve` (no password), role `PVEAuditor` on `/`.
- Token `pmp-monitor@pve!exporter`, privilege-separated, role `PVEAuditor` on `/`.

## Ports
- `192.168.10.23` to `192.168.10.6` TCP `8006`: PVE API (existing service).
- `192.168.10.23` to `192.168.10.6` TCP `9100`: node_exporter. The systemd unit accepts only
  `192.168.10.23` and the node itself (`IPAddressAllow`). No firewall rule is changed. If the PVE
  firewall is enabled and blocks 9100, the check fails and we stop; adding a rule needs a new approval.

## Commands
Run from the repository root on the monitoring host, with SSH access to the node as root.
The node's host key must be checked, not accepted blindly.

```bash
W=$(mktemp -d); V=1.10.2; NODE=root@192.168.10.6
KEY=~/.ssh/pmp_stage8
ssh() { command ssh -i "$KEY" -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes "$@"; }
scp() { command scp -i "$KEY" -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes "$@"; }
curl -fL -o "$W/node_exporter.tar.gz" \
  https://github.com/prometheus/node_exporter/releases/download/v$V/node_exporter-$V.linux-amd64.tar.gz

# 1. Baseline and dry run (read-only)
ssh $NODE 'pveversion; cat /proc/loadavg; free -m; pveum user list; ss -ltn "sport = :9100"; pve-firewall status'
R=$(ssh $NODE 'mktemp -d /root/pmp.XXXXXX')
scp scripts/stage8/pve_node.sh "$W/node_exporter.tar.gz" $NODE:$R/
ssh $NODE "bash $R/pve_node.sh plan"

# 2. Apply and verify on the node
ssh $NODE "bash $R/pve_node.sh apply $R/node_exporter.tar.gz"
ssh $NODE "bash $R/pve_node.sh verify"

# 3. Live check from the monitoring host
scp $NODE:/var/lib/pmp-stage8/token.json "$W/token.json"
scp $NODE:/etc/pve/pve-root-ca.pem "$W/ca.pem"
chmod 600 "$W/token.json"
bash scripts/stage8/verify_live.sh "$W/token.json" "$W/ca.pem"

# 4. Access restriction: from any OTHER machine this must time out
curl -m 5 http://192.168.10.6:9100/metrics

# 5. Load after 30 minutes, compared with step 1
ssh $NODE "bash $R/pve_node.sh verify"
```

Keep `$W/token.json` only if Stage 10 will reuse the token; otherwise delete `$W`.

## Exit criteria
All `PASS` lines from both scripts, step 4 times out, and load and memory on the node are not
materially different from the baseline after 30 minutes.

## Stop and roll back if
Any command fails, the node's load or memory rises noticeably, or any guest or PVE service misbehaves.

```bash
ssh $NODE "bash $R/pve_node.sh rollback"
ssh $NODE 'ss -ltn "sport = :9100"; pveum user list'   # port free, pmp-monitor gone
ssh $NODE "rm -rf $R"; rm -rf "$W"
```

Rollback removes only what `apply` created. `apply` refuses to run if port 9100, the service files
or the user already belong to something else.
