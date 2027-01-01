"""Localhost-only HTTP mock exporter server for isolated staging tests.

MOCKED METRIC SOURCE — never represents live Windows Exporter or pve-exporter
compatibility. Binds strictly to 127.0.0.1.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Literal

Mode = Literal["normal", "high_cpu", "high_mem", "low_disk", "unavailable", "missing_metric"]


def render_linux_metrics(mode: Mode = "normal") -> str:
    if mode == "missing_metric":
        return "# HELP node_uname_info Mock uname\n# TYPE node_uname_info gauge\nnode_uname_info{nodename=\"staging-ubuntu-01\"} 1\n"
    idle = 0.05 if mode == "high_cpu" else 0.85
    mem_avail = 500_000_000 if mode == "high_mem" else 6_000_000_000
    fs_avail = 5_000_000_000 if mode == "low_disk" else 50_000_000_000
    return "\n".join(
        [
            "# HELP node_cpu_seconds_total Mock CPU seconds",
            "# TYPE node_cpu_seconds_total counter",
            f'node_cpu_seconds_total{{mode="idle",cpu="0"}} {idle * 1000:.1f}',
            f'node_cpu_seconds_total{{mode="user",cpu="0"}} {(1 - idle) * 1000:.1f}',
            "# HELP node_memory_MemTotal_bytes Mock total memory",
            "# TYPE node_memory_MemTotal_bytes gauge",
            "node_memory_MemTotal_bytes 8589934592",
            "# HELP node_memory_MemAvailable_bytes Mock available memory",
            "# TYPE node_memory_MemAvailable_bytes gauge",
            f"node_memory_MemAvailable_bytes {mem_avail}",
            "# HELP node_filesystem_size_bytes Mock fs size",
            "# TYPE node_filesystem_size_bytes gauge",
            'node_filesystem_size_bytes{mountpoint="/",fstype="ext4"} 100000000000',
            "# HELP node_filesystem_avail_bytes Mock fs avail",
            "# TYPE node_filesystem_avail_bytes gauge",
            f'node_filesystem_avail_bytes{{mountpoint="/",fstype="ext4"}} {fs_avail}',
            "# HELP node_disk_read_bytes_total Mock disk read",
            "# TYPE node_disk_read_bytes_total counter",
            'node_disk_read_bytes_total{device="sda"} 1048576',
            "# HELP node_disk_written_bytes_total Mock disk write",
            "# TYPE node_disk_written_bytes_total counter",
            'node_disk_written_bytes_total{device="sda"} 2097152',
            "# HELP node_network_receive_bytes_total Mock net rx",
            "# TYPE node_network_receive_bytes_total counter",
            'node_network_receive_bytes_total{device="eth0"} 5242880',
            "# HELP node_network_transmit_bytes_total Mock net tx",
            "# TYPE node_network_transmit_bytes_total counter",
            'node_network_transmit_bytes_total{device="eth0"} 2621440',
            'node_scrape_collector_success{collector="cpu"} 1',
            "# HELP node_boot_time_seconds Mock boot time",
            "# TYPE node_boot_time_seconds gauge",
            "node_boot_time_seconds 1700000000",
            "",
        ]
    )


def render_windows_metrics(mode: Mode = "normal") -> str:
    if mode == "missing_metric":
        return "# HELP windows_exporter_build_info Mock info\n# TYPE windows_exporter_build_info gauge\nwindows_exporter_build_info{version=\"0.29.2\"} 1\n"
    idle = 0.05 if mode == "high_cpu" else 0.80
    mem_free = 500_000_000 if mode == "high_mem" else 4_000_000_000
    disk_free = 5_000_000_000 if mode == "low_disk" else 60_000_000_000
    return "\n".join(
        [
            "# HELP windows_cpu_time_total Mock Windows CPU",
            "# TYPE windows_cpu_time_total counter",
            f'windows_cpu_time_total{{mode="idle",core="0,0"}} {idle * 1000:.1f}',
            "# HELP windows_memory_physical_total_bytes Mock Windows total RAM",
            "# TYPE windows_memory_physical_total_bytes gauge",
            "windows_memory_physical_total_bytes 8589934592",
            "# HELP windows_memory_available_bytes Mock Windows free RAM",
            "# TYPE windows_memory_available_bytes gauge",
            f"windows_memory_available_bytes {mem_free}",
            "# HELP windows_logical_disk_size_bytes Mock disk size",
            "# TYPE windows_logical_disk_size_bytes gauge",
            'windows_logical_disk_size_bytes{volume="C:"} 100000000000',
            "# HELP windows_logical_disk_free_bytes Mock disk free",
            "# TYPE windows_logical_disk_free_bytes gauge",
            f'windows_logical_disk_free_bytes{{volume="C:"}} {disk_free}',
            "# HELP windows_net_bytes_received_total Mock net rx",
            "# TYPE windows_net_bytes_received_total counter",
            'windows_net_bytes_received_total{nic="Ethernet0"} 1048576',
            "# HELP windows_net_bytes_sent_total Mock net tx",
            "# TYPE windows_net_bytes_sent_total counter",
            'windows_net_bytes_sent_total{nic="Ethernet0"} 524288',
            'windows_exporter_collector_success{collector="memory"} 1',
            "# HELP windows_system_system_up_time Mock uptime",
            "# TYPE windows_system_system_up_time gauge",
            "windows_system_system_up_time 1700000000",
            "",
        ]
    )


def render_proxmox_metrics(mode: Mode = "normal") -> str:
    """Mimic pve-exporter output: no host_id (Prometheus adds it from file_sd)."""
    if mode == "missing_metric":
        return "# HELP pve_version_info Mock info\n# TYPE pve_version_info gauge\npve_version_info{version=\"9.1.0\"} 1\n"
    cpu_ratio = 0.95 if mode == "high_cpu" else 0.18
    mem_used = 16_000_000_000 if mode == "high_mem" else 4_294_967_296
    return "\n".join(
        [
            "# HELP pve_up Mock Proxmox status",
            "# TYPE pve_up gauge",
            'pve_up{id="node/STAGING-PVE-1"} 1',
            'pve_up{id="qemu/101"} 1',
            'pve_up{id="lxc/201"} 1',
            "# HELP pve_cpu_usage_ratio Mock PVE CPU ratio",
            "# TYPE pve_cpu_usage_ratio gauge",
            f'pve_cpu_usage_ratio{{id="node/STAGING-PVE-1"}} {cpu_ratio}',
            "# HELP pve_memory_usage_bytes Mock PVE mem used",
            "# TYPE pve_memory_usage_bytes gauge",
            f'pve_memory_usage_bytes{{id="node/STAGING-PVE-1"}} {mem_used}',
            "# HELP pve_memory_size_bytes Mock PVE mem total",
            "# TYPE pve_memory_size_bytes gauge",
            'pve_memory_size_bytes{id="node/STAGING-PVE-1"} 17179869184',
            "# HELP pve_disk_usage_bytes Mock PVE storage used",
            "# TYPE pve_disk_usage_bytes gauge",
            'pve_disk_usage_bytes{id="storage/local-lvm"} 25000000000',
            "# HELP pve_disk_size_bytes Mock PVE storage total",
            "# TYPE pve_disk_size_bytes gauge",
            'pve_disk_size_bytes{id="storage/local-lvm"} 100000000000',
            "",
        ]
    )


class MockExporterServer:
    """Manage a localhost-only mock exporter HTTP server in a background thread."""

    def __init__(self, kind: Literal["linux", "windows", "proxmox"]) -> None:
        self.kind = kind
        self.mode: Mode = "normal"

        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                if outer.mode == "unavailable":
                    self.send_response(503)
                    self.end_headers()
                    return
                if self.path.startswith("/health"):
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"ok\n")
                    return
                if outer.kind == "linux":
                    body = render_linux_metrics(outer.mode)
                elif outer.kind == "windows":
                    body = render_windows_metrics(outer.mode)
                else:
                    body = render_proxmox_metrics(outer.mode)
                data = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def start(self) -> "MockExporterServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2.0)


SLOW_SECONDS = 8.5


def _mode_for(control_file: str | None, port: int) -> str:
    if not control_file:
        return "normal"
    try:
        with open(control_file, encoding="utf-8") as handle:
            return json.load(handle).get(str(port), "normal")
    except (OSError, ValueError):
        return "normal"


def main() -> int:
    """Run mock exporter HTTP server (defaults to 127.0.0.1 binding)."""
    import argparse
    import signal

    parser = argparse.ArgumentParser(description="Mock Prometheus exporter for isolated staging")
    parser.add_argument("--bind", default="127.0.0.1", help="Bind address (use 0.0.0.0 ONLY inside isolated Compose network)")
    parser.add_argument("--linux-port", type=int, default=19100)
    parser.add_argument("--node-port", type=int, default=19101)
    parser.add_argument("--windows-port", type=int, default=19182)
    parser.add_argument("--proxmox-port", type=int, default=19221)
    parser.add_argument("--control-file", help="JSON {port: mode} re-read on every request (fault injection)")
    args = parser.parse_args()

    def _start_listener(kind: Literal["linux", "windows", "proxmox"], port: int) -> ThreadingHTTPServer:
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                if self.path.startswith("/health"):
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"ok\n")
                    return
                mode = _mode_for(args.control_file, port)
                if mode == "unavailable":
                    self.send_response(503)
                    self.end_headers()
                    return
                if mode == "slow":
                    time.sleep(SLOW_SECONDS)
                    mode = "normal"
                if kind == "linux":
                    body = render_linux_metrics(mode)
                elif kind == "windows":
                    body = render_windows_metrics(mode)
                else:
                    body = render_proxmox_metrics(mode)
                data = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

        srv = ThreadingHTTPServer((args.bind, port), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv

    servers = [
        _start_listener("linux", args.linux_port),
        _start_listener("linux", args.node_port),
        _start_listener("windows", args.windows_port),
        _start_listener("proxmox", args.proxmox_port),
    ]
    stop_event = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
    signal.signal(signal.SIGINT, lambda *_: stop_event.set())
    stop_event.wait()
    for srv in servers:
        srv.shutdown()
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
