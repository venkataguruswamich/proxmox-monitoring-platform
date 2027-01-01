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
PYTHONPATH=src python3 -m unittest discover -s tests -q -b

echo "=== 3. Staging unit tests ==="
PYTHONPATH=src python3 -m unittest discover -s staging/tests -q -b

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
PROM_IMAGE="prom/prometheus:v3.13.7"
if command -v promtool >/dev/null 2>&1; then
  PROMTOOL=(promtool); REPO="$REPO_ROOT"
elif command -v docker >/dev/null 2>&1 && docker image inspect "$PROM_IMAGE" >/dev/null 2>&1; then
  PROMTOOL=(docker run --rm --pull never --network none --user "$(id -u):$(id -g)" --entrypoint promtool
            -v "$REPO_ROOT:/repo:ro"
            -v "$REPO_ROOT/prometheus/rules:/etc/prometheus/rules:ro"
            -v "$REPO_ROOT/deploy:/etc/prometheus/targets:ro"
            -v "$REPO_ROOT/staging/prometheus/alerts:/etc/prometheus/alerts:ro"
            -v "$REPO_ROOT/staging/prometheus/file_sd:/etc/prometheus/file_sd:ro"
            "$PROM_IMAGE")
  REPO="/repo"
else
  PROMTOOL=()
  echo "SKIPPED: neither promtool nor local $PROM_IMAGE image available"
fi
if [ "${#PROMTOOL[@]}" -gt 0 ]; then
  RULE_FILES=()
  for f in prometheus/rules/*-alerts.yml config/alert_rules.yml.example staging/prometheus/alerts/*-alerts.yml; do
    RULE_FILES+=("$REPO/$f")
  done
  "${PROMTOOL[@]}" check rules "${RULE_FILES[@]}"
  "${PROMTOOL[@]}" test rules "$REPO"/tests/prometheus/alerts_test.yml
  # Config checks need the rule files at /etc/prometheus (provided by the container mounts).
  if [ "$REPO" = "/repo" ]; then
    "${PROMTOOL[@]}" check config "$REPO"/config/prometheus.yml.example
    "${PROMTOOL[@]}" check config "$REPO"/staging/prometheus/prometheus.yml
  else
    echo "SKIPPED: config checks require the container mounts (run without a host promtool)"
  fi
fi

echo "=== ALL OFFLINE VALIDATION CHECKS COMPLETED ==="
