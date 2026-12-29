# Isolated Local Staging Environment (Milestone 7.1A Preflight)

All staging configurations bind strictly to `127.0.0.1` on non-conflicting ports (`19090` Prometheus, `13000` Grafana). The `mock-exporters` service runs internally on `staging-net` with **zero published host/LAN ports**. No floating `:latest` tags are used.

## Image Inventory (NONE Pulled Yet)

| Image Repository | Version Tag | Arch | Registry | Digest | Required? | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `prom/prometheus` | `v3.13.7` | `linux/amd64` | Docker Hub | **NOT VERIFIED** | **Yes** | Not present locally |
| `grafana/grafana` | `13.4.0` | `linux/amd64` | Docker Hub | **NOT VERIFIED** | **Yes** | Not present locally |
| `python` | `3.12-slim` | `linux/amd64` | Docker Hub | **NOT VERIFIED** | **Yes** (for `mock-exporters` container) | Not present locally |
| `prom/node-exporter` | `v1.10.2` | `linux/amd64` | Docker Hub | **NOT VERIFIED** | Optional (excluded from Compose) | Not present locally |

## Post-Pull Digest Pinning Procedure (After Explicit Approval)
1. Pull only the explicitly approved images.
2. Inspect each image: `docker image inspect <repo>:<tag> --format '{{.Architecture}} {{json .RepoDigests}}'`
3. Verify `amd64` architecture and record the exact `RepoDigest` (`@sha256:...`).
4. Replace tag-only references in `staging/docker-compose.yml` with `<repo>@sha256:<digest>` while preserving the human-readable version tag in comments/docs.

## Preflight Validation Commands (Offline)
```bash
python3 -m compileall -q src tests staging
python3 staging/scripts/check_staging_safety.py staging
docker compose -f staging/docker-compose.yml config -q
PYTHONPATH=src python3 -m unittest discover -s tests -q
PYTHONPATH=src python3 -m unittest discover -s staging/tests -v
```
