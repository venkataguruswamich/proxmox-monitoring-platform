# Test Strategy

## 1. Test Pyramid

| Layer | Framework | Scope | Milestone |
| --- | --- | --- | --- |
| Unit tests | Python `unittest` (pytest-compatible) | Models, config validation, secret redaction, UID stability, atomic writes, backup/rollback, CLI parsing | M1+ |
| Mocked integration tests | `unittest.mock` | Multi-host Proxmox discovery, QEMU/LXC tagging, duplicate target prevention, Grafana dashboard upsert & UID protection | M2–M4 |
| Static validation | Python YAML/JSON checks + `promtool check config` | `prometheus.yml`, `pve.yml`, alert rules, generated Grafana dashboard JSON | M3–M4 |
| Live validation (staging/prod) | Read-only API probes & PromQL checks | Real `EXFSERVPS1` metrics, host 2 & 3 onboarding, pilot `test-vl-linux` exporter, end-to-end rollback drill | M6 |

## 2. Required Test Coverage Matrix

1. **Proxmox authentication**: valid token, missing env secret, expired/401 token, per-host TLS flag.
2. **Multi-host discovery**: 3 standalone hosts with distinct host IDs and non-overlapping labels.
3. **QEMU & LXC identification**: correct `guest_type`, stopped vs. running, OS classification (`linux`, `kali`, `windows`, `other`).
4. **Metric labels**: `pve_host_id`, `pve_host`, `vmid`, `vm_name`, `os_family`, `exporter`.
5. **Prometheus target generation**: valid `file_sd` JSON, manual scrape preservation.
6. **Duplicate prevention**: repeated `sync-targets` runs produce identical output with no duplicate targets.
7. **Grafana dashboard generation**: valid JSON schema, exact 3 hosts on main overview, hypervisor vs. guest OS separation.
8. **Stable dashboard UIDs**: deterministic, ≤40 chars, unchanged across hostname/IP updates.
9. **Stopped VM handling**: dashboard still generated; guest OS state marked unavailable/stale; no auto-start.
10. **Stale data detection**: alert rules & panel expressions flag missing/stale exporter scrapes.
11. **Rollback behavior**: backup creation, restore exact previous content & permissions, missing backup error handling.
12. **Secret leakage prevention**: logs, exceptions, and reports never emit raw token secrets.

## 3. Running Local Tests (Milestone 1)

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
