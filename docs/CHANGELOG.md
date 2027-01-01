# Changelog

## 2027-01-01 (file guide and further learning)
- README: six sections, with a file-by-file guide checked by a test, and further reading.
- Fixed: the README no longer removed the temporary SSH key from the nodes.
- Diagram redrawn with isometric nodes.

## 2027-01-01 (short README, architecture image)
- README reduced to four sections; the detail moved to `runbook.md`.
- Added: `architecture.svg` (animated) and `deploy/add_pve_module.py` with a test.
- Fixed: a stale `nosec` comment raised a Bandit warning; test runs printed expected log noise.

## 2027-01-01 (final audit and README rewrite)
- Fixed: rerunning `merge_prometheus.py --drop proxmox` failed instead of being a no-op.
- Fixed: shipped target files listed unprepared nodes, all pointing at one node's token module.
- Fixed: example datasource UID `prometheus-main` differed from the production UID `prometheus`.
- Fixed: corrected the firewall notes, and say that the deployment files exist only on the feature
  branch.
- Added: `deploy/new-server/docker-compose.yml` (syntax-checked, never started).

## 2027-01-01 (production deployment guide checked against the live server)
- Fixed: `deploy/proxmox-nodes.json` lacked `node_name` and `environment`, so Node Overview would be empty.
- Fixed: the guide ignored existing scrape jobs, the UFW rule needed for a local node_exporter, and the
  retention flags already set.
- Added: `deploy/merge_prometheus.py` with tests.

## 2026-12-31 (Stages 7B to 8 preparation)
- Fixed: generated target, rule and dashboard files were `0600`; existing output directories were
  re-permissioned; rollback could leave a restored file unreadable.
- Fixed: inventory audit ignored the new rule file and dashboards; "No Data" on four healthy panels.
- Added: `--file-mode` for `sync-targets`; example Alertmanager routing; fault-injection and routing
  checks; pinned ruff rules in CI; `requests>=2.33.0`; Stage 8 scripts and plan (not run).

## Unreleased (2026-12-31)
### Fixed
- Prometheus example used `cluster: ["0"]`, which disables pve-exporter's status and resource collectors.
- Metric validator required `host_id` on raw pve-exporter output; it is a Prometheus target label.
- `GuestExporterStaleMetrics` could not fire (`up` is rewritten every scrape and vanishes with its target).
- Exporter install document used a non-existent `--config` option.

### Changed
- `ProxmoxHostDown`, `ProxmoxMonitoringTargetDown` (now `warning`) and new `PveExporterDown` are distinct.
- `LinuxInstanceDown` / `WindowsInstanceDown` are suppressed for VMs Proxmox reports stopped.
- `GuestExporterDown` (only in the all-in-one example) removed: duplicate of the two alerts above.
  Update any routing that matched it, or the `vmid` label (now `guest_id`).
- `config/alert_rules.yml.example` is now generated and holds every rule.
- Dashboards use a `${datasource}` variable instead of the UID `prometheus-main`.
- Windows memory queries use `windows_memory_*` names.
- "Running vs Stopped VMs" groups by host and ID, so equal VMIDs on different hosts stay separate.

### Added
- Alerts: ProxmoxStorageHighUsage, PrometheusTargetMissing, PrometheusScrapeFailure, PrometheusScrapeDurationHigh, PveExporterDown.
- Dashboards: Prometheus Monitoring, Exporter Health.
- `pve-exporter` self-scrape job, `pve_hosts.example.json`, remote-scrape exporter profile example.
- Regression tests, metric fixtures, `promtool` rule tests, isolated end-to-end test.

### Upgrade notes
Add the `pve-exporter` scrape job and `monitoring-alerts.yml`, or `PveExporterDown` can never fire.
