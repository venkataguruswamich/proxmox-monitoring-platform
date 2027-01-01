# Installation (development workstation)

This installs the tooling only. For monitoring components see the [deployment guide](deployment-guide.md).

```bash
sudo apt update && sudo apt install -y git python3 python3-venv python3-pip   # Ubuntu/Debian
git clone https://github.com/venkataguruswamich/proxmox-monitoring-platform.git
cd proxmox-monitoring-platform
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pip install -e .
proxmox-mon --help
bash scripts/validate_all.sh
```

Optional local configuration (gitignored):

```bash
cp .env.example .env && chmod 600 .env
cp config/hosts.example.yaml config/hosts.yaml && chmod 600 config/hosts.yaml
```

| Problem | Fix |
| --- | --- |
| `proxmox-mon: command not found` | Activate `.venv`, or use `PYTHONPATH=src python3 -m proxmox_mon.cli` |
| `No module named 'yaml'` | `pip install -r requirements.txt` inside `.venv` |
| Python older than 3.11 | Install a newer Python |
| `SKIPPED: neither promtool nor ... image` | Install `promtool`, or have `prom/prometheus:v3.13.7` available locally |
