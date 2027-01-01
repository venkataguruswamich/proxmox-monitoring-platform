"""Minimal fake Proxmox VE API (HTTPS :8006) with synthetic data, for isolated tests only."""

from __future__ import annotations

import json
import ssl
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NODE = "pve-lab-01"
GUESTS = [
    {"type": "qemu", "id": "qemu/101", "vmid": 101, "node": NODE, "name": "lab-linux-01", "status": "running",
     "template": 0, "cpu": 0.05, "maxcpu": 2, "mem": 1 << 30, "maxmem": 4 << 30, "disk": 0, "maxdisk": 32 << 30, "uptime": 3600},
    {"type": "qemu", "id": "qemu/102", "vmid": 102, "node": NODE, "name": "lab-win-01", "status": "running",
     "template": 0, "cpu": 0.10, "maxcpu": 4, "mem": 2 << 30, "maxmem": 8 << 30, "disk": 0, "maxdisk": 64 << 30, "uptime": 3600},
]
ROUTES = {
    "/version": {"release": "9.1", "repoid": "synthetic", "version": "9.1.0"},
    "/cluster/status": [{"type": "node", "id": f"node/{NODE}", "name": NODE, "online": 1, "level": "", "nodeid": 0, "local": 1}],
    "/cluster/resources": [
        {"type": "node", "id": f"node/{NODE}", "node": NODE, "status": "online", "cpu": 0.25, "maxcpu": 8, "mem": 4 << 30,
         "maxmem": 16 << 30, "disk": 20 << 30, "maxdisk": 100 << 30, "uptime": 86400},
        *GUESTS,
        {"type": "storage", "id": f"storage/{NODE}/local", "node": NODE, "storage": "local", "status": "available",
         "disk": 10 << 30, "maxdisk": 100 << 30, "shared": 0},
    ],
    f"/nodes/{NODE}/qemu": [{"vmid": 101}, {"vmid": 102}],
    f"/nodes/{NODE}/qemu/101/config": {"onboot": 1},
    f"/nodes/{NODE}/qemu/102/config": {"onboot": 1},
    f"/nodes/{NODE}/lxc": [],
    f"/nodes/{NODE}/replication": [],
    f"/nodes/{NODE}/subscription": {"status": "notfound"},
    "/cluster/backup-info/not-backed-up": [],
}


def _faults() -> dict:
    """Optional fault injection from the JSON file given as the third argument."""
    try:
        with open(sys.argv[3], encoding="utf-8") as handle:
            return json.load(handle)
    except (IndexError, OSError, ValueError):
        return {}


def _apply(entry: dict, faults: dict) -> dict:
    if entry["type"] == "node":
        if faults.get("high_cpu"):
            entry["cpu"] = 0.97
        if faults.get("high_mem"):
            entry["mem"] = int(entry["maxmem"] * 0.97)
    if entry["type"] == "storage" and faults.get("storage_full"):
        entry["disk"] = int(entry["maxdisk"] * 0.95)
    if entry.get("id") in faults.get("stopped", []):
        entry["status"] = "stopped"
    return entry


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        path, _, query = self.path.partition("?")
        route = path.removeprefix("/api2/json")
        data = ROUTES.get(route)
        faults = _faults()
        if faults.get("api_down"):
            data = None
        elif route == "/cluster/resources":
            wanted = {"type=vm": ("qemu", "lxc"), "type=storage": ("storage",), "type=node": ("node",)}.get(query)
            data = [_apply(dict(entry), faults) for entry in data if not wanted or entry["type"] in wanted]
        body = json.dumps({"data": data}).encode()
        self.send_response(200 if data is not None else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8006), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(sys.argv[1], sys.argv[2])
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    server.serve_forever()
