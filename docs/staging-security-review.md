# Staging Security Review (Milestone 7.1A)

| Control | Status | Evidence |
| --- | --- | --- |
| Localhost-only bindings (`127.0.0.1:19090`, `127.0.0.1:13000`) | **PASS** | `staging/docker-compose.yml` + `test_docker_compose_preflight_security_and_mounts` |
| Mock exporter has ZERO published host/LAN ports | **PASS** | `staging/docker-compose.yml` (`mock-exporters` on `staging-net` only) |
| No floating `:latest` image tags | **PASS** | All 3 services digest-pinned (`@sha256:...`) |
| Immutable `@sha256:...` digests pinned | **PASS** | Verified in `staging/image-inventory.md` and `staging/docker-compose.yml` |
| No Docker socket mount, no host network, no privileged containers, `no-new-privileges:true` | **PASS** | Verified via both `test_docker_compose_preflight_security_and_mounts` and live `docker inspect` |
| Live container startup & isolation validated | **PASS** | `docs/staging-runtime-validation.md` (`staging-net` only; ports `127.0.0.1:19090` / `13000`) |
| Health checks on all 3 services | **PASS** | `mock-exporters`, `prometheus-staging` (`/-/healthy`), `grafana-staging` (`/api/health`) |
| No production IPs (`192.168.10.23`, `.6`, `.4`, `.5`, `.222`) | **PASS** | `staging/scripts/check_staging_safety.py` |
| Zero image pulls / zero containers started | **PASS** | Local `docker images` and `docker ps -a` unchanged |
