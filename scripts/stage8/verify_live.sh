#!/usr/bin/env bash
# Stage 8 live check from the monitoring host, using THROWAWAY containers only.
# Publishes no ports, mounts no production volume, joins no existing network, removes itself.
#
#   verify_live.sh <token.json from the node> <pve-root-ca.pem>
set -euo pipefail

TARGET="${TARGET:-192.168.10.6}"
NODE_PORT="${NODE_PORT:-9100}"
NET="${NET:-pmp-s8-verify}"          # "container:<name>" is used by the offline test
PROM_IMAGE="${PROM_IMAGE:-prom/prometheus:v3.13.7}"
PVE_IMAGE="${PVE_IMAGE:-pve-exporter-python312:test}"
token_json="${1:?token.json required}"
ca="${2:?CA certificate required}"

dir="$(mktemp -d)"
created_net=""
# shellcheck disable=SC2329  # invoked by the trap
cleanup() {
    docker rm -f pmp-s8-pve pmp-s8-prom >/dev/null 2>&1 || true
    if [ -n "$created_net" ]; then docker network rm "$NET" >/dev/null || true; fi
    rm -rf "$dir"
}
trap cleanup EXIT
umask 077

python3 -I - "$token_json" "$dir/pve.yml" <<'PY'
import json, sys
token = json.load(open(sys.argv[1]))
user, name = token["full-tokenid"].split("!")
json.dump({"default": {"user": user, "token_name": name, "token_value": token["value"], "verify_ssl": True}},
          open(sys.argv[2], "w"))
PY
cp "$ca" "$dir/ca.pem"
cat > "$dir/prometheus.yml" <<EOF2
global: {scrape_interval: 5s}
scrape_configs:
  - job_name: pve
    metrics_path: /pve
    params: {module: [default], cluster: ["1"], node: ["1"]}
    static_configs: [{targets: ["$TARGET"]}]
    relabel_configs:
      - {source_labels: [__address__], target_label: __param_target}
      - {target_label: __address__, replacement: "127.0.0.1:9221"}
  - job_name: node
    static_configs: [{targets: ["$TARGET:$NODE_PORT"]}]
EOF2

case "$NET" in
    container:*) pve_net="$NET" ;;
    *) docker network create "$NET" >/dev/null; created_net=1; pve_net="container:pmp-s8-prom" ;;
esac
run=(docker run -d --pull never --user "$(id -u):$(id -g)" -v "$dir:/cfg:ro")
"${run[@]}" --name pmp-s8-prom --network "$NET" --tmpfs /prometheus:mode=1777 "$PROM_IMAGE" \
    --config.file=/cfg/prometheus.yml --storage.tsdb.path=/prometheus >/dev/null
"${run[@]}" --name pmp-s8-pve --network "$pve_net" -e REQUESTS_CA_BUNDLE=/cfg/ca.pem --entrypoint pve_exporter \
    "$PVE_IMAGE" --config.file /cfg/pve.yml --web.listen-address 127.0.0.1:9221 >/dev/null
sleep "${WAIT:-20}"

rc=0
check() {  # name, PromQL that must return a non-empty result
    local out
    out="$(docker exec pmp-s8-prom promtool query instant http://127.0.0.1:9090 "$2")"
    if [ -n "$out" ]; then echo "PASS $1"; printf '%s\n' "$out" | sed 's/^/     /'; else echo "FAIL $1"; rc=1; fi
}
check "pve scrape up" 'up{job="pve"} == 1'
check "node scrape up" 'up{job="node"} == 1'
check "host metrics" 'count(node_cpu_seconds_total{job="node"}) or count(node_uname_info{job="node"})'
check "node seen by PVE API" 'count(pve_up{id=~"node/.*"} == 1)'
check "VM metrics" 'count(pve_up{id=~"qemu/.*"})'
echo "LXC count (empty is fine if the node has none):"
docker exec pmp-s8-prom promtool query instant http://127.0.0.1:9090 'count(pve_up{id=~"lxc/.*"})'
exit "$rc"
