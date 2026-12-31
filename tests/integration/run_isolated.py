"""Isolated end-to-end check: fake PVE API -> pve-exporter -> Prometheus, plus mock guest exporters.

All containers share one network namespace created with --network none: nothing can
reach the host, the LAN or other containers. Only images already present locally are
used (--pull never). Containers are named pmp-it-* and removed afterwards. Dashboard rendering in a browser
is not covered; only Grafana's import and datasource health are.

Usage: PVE_EXPORTER_SITE=<venv>/lib/python3.12/site-packages \
       ALERTMANAGER_DIR=<unpacked alertmanager release> python3 tests/integration/run_isolated.py
(the venv must contain prometheus-pve-exporter==3.4.3; openssl must be on PATH.
Set PVE_EXPORTER_IMAGE=<local image> instead of PVE_EXPORTER_SITE to test another version.
Without ALERTMANAGER_DIR the fault-injection scenarios are reported as BLOCKED.)

The scenarios shorten every alert's "for" duration to seconds; the real durations are
covered by the promtool unit tests in tests/prometheus/.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from proxmox_mon.alert_rules import build_rule_bundles  # noqa: E402
from proxmox_mon.dashboard_generator import build_individual_vm_dashboard, generate_dashboards  # noqa: E402
from proxmox_mon.models import DiscoveredGuest  # noqa: E402

PROM_IMAGE = "prom/prometheus:v3.13.7"
PY_IMAGE = "python:3.12-slim"
GRAFANA_IMAGE = "grafana/grafana:13.4.0"
PROM = "pmp-it-prom"
NAMES = (PROM, "pmp-it-api", "pmp-it-pve", "pmp-it-guests", "pmp-it-grafana", "pmp-it-am", "pmp-it-sink", "pmp-it-slow")
CHECKS: list[tuple[str, bool, str]] = []


def docker(*args: str) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True).stdout


def check(name: str, ok: bool, detail: str = "") -> None:
    CHECKS.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


def query(expr: str) -> dict:
    url = "http://127.0.0.1:9090/api/v1/query?" + urllib.parse.urlencode({"query": expr})
    return json.loads(docker("exec", PROM, "wget", "-qO-", url))


def results(expr: str) -> list:
    return query(expr)["data"]["result"]


def concrete(expr: str) -> str:
    """Replace Grafana variables with match-anything regexes."""
    return re.sub(r'=~"\$[a-z_]+(\|?)"', '=~".*"', expr)


def write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")
    path.chmod(0o644)


def prometheus_config(tmp: Path) -> None:
    """Start from the shipped example and change only addresses and intervals."""
    cfg = yaml.safe_load((ROOT / "config" / "prometheus.yml.example").read_text(encoding="utf-8"))
    cfg["global"] = {"scrape_interval": "2s", "evaluation_interval": "2s"}
    for job in cfg["scrape_configs"]:
        job["scrape_interval"] = "2s"
        job["scrape_timeout"] = "2s"
        for sd in job.get("file_sd_configs", []):
            sd["refresh_interval"] = "5s"
        if job["job_name"] == "pve-exporter":
            job["static_configs"] = [{"targets": ["127.0.0.1:9221"]}]
        for relabel in job.get("relabel_configs", []):
            if relabel.get("replacement") == "pve-exporter:9221":
                relabel["replacement"] = "127.0.0.1:9221"
    if os.environ.get("ALERTMANAGER_DIR"):
        cfg["alerting"] = {"alertmanagers": [{"static_configs": [{"targets": ["127.0.0.1:9093"]}]}]}
        # Scenario-only jobs: a target with nothing listening, one removed later, one that turns slow.
        cfg["scrape_configs"] += [
            {"job_name": "extra", "scrape_interval": "2s", "scrape_timeout": "2s",
             "file_sd_configs": [{"files": ["/etc/prometheus/targets/extra.json"], "refresh_interval": "5s"}]},
            {"job_name": "slow", "scrape_interval": "10s", "scrape_timeout": "10s",
             "static_configs": [{"targets": ["127.0.0.1:19102"]}]},
        ]
    (tmp / "prometheus.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    targets = tmp / "targets"
    targets.mkdir()
    base = {"host_id": "pve-lab-01", "environment": "test"}
    guest = lambda vmid, name, fam, exp: {**base, "guest_id": f"vm-{vmid}", "vm_name": name,  # noqa: E731
                                          "guest_type": "qemu", "os_family": fam, "exporter": exp}
    files = {
        "pve_hosts.json": ("127.0.0.1", {**base, "exporter_module": "lab", "exporter": "pve_exporter"}),
        "linux.json": ("127.0.0.1:19100", guest(101, "lab-linux-01", "linux", "node_exporter")),
        "windows.json": ("127.0.0.1:19182", guest(102, "lab-win-01", "windows", "windows_exporter")),
        "proxmox-nodes.json": ("127.0.0.1:19101", {**base, "node_name": "pve-lab-01", "exporter": "node_exporter"}),
    }
    for name, (target, labels) in files.items():
        (targets / name).write_text(json.dumps([{"targets": [target], "labels": labels}]), encoding="utf-8")
    write_json(targets / "extra.json", [{"targets": ["127.0.0.1:1"]}, {"targets": ["127.0.0.1:19100"]}])
    rules = tmp / "rules"
    rules.mkdir()
    for name, doc in build_rule_bundles().items():
        if os.environ.get("ALERTMANAGER_DIR"):
            for group in doc["groups"]:
                for rule in group["rules"]:
                    rule["for"] = "4s"
        (rules / name).write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


def individual_dashboards():
    guests = [DiscoveredGuest(pve_host_id="pve-lab-01", pve_host="192.0.2.11", node_name="pve-lab-01", vmid=vmid,
                              name=name, guest_type="qemu", status="running", os_family=family)
              for vmid, name, family in ((101, "lab-linux-01", "linux"), (102, "lab-win-01", "windows"))]
    return [build_individual_vm_dashboard(g) for g in guests]


def active_alerts() -> dict[str, list[dict[str, str]]]:
    data = json.loads(docker("exec", PROM, "wget", "-qO-", "http://127.0.0.1:9090/api/v1/alerts"))
    found: dict[str, list[dict[str, str]]] = {}
    for alert in data["data"]["alerts"]:
        if alert["state"] == "firing":
            found.setdefault(alert["labels"]["alertname"], []).append(alert["labels"])
    return found


def scenario(tmp: Path, name: str, modes: dict, faults: dict, want: set[str], absent: set[str] = frozenset(),
             timeout: int = 90) -> None:
    write_json(tmp / "modes.json", modes)
    write_json(tmp / "api.json", faults)
    deadline = time.time() + timeout
    time.sleep(14)  # several scrapes plus the shortened "for", so old alerts can resolve
    while True:
        firing = set(active_alerts())
        if (want <= firing and not absent & firing) or time.time() > deadline:
            break
        time.sleep(3)
    check(f"scenario: {name}", want <= firing and not absent & firing,
          f"missing={sorted(want - firing)} unexpected={sorted(absent & firing)}")


def scenarios(tmp: Path, shared: list[str]) -> None:
    am_dir = Path(os.environ["ALERTMANAGER_DIR"]).resolve()
    cfg = yaml.safe_load((ROOT / "config" / "alertmanager.yml.example").read_text(encoding="utf-8"))
    for receiver in cfg["receivers"]:
        receiver["webhook_configs"][0]["url"] = f"http://127.0.0.1:9095/{receiver['name']}"
    for route in [cfg["route"], *cfg["route"]["routes"]]:
        route.update({"group_wait": "1s", "repeat_interval": "1h"})
    cfg["route"]["group_interval"] = "2s"
    (tmp / "am.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    (tmp / "am.yml").chmod(0o644)
    docker(*shared, "--name", "pmp-it-sink", "-v", f"{ROOT}/tests/integration:/app:ro",
           PY_IMAGE, "python3", "-B", "/app/webhook_sink.py")
    docker(*shared, "--name", "pmp-it-am", "--tmpfs", "/data:mode=1777", "-v", f"{am_dir}:/am:ro", "-v", f"{tmp}:/cfg:ro",
           PY_IMAGE, "/am/alertmanager", "--config.file=/cfg/am.yml", "--storage.path=/data",
           "--web.listen-address=127.0.0.1:9093", "--cluster.listen-address=")
    lint = docker("exec", "pmp-it-am", "/am/amtool", "check-config", "/cfg/am.yml")
    check("alertmanager configuration", "SUCCESS" in lint)

    ln, nx, win, slow = "19100", "19101", "19182", "19102"
    write_json(tmp / "targets" / "extra.json", [{"targets": ["127.0.0.1:1"]}])
    scenario(tmp, "resource pressure, dead, slow and removed targets",
             {ln: "high_mem", win: "high_mem", slow: "slow"},
             {"high_cpu": True, "high_mem": True, "storage_full": True},
             {"LinuxHighCPUUsage", "LinuxHighMemoryUsage", "WindowsHighCPUUsage", "WindowsHighMemoryUsage",
              "ProxmoxHostHighCPU", "ProxmoxHostHighMemory", "ProxmoxStorageHighUsage",
              "PrometheusScrapeFailure", "PrometheusScrapeDurationHigh", "PrometheusTargetMissing"})
    scenario(tmp, "low disk", {ln: "low_disk", win: "low_disk"}, {},
             {"LinuxLowFilesystemSpace", "WindowsLowDiskSpace"}, {"ProxmoxStorageHighUsage"})
    scenario(tmp, "metrics missing / Windows exporter down", {ln: "missing_metric", win: "unavailable"}, {},
             {"GuestExporterStaleMetrics", "WindowsInstanceDown"}, {"LinuxInstanceDown", "ProxmoxHostDown"})
    scenario(tmp, "Linux exporter down, API failing, node fine", {ln: "unavailable"}, {"api_down": True},
             {"LinuxInstanceDown", "ProxmoxMonitoringTargetDown"}, {"ProxmoxHostDown", "PveExporterDown"})
    scenario(tmp, "stopped guest is not reported", {ln: "unavailable"}, {"stopped": ["qemu/101"]},
             set(), {"LinuxInstanceDown", "GuestExporterStaleMetrics", "ProxmoxMonitoringTargetDown"})
    scenario(tmp, "host down", {nx: "unavailable"}, {"api_down": True},
             {"ProxmoxHostDown", "ProxmoxNodeExporterDown"}, {"ProxmoxMonitoringTargetDown", "PveExporterDown"})
    time.sleep(4)
    am = json.loads(docker("exec", PROM, "wget", "-qO-", "http://127.0.0.1:9093/api/v2/alerts"))
    node = [a for a in am if a["labels"]["alertname"] == "ProxmoxNodeExporterDown"]
    check("host-down inhibits the node exporter notification",
          bool(node) and all(a["status"]["inhibitedBy"] for a in node), str([a["status"]["state"] for a in node]))
    docker("stop", "-t", "2", "pmp-it-pve")
    scenario(tmp, "pve-exporter down is not host down", {nx: "unavailable"}, {},
             {"PveExporterDown"}, {"ProxmoxHostDown", "ProxmoxMonitoringTargetDown"})

    time.sleep(10)
    sent = [json.loads(line) for line in docker("logs", "pmp-it-sink").splitlines() if line.startswith("{")]
    firing = [s for s in sent if s["status"] == "firing"]
    names = {s["labels"]["alertname"] for s in firing}
    everything = {r["alert"] for d in build_rule_bundles().values() for g in d["groups"] for r in g["rules"]}
    check("every alert was delivered to a receiver", names >= everything,
          f"{len(names & everything)}/{len(everything)}, missing={sorted(everything - names)}")
    wrong = [s for s in firing if s["receiver"] != s["labels"]["severity"]]
    check("routing follows severity", bool(firing) and not wrong, f"{len(firing)} notifications, misrouted={len(wrong)}")
    write_json(tmp / "modes.json", {})


def grafana_import(tmp: Path, shared: list[str]) -> None:
    """Provision the shipped dashboards into a throwaway Grafana with a non-default datasource UID."""
    prov = tmp / "provisioning"
    (prov / "datasources").mkdir(parents=True)
    (prov / "dashboards").mkdir()
    (prov / "datasources" / "ds.yaml").write_text(yaml.safe_dump({"apiVersion": 1, "datasources": [
        {"name": "Lab Prometheus", "uid": "lab-prom", "type": "prometheus", "access": "proxy",
         "url": "http://127.0.0.1:9090", "isDefault": True}]}), encoding="utf-8")
    (prov / "dashboards" / "d.yaml").write_text(yaml.safe_dump({"apiVersion": 1, "providers": [
        {"name": "it", "type": "file", "options": {"path": "/dashboards"}}]}), encoding="utf-8")
    for p in (prov, *prov.rglob("*")):
        p.chmod(0o755 if p.is_dir() else 0o644)
    env = ["GF_AUTH_ANONYMOUS_ENABLED=true", "GF_ANALYTICS_REPORTING_ENABLED=false",
           "GF_ANALYTICS_CHECK_FOR_UPDATES=false", "GF_PLUGINS_PREINSTALL_DISABLED=true"]
    docker(*shared, "--name", "pmp-it-grafana", "--tmpfs", "/var/lib/grafana:mode=1777",
           "-v", f"{prov}:/etc/grafana/provisioning:ro", "-v", f"{ROOT}/grafana/dashboards:/dashboards:ro",
           *[a for e in env for a in ("-e", e)], GRAFANA_IMAGE)

    def get(path: str):
        return json.loads(docker("exec", "pmp-it-grafana", "wget", "-qO-", f"http://127.0.0.1:3000{path}"))

    want = {d.uid for d in generate_dashboards()}
    found: set[str] = set()
    for _ in range(60):
        try:
            found = {d["uid"] for d in get("/api/search?type=dash-db")}
        except subprocess.CalledProcessError:
            pass
        if want <= found:
            break
        time.sleep(2)
    check("Grafana loads all dashboards", found == want, f"{len(found)}/{len(want)}")
    kept = [u for u in sorted(found) if get(f"/api/dashboards/uid/{u}")["dashboard"]["templating"]["list"][0]["type"] == "datasource"]
    check("Grafana keeps the selectable datasource variable", len(kept) == len(want), f"{len(kept)}/{len(want)}")
    exprs = [t["expr"] for d in [*generate_dashboards(), *individual_dashboards()]
             for p in d.document["panels"] for t in p["targets"]]
    bad = []
    for expr in exprs:
        body = {"from": "now-5m", "to": "now", "queries": [{
            "refId": "A", "datasource": {"type": "prometheus", "uid": "lab-prom"},
            "expr": concrete(expr), "instant": True, "intervalMs": 2000, "maxDataPoints": 100}]}
        try:
            reply = json.loads(docker("exec", "pmp-it-grafana", "wget", "-qO-", "--header=Content-Type: application/json",
                                      f"--post-data={json.dumps(body)}", "http://127.0.0.1:3000/api/ds/query"))
            frames = reply["results"]["A"].get("frames", [])
            if not any(f["data"]["values"] and f["data"]["values"][0] for f in frames):
                bad.append(f"no data: {expr[:80]}")
        except subprocess.CalledProcessError:
            bad.append(f"error: {expr[:80]}")
    check("every panel query returns data through Grafana", not bad, f"{len(exprs) - len(bad)}/{len(exprs)} {bad[:5]}")
    health = get("/api/datasources/uid/lab-prom/health")
    check("Grafana reaches the isolated Prometheus", health.get("status") == "OK", str(health.get("status")))


def main() -> int:
    site = os.environ.get("PVE_EXPORTER_SITE")
    image = os.environ.get("PVE_EXPORTER_IMAGE")
    if not image and (not site or not (Path(site) / "pve_exporter").is_dir()):
        print("BLOCKED: set PVE_EXPORTER_SITE (site-packages with pve_exporter) or PVE_EXPORTER_IMAGE")
        return 2
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        prometheus_config(tmp)
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj",
                        "/CN=127.0.0.1", "-keyout", str(tmp / "k.pem"), "-out", str(tmp / "c.pem")],
                       check=True, capture_output=True)
        # verify_ssl is false ONLY because the fake API uses a throwaway certificate.
        (tmp / "pve.yml").write_text("lab:\n  user: test@pve\n  token_name: synthetic\n"
                                     "  token_value: synthetic\n  verify_ssl: false\n", encoding="utf-8")
        for p in (tmp, *tmp.rglob("*")):
            p.chmod(0o755 if p.is_dir() else 0o644)
        common = ["run", "-d", "--pull", "never", "--user", f"{os.getuid()}:{os.getgid()}"]
        shared = [*common, "--network", f"container:{PROM}"]
        try:
            docker(*common, "--name", PROM, "--network", "none", "--tmpfs", "/prometheus:mode=1777",
                   "-v", f"{tmp}/prometheus.yml:/etc/prometheus/prometheus.yml:ro",
                   "-v", f"{tmp}/targets:/etc/prometheus/targets:ro",
                   "-v", f"{tmp}/rules:/etc/prometheus/rules:ro", PROM_IMAGE)
            docker(*shared, "--name", "pmp-it-api", "-v", f"{tmp}:/cfg:ro", "-v", f"{ROOT}/tests/integration:/app:ro",
                   PY_IMAGE, "python3", "-B", "/app/fake_pve_api.py", "/cfg/c.pem", "/cfg/k.pem", "/cfg/api.json")
            docker(*shared, "--name", "pmp-it-guests", "-v", f"{tmp}:/cfg:ro", "-v", f"{ROOT}/staging/mock_exporters:/app:ro",
                   PY_IMAGE, "python3", "-B", "/app/server.py", "--control-file", "/cfg/modes.json")
            docker(*shared, "--name", "pmp-it-slow", "-v", f"{tmp}:/cfg:ro", "-v", f"{ROOT}/staging/mock_exporters:/app:ro",
                   PY_IMAGE, "python3", "-B", "/app/server.py", "--control-file", "/cfg/modes.json",
                   "--linux-port", "19102", "--node-port", "19103", "--windows-port", "19104", "--proxmox-port", "19105")
            flags = ["--config.file", "/cfg/pve.yml", "--web.listen-address", "127.0.0.1:9221"]
            if image:
                docker(*shared, "--name", "pmp-it-pve", "-v", f"{tmp}:/cfg:ro", "--entrypoint", "pve_exporter",
                       image, *flags)
            else:
                docker(*shared, "--name", "pmp-it-pve", "-v", f"{tmp}:/cfg:ro", "-v", f"{site}:/site:ro",
                       "-e", "PYTHONPATH=/site", PY_IMAGE, "python3", "-B", "-m", "pve_exporter", *flags)
            time.sleep(25)

            up = {r["metric"]["job"]: r["value"][1] for r in results("up")}
            expected = {"prometheus", "pve-exporter", "proxmox-pve", "proxmox-linux", "proxmox-windows", "proxmox-nodes"}
            up = {j: v for j, v in up.items() if j not in ("extra", "slow")}
            check("all scrape jobs up", set(up) == expected and set(up.values()) == {"1"}, json.dumps(up, sort_keys=True))
            pve_up = results('pve_up{id=~"qemu/.*"}')
            check("cluster=1 yields pve_up with host_id added by Prometheus",
                  len(pve_up) == 2 and all(r["metric"].get("host_id") == "pve-lab-01" for r in pve_up), f"{len(pve_up)} series")
            url = "http://127.0.0.1:9221/pve?module=lab&target=127.0.0.1&node=1&cluster="
            on = docker("exec", PROM, "wget", "-qO-", url + "1")
            off = docker("exec", PROM, "wget", "-qO-", url + "0")
            check("control: cluster=0 drops the core metrics",
                  "pve_up{" in on and "pve_up" not in off and "pve_cpu_usage_ratio" not in off,
                  f"cluster=1: {len(on)} bytes, cluster=0: {len(off)} bytes")

            series = [line.rsplit(" ", 1)[0] for line in on.splitlines() if line and not line.startswith("#")]
            check("exporter output has no duplicate series", len(series) == len(set(series)),
                  f"{len(series) - len(set(series))} duplicates")

            groups = json.loads(docker("exec", PROM, "wget", "-qO-", "http://127.0.0.1:9090/api/v1/rules"))["data"]["groups"]
            loaded = [r for g in groups for r in g["rules"]]
            want = sum(len(g["rules"]) for d in build_rule_bundles().values() for g in d["groups"])
            bad = [r["name"] for r in loaded if r["health"] != "ok"]
            active = {r["name"]: r["state"] for r in loaded if r["state"] != "inactive"}
            check("all alert rules loaded and evaluating", len(loaded) == want and not bad, f"{len(loaded)}/{want}, unhealthy={bad}")
            # The guest mocks serve constant CPU counters (idle rate 0 = "100% busy"),
            # so the two guest CPU alerts are expected to be pending, never firing here.
            static_cpu = {"LinuxHighCPUUsage", "WindowsHighCPUUsage"}
            # With shortened durations the guest CPU alerts reach firing, and the dead "extra" target alerts.
            if os.environ.get("ALERTMANAGER_DIR"):
                unexpected = {n: s for n, s in active.items() if n not in static_cpu | {"PrometheusScrapeFailure"}}
            else:
                unexpected = {n: s for n, s in active.items() if not (n in static_cpu and s == "pending")}
            check("no unexpected alert on a healthy lab", not unexpected, f"unexpected={unexpected}, active={active}")

            for dash in generate_dashboards():
                exprs = [t["expr"] for p in dash.document["panels"] for t in p["targets"]]
                empty, errors = [], []
                for panel in dash.document["panels"]:
                    for target in panel["targets"]:
                        res = query(concrete(target["expr"]))
                        if res["status"] != "success":
                            errors.append(panel["title"])
                        elif not res["data"]["result"]:
                            empty.append(panel["title"])
                check(f"dashboard queries: {dash.uid}", not errors and not empty,
                      f"{len(exprs) - len(empty)}/{len(exprs)} returned data; no data: {empty}")
            grafana_import(tmp, shared)
            if os.environ.get("ALERTMANAGER_DIR"):
                scenarios(tmp, shared)
            else:
                print("BLOCKED  alert scenarios and routing: ALERTMANAGER_DIR is not set")
        finally:
            for name in NAMES[::-1]:
                subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    failed = [c for c in CHECKS if not c[1]]
    print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} checks passed")
    return 1 if failed or not CHECKS else 0


if __name__ == "__main__":
    sys.exit(main())
