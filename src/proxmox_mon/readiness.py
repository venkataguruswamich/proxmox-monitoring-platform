"""Deterministic, side-effect-free offline readiness validator for Proxmox hosts.

Safety guarantees:
- Strictly offline: performs zero network operations and zero shell commands.
- Zero file writes: never modifies production configs, targets, or dashboards.
- Secret-safe: never logs, returns, or embeds token names, token values, or
  other secret material in findings or serialized reports.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Mapping

from .models import HostDiscoveryResult, PlatformConfig, ProxmoxHostConfig
from .readiness_models import HostReadinessReport, ReadinessFinding, ReadinessMode
from .uid import normalize_host_id
from .validators import (
    validate_address,
    validate_env_name,
    validate_node_name,
    validate_port,
)

_PVE_VERSION_RE = re.compile(r"^\d+\.\d+(?:\.\d+)?(?:[-+][A-Za-z0-9._-]+)?$")
_ENV_PLACEHOLDER_RE = re.compile(r"^\$\{([^}]+)\}$")


def validate_pve_version_format(version: str) -> str:
    """Validate a Proxmox VE version string (e.g., ``8.2.4`` or ``9.1.0``)."""
    cleaned = version.strip()
    if not cleaned or not _PVE_VERSION_RE.match(cleaned):
        raise ValueError(
            f"Invalid Proxmox version format {version!r}: expected MAJOR.MINOR[.PATCH]"
        )
    return cleaned


def _validate_credential_field(
    host_id: str,
    field_name: str,
    value: str,
    mode: ReadinessMode,
    *,
    is_secret: bool,
) -> ReadinessFinding:
    """Validate a credential field without ever emitting its raw value."""
    check = f"credential.{field_name}"
    cleaned = (value or "").strip()

    if not cleaned:
        if mode == "live":
            return ReadinessFinding(
                host_id=host_id,
                check=check,
                status="FAIL",
                message=f"Required credential field '{field_name}' is missing or empty.",
                remediation=(
                    f"Set '{field_name}' via an environment variable placeholder "
                    "(e.g., ${PVE_HOST_TOKEN_VALUE}) before live checks."
                ),
            )
        return ReadinessFinding(
            host_id=host_id,
            check=check,
            status="WARN",
            message=(
                f"Credential field '{field_name}' is not supplied "
                "(acceptable for offline checks; required for live readiness)."
            ),
            remediation=(
                f"Configure '{field_name}' using an ${{ENV_VAR}} placeholder "
                "and supply it securely at runtime for live connectivity."
            ),
        )

    placeholder_match = _ENV_PLACEHOLDER_RE.match(cleaned)
    if placeholder_match:
        var_name = placeholder_match.group(1)
        try:
            validate_env_name(var_name, field_name)
        except ValueError:
            return ReadinessFinding(
                host_id=host_id,
                check=check,
                status="FAIL",
                message=f"Credential field '{field_name}' uses an invalid env-var placeholder name.",
                remediation="Use uppercase POSIX env-var names such as ${PVE_HOST_TOKEN_VALUE}.",
            )
        if mode == "live":
            return ReadinessFinding(
                host_id=host_id,
                check=check,
                status="FAIL",
                message=f"Credential field '{field_name}' placeholder '${{{var_name}}}' is unresolved.",
                remediation=f"Export environment variable {var_name} securely before live validation.",
            )
        return ReadinessFinding(
            host_id=host_id,
            check=check,
            status="PASS",
            message=f"Credential field '{field_name}' references valid env-var placeholder '${{{var_name}}}'.",
            remediation="",
        )

    # Reject malformed partial placeholders without echoing the raw value.
    if "${" in cleaned or "}" in cleaned:
        return ReadinessFinding(
            host_id=host_id,
            check=check,
            status="FAIL",
            message=f"Credential field '{field_name}' contains a malformed env-var placeholder.",
            remediation="Use exact ${ENV_VAR} syntax with uppercase POSIX variable names.",
        )

    detail = "present (redacted)" if is_secret else "present"
    return ReadinessFinding(
        host_id=host_id,
        check=check,
        status="PASS",
        message=f"Credential field '{field_name}' is {detail}.",
        remediation="",
    )


def _validate_tls_config(
    host_id: str,
    host: ProxmoxHostConfig,
    *,
    check_ca_bundle_exists: bool,
) -> list[ReadinessFinding]:
    """Validate TLS verification and optional custom CA bundle settings."""
    findings: list[ReadinessFinding] = []
    ca_bundle = (host.tls_ca_bundle or "").strip() if host.tls_ca_bundle else ""

    if ca_bundle:
        if "\x00" in ca_bundle or not ca_bundle.startswith("/"):
            findings.append(
                ReadinessFinding(
                    host_id=host_id,
                    check="tls.ca_bundle",
                    status="FAIL",
                    message="tls_ca_bundle must be an absolute filesystem path.",
                    remediation="Specify an absolute path such as /etc/ssl/certs/proxmox-ca.pem.",
                )
            )
        elif ".." in Path(ca_bundle).parts:
            findings.append(
                ReadinessFinding(
                    host_id=host_id,
                    check="tls.ca_bundle",
                    status="FAIL",
                    message="tls_ca_bundle must not contain path traversal segments ('..').",
                    remediation="Use a canonical absolute path to the trusted CA bundle.",
                )
            )
        elif check_ca_bundle_exists:
            ca_path = Path(ca_bundle)
            if ca_path.is_symlink():
                findings.append(
                    ReadinessFinding(
                        host_id=host_id,
                        check="tls.ca_bundle",
                        status="FAIL",
                        message="tls_ca_bundle path must not be a symlink.",
                        remediation="Point tls_ca_bundle directly to a regular PEM file.",
                    )
                )
            elif not ca_path.is_file():
                findings.append(
                    ReadinessFinding(
                        host_id=host_id,
                        check="tls.ca_bundle",
                        status="FAIL",
                        message=f"tls_ca_bundle file does not exist: {ca_bundle}",
                        remediation="Install the trusted CA bundle at the configured path.",
                    )
                )
            else:
                findings.append(
                    ReadinessFinding(
                        host_id=host_id,
                        check="tls.ca_bundle",
                        status="PASS",
                        message="Custom TLS CA bundle path exists and is a regular file.",
                        remediation="",
                    )
                )
        else:
            findings.append(
                ReadinessFinding(
                    host_id=host_id,
                    check="tls.ca_bundle",
                    status="PASS",
                    message="Custom TLS CA bundle path format is valid (existence not checked offline).",
                    remediation="",
                )
            )

    if not host.tls_verify and not ca_bundle:
        reason = (host.tls_insecure_reason or "").strip()
        if reason:
            findings.append(
                ReadinessFinding(
                    host_id=host_id,
                    check="tls.verify",
                    status="WARN",
                    message=f"TLS verification is disabled (documented reason: {reason}).",
                    remediation="Install a trusted CA certificate and enable tls_verify: true.",
                )
            )
        else:
            findings.append(
                ReadinessFinding(
                    host_id=host_id,
                    check="tls.verify",
                    status="FAIL",
                    message="TLS verification is disabled without tls_insecure_reason.",
                    remediation="Enable tls_verify: true or document tls_insecure_reason explicitly.",
                )
            )
    elif not host.tls_verify and ca_bundle:
        findings.append(
            ReadinessFinding(
                host_id=host_id,
                check="tls.verify",
                status="WARN",
                message="tls_verify is false while tls_ca_bundle is set; TLS verification remains enabled via CA bundle.",
                remediation="Set tls_verify: true for clarity when using tls_ca_bundle.",
            )
        )
    else:
        findings.append(
            ReadinessFinding(
                host_id=host_id,
                check="tls.verify",
                status="PASS",
                message="TLS certificate verification is enabled.",
                remediation="",
            )
        )

    return findings


def _validate_discovery_alignment(
    host_id: str,
    host: ProxmoxHostConfig,
    discovery: HostDiscoveryResult,
) -> list[ReadinessFinding]:
    """Compare configured host expectations against supplied discovery data."""
    findings: list[ReadinessFinding] = []

    if not discovery.reachable:
        findings.append(
            ReadinessFinding(
                host_id=host_id,
                check="discovery.reachable",
                status="FAIL",
                message=f"Host was unreachable during discovery ({discovery.error_type or 'error'}).",
                remediation="Verify network ACLs, TLS trust, and read-only API token permissions.",
            )
        )
        return findings

    findings.append(
        ReadinessFinding(
            host_id=host_id,
            check="discovery.reachable",
            status="PASS",
            message="Discovery snapshot indicates host is reachable.",
            remediation="",
        )
    )

    # Version check
    if discovery.pve_version is None or not str(discovery.pve_version).strip():
        findings.append(
            ReadinessFinding(
                host_id=host_id,
                check="discovery.version",
                status="WARN",
                message="Discovered Proxmox VE version is missing from discovery snapshot.",
                remediation="Confirm the read-only API token can query GET /api2/json/version.",
            )
        )
    else:
        try:
            discovered_ver = validate_pve_version_format(discovery.pve_version)
        except ValueError:
            findings.append(
                ReadinessFinding(
                    host_id=host_id,
                    check="discovery.version",
                    status="FAIL",
                    message=f"Discovered Proxmox VE version has invalid format: {discovery.pve_version!r}.",
                    remediation="Inspect the discovery fixture or Proxmox /version response.",
                )
            )
        else:
            if host.expected_version and host.expected_version.strip():
                if discovered_ver != host.expected_version.strip():
                    findings.append(
                        ReadinessFinding(
                            host_id=host_id,
                            check="discovery.version",
                            status="FAIL",
                            message=(
                                f"Expected Proxmox version {host.expected_version.strip()!r} "
                                f"does not match discovered version {discovered_ver!r}."
                            ),
                            remediation="Confirm the host identity and update expected_version after review.",
                        )
                    )
                else:
                    findings.append(
                        ReadinessFinding(
                            host_id=host_id,
                            check="discovery.version",
                            status="PASS",
                            message=f"Discovered Proxmox version {discovered_ver!r} matches expected_version.",
                            remediation="",
                        )
                    )
            else:
                findings.append(
                    ReadinessFinding(
                        host_id=host_id,
                        check="discovery.version",
                        status="PASS",
                        message=f"Discovered Proxmox version {discovered_ver!r} is well-formed.",
                        remediation="Record expected_version in config to detect unexpected upgrades.",
                    )
                )

    # Node name check
    discovered_nodes = {n.node_name.strip().lower() for n in discovery.nodes if n.node_name.strip()}
    configured_node = (host.node_name or "").strip()
    if not discovered_nodes:
        findings.append(
            ReadinessFinding(
                host_id=host_id,
                check="discovery.node_name",
                status="WARN",
                message="No nodes present in discovery snapshot.",
                remediation="Confirm the read-only API token can query GET /api2/json/nodes.",
            )
        )
    elif configured_node and configured_node.lower() not in discovered_nodes:
        findings.append(
            ReadinessFinding(
                host_id=host_id,
                check="discovery.node_name",
                status="FAIL",
                message=(
                    f"Configured node_name {configured_node!r} not found in discovered nodes "
                    f"{sorted(discovered_nodes)}."
                ),
                remediation="Verify the Proxmox node name and update node_name in hosts.yaml.",
            )
        )
    elif configured_node:
        findings.append(
            ReadinessFinding(
                host_id=host_id,
                check="discovery.node_name",
                status="PASS",
                message=f"Configured node_name {configured_node!r} matches discovered node.",
                remediation="",
            )
        )

    return findings


def validate_host_readiness(
    host: ProxmoxHostConfig,
    *,
    mode: ReadinessMode = "offline",
    discovery: HostDiscoveryResult | None = None,
    check_ca_bundle_exists: bool = False,
) -> HostReadinessReport:
    """Validate readiness for a single Proxmox host without side effects."""
    raw_host_id = (host.host_id or "").strip()
    report_host_id = raw_host_id or "<missing-host-id>"
    findings: list[ReadinessFinding] = []

    # 1. host_id
    if not raw_host_id:
        findings.append(
            ReadinessFinding(
                host_id=report_host_id,
                check="config.host_id",
                status="FAIL",
                message="host_id is required and must not be empty.",
                remediation="Assign a unique lowercase host_id (e.g., pve-host1).",
            )
        )
    else:
        try:
            normalized = normalize_host_id(raw_host_id)
            report_host_id = normalized
            findings.append(
                ReadinessFinding(
                    host_id=report_host_id,
                    check="config.host_id",
                    status="PASS",
                    message=f"host_id {normalized!r} is valid.",
                    remediation="",
                )
            )
        except ValueError as exc:
            findings.append(
                ReadinessFinding(
                    host_id=report_host_id,
                    check="config.host_id",
                    status="FAIL",
                    message=str(exc),
                    remediation="Use lowercase alphanumeric characters, '.', '_', or '-' (max 48 chars).",
                )
            )

    # 2. hostname
    hostname = (host.hostname or "").strip()
    if not hostname:
        findings.append(
            ReadinessFinding(
                host_id=report_host_id,
                check="config.hostname",
                status="FAIL",
                message="hostname is required and must not be empty.",
                remediation="Set the verified Proxmox hostname in hosts.yaml.",
            )
        )
    else:
        try:
            validate_address(hostname, "hostname")
            findings.append(
                ReadinessFinding(
                    host_id=report_host_id,
                    check="config.hostname",
                    status="PASS",
                    message=f"hostname {hostname!r} is valid.",
                    remediation="",
                )
            )
        except ValueError as exc:
            findings.append(
                ReadinessFinding(
                    host_id=report_host_id,
                    check="config.hostname",
                    status="FAIL",
                    message=str(exc),
                    remediation="Provide a valid RFC-1123 hostname.",
                )
            )

    # 3. address
    address = (host.address or "").strip()
    try:
        validate_address(address, "address")
        findings.append(
            ReadinessFinding(
                host_id=report_host_id,
                check="config.address",
                status="PASS",
                message=f"address {address!r} is valid.",
                remediation="",
            )
        )
    except ValueError as exc:
        findings.append(
            ReadinessFinding(
                host_id=report_host_id,
                check="config.address",
                status="FAIL",
                message=str(exc),
                remediation="Provide a valid IPv4/IPv6 address or RFC-1123 DNS hostname.",
            )
        )

    # 4. port
    try:
        valid_port = validate_port(host.port, "port")
        findings.append(
            ReadinessFinding(
                host_id=report_host_id,
                check="config.port",
                status="PASS",
                message=f"port {valid_port} is valid.",
                remediation="",
            )
        )
    except ValueError as exc:
        findings.append(
            ReadinessFinding(
                host_id=report_host_id,
                check="config.port",
                status="FAIL",
                message=str(exc),
                remediation="Specify an integer TCP port between 1 and 65535 (default 8006).",
            )
        )

    # 5. node_name
    node_name = (host.node_name or "").strip()
    try:
        validate_node_name(node_name)
        findings.append(
            ReadinessFinding(
                host_id=report_host_id,
                check="config.node_name",
                status="PASS",
                message=f"node_name {node_name!r} is valid.",
                remediation="",
            )
        )
    except ValueError as exc:
        findings.append(
            ReadinessFinding(
                host_id=report_host_id,
                check="config.node_name",
                status="FAIL",
                message=str(exc),
                remediation="Provide the exact Proxmox node name matching GET /api2/json/nodes.",
            )
        )

    # 6. exporter_module
    exporter_module = (host.exporter_module or "").strip()
    if not exporter_module:
        findings.append(
            ReadinessFinding(
                host_id=report_host_id,
                check="config.exporter_module",
                status="FAIL",
                message="exporter_module is required and must not be empty.",
                remediation="Assign a unique pve-exporter module name for this host.",
            )
        )
    else:
        findings.append(
            ReadinessFinding(
                host_id=report_host_id,
                check="config.exporter_module",
                status="PASS",
                message=f"exporter_module {exporter_module!r} is configured.",
                remediation="",
            )
        )

    # 7. expected_version format
    expected_version = host.expected_version.strip() if host.expected_version is not None else None
    if expected_version is not None:
        try:
            validate_pve_version_format(expected_version)
            findings.append(
                ReadinessFinding(
                    host_id=report_host_id,
                    check="config.expected_version",
                    status="PASS",
                    message=f"expected_version {expected_version!r} format is valid.",
                    remediation="",
                )
            )
        except ValueError as exc:
            findings.append(
                ReadinessFinding(
                    host_id=report_host_id,
                    check="config.expected_version",
                    status="FAIL",
                    message=str(exc),
                    remediation="Use Proxmox version format MAJOR.MINOR[.PATCH], e.g., 9.1.0.",
                )
            )

    # 8. api_user & credential fields (never emit raw values)
    api_user = (host.api_user or "").strip()
    if not api_user:
        findings.append(
            ReadinessFinding(
                host_id=report_host_id,
                check="credential.api_user",
                status="FAIL" if mode == "live" else "WARN",
                message="api_user is missing or empty.",
                remediation="Configure a dedicated least-privilege user such as monitoring@pve.",
            )
        )
    else:
        findings.append(
            ReadinessFinding(
                host_id=report_host_id,
                check="credential.api_user",
                status="PASS",
                message=f"api_user {api_user!r} is configured.",
                remediation="",
            )
        )

    findings.append(
        _validate_credential_field(
            report_host_id,
            "token_name",
            host.token_name,
            mode,
            is_secret=False,
        )
    )
    findings.append(
        _validate_credential_field(
            report_host_id,
            "token_value",
            host.token_value,
            mode,
            is_secret=True,
        )
    )

    # 9. TLS settings
    findings.extend(
        _validate_tls_config(
            report_host_id,
            host,
            check_ca_bundle_exists=check_ca_bundle_exists,
        )
    )

    # 10. Enabled flag (disabled hosts are never marked ready)
    if not host.enabled:
        findings.append(
            ReadinessFinding(
                host_id=report_host_id,
                check="config.enabled",
                status="WARN",
                message="Host is disabled (enabled: false) and is not production-ready.",
                remediation="Verify identity, version, TLS, and read-only token before setting enabled: true.",
            )
        )
    else:
        findings.append(
            ReadinessFinding(
                host_id=report_host_id,
                check="config.enabled",
                status="PASS",
                message="Host is enabled.",
                remediation="",
            )
        )

    # 11. Optional discovery alignment checks
    if discovery is not None:
        findings.extend(_validate_discovery_alignment(report_host_id, host, discovery))

    sorted_findings = tuple(
        sorted(findings, key=lambda f: (f.check, f.status, f.message))
    )
    is_ready = host.enabled and all(f.status != "FAIL" for f in sorted_findings)

    return HostReadinessReport(
        host_id=report_host_id,
        hostname=hostname,
        address=address,
        pve_version=discovery.pve_version if discovery is not None else None,
        expected_version=expected_version,
        findings=sorted_findings,
        ready=is_ready,
        mode=mode,
    )


def validate_hosts_readiness(
    hosts: Iterable[ProxmoxHostConfig],
    *,
    mode: ReadinessMode = "offline",
    discoveries: Mapping[str, HostDiscoveryResult] | None = None,
    check_ca_bundle_exists: bool = False,
) -> tuple[HostReadinessReport, ...]:
    """Validate multiple Proxmox hosts including cross-host uniqueness checks."""
    host_list = list(hosts)
    discovery_map = discoveries or {}

    # Pre-compute cross-host duplicates using normalized keys.
    id_counts: dict[str, int] = {}
    addr_counts: dict[str, int] = {}
    addr_port_counts: dict[tuple[str, int], int] = {}
    node_counts: dict[str, int] = {}
    module_counts: dict[str, int] = {}

    for h in host_list:
        hid = (h.host_id or "").strip().lower()
        if hid:
            id_counts[hid] = id_counts.get(hid, 0) + 1
        addr = (h.address or "").strip().lower()
        if addr:
            addr_counts[addr] = addr_counts.get(addr, 0) + 1
            if isinstance(h.port, int) and not isinstance(h.port, bool):
                key = (addr, h.port)
                addr_port_counts[key] = addr_port_counts.get(key, 0) + 1
        node = (h.node_name or "").strip().lower()
        if node:
            node_counts[node] = node_counts.get(node, 0) + 1
        mod = (h.exporter_module or "").strip().lower()
        if mod:
            module_counts[mod] = module_counts.get(mod, 0) + 1

    reports: list[HostReadinessReport] = []
    for h in host_list:
        hid_norm = (h.host_id or "").strip().lower()
        discovery = discovery_map.get(h.host_id) or discovery_map.get(hid_norm)
        base = validate_host_readiness(
            h,
            mode=mode,
            discovery=discovery,
            check_ca_bundle_exists=check_ca_bundle_exists,
        )
        extra: list[ReadinessFinding] = []

        if hid_norm and id_counts.get(hid_norm, 0) > 1:
            extra.append(
                ReadinessFinding(
                    host_id=base.host_id,
                    check="uniqueness.host_id",
                    status="FAIL",
                    message=f"Duplicate host_id detected: {hid_norm!r}.",
                    remediation="Assign a unique host_id to every standalone Proxmox host.",
                )
            )
        addr_norm = (h.address or "").strip().lower()
        if addr_norm and addr_counts.get(addr_norm, 0) > 1:
            extra.append(
                ReadinessFinding(
                    host_id=base.host_id,
                    check="uniqueness.address",
                    status="FAIL",
                    message=f"Duplicate host address detected: {addr_norm!r}.",
                    remediation="Each standalone Proxmox host must have a unique address.",
                )
            )
        if (
            addr_norm
            and isinstance(h.port, int)
            and not isinstance(h.port, bool)
            and addr_port_counts.get((addr_norm, h.port), 0) > 1
        ):
            extra.append(
                ReadinessFinding(
                    host_id=base.host_id,
                    check="uniqueness.address_port",
                    status="FAIL",
                    message=f"Duplicate host address:port detected: {addr_norm}:{h.port}.",
                    remediation="Ensure each standalone Proxmox endpoint (address:port) is unique.",
                )
            )
        node_norm = (h.node_name or "").strip().lower()
        if node_norm and node_counts.get(node_norm, 0) > 1:
            extra.append(
                ReadinessFinding(
                    host_id=base.host_id,
                    check="uniqueness.node_name",
                    status="FAIL",
                    message=f"Duplicate node_name detected: {node_norm!r}.",
                    remediation="Ensure each standalone Proxmox host has a distinct node_name.",
                )
            )
        mod_norm = (h.exporter_module or "").strip().lower()
        if mod_norm and module_counts.get(mod_norm, 0) > 1:
            extra.append(
                ReadinessFinding(
                    host_id=base.host_id,
                    check="uniqueness.exporter_module",
                    status="FAIL",
                    message=f"Duplicate exporter_module detected: {mod_norm!r}.",
                    remediation="Assign a unique pve-exporter module per standalone Proxmox host.",
                )
            )

        if extra:
            all_findings = tuple(
                sorted(list(base.findings) + extra, key=lambda f: (f.check, f.status, f.message))
            )
            reports.append(
                HostReadinessReport(
                    host_id=base.host_id,
                    hostname=base.hostname,
                    address=base.address,
                    pve_version=base.pve_version,
                    expected_version=base.expected_version,
                    findings=all_findings,
                    ready=h.enabled and all(f.status != "FAIL" for f in all_findings),
                    mode=base.mode,
                )
            )
        else:
            reports.append(base)

    reports.sort(key=lambda r: (r.host_id, r.address))
    return tuple(reports)


def validate_platform_readiness(
    config: PlatformConfig,
    *,
    mode: ReadinessMode = "offline",
    discoveries: Mapping[str, HostDiscoveryResult] | None = None,
    check_ca_bundle_exists: bool = False,
) -> tuple[HostReadinessReport, ...]:
    """Validate readiness for all Proxmox hosts in a loaded PlatformConfig."""
    return validate_hosts_readiness(
        config.proxmox_hosts,
        mode=mode,
        discoveries=discoveries,
        check_ca_bundle_exists=check_ca_bundle_exists,
    )
