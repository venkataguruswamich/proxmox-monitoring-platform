# Repository Structure

```text
proxmox-monitoring-platform/
├── .env.example                     # Non-secret environment variable template
├── .gitignore                       # Blocks .env, real configs, backups, reports, caches
├── pyproject.toml                   # Package metadata, dependencies, CLI entry point
├── README.md                        # Quickstart and operational overview
├── config/
│   ├── hosts.example.yaml           # Multi-host standalone Proxmox registry template
│   ├── pve.yml.example              # pve_exporter multi-module template
│   ├── prometheus.yml.example       # Prometheus scrape + file_sd example
│   └── alert_rules.yml.example      # Host and guest Prometheus alert rules
├── docs/
│   ├── architecture.md              # System architecture and design decisions
│   ├── implementation-plan.md       # Milestone plan and staged rollout
│   ├── repository-structure.md      # This file
│   ├── security-design.md           # Threat model, secret handling, firewall rules
│   └── test-strategy.md             # Unit, integration, and validation matrix
├── src/
│   └── proxmox_mon/
│       ├── __init__.py
│       ├── cli.py                   # CLI entry point (all 10 subcommands)
│       ├── config.py                # Config loading, env interpolation, validation
│       ├── fs_utils.py              # Atomic writes, backups, rollback, chmod 0600
│       ├── logging_utils.py         # Structured logging with secret redaction
│       ├── models.py                # Dataclasses for hosts, guests, targets, config
│       └── uid.py                   # Stable Grafana dashboard UID generator
└── tests/
    ├── __init__.py
    ├── test_cli.py                  # CLI parser, dry-run, backup/rollback smoke tests
    ├── test_config.py               # Validation, env resolution, secret masking tests
    ├── test_fs_utils.py             # Atomic write, backup, rollback, perms tests
    ├── test_logging_utils.py        # Structured log formatting & redaction tests
    └── test_uid.py                  # Deterministic UID & rename/IP invariance tests
```

Future milestones will add modules under `src/proxmox_mon/`:
- `proxmox_client.py` (Milestone 2)
- `prometheus_sync.py` (Milestone 3)
- `dashboard_builder.py` & `grafana_client.py` (Milestone 4)
- `exporter_installer.py` (Milestone 5)
