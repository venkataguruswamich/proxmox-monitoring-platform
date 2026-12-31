"""Read-only Proxmox VE API readiness probe (reuses ``ProxmoxClient``).

Safety guarantees:
- Strictly GET-only via ``ProxmoxClient``; never adds POST/PUT/PATCH/DELETE.
- Calls only the four readiness endpoints:
    /version
    /nodes
    /nodes/{node}/status
    /nodes/{node}/storage
- Never inspects VM configs, guest-agent interfaces, or storage contents.
- Conservative permission semantics: HTTP 200 on readiness endpoints never
  claims full least-privilege or guest-level permission verification.
- Zero raw credentials, token names, or token values in findings or reports.
"""

from __future__ import annotations

import logging
import time
from typing import Callable

import requests

from .models import ProxmoxHostConfig
from .proxmox_client import (
    DEFAULT_BACKOFF_SECONDS,
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT_SECONDS,
    ProxmoxAPIError,
    ProxmoxAuthError,
    ProxmoxClient,
    ProxmoxTimeoutError,
    ProxmoxUnreachableError,
)
from .readiness import validate_host_readiness, validate_pve_version_format
from .readiness_models import HostReadinessReport, ReadinessFinding
from .validators import validate_node_name

logger = logging.getLogger("proxmox_mon.api_readiness")


def _classify_api_error(
    host_id: str,
    check: str,
    exc: ProxmoxAPIError,
    *,
    required: bool,
) -> ReadinessFinding:
    """Map ``ProxmoxAPIError`` subclasses into structured, secret-free findings."""
    msg = str(exc)
    if isinstance(exc, ProxmoxAuthError):
        status = "FAIL" if required or "401" in msg else "WARN"
        if "403" in msg:
            remediation = (
                "Grant the required read-only Proxmox privilege (e.g., Sys.Audit, Datastore.Audit) "
                "to the dedicated monitoring token."
            )
        else:
            remediation = "Verify monitoring@pve API token name/value and expiration."
        return ReadinessFinding(
            host_id=host_id,
            check=check,
            status=status,
            message=msg,
            remediation=remediation,
        )
    if isinstance(exc, ProxmoxTimeoutError):
        return ReadinessFinding(
            host_id=host_id,
            check=check,
            status="FAIL" if required else "WARN",
            message=msg,
            remediation="Verify firewall ACLs and Proxmox API responsiveness.",
        )
    if isinstance(exc, ProxmoxUnreachableError):
        return ReadinessFinding(
            host_id=host_id,
            check=check,
            status="FAIL" if required else "WARN",
            message=msg,
            remediation="Verify host address, port 8006, and network reachability.",
        )
    return ReadinessFinding(
        host_id=host_id,
        check=check,
        status="FAIL" if required else "WARN",
        message=msg,
        remediation="Inspect Proxmox TLS configuration, redirect rules, and API response format.",
    )


def probe_proxmox_api_readiness(
    host: ProxmoxHostConfig,
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
    session: requests.Session | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    client_factory: Callable[..., ProxmoxClient] | None = None,
) -> HostReadinessReport:
    """Execute a read-only GET-only readiness probe against a Proxmox host config.

    Intended to be used with mocked ``session`` objects in offline tests.
    """
    base_report = validate_host_readiness(host, mode="live")
    host_id = base_report.host_id
    findings: list[ReadinessFinding] = list(base_report.findings)

    # Stop before creating a client if static config / endpoint / credentials failed.
    config_failed = any(f.status == "FAIL" for f in base_report.findings)
    if config_failed:
        findings.append(
            ReadinessFinding(
                host_id=host_id,
                check="api.probe",
                status="FAIL",
                message="API probe skipped because live configuration checks failed.",
                remediation="Resolve configuration, TLS, or credential findings before probing.",
            )
        )
        sorted_findings = tuple(sorted(findings, key=lambda f: (f.check, f.status, f.message)))
        return HostReadinessReport(
            host_id=host_id,
            hostname=base_report.hostname,
            address=base_report.address,
            pve_version=None,
            expected_version=base_report.expected_version,
            findings=sorted_findings,
            ready=False,
            mode="live",
        )

    factory = client_factory or ProxmoxClient
    try:
        client = factory(
            host,
            timeout=timeout,
            max_retries=max_retries,
            backoff_seconds=backoff_seconds,
            session=session,
            sleep_fn=sleep_fn,
        )
    except (ProxmoxAPIError, ValueError) as exc:
        findings.append(
            ReadinessFinding(
                host_id=host_id,
                check="api.client",
                status="FAIL",
                message=str(exc),
                remediation="Verify host endpoint, TLS settings, and token configuration.",
            )
        )
        sorted_findings = tuple(sorted(findings, key=lambda f: (f.check, f.status, f.message)))
        return HostReadinessReport(
            host_id=host_id,
            hostname=base_report.hostname,
            address=base_report.address,
            pve_version=None,
            expected_version=base_report.expected_version,
            findings=sorted_findings,
            ready=False,
            mode="live",
        )

    logger.info("Starting read-only API readiness probe for host=%s", host_id)

    # 1. GET /api2/json/version (required — verifies auth, TLS, connectivity, version)
    discovered_version: str | None = None
    try:
        raw_version = client.get("/version")
        if not isinstance(raw_version, dict) or raw_version.get("version") is None:
            findings.append(
                ReadinessFinding(
                    host_id=host_id,
                    check="api.version",
                    status="FAIL",
                    message="GET /version response did not include a 'version' field.",
                    remediation="Verify the Proxmox API endpoint returns standard version JSON.",
                )
            )
        else:
            candidate_ver = str(raw_version["version"]).strip()
            try:
                discovered_version = validate_pve_version_format(candidate_ver)
            except ValueError:
                findings.append(
                    ReadinessFinding(
                        host_id=host_id,
                        check="api.version",
                        status="FAIL",
                        message=f"Proxmox API returned invalid version format {candidate_ver!r}.",
                        remediation="Inspect the Proxmox /version API payload.",
                    )
                )
            else:
                expected = (host.expected_version or "").strip()
                if expected and discovered_version != expected:
                    findings.append(
                        ReadinessFinding(
                            host_id=host_id,
                            check="api.version",
                            status="FAIL",
                            message=(
                                f"Discovered Proxmox version {discovered_version!r} "
                                f"does not match expected_version {expected!r}."
                            ),
                            remediation="Confirm host identity and update expected_version after review.",
                        )
                    )
                else:
                    findings.append(
                        ReadinessFinding(
                            host_id=host_id,
                            check="api.version",
                            status="PASS",
                            message=f"Authenticated GET /version succeeded (version={discovered_version}).",
                            remediation="",
                        )
                    )
    except ProxmoxAPIError as exc:
        findings.append(_classify_api_error(host_id, "api.version", exc, required=True))
        logger.warning("Readiness probe /version failed for host=%s: %s", host_id, exc)
        # Abort further probes after auth/TLS/reachability/version endpoint failure.
        sorted_findings = tuple(sorted(findings, key=lambda f: (f.check, f.status, f.message)))
        return HostReadinessReport(
            host_id=host_id,
            hostname=base_report.hostname,
            address=base_report.address,
            pve_version=None,
            expected_version=base_report.expected_version,
            findings=sorted_findings,
            ready=False,
            mode="live",
        )

    # 2. GET /api2/json/nodes (required)
    discovered_nodes: list[str] = []
    try:
        raw_nodes = client.get("/nodes")
        if not isinstance(raw_nodes, list):
            findings.append(
                ReadinessFinding(
                    host_id=host_id,
                    check="api.nodes",
                    status="FAIL",
                    message="GET /nodes returned an unexpected payload type.",
                    remediation="Verify the Proxmox API endpoint returns a JSON array of nodes.",
                )
            )
        else:
            discovered_nodes = sorted(
                {
                    str(item.get("node", "")).strip()
                    for item in raw_nodes
                    if isinstance(item, dict) and str(item.get("node", "")).strip()
                }
            )
            if not discovered_nodes:
                findings.append(
                    ReadinessFinding(
                        host_id=host_id,
                        check="api.nodes",
                        status="FAIL",
                        message="GET /nodes returned zero nodes.",
                        remediation="Verify Sys.Audit read-only permissions for the monitoring token.",
                    )
                )
            else:
                expected_node = (host.node_name or "").strip()
                lower_map = {n.lower(): n for n in discovered_nodes}
                if expected_node.lower() not in lower_map:
                    findings.append(
                        ReadinessFinding(
                            host_id=host_id,
                            check="api.nodes",
                            status="FAIL",
                            message=(
                                f"Expected node_name {expected_node!r} not found in "
                                f"discovered nodes {discovered_nodes}."
                            ),
                            remediation="Verify host identity and configured node_name in hosts.yaml.",
                        )
                    )
                else:
                    matched_node = lower_map[expected_node.lower()]
                    extra_nodes = [n for n in discovered_nodes if n != matched_node]
                    findings.append(
                        ReadinessFinding(
                            host_id=host_id,
                            check="api.nodes",
                            status="PASS",
                            message=f"GET /nodes succeeded and matched expected node {matched_node!r}.",
                            remediation="",
                        )
                    )
                    if extra_nodes:
                        findings.append(
                            ReadinessFinding(
                                host_id=host_id,
                                check="api.nodes.unexpected",
                                status="WARN",
                                message=(
                                    f"Additional unexpected node(s) returned by /nodes: {extra_nodes}."
                                ),
                                remediation=(
                                    "Confirm whether this host is standalone or clustered before proceeding."
                                ),
                            )
                        )
    except ProxmoxAPIError as exc:
        findings.append(_classify_api_error(host_id, "api.nodes", exc, required=True))

    # 3. GET /api2/json/nodes/{node}/status (optional/WARN if unavailable)
    target_node = (host.node_name or "").strip()
    try:
        safe_node = validate_node_name(target_node)
    except ValueError as exc:
        findings.append(
            ReadinessFinding(
                host_id=host_id,
                check="api.node_status",
                status="FAIL",
                message=f"Invalid node name for status probe: {exc}",
                remediation="Set a valid Proxmox node_name before probing node status.",
            )
        )
        safe_node = ""

    if safe_node:
        try:
            raw_status = client.get(f"/nodes/{safe_node}/status")
            if isinstance(raw_status, dict):
                findings.append(
                    ReadinessFinding(
                        host_id=host_id,
                        check="api.node_status",
                        status="PASS",
                        message=f"GET /nodes/{safe_node}/status succeeded.",
                        remediation="",
                    )
                )
            else:
                findings.append(
                    ReadinessFinding(
                        host_id=host_id,
                        check="api.node_status",
                        status="WARN",
                        message=f"GET /nodes/{safe_node}/status returned an unexpected payload type.",
                        remediation="Verify Proxmox node status endpoint availability.",
                    )
                )
        except ProxmoxAPIError as exc:
            findings.append(_classify_api_error(host_id, "api.node_status", exc, required=False))

        # 4. GET /api2/json/nodes/{node}/storage (optional/WARN if unavailable or 403)
        try:
            raw_storage = client.get(f"/nodes/{safe_node}/storage")
            if isinstance(raw_storage, list):
                findings.append(
                    ReadinessFinding(
                        host_id=host_id,
                        check="api.storage",
                        status="PASS",
                        message=f"GET /nodes/{safe_node}/storage succeeded ({len(raw_storage)} pool(s)).",
                        remediation="",
                    )
                )
            else:
                findings.append(
                    ReadinessFinding(
                        host_id=host_id,
                        check="api.storage",
                        status="WARN",
                        message=f"GET /nodes/{safe_node}/storage returned an unexpected payload type.",
                        remediation="Verify Datastore.Audit permissions and endpoint response.",
                    )
                )
        except ProxmoxAPIError as exc:
            findings.append(_classify_api_error(host_id, "api.storage", exc, required=False))

    # Conservative permission note: HTTP 200 on readiness GETs never proves full least privilege.
    findings.append(
        ReadinessFinding(
            host_id=host_id,
            check="api.permissions.scope",
            status="WARN",
            message=(
                "Read-only readiness endpoints do not conclusively verify least-privilege token "
                "scope or guest-level permissions (VM.Audit, VM.Monitor)."
            ),
            remediation="Manually confirm monitoring@pve role privileges on the Proxmox host.",
        )
    )

    sorted_findings = tuple(sorted(findings, key=lambda f: (f.check, f.status, f.message)))
    is_ready = host.enabled and all(f.status != "FAIL" for f in sorted_findings)
    return HostReadinessReport(
        host_id=host_id,
        hostname=base_report.hostname,
        address=base_report.address,
        pve_version=discovered_version,
        expected_version=base_report.expected_version,
        findings=sorted_findings,
        ready=is_ready,
        mode="live",
    )
