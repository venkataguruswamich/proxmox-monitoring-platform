# Local Staging Architecture (Milestone 7.1A)

- **Network:** Dedicated bridge network `staging-net`. No `host` networking and no `host.docker.internal` dependency.
- **Services (`staging/docker-compose.yml`):**
  - `mock-exporters` (`python:3.12-slim`, **no published ports**): mounts `./mock_exporters:/app:ro` and serves Linux (`:19100`), Proxmox node (`:19101`), Windows (`:19182`), and PVE (`:19221`) mock endpoints strictly inside `staging-net`.
  - `prometheus-staging` (`prom/prometheus:v3.13.7`, `127.0.0.1:19090:9090`): scrapes `mock-exporters:*` via `file_sd` JSON files, healthcheck `/-/healthy`.
  - `grafana-staging` (`grafana/grafana:13.4.0`, `127.0.0.1:13000:3000`): provisions datasource `prometheus-main` -> `http://prometheus-staging:9090` and the 4 standard dashboards, healthcheck `/api/health`.
- **Optional excluded image:** `prom/node-exporter:v1.10.2` (not required while using `mock-exporters`).
- **Remaining blocker:** `prom/prometheus:v3.13.7`, `grafana/grafana:13.4.0`, and `python:3.12-slim` are not present locally; explicit approval is required before pulling.
