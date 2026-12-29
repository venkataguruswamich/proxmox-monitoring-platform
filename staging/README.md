# Isolated Local Staging Environment (Milestone 7.1A Preflight)

All staging configurations bind strictly to `127.0.0.1` on non-conflicting ports (`19090` Prometheus, `13000` Grafana). The `mock-exporters` service runs internally on `staging-net` with **zero published host/LAN ports**. No floating `:latest` tags are used.

## Runtime Validation Status (Milestone 7.1C)
Full runtime validation completed and documented in [docs/staging-runtime-validation.md](../docs/staging-runtime-validation.md). Containers were stopped cleanly with `docker compose -f staging/docker-compose.yml down` (named volumes preserved).

## Image Inventory (Digest-Pinned)

See [image-inventory.md](image-inventory.md) for verified image IDs and `RepoDigests`:
- `prom/prometheus@sha256:51c6c8c4b7866c76507995b1a16559e32ea8e96a75f77aba60d681ff40a973b9` (`v3.13.7`)
- `grafana/grafana@sha256:0dcf4655bb133fe9f477dadc16c89b28d3da234b4598221ea693c391ac0d68b2` (`13.4.0`)
- `python@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76` (`3.12-slim`)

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
