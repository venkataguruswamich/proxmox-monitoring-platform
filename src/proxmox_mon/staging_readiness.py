"""Staging-only end-to-end readiness and target mapping validation.

Combines:
    load_config -> validate_hosts_readiness (offline) -> mocked HostDiscoveryResult
    -> validate_exporter_metrics -> generate_targets -> staging safety validation

Safety guarantees:
- Zero network calls, zero real HTTP clients, zero Proxmox API access.
- Never writes to production Prometheus, Grafana, or /opt/monitoring paths.
- Never weakens staging/scripts/check_staging_safety.py (reuses it directly).
- Distinguishes generated targets from approved targets and never silently
  discards rejected targets.
- Secret-free, deterministic JSON serialization.
"""

from __future__ import annotations

import importlib.util
import ipaddress
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping

from .config import load_config
from .metric_compatibility import MetricCompatibilityReport, validate_exporter_metrics
from .models import HostDiscoveryResult, PlatformConfig, ProxmoxHostConfig
from .profile_manager import ProfileConfig
from .readiness import validate_hosts_readiness
from .readiness_models import HostReadinessReport, ReadinessFinding
from .target_generator import TargetGenerationResult, generate_targets
from .target_sync import TargetSyncError, validate_file_sd_payload

_REQUIRED_TARGET_LABELS = ("host_id", "guest_type", "os_family", "exporter", "environment")
_CHECK_STAGING_SAFETY_PATH = (
    Path(__file__).resolve().parents[2] / "staging" / "scripts" / "check_staging_safety.py"
)


def _load_forbidden_production_ips() -> tuple[str, ...]:
    """Load authoritative forbidden production IPs from staging safety guard."""
    spec = importlib.util.spec_from_file_location(
        "proxmox_mon_staging_safety",
        _CHECK_STAGING_SAFETY_PATH,
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load staging safety module: {_CHECK_STAGING_SAFETY_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ips = getattr(mod, "FORBIDDEN_PRODUCTION_IPS", None)
    if not isinstance(ips, tuple) or not ips:
        raise RuntimeError("staging safety guard missing FORBIDDEN_PRODUCTION_IPS")
    return ips


@dataclass(frozen=True)
class RejectedTarget:
    """Target that was generated or checked but not approved."""

    filename: str
    target: str
    host_id: str
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "filename": self.filename,
            "target": self.target,
            "host_id": self.host_id,
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True)
class StagingReadinessSummary:
    """Deterministic, secret-free summary of the staging-only workflow."""

    host_reports: tuple[HostReadinessReport, ...]
    metric_reports: tuple[MetricCompatibilityReport, ...]
    generated_targets: tuple[tuple[str, tuple[dict[str, object], ...]], ...]
    approved_targets: tuple[tuple[str, tuple[dict[str, object], ...]], ...]
    rejected_targets: tuple[RejectedTarget, ...]
    findings: tuple[ReadinessFinding, ...]
    unresolved: tuple[dict[str, object], ...]
    disabled: tuple[dict[str, object], ...]
    invalid: tuple[dict[str, object], ...]
    staging_safe: bool
    all_approved: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "staging_safe": self.staging_safe,
            "all_approved": self.all_approved,
            "host_reports": [r.to_dict() for r in self.host_reports],
            "metric_reports": [m.to_dict() for m in self.metric_reports],
            "generated_targets": {k: list(v) for k, v in self.generated_targets},
            "approved_targets": {k: list(v) for k, v in self.approved_targets},
            "rejected_targets": [r.to_dict() for r in self.rejected_targets],
            "findings": [f.to_dict() for f in self.findings],
            "unresolved": list(self.unresolved),
            "disabled": list(self.disabled),
            "invalid": list(self.invalid),
        }


def _extract_endpoint_host(endpoint: str) -> tuple[str | None, str | None]:
    """Extract host/IP from a scrape endpoint string.

    Returns ``(host, error)``. A non-None ``error`` indicates a malformed or
    ambiguous endpoint and callers must fail closed.
    """
    cleaned = endpoint.strip()
    if not cleaned:
        return None, "empty endpoint"
    if "://" in cleaned or "/" in cleaned or "?" in cleaned or "#" in cleaned:
        return None, "endpoint must not contain URL scheme, path, query, or fragment"

    if cleaned.startswith("["):
        close_idx = cleaned.find("]")
        if close_idx == -1:
            return None, "unclosed IPv6 bracket"
        host_part = cleaned[1:close_idx]
        rest = cleaned[close_idx + 1 :]
        if rest:
            if not rest.startswith(":"):
                return None, "unexpected trailing characters after IPv6 bracket"
            port_str = rest[1:]
            if not port_str.isdigit() or not (1 <= int(port_str) <= 65535):
                return None, f"invalid port {port_str!r}"
        if not host_part:
            return None, "empty IPv6 address in brackets"
        return host_part, None

    if cleaned.count(":") > 1:
        try:
            ipaddress.ip_address(cleaned)
            return cleaned, None
        except ValueError:
            return None, "malformed IPv6 or ambiguous multi-colon endpoint"

    if ":" in cleaned:
        host_part, port_str = cleaned.rsplit(":", 1)
        if not host_part or not port_str.isdigit() or not (1 <= int(port_str) <= 65535):
            return None, f"invalid host:port endpoint {cleaned!r}"
        return host_part, None

    return cleaned, None


def _check_forbidden_ip(endpoint: str, forbidden_ips: tuple[str, ...]) -> tuple[list[str], str | None]:
    """Check whether ``endpoint`` matches a forbidden production IP exactly.

    Returns ``(matched_ips, parse_error)``. Malformed or ambiguous endpoints
    return a non-None ``parse_error`` so callers fail closed.
    """
    host_part, error = _extract_endpoint_host(endpoint)
    if error is not None or host_part is None:
        return [], error or "invalid endpoint"

    forbidden_map: dict[ipaddress.IPv4Address | ipaddress.IPv6Address, str] = {
        ipaddress.ip_address(ip): ip for ip in forbidden_ips
    }

    try:
        parsed_ip = ipaddress.ip_address(host_part)
    except ValueError:
        # Reject all-numeric dotted strings (e.g., 999.999.999.999) as malformed IPv4 literals.
        if all(part.isdigit() for part in host_part.split(".")):
            return [], f"malformed IPv4 address {host_part!r}"
        return [], None

    matched: list[str] = []
    if parsed_ip in forbidden_map:
        matched.append(forbidden_map[parsed_ip])
    if isinstance(parsed_ip, ipaddress.IPv6Address) and parsed_ip.ipv4_mapped is not None:
        if parsed_ip.ipv4_mapped in forbidden_map:
            matched.append(forbidden_map[parsed_ip.ipv4_mapped])
    return sorted(set(matched)), None


def _required_compatibility_exporters_for_target(
    filename: str,
    labels: Mapping[str, object],
) -> tuple[str, ...]:
    """Return canonical metric-compatibility exporter keys applicable to a target.

    Proxmox host targets (``proxmox-nodes.json`` / ``guest_type=pve_node``) depend
    on both their target exporter label (typically ``node_exporter``) and the
    host's ``pve-exporter`` compatibility result keyed by ``host_id``.
    """
    exp_label = str(labels.get("exporter", ""))
    compat_key = _normalize_exporter_for_compatibility(exp_label)
    guest_type = str(labels.get("guest_type", "")).strip().lower()

    keys: list[str] = []
    if compat_key is not None:
        keys.append(compat_key)
    if (guest_type == "pve_node" or filename == "proxmox-nodes.json") and "pve-exporter" not in keys:
        keys.append("pve-exporter")
    return tuple(keys)


def _normalize_exporter_for_compatibility(exporter_label: str) -> str | None:
    val = exporter_label.strip().lower()
    if val in ("node_exporter", "linux_node_exporter"):
        return "node_exporter"
    if val == "windows_exporter":
        return "windows_exporter"
    if val in ("pve-exporter", "pve_exporter"):
        return "pve-exporter"
    return None


def _check_unexpected_nodes(
    hosts: Iterable[ProxmoxHostConfig],
    discoveries: Mapping[str, HostDiscoveryResult],
) -> list[ReadinessFinding]:
    """Conservatively flag any unexpected extra node reported by discovery."""
    findings: list[ReadinessFinding] = []
    for host in hosts:
        hid = (host.host_id or "").strip().lower()
        disc = discoveries.get(host.host_id) or discoveries.get(hid)
        if disc is None or not disc.reachable:
            continue
        expected = (host.node_name or "").strip().lower()
        discovered = sorted({n.node_name.strip() for n in disc.nodes if n.node_name.strip()})
        extras = [n for n in discovered if n.lower() != expected]
        if extras and expected in {n.lower() for n in discovered}:
            findings.append(
                ReadinessFinding(
                    host_id=hid or host.host_id,
                    check="staging.discovery.unexpected_nodes",
                    status="WARN",
                    message=f"Unexpected additional node(s) in discovery fixture: {extras}.",
                    remediation="Confirm standalone topology before approving targets for this host.",
                )
            )
    return findings


def run_staging_readiness_workflow(
    config: PlatformConfig,
    discoveries: Iterable[HostDiscoveryResult],
    *,
    metric_fixtures: Mapping[tuple[str, str], str] | None = None,
    profile_config: ProfileConfig | None = None,
    exporter_versions: Mapping[str, str] | None = None,
) -> StagingReadinessSummary:
    """Run the offline staging-only readiness, compatibility, and target workflow."""
    forbidden_ips = _load_forbidden_production_ips()
    discovery_list = list(discoveries)
    discovery_map: dict[str, HostDiscoveryResult] = {}
    for d in discovery_list:
        discovery_map[d.pve_host_id] = d
        discovery_map[d.pve_host_id.strip().lower()] = d

    # 1. Offline host readiness (including discovery alignment checks)
    host_reports = validate_hosts_readiness(
        config.proxmox_hosts,
        mode="offline",
        discoveries=discovery_map,
    )
    host_ready_map = {r.host_id: r.ready for r in host_reports}
    configured_host_ids = {h.host_id.strip().lower() for h in config.proxmox_hosts if h.host_id.strip()}

    findings: list[ReadinessFinding] = _check_unexpected_nodes(config.proxmox_hosts, discovery_map)
    unexpected_node_hosts = {
        f.host_id for f in findings if f.check == "staging.discovery.unexpected_nodes"
    }

    # 2. Offline exporter metric compatibility checks against synthetic fixtures
    metric_reports_list: list[MetricCompatibilityReport] = []
    metric_compat_map: dict[tuple[str, str], bool] = {}
    versions = exporter_versions or {}
    for (host_id, exporter_name), exposition_text in sorted((metric_fixtures or {}).items()):
        hid_norm = host_id.strip().lower()
        exp_norm = _normalize_exporter_for_compatibility(exporter_name) or exporter_name.strip().lower()
        rep = validate_exporter_metrics(
            exp_norm,
            exposition_text,
            version=versions.get(exp_norm),
            expected_host_id=hid_norm if exp_norm == "pve-exporter" else None,
        )
        metric_reports_list.append(rep)
        metric_compat_map[(hid_norm, exp_norm)] = rep.compatible
        if not rep.compatible:
            findings.append(
                ReadinessFinding(
                    host_id=hid_norm,
                    check=f"staging.metrics.{exp_norm}",
                    status="FAIL",
                    message=f"Metric compatibility failed for exporter {exp_norm!r}.",
                    remediation="Resolve missing/invalid metrics or labels before approving targets.",
                )
            )

    # 3. Generate deterministic targets using existing target_generator
    gen_result: TargetGenerationResult = generate_targets(discovery_list, profile_config=profile_config)
    files_map = gen_result.files_map()

    generated_pairs: list[tuple[str, tuple[dict[str, object], ...]]] = []
    approved_pairs: list[tuple[str, tuple[dict[str, object], ...]]] = []
    rejected: list[RejectedTarget] = []
    seen_targets: set[str] = set()
    staging_safe = True

    for filename in sorted(files_map.keys()):
        raw_entries = files_map[filename]
        generated_pairs.append((filename, tuple(raw_entries)))

        # Validate file_sd schema without mutating or discarding silently
        try:
            validate_file_sd_payload(raw_entries, filename)
        except TargetSyncError as exc:
            staging_safe = False
            findings.append(
                ReadinessFinding(
                    host_id="<all>",
                    check=f"staging.file_sd.{filename}",
                    status="FAIL",
                    message=f"Generated target file failed schema validation: {exc}",
                    remediation="Fix target generation or duplicate endpoint inputs.",
                )
            )

        approved_entries: list[dict[str, object]] = []
        for entry in raw_entries:
            targets_val = entry.get("targets", [])
            labels_val = entry.get("labels", {})
            target_str = str(targets_val[0]) if isinstance(targets_val, list) and targets_val else "<missing>"
            labels = labels_val if isinstance(labels_val, dict) else {}
            host_id = str(labels.get("host_id", "")).strip().lower()
            reasons: list[str] = []

            # Required labels
            missing_labels = [lbl for lbl in _REQUIRED_TARGET_LABELS if not str(labels.get(lbl, "")).strip()]
            if missing_labels:
                reasons.append(f"missing required label(s): {missing_labels}")

            # Host identity must match configured host and pass readiness
            if host_id and host_id not in configured_host_ids:
                reasons.append(f"unknown host_id {host_id!r} not in configuration")
            elif not host_ready_map.get(host_id, False):
                reasons.append(f"host {host_id!r} is disabled or failed offline readiness")

            # Conservative handling for unexpected discovery nodes
            if host_id in unexpected_node_hosts:
                reasons.append(f"host {host_id!r} has unexpected additional discovery node(s)")

            # Duplicate endpoint across all files
            if target_str in seen_targets:
                reasons.append(f"duplicate target endpoint {target_str!r}")
            else:
                seen_targets.add(target_str)

            # Staging safety check against authoritative production IP list (exact IP match, fail-closed)
            bad_ips, endpoint_error = _check_forbidden_ip(target_str, forbidden_ips)
            if endpoint_error is not None:
                staging_safe = False
                reasons.append(f"malformed or ambiguous target endpoint: {endpoint_error}")
                findings.append(
                    ReadinessFinding(
                        host_id=host_id or "<unknown>",
                        check="staging.safety.endpoint_invalid",
                        status="FAIL",
                        message=f"Target {target_str!r} is malformed or ambiguous ({endpoint_error}).",
                        remediation="Use a valid RFC 5737 host:port endpoint in staging fixtures.",
                    )
                )
            elif bad_ips:
                staging_safe = False
                reasons.append(f"contains forbidden production IP(s): {bad_ips}")
                findings.append(
                    ReadinessFinding(
                        host_id=host_id or "<unknown>",
                        check="staging.safety.production_ip",
                        status="FAIL",
                        message=f"Target {target_str!r} references forbidden production IP(s).",
                        remediation="Use RFC 5737 documentation IPs in staging fixtures only.",
                    )
                )

            # Metric compatibility gate matched by canonical host_id and applicable exporter(s)
            for compat_key in _required_compatibility_exporters_for_target(filename, labels):
                if (host_id, compat_key) in metric_compat_map and not metric_compat_map[(host_id, compat_key)]:
                    reasons.append(f"metric compatibility failed for exporter {compat_key!r}")

            if reasons:
                rejected.append(
                    RejectedTarget(
                        filename=filename,
                        target=target_str,
                        host_id=host_id or "<missing>",
                        reasons=tuple(sorted(reasons)),
                    )
                )
            else:
                approved_entries.append(entry)

        approved_pairs.append((filename, tuple(approved_entries)))

    rejected.sort(key=lambda r: (r.filename, r.host_id, r.target))
    findings.sort(key=lambda f: (f.host_id, f.check, f.status, f.message))

    unresolved = tuple(
        sorted(
            (
                {"host_id": s.host_id, "guest_id": s.guest_id, "reason": s.reason, "category": s.category}
                for s in gen_result.unresolved
            ),
            key=lambda x: (str(x["host_id"]), str(x["guest_id"] or "")),
        )
    )
    disabled = tuple(
        sorted(
            (
                {"host_id": s.host_id, "guest_id": s.guest_id, "reason": s.reason, "category": s.category}
                for s in gen_result.disabled
            ),
            key=lambda x: (str(x["host_id"]), str(x["guest_id"] or "")),
        )
    )
    invalid = tuple(
        sorted(
            (
                {"host_id": s.host_id, "guest_id": s.guest_id, "reason": s.reason, "category": s.category}
                for s in gen_result.invalid
            ),
            key=lambda x: (str(x["host_id"]), str(x["guest_id"] or "")),
        )
    )

    has_fail_finding = any(f.status == "FAIL" for f in findings)
    all_approved = (
        staging_safe
        and not rejected
        and not invalid
        and not has_fail_finding
        and all(r.ready for r in host_reports)
    )

    return StagingReadinessSummary(
        host_reports=host_reports,
        metric_reports=tuple(metric_reports_list),
        generated_targets=tuple(generated_pairs),
        approved_targets=tuple(approved_pairs),
        rejected_targets=tuple(rejected),
        findings=tuple(findings),
        unresolved=unresolved,
        disabled=disabled,
        invalid=invalid,
        staging_safe=staging_safe,
        all_approved=all_approved,
    )


def run_staging_readiness_from_config(
    config_path: Path | str,
    discoveries: Iterable[HostDiscoveryResult],
    *,
    metric_fixtures: Mapping[tuple[str, str], str] | None = None,
    profile_config: ProfileConfig | None = None,
    exporter_versions: Mapping[str, str] | None = None,
    environ: Mapping[str, str] | None = None,
) -> StagingReadinessSummary:
    """Load config offline (never requiring secrets) and execute staging workflow."""
    cfg = load_config(config_path, environ=environ, require_secrets=False)
    return run_staging_readiness_workflow(
        cfg,
        discoveries,
        metric_fixtures=metric_fixtures,
        profile_config=profile_config,
        exporter_versions=exporter_versions,
    )
