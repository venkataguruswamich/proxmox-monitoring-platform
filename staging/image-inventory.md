# Staging Docker Image Inventory (Milestone 7.1B)

**Acquisition Date:** 2026-12-30  
**Registry:** Docker Hub (`docker.io`)  
**Containers Started:** None (image acquisition and digest pinning only).

| Image Repository | Original Tag | OS / Arch | Image ID | Exact RepoDigest | Pull Status | Verification Status |
| --- | --- | --- | --- | --- | --- | --- |
| `prom/prometheus` | `v3.13.7` | `linux/amd64` | `sha256:51c6c8c4b7866c76507995b1a16559e32ea8e96a75f77aba60d681ff40a973b9` | `prom/prometheus@sha256:51c6c8c4b7866c76507995b1a16559e32ea8e96a75f77aba60d681ff40a973b9` | **PASS** | **PASS** (digest pinned) |
| `grafana/grafana` | `13.4.0` | `linux/amd64` | `sha256:0dcf4655bb133fe9f477dadc16c89b28d3da234b4598221ea693c391ac0d68b28d3da234b4598221ea693c391ac0d68b2` | `grafana/grafana@sha256:0dcf4655bb133fe9f477dadc16c89b28d3da234b4598221ea693c391ac0d68b2` | **PASS** | **PASS** (digest pinned) |
| `python` | `3.12-slim` | `linux/amd64` | `sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76` | `python@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76` | **PASS** | **PASS** (digest pinned) |

*Note:* Optional `prom/node-exporter:v1.10.2` was **not** pulled and remains excluded from `staging/docker-compose.yml`.
