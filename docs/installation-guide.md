# Local Installation & Development Guide

## Prerequisites (Development Workstation)
- Ubuntu / Linux (modern LTS)
- Python **3.11+** (`pyproject.toml`)
- `git`, `python3-venv`, `python3-pip`
- Optional: Docker (used by `scripts/validate_all.sh` for `promtool` validation via `prom/prometheus:v3.13.7`)

## Step-by-Step Setup
```bash
# 1. Install OS packages (Ubuntu/Debian)
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip

# 2. Clone the repository
git clone https://github.com/venkataguruswamich/proxmox-monitoring-platform.git
cd proxmox-monitoring-platform

# 3. Create & activate virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 4. Install runtime dependencies and package in editable mode
pip install -r requirements.txt
pip install -e .

# 5. Verify CLI and run offline validation
proxmox-mon --help
bash scripts/validate_all.sh
```

Alternatively, run directly without installing:
```bash
PYTHONPATH=src python3 -m proxmox_mon.cli --help
```

## Optional Configuration Files (Local Only, Gitignored)
```bash
cp .env.example .env && chmod 600 .env
cp config/hosts.example.yaml config/hosts.yaml && chmod 600 config/hosts.yaml
```
- Never commit `.env` or `config/hosts.yaml`.
- Use `${ENV_VAR}` placeholders exclusively for credentials.

## Common Installation Issues
- `proxmox-mon: command not found`: activate `.venv` or use `PYTHONPATH=src python3 -m proxmox_mon.cli`.
- `ModuleNotFoundError: No module named 'yaml'`: run `pip install -r requirements.txt` inside `.venv`.
- `Python version mismatch`: verify `python3 --version` reports `3.11` or newer.
