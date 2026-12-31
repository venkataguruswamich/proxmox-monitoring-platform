"""Unified offline readiness workflow orchestrating Stage 1A–1D modules.

Safety guarantees:
- Strictly offline: zero network calls, zero Proxmox API requests, zero shell commands.
- Zero writes to production Prometheus, Grafana, or target directories.
- Reuses Stage 1 modules (``config``, ``readiness``, ``metric_compatibility``,
  ``staging_readiness``) without duplicating validation logic.
- Never treats missing metric fixtures or skipped staging validation as PASS.
- Deterministic, secret-free JSON and human-readable text rendering.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Mapping, Sequence

from .config import ConfigError, load_config
from .fs_utils import ensure_not_symlink
from .metric_compatibility import MetricCompatibilityReport, validate_exporter_metrics
from .models import (
    DiscoveredGuest,
    DiscoveredNode,
    DiscoveredStorage,
    HostDiscoveryResult,
    PlatformConfig,
)
from .readiness import validate_hosts_readiness
from .readiness_models import HostReadinessReport, ReadinessFinding, ReadinessStatus
from .staging_readiness import StagingReadinessSummary, run_staging_readiness_workflow

SUPPORTED_MODES = ("offline",)


class UnifiedReadinessError(ValueError):
    """Raised when unified readiness inputs or fixture files are invalid."""


@dataclass(frozen=True)
class UnifiedReadinessReport:
    """Consolidated, deterministic, secret-free Stage 2 readiness report."""

    mode: str
    config_path: str
    overall_status: ReadinessStatus
    passed: bool
    strict: bool
    metrics_status: str  # "PASS" | "FAIL" | "NOT_PROVIDED"
    staging_status: str  # "PASS" | "INCOMPLETE" | "FAIL" | "SKIPPED"
    host_reports: tuple[HostReadinessReport, ...]
    metric_reports: tuple[MetricCompatibilityReport, ...]
    staging_summary: StagingReadinessSummary | None
    findings: tuple[ReadinessFinding, ...]

    @property
    def fail_count(self) -> int:
        return sum(1 for f in self.findings if f.status == "FAIL")

    @property
    def warn_count(self) -> int:
        return sum(1 for f in self.findings if f.status == "WARN")

    @property
    def pass_count(self) -> int:
        return sum(1 for f in self.findings if f.status == "PASS")

    def to_dict(self) -> dict[str, object]:
        return {
            "mode": self.mode,
            "config_path": self.config_path,
            "overall_status": self.overall_status,
            "passed": self.passed,
            "strict": self.strict,
            "metrics_status": self.metrics_status,
            "staging_status": self.staging_status,
            "summary": {
                "hosts_total": len(self.host_reports),
                "hosts_ready": sum(1 for r in self.host_reports if r.ready),
                "hosts_failed": sum(1 for r in self.host_reports if r.fail_count > 0),
                "metric_checks_total": len(self.metric_reports),
                "metric_checks_failed": sum(1 for m in self.metric_reports if not m.compatible),
                "findings_pass": self.pass_count,
                "findings_warn": self.warn_count,
                "findings_fail": self.fail_count,
            },
            "host_reports": [r.to_dict() for r in self.host_reports],
            "metric_reports": [m.to_dict() for m in self.metric_reports],
            "staging_summary": self.staging_summary.to_dict() if self.staging_summary is not None else None,
            "findings": [f.to_dict() for f in self.findings],
        }


def parse_metric_fixture_spec(spec: str) -> tuple[str, str, Path]:
    """Parse a CLI fixture argument of the form ``HOST_ID:EXPORTER=PATH``."""
    if "=" not in spec:
        raise UnifiedReadinessError(
            f"Invalid --metric-fixture {spec!r}: expected HOST_ID:EXPORTER=PATH"
        )
    lhs, raw_path = spec.split("=", 1)
    if ":" not in lhs:
        raise UnifiedReadinessError(
            f"Invalid --metric-fixture {spec!r}: expected HOST_ID:EXPORTER=PATH"
        )
    host_id, exporter = lhs.split(":", 1)
    host_id = host_id.strip().lower()
    exporter = exporter.strip().lower()
    path_str = raw_path.strip()
    if not host_id or not exporter or not path_str:
        raise UnifiedReadinessError(
            f"Invalid --metric-fixture {spec!r}: host_id, exporter, and path must be non-empty"
        )
    fixture_path = ensure_not_symlink(path_str)
    if not fixture_path.is_file():
        raise UnifiedReadinessError(f"Metric fixture file not found: {fixture_path}")
    return host_id, exporter, fixture_path


def parse_exporter_version_spec(spec: str) -> tuple[str, str]:
    """Parse a CLI exporter version argument of the form ``EXPORTER=VERSION``."""
    if "=" not in spec:
        raise UnifiedReadinessError(
            f"Invalid --exporter-version {spec!r}: expected EXPORTER=VERSION"
        )
    exporter, version = spec.split("=", 1)
    exporter = exporter.strip().lower()
    version = version.strip()
    if not exporter or not version:
        raise UnifiedReadinessError(
            f"Invalid --exporter-version {spec!r}: exporter and version must be non-empty"
        )
    return exporter, version


def load_discovery_fixtures_json(path: Path | str) -> tuple[HostDiscoveryResult, ...]:
    """Load local mocked ``HostDiscoveryResult`` fixtures safely from JSON."""
    fp = ensure_not_symlink(path)
    if not fp.is_file():
        raise UnifiedReadinessError(f"Discovery fixture JSON not found: {fp}")
    try:
        raw = json.loads(fp.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise UnifiedReadinessError(f"Invalid discovery fixture JSON {fp}: {exc}") from exc

    if isinstance(raw, dict) and isinstance(raw.get("hosts"), list):
        items = raw["hosts"]
    elif isinstance(raw, list):
        items = raw
    else:
        raise UnifiedReadinessError(
            f"Invalid discovery fixture schema in {fp}: expected list or object with 'hosts' list"
        )

    results: list[HostDiscoveryResult] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            raise UnifiedReadinessError(f"Discovery fixture entry [{idx}] must be an object")
        host_id = str(item.get("pve_host_id") or item.get("host_id") or "").strip()
        address = str(item.get("address") or "").strip()
        if not host_id or not address:
            raise UnifiedReadinessError(
                f"Discovery fixture entry [{idx}] requires non-empty 'pve_host_id'/'host_id' and 'address'"
            )
        hostname = str(item.get("hostname") or host_id).strip()
        pve_version = str(item["pve_version"]).strip() if item.get("pve_version") is not None else None
        reachable = bool(item.get("reachable", True))

        nodes_raw = item.get("nodes", [])
        if not isinstance(nodes_raw, list):
            raise UnifiedReadinessError(f"Discovery fixture entry [{idx}].nodes must be a list")
        nodes: list[DiscoveredNode] = []
        for n in nodes_raw:
            if not isinstance(n, dict) or not str(n.get("node_name", "")).strip():
                raise UnifiedReadinessError(f"Discovery fixture entry [{idx}] contains invalid node record")
            nodes.append(
                DiscoveredNode(
                    pve_host_id=host_id,
                    pve_host=address,
                    node_name=str(n["node_name"]).strip(),
                    status=str(n.get("status", "online")).strip().lower(),
                )
            )

        guests_raw = item.get("guests", [])
        if not isinstance(guests_raw, list):
            raise UnifiedReadinessError(f"Discovery fixture entry [{idx}].guests must be a list")
        guests: list[DiscoveredGuest] = []
        for g in guests_raw:
            if not isinstance(g, dict):
                raise UnifiedReadinessError(f"Discovery fixture entry [{idx}] contains invalid guest record")
            vmid = g.get("vmid")
            if isinstance(vmid, bool) or not isinstance(vmid, int) or vmid <= 0:
                raise UnifiedReadinessError(f"Discovery fixture entry [{idx}] guest missing valid integer vmid")
            guests.append(
                DiscoveredGuest(
                    pve_host_id=str(g.get("pve_host_id") or host_id).strip(),
                    pve_host=str(g.get("pve_host") or address).strip(),
                    node_name=str(g.get("node_name") or (nodes[0].node_name if nodes else hostname)).strip(),
                    vmid=vmid,
                    name=str(g.get("name") or f"vm-{vmid}").strip(),
                    guest_type=str(g.get("guest_type") or "qemu").strip().lower(),  # type: ignore[arg-type]
                    status=str(g.get("status") or "unknown").strip().lower(),  # type: ignore[arg-type]
                    os_family=str(g.get("os_family") or "other").strip().lower(),  # type: ignore[arg-type]
                    guest_ip=str(g["guest_ip"]).strip() if g.get("guest_ip") else None,
                    ip_resolution_status=str(g.get("ip_resolution_status") or ("resolved" if g.get("guest_ip") else "unresolved")),
                    ip_resolution_reason=str(g["ip_resolution_reason"]) if g.get("ip_resolution_reason") else None,
                )
            )

        storages_raw = item.get("storages", [])
        if not isinstance(storages_raw, list):
            raise UnifiedReadinessError(f"Discovery fixture entry [{idx}].storages must be a list")
        storages: list[DiscoveredStorage] = []
        for s in storages_raw:
            if not isinstance(s, dict):
                raise UnifiedReadinessError(f"Discovery fixture entry [{idx}] contains invalid storage record")
            storages.append(
                DiscoveredStorage(
                    pve_host_id=host_id,
                    node_name=str(s.get("node_name") or (nodes[0].node_name if nodes else hostname)).strip(),
                    storage=str(s.get("storage") or "").strip(),
                    storage_type=str(s.get("storage_type") or "").strip(),
                )
            )

        results.append(
            HostDiscoveryResult(
                pve_host_id=host_id,
                hostname=hostname,
                address=address,
                pve_version=pve_version,
                reachable=reachable,
                error=str(item["error"]) if item.get("error") else None,
                error_type=str(item["error_type"]) if item.get("error_type") else None,
                nodes=tuple(nodes),
                guests=tuple(guests),
                storages=tuple(storages),
            )
        )

    results.sort(key=lambda r: r.pve_host_id)
    return tuple(results)


_EXPORTER_ALIAS_MAP = {
    "linux_node_exporter": "node_exporter",
    "pve_exporter": "pve-exporter",
}


def run_unified_readiness(
    config_path: Path | str,
    *,
    mode: str = "offline",
    discovery_json: Path | str | None = None,
    metric_fixture_specs: Sequence[str] = (),
    exporter_version_specs: Sequence[str] = (),
    check_ca_bundle_exists: bool = False,
    strict: bool = False,
    environ: Mapping[str, str] | None = None,
    config: PlatformConfig | None = None,
) -> UnifiedReadinessReport:
    """Execute the unified offline readiness workflow across Stages 1A–1D."""
    norm_mode = (mode or "").strip().lower()
    if norm_mode not in SUPPORTED_MODES:
        raise UnifiedReadinessError(
            f"Unsupported mode {mode!r}: only 'offline' is allowed in Stage 2 (live probing is deferred)."
        )

    cfg = config if config is not None else load_config(config_path, environ=environ, require_secrets=False)

    # Parse optional local exporter versions and metric fixtures safely.
    exporter_versions: dict[str, str] = {}
    for spec in exporter_version_specs:
        exp, ver = parse_exporter_version_spec(spec)
        exp_norm = _EXPORTER_ALIAS_MAP.get(exp, exp)
        exporter_versions[exp_norm] = ver

    metric_fixtures: dict[tuple[str, str], str] = {}
    for spec in metric_fixture_specs:
        hid, exp, fp = parse_metric_fixture_spec(spec)
        exp_norm = _EXPORTER_ALIAS_MAP.get(exp, exp)
        key = (hid, exp_norm)
        if key in metric_fixtures:
            raise UnifiedReadinessError(
                f"Duplicate --metric-fixture for host_id={hid!r} and exporter={exp_norm!r}"
            )
        try:
            text = fp.read_text(encoding="utf-8")
        except OSError as exc:
            raise UnifiedReadinessError(f"Failed to read metric fixture {fp}: {exc}") from exc
        metric_fixtures[key] = text

    discoveries: tuple[HostDiscoveryResult, ...] | None = None
    discovery_map: dict[str, HostDiscoveryResult] | None = None
    if discovery_json is not None:
        discoveries = load_discovery_fixtures_json(discovery_json)
        discovery_map = {}
        for d in discoveries:
            discovery_map[d.pve_host_id] = d
            discovery_map[d.pve_host_id.strip().lower()] = d

    # 1. Offline host readiness (Stage 1A)
    host_reports = validate_hosts_readiness(
        cfg.proxmox_hosts,
        mode="offline",
        discoveries=discovery_map,
        check_ca_bundle_exists=check_ca_bundle_exists,
    )

    findings: list[ReadinessFinding] = []
    for hr in host_reports:
        findings.extend(hr.findings)

    # 2. Metric compatibility checks (Stage 1B) — missing fixtures are never treated as PASS.
    metric_reports: list[MetricCompatibilityReport] = []
    if not metric_fixtures:
        metrics_status = "NOT_PROVIDED"
        findings.append(
            ReadinessFinding(
                host_id="<all>",
                check="readiness.metrics.missing",
                status="WARN",
                message="No local metric fixture files were provided; exporter metric compatibility is NOT VERIFIED.",
                remediation="Supply synthetic or captured local exposition files via --metric-fixture HOST_ID:EXPORTER=PATH.",
            )
        )
    else:
        for (hid, exp), exposition in sorted(metric_fixtures.items()):
            rep = validate_exporter_metrics(
                exp,
                exposition,
                version=exporter_versions.get(exp),
                expected_host_id=hid if exp in ("pve-exporter", "pve_exporter") else None,
            )
            metric_reports.append(rep)
            if not rep.compatible:
                findings.append(
                    ReadinessFinding(
                        host_id=hid,
                        check=f"readiness.metrics.{rep.exporter}",
                        status="FAIL",
                        message=f"Metric compatibility failed for exporter {rep.exporter!r} ({rep.fail_count} failing metric check(s)).",
                        remediation="Resolve missing or invalid metrics/labels before approving targets.",
                    )
                )
        metrics_status = "FAIL" if any(not m.compatible for m in metric_reports) else "PASS"

    # 3. Staging target validation (Stage 1D) — skipped explicitly if no discovery JSON provided.
    staging_summary: StagingReadinessSummary | None = None
    if discoveries is None:
        staging_status = "SKIPPED"
        findings.append(
            ReadinessFinding(
                host_id="<all>",
                check="readiness.staging.skipped",
                status="WARN",
                message="No local discovery fixture JSON was provided; staging target validation was skipped.",
                remediation="Supply a local RFC 5737 discovery fixture via --discovery-json PATH.",
            )
        )
    else:
        staging_summary = run_staging_readiness_workflow(
            cfg,
            discoveries,
            metric_fixtures=metric_fixtures or None,
            exporter_versions=exporter_versions or None,
        )
        findings.extend(staging_summary.findings)
        if not staging_summary.staging_safe or not staging_summary.all_approved or metrics_status == "FAIL":
            staging_status = "FAIL"
        elif metrics_status == "NOT_PROVIDED":
            # Never report staging approval as complete when metric compatibility was not provided.
            staging_summary = replace(staging_summary, all_approved=False)
            staging_status = "INCOMPLETE"
            findings.append(
                ReadinessFinding(
                    host_id="<all>",
                    check="readiness.staging.incomplete",
                    status="WARN",
                    message="Staging target validation ran without metric fixtures; target approval is blocked (INCOMPLETE).",
                    remediation="Supply local metric fixtures via --metric-fixture HOST_ID:EXPORTER=PATH to complete approval.",
                )
            )
        else:
            staging_status = "PASS"

    # Deduplicate exact identical findings and sort deterministically.
    unique_findings = tuple(
        sorted(set(findings), key=lambda f: (f.host_id, f.check, f.status, f.message))
    )

    has_fail = (
        any(r.fail_count > 0 for r in host_reports)
        or metrics_status == "FAIL"
        or staging_status == "FAIL"
        or any(f.status == "FAIL" for f in unique_findings)
    )
    has_warn = any(f.status == "WARN" for f in unique_findings) or any(not r.ready for r in host_reports)

    if has_fail:
        overall_status: ReadinessStatus = "FAIL"
        passed = False
    elif has_warn:
        overall_status = "WARN"
        passed = not strict
    else:
        overall_status = "PASS"
        passed = True

    return UnifiedReadinessReport(
        mode=norm_mode,
        config_path=str(config_path),
        overall_status=overall_status,
        passed=passed,
        strict=strict,
        metrics_status=metrics_status,
        staging_status=staging_status,
        host_reports=host_reports,
        metric_reports=tuple(metric_reports),
        staging_summary=staging_summary,
        findings=unique_findings,
    )


def render_unified_readiness_text(report: UnifiedReadinessReport) -> str:
    """Render a concise, human-readable summary of the unified readiness report."""
    lines: list[str] = [
        f"Proxmox Unified Readiness Report (mode={report.mode})",
        f"Config: {report.config_path}",
        f"Overall Status: {report.overall_status} (passed={report.passed}, strict={report.strict})",
        f"Metrics Validation: {report.metrics_status}",
        f"Staging Validation: {report.staging_status}",
        f"Findings Summary: PASS={report.pass_count} WARN={report.warn_count} FAIL={report.fail_count}",
        "",
        "Hosts:",
    ]
    for hr in report.host_reports:
        lines.append(
            f"  - {hr.host_id} ({hr.address}): ready={hr.ready} "
            f"[PASS={hr.pass_count} WARN={hr.warn_count} FAIL={hr.fail_count}]"
        )

    if report.metric_reports:
        lines.append("")
        lines.append("Metric Compatibility:")
        for mr in report.metric_reports:
            lines.append(
                f"  - {mr.exporter} (version={mr.version or 'unspecified'}): "
                f"compatible={mr.compatible} [PASS={mr.pass_count} WARN={mr.warn_count} FAIL={mr.fail_count}]"
            )

    if report.staging_summary is not None:
        st = report.staging_summary
        approved_count = sum(len(v) for _, v in st.approved_targets)
        generated_count = sum(len(v) for _, v in st.generated_targets)
        lines.append("")
        lines.append(
            f"Staging Targets: safe={st.staging_safe} all_approved={st.all_approved} "
            f"generated={generated_count} approved={approved_count} rejected={len(st.rejected_targets)}"
        )

    non_pass = [f for f in report.findings if f.status != "PASS"]
    if non_pass:
        lines.append("")
        lines.append("Warnings / Failures:")
        for f in non_pass:
            lines.append(f"  [{f.status}] {f.host_id} {f.check}: {f.message}")

    return "\n".join(lines) + "\n"


def format_unified_readiness_json(report: UnifiedReadinessReport) -> str:
    """Render deterministic, secret-free JSON output."""
    return json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n"
