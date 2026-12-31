#!/usr/bin/env bash
# Stage 8: prepare ONE Proxmox VE node for monitoring. Runs on the node itself, as root.
#
#   pve_node.sh plan                      show what apply would do (default, changes nothing)
#   pve_node.sh apply <node_exporter.tar.gz>
#   pve_node.sh verify                    read-only checks
#   pve_node.sh rollback                  remove only what apply created
#
# Never touches the PVE firewall, network, certificates or guests. Reach of node_exporter is
# limited by the systemd unit itself (IPAddressAllow), so no firewall change is needed.
set -euo pipefail

NODE_IP="${NODE_IP:-192.168.10.6}"
MONITOR_IP="${MONITOR_IP:-192.168.10.23}"
VERSION="1.10.2"
# From the release's sha256sums.txt. Overridable only for the offline test.
SHA256="${NODE_EXPORTER_SHA256:-c46e5b6f53948477ff3a19d97c58307394a29fe64a01905646f026ddc32cb65b}"
ROOT="${PMP_ROOT:-}"   # test prefix; empty on a real node

PVE_USER="pmp-monitor@pve"
TOKEN_NAME="exporter"
SVC="pmp-node-exporter"
BIN="$ROOT/usr/local/bin/$SVC"
UNIT="$ROOT/etc/systemd/system/$SVC.service"
STATE="$ROOT/var/lib/pmp-stage8"
TOKEN_FILE="$STATE/token.json"

die() { echo "ERROR: $*" >&2; exit 1; }
say() { echo "== $*"; }

preflight() {
    [ "$(id -u)" = "0" ] || die "run as root"
    command -v pveum >/dev/null || die "pveum not found: this is not a Proxmox VE node"
    grep -qF " $NODE_IP/" <<<"$(ip -4 -o addr show)" || die "this host does not own $NODE_IP; refusing to run"
}

user_exists()  { grep -qF "\"userid\":\"$PVE_USER\"" <<<"$(pveum user list --output-format json)"; }
token_exists() { grep -qF "\"tokenid\":\"$TOKEN_NAME\"" <<<"$(pveum user token list "$PVE_USER" --output-format json)"; }
port_in_use()  { [ -n "$(ss -H -ltn "sport = :9100")" ]; }
ours()         { [ -e "$STATE/created.$1" ]; }
mark()         { : > "$STATE/created.$1"; }

unit_text() {
    cat <<EOF
[Unit]
Description=Proxmox monitoring platform node_exporter $VERSION
After=network-online.target
Wants=network-online.target

[Service]
User=$SVC
ExecStart=/usr/local/bin/$SVC --web.listen-address=$NODE_IP:9100
Restart=on-failure
IPAddressDeny=any
IPAddressAllow=$MONITOR_IP
IPAddressAllow=$NODE_IP
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=read-only
CPUQuota=20%
MemoryMax=128M

[Install]
WantedBy=multi-user.target
EOF
}

plan() {
    cat <<EOF
Plan for node $NODE_IP (monitoring host $MONITOR_IP):
  1. PVE user $PVE_USER (no password), role PVEAuditor (read-only) on /
  2. API token $PVE_USER!$TOKEN_NAME, privilege-separated, role PVEAuditor on /
     secret stored in $TOKEN_FILE (0600, root)
  3. system user $SVC, binary $BIN (node_exporter $VERSION, SHA256 checked)
  4. unit $UNIT listening on $NODE_IP:9100, reachable only from $MONITOR_IP and this node
Unit file:
$(unit_text | sed 's/^/    /')
EOF
}

apply() {
    local tarball="${1:-}" tmp
    [ -f "$tarball" ] || die "usage: $0 apply <node_exporter-$VERSION.linux-amd64.tar.gz>"
    preflight
    echo "$SHA256  $tarball" | sha256sum -c --quiet - || die "checksum mismatch; nothing changed"
    # Refuse to take over anything this script did not create.
    if ! ours unit && { [ -e "$UNIT" ] || [ -e "$BIN" ] || port_in_use; }; then
        die "port 9100 or $SVC already in use by something else; nothing changed"
    fi
    install -d -m 700 "$STATE"

    say "PVE user and token"
    if user_exists; then
        ours pveuser || die "$PVE_USER already exists and was not created by this script"
    else
        pveum user add "$PVE_USER" --comment "Proxmox monitoring platform (read-only)"
        mark pveuser
    fi
    pveum acl modify / --users "$PVE_USER" --roles PVEAuditor
    if ! token_exists; then
        ( umask 077; pveum user token add "$PVE_USER" "$TOKEN_NAME" --privsep 1 --output-format json > "$TOKEN_FILE" )
        mark token
    fi
    pveum acl modify / --tokens "$PVE_USER!$TOKEN_NAME" --roles PVEAuditor

    say "node_exporter"
    if ! id "$SVC" >/dev/null 2>&1; then
        useradd --system --no-create-home --shell /usr/sbin/nologin "$SVC"
        mark sysuser
    fi
    tmp="$(mktemp -d)"
    tar -xzf "$tarball" -C "$tmp" --strip-components=1
    mark unit   # from here on the binary and unit are ours, even if a later step fails
    install -D -m 755 "$tmp/node_exporter" "$BIN"
    rm -rf "$tmp"
    mkdir -p "$(dirname "$UNIT")"
    unit_text > "$UNIT"
    systemctl daemon-reload
    systemctl enable "$SVC"
    systemctl restart "$SVC"
    say "done. Token secret is in $TOKEN_FILE; it was not printed."
}

verify() {
    preflight
    local rc=0
    check() { if "${@:2}" >/dev/null 2>&1; then echo "PASS $1"; else echo "FAIL $1"; rc=1; fi; }
    check "PVE user exists" user_exists
    check "API token exists" token_exists
    check "service active" systemctl is-active --quiet "$SVC"
    check "metrics on $NODE_IP:9100" curl -sf -m 5 -o /dev/null "http://$NODE_IP:9100/metrics"
    echo "load average: $(cut -d' ' -f1-3 /proc/loadavg)"
    ps -o rss=,pcpu= -C "$SVC" 2>/dev/null | awk '{print "node_exporter RSS KiB: "$1", CPU%: "$2}' || true
    return "$rc"
}

rollback() {
    preflight
    [ -d "$STATE" ] || { say "nothing to roll back"; return 0; }
    if ours unit; then
        systemctl disable --now "$SVC" || true
        rm -f "$UNIT" "$BIN"
        systemctl daemon-reload
    fi
    if ours sysuser; then userdel "$SVC"; fi
    if ours token; then pveum user token remove "$PVE_USER" "$TOKEN_NAME"; fi
    if ours pveuser; then
        pveum acl modify / --users "$PVE_USER" --roles PVEAuditor --delete 1
        pveum user delete "$PVE_USER"
    fi
    rm -rf "$STATE"
    say "rollback complete"
}

case "${1:-plan}" in
    plan)     plan ;;
    apply)    apply "${2:-}" ;;
    verify)   verify ;;
    rollback) rollback ;;
    *)        die "usage: $0 {plan|apply <tarball>|verify|rollback}" ;;
esac
