# Exporters Directory

Contains sanitized example metadata for exporter lifecycle planning and SHA-256 artifact verification.

- **`registry.example.json`** — example ownership registry schema matching `proxmox_mon.exporter_registry`.
- **`checksums.example.sha256`** — placeholder SHA-256 manifest demonstrating the expected format for `proxmox_mon.artifact_integrity`. **Do not** trust placeholder hashes; replace with out-of-band verified release digests before any real deployment.
- Live runtime registries (`exporters/registry.json`) are **gitignored**.
- Exporter profiles live in [`../config/exporters.example.yaml`](../config/exporters.example.yaml).

> **Safety Boundary:** Real remote exporter installation (SSH/WinRM/Ansible) is intentionally disabled in this repository. Use `plan-exporter-install`, `validate-exporter-plan`, `list-managed-exporters`, and `rollback-exporter` for safe offline planning and rollback generation.
