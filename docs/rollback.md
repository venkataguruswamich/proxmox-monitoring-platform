# Rollback

> Examples only; run inside an approved change window. Replace `<PLACEHOLDERS>`.

## 1. Back up before changing
```bash
B=/var/backups/monitoring/$(date +%Y%m%dT%H%M%S); sudo mkdir -p "$B"
sudo cp -a <PROMETHEUS_DIR>/prometheus.yml <PROMETHEUS_DIR>/rules <PROMETHEUS_DIR>/targets "$B"/
```
Also export each existing Grafana dashboard you might replace (**Share → Export**), and record
current target health (`up`).

## 2. Restore previous configuration
Copy the backed-up `prometheus.yml` back and run `promtool check config`.

## 3. Remove newly introduced scrape targets
Restore the old `targets/` directory, or remove only the new files. Jobs that no longer exist
disappear after reload.

## 4. Disable newly introduced alert rules
Restore the old `rules/` directory and `rule_files` list, then reload (HUP or `/-/reload`).

## 5. Restore previous dashboards
Re-import the exported JSON. Delete new dashboards in the UI only if they are yours. With file
provisioning, `disableDeletion: true` keeps removed dashboards until deleted manually.

## 6. Exporters
`sudo systemctl disable --now <unit>` on Linux; uninstall the MSI on Windows (removes its firewall
exception); remove any firewall rule you added; delete the API token
(`pveum user token remove monitoring@pve prometheus`) if it is no longer needed.

## 7. Validate recovery
Previous jobs are `UP`, previous rules loaded, previous dashboards render, no new errors in logs.

## 8. Record
Date, operator, trigger, steps taken, validation result, follow-ups.

## Local files
```bash
proxmox-mon backup --file config/hosts.yaml
proxmox-mon rollback --target config/hosts.yaml
proxmox-mon rollback-exporter --target-id <id> --registry exporters/registry.json   # plan only
```
For Git, use `git revert`; avoid `git reset --hard` on shared branches.
