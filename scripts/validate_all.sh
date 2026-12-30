#!/usr/bin/env bash
set -euo pipefail

# Offline validation suite for proxmox-monitoring-platform.
# Never touches /opt/monitoring, production APIs, or pulls Docker images.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

echo "=== 1. Python syntax check ==="
python3 -m compileall -q src tests staging scripts
echo "PASS"

echo "=== 2. Unit & integration tests ==="
PYTHONPATH=src python3 -m unittest discover -s tests -q

echo "=== 3. Staging unit tests ==="
PYTHONPATH=src python3 -m unittest discover -s staging/tests -q

echo "=== 4. Staging safety check ==="
python3 staging/scripts/check_staging_safety.py

echo "=== 5. Secret & example-config hygiene scan ==="
python3 scripts/secret_scan.py

echo "=== 6. JSON & YAML syntax validation ==="
python3 - <<'PY'
import glob, json, sys, yaml

bad = 0
for f in sorted(glob.glob("**/*.json", recursive=True)):
    try:
        with open(f, "r", encoding="utf-8") as fh:
            json.load(fh)
    except Exception as exc:
        print(f"FAIL JSON {f}: {exc}")
        bad += 1

for f in sorted(glob.glob("**/*.yml*", recursive=True) + glob.glob("**/*.yaml*", recursive=True)):
    try:
        with open(f, "r", encoding="utf-8") as fh:
            yaml.safe_load(fh)
    except Exception as exc:
        print(f"FAIL YAML {f}: {exc}")
        bad += 1

if bad:
    sys.exit(bad)
print("PASS")
PY

echo "=== 7. Grafana dashboard validation (CLI) ==="
PYTHONPATH=src python3 -m proxmox_mon.cli validate-dashboards --dir grafana/dashboards

echo "=== 8. Prometheus promtool validation ==="
if command -v promtool >/dev/null 2>&1; then
  promtool check rules prometheus/rules/*.yml config/alert_rules.yml.example staging/prometheus/alerts/*.yml
  promtool check config staging/prometheus/prometheus.yml
elif command -v docker >/dev/null 2>&1 && docker image inspect prom/prometheus:v3.13.7 >/dev/null 2>&1; then
  docker run --rm --network none --user "$(id -u):$(id -g)" --entrypoint promtool \
    -v "$REPO_ROOT:/repo:ro" prom/prometheus:v3.13.7 \
    check rules /repo/prometheus/rules/linux-alerts.yml /repo/prometheus/rules/windows-alerts.yml /repo/prometheus/rules/proxmox-alerts.yml /repo/config/alert_rules.yml.example
  docker run --rm --network none --user "$(id -u):$(id -g)" --entrypoint promtool \
    -v "$REPO_ROOT/staging/prometheus:/etc/prometheus:ro" prom/prometheus:v3.13.7 \
    check config /etc/prometheus/prometheus.yml
else
  echo "SKIPPED: neither promtool nor local prom/prometheus:v3.13.7 image available"
fi

echo "=== ALL OFFLINE VALIDATION CHECKS COMPLETED ==="
