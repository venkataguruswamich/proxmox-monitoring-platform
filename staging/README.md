# Isolated Local Staging Environment (Milestone 7)

All staging configurations bind strictly to `127.0.0.1` on non-conflicting ports (`19090` for Prometheus, `13000` for Grafana) and contain **zero production IP addresses or credentials**.

> **Image availability note:** `prom/prometheus` and `grafana/grafana` images are **not** present locally on this machine, so Docker Compose containers were **not** pulled or started (`BLOCKED` until image pull is explicitly approved). All HTTP scrape, failure, and recovery tests run locally against `staging/mock_exporters/server.py` (`REAL LOCAL SERVICE` using `MOCKED METRIC SOURCE`).

## Commands
```bash
# Safety guard: confirm zero production IPs in staging/
python3 staging/scripts/check_staging_safety.py staging

# Validate Docker Compose file without pulling images
docker compose -f staging/docker-compose.yml config

# Run isolated staging test suite (localhost HTTP mock exporters)
PYTHONPATH=src python3 -m unittest discover -s staging/tests -v

# Start containers ONLY after explicitly approving image pulls:
# docker compose -f staging/docker-compose.yml up -d
# docker compose -f staging/docker-compose.yml ps
# docker compose -f staging/docker-compose.yml down
```
