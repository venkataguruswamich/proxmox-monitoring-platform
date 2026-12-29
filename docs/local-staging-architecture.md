# Local Staging Architecture (Milestone 7)

- **Compose stack:** `staging/docker-compose.yml` (`127.0.0.1:19090` Prometheus, `127.0.0.1:13000` Grafana). No Docker socket, no host networking, `no-new-privileges:true`, separate named volumes, read-only config mounts.
- **Mock exporter server:** `staging/mock_exporters/server.py` — stdlib `ThreadingHTTPServer` bound strictly to `127.0.0.1` serving representative Linux, Windows, and Proxmox Prometheus text-format metrics with fault-injection modes (`normal`, `high_cpu`, `high_mem`, `low_disk`, `unavailable`, `missing_metric`).
- **Safety guard:** `staging/scripts/check_staging_safety.py` — blocks `192.168.10.23`, `192.168.10.6`, `192.168.10.4`, `192.168.10.5`, and `192.168.10.222` from appearing in any staging config/target file.
