"""Offline inventory audit orchestrating existing Stage 1/2 readiness models.

Safety guarantees:
- Strictly offline: zero network calls, zero Proxmox API requests, zero SSH.
- Zero writes to production Prometheus, Grafana, or target directories.
- Never inspects /opt/monitoring/automation/proxmox_monitor.py automatically.
- Reuses existing config, readiness, exporter registry, and staging safety
  modules without duplicating validation logic.
- Deterministic, secret-free JSON and human-readable text output.
"""

from __future__ import annotations

import importlib.util
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from .config import load_config
from .exporter_profiles import default_exporter_profiles
from .exporter_registry import ExporterRegistryError, load_exporter_registry
from .fs_utils import ensure_not_symlink
from .models import HostDiscoveryResult, PlatformConfig
from .readiness import validate_hosts_readiness
from .readiness_models import HostReadinessReport, ReadinessFinding, ReadinessStatus
from .unified_readiness import UnifiedReadinessError, load_discovery_fixtures_json

_CHECK_STAGING_SAFETY_PATH = (
    Path(__file__).resolve().parents[2] / "staging" / "scripts" / "check_staging_safety.py"
)

_EXPECTED_ALERT_FILES = (
    "prometheus/rules/linux-alerts.yml",
    "prometheus/rules/windows-alerts.yml",
    "prometheus/rules/proxmox-alerts.yml",
    "prometheus/rules/monitoring-alerts.yml",
)

_EXPECTED_DASHBOARD_FILES = (
    "grafana/dashboards/proxmox-infrastructure-overview.json",
    "grafana/dashboards/proxmox-node-overview.json",
    "grafana/dashboards/proxmox-linux-vms.json",
    "grafana/dashboards/proxmox-windows-vms.json",
    "grafana/dashboards/proxmox-prometheus-monitoring.json",
    "grafana/dashboards/proxmox-exporter-health.json",
)


class InventoryAuditError(ValueError):
    """Raised when inventory audit inputs or files are invalid."""


@dataclass(frozen=True)
class GuestInventorySummary:
    """Deterministic guest breakdown from an offline inventory JSON fixture."""

    qemu_total: int = 0
    qemu_linux: int = 0
    qemu_kali: int = 0
    qemu_windows: int = 0
    qemu_other: int = 0
    lxc_total: int = 0
    missing_os_count: int = 0
    missing_ip_qemu_count: int = 0
    unmapped_host_count: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "qemu_total": self.qemu_total,
            "qemu_linux": self.qemu_linux,
            "qemu_kali": self.qemu_kali,
            "qemu_windows": self.qemu_windows,
            "qemu_other": self.qemu_other,
            "lxc_total": self.lxc_total,
            "missing_os_count": self.missing_os_count,
            "missing_ip_qemu_count": self.missing_ip_qemu_count,
            "unmapped_host_count": self.unmapped_host_count,
        }


@dataclass(frozen=True)
class InventoryAuditReport:
    """Consolidated, deterministic, secret-free offline inventory audit report."""

    config_path: str
    overall_status: ReadinessStatus
    passed: bool
    strict: bool
    inventory_status: str  # "AUDITED" | "NOT_PROVIDED"
    exporter_registry_status: str  # "AUDITED" | "NOT_PROVIDED"
    staging_safety_status: str  # "PASS" | "FAIL" | "SKIPPED"
    host_reports: tuple[HostReadinessReport, ...]
    guest_summary: GuestInventorySummary | None
    exporters_count: int
    findings: tuple[ReadinessFinding, ...]

    @property
    def pass_count(self) -> int:
        return sum(1 for f in self.findings if f.status == "PASS")

    @property
    def warn_count(self) -> int:
        return sum(1 for f in self.findings if f.status == "WARN")

    @property
    def fail_count(self) -> int:
        return sum(1 for f in self.findings if f.status == "FAIL")

    def to_dict(self) -> dict[str, object]:
        return {
            "config_path": self.config_path,
            "overall_status": self.overall_status,
            "passed": self.passed,
            "strict": self.strict,
            "inventory_status": self.inventory_status,
            "exporter_registry_status": self.exporter_registry_status,
            "staging_safety_status": self.staging_safety_status,
            "summary": {
                "hosts_total": len(self.host_reports),
                "hosts_ready": sum(1 for r in self.host_reports if r.ready),
                "hosts_failed": sum(1 for r in self.host_reports if r.fail_count > 0),
                "exporters_count": self.exporters_count,
                "findings_pass": self.pass_count,
                "findings_warn": self.warn_count,
                "findings_fail": self.fail_count,
            },
            "host_reports": [r.to_dict() for r in self.host_reports],
            "guest_summary": self.guest_summary.to_dict() if self.guest_summary is not None else None,
            "findings": [f.to_dict() for f in self.findings],
        }


def _scan_staging_directory(staging_dir: Path | str) -> list[str]:
    """Reuse authoritative staging safety guard without duplicating IP lists."""
    checked_dir = ensure_not_symlink(staging_dir)
    if not checked_dir.exists():
        raise InventoryAuditError(f"Staging directory not found: {checked_dir}")
    if not checked_dir.is_dir():
        raise InventoryAuditError(f"Staging path is not a directory: {checked_dir}")
    spec = importlib.util.spec_from_file_location(
        "proxmox_mon_staging_safety_audit",
        _CHECK_STAGING_SAFETY_PATH,
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load staging safety module: {_CHECK_STAGING_SAFETY_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    scan_fn = getattr(mod, "scan_staging_dir", None)
    if not callable(scan_fn):
        raise RuntimeError("staging safety module missing scan_staging_dir()")
    return list(scan_fn(checked_dir))


def _audit_guests(
    discoveries: tuple[HostDiscoveryResult, ...],
    configured_host_ids: set[str],
) -> tuple[GuestInventorySummary, list[ReadinessFinding]]:
    qemu_total = 0
    qemu_linux = 0
    qemu_kali = 0
    qemu_windows = 0
    qemu_other = 0
    lxc_total = 0
    missing_os = 0
    missing_ip_qemu = 0
    unmapped_hosts = 0
    findings: list[ReadinessFinding] = []

    for disc in discoveries:
        disc_hid = disc.pve_host_id.strip().lower()
        if disc_hid not in configured_host_ids:
            unmapped_hosts += 1
            findings.append(
                ReadinessFinding(
                    host_id=disc_hid or "<missing>",
                    check="inventory.host.unmapped",
                    status="FAIL",
                    message=(
                        f"Inventory host {disc_hid!r} is not defined in hosts configuration."
                    ),
                    remediation="Align pve_host_id values between hosts.yaml and the inventory JSON.",
                )
            )

        for g in disc.guests:
            g_hid = (g.pve_host_id or disc.pve_host_id).strip().lower()
            if g.guest_type == "lxc":
                lxc_total += 1
                continue
            qemu_total += 1
            os_fam = (g.os_family or "other").strip().lower()
            if os_fam == "linux":
                qemu_linux += 1
            elif os_fam == "kali":
                qemu_kali += 1
            elif os_fam == "windows":
                qemu_windows += 1
            else:
                qemu_other += 1
                missing_os += 1
                findings.append(
                    ReadinessFinding(
                        host_id=g_hid,
                        check="inventory.guest.os_missing",
                        status="WARN",
                        message=f"QEMU guest vmid={g.vmid} ({g.name}) has unverified os_family={os_fam!r}.",
                        remediation="Confirm guest OS family before assigning an exporter profile.",
                    )
                )
            if not g.guest_ip:
                missing_ip_qemu += 1
                findings.append(
                    ReadinessFinding(
                        host_id=g_hid,
                        check="inventory.guest.ip_missing",
                        status="WARN",
                        message=f"QEMU guest vmid={g.vmid} ({g.name}) has no recorded guest_ip.",
                        remediation="Confirm QEMU Guest Agent or configure a static_ip override.",
                    )
                )

    return (
        GuestInventorySummary(
            qemu_total=qemu_total,
            qemu_linux=qemu_linux,
            qemu_kali=qemu_kali,
            qemu_windows=qemu_windows,
            qemu_other=qemu_other,
            lxc_total=lxc_total,
            missing_os_count=missing_os,
            missing_ip_qemu_count=missing_ip_qemu,
            unmapped_host_count=unmapped_hosts,
        ),
        findings,
    )


def _audit_exporter_registry(path: Path | str) -> tuple[int, list[ReadinessFinding]]:
    fp = ensure_not_symlink(path)
    if not fp.is_file():
        raise InventoryAuditError(f"Exporter registry file not found: {fp}")
    try:
        records = load_exporter_registry(fp)
    except (ExporterRegistryError, ValueError, OSError) as exc:
        raise InventoryAuditError(f"Failed to load exporter registry {fp}: {exc}") from exc

    pinned_by_exporter: dict[str, set[str]] = {}
    for prof in default_exporter_profiles().values():
        pinned_by_exporter.setdefault(prof.exporter, set()).add(prof.pinned_version)

    findings: list[ReadinessFinding] = []
    if not records:
        findings.append(
            ReadinessFinding(
                host_id="<all>",
                check="inventory.exporters.empty",
                status="WARN",
                message="Exporter registry contains zero managed exporter records.",
                remediation="Record verified managed exporters before production cutover.",
            )
        )

    for tid, rec in sorted(records.items()):
        allowed_versions = pinned_by_exporter.get(rec.exporter, set())
        if allowed_versions and rec.installed_version not in allowed_versions:
            findings.append(
                ReadinessFinding(
                    host_id=tid,
                    check="inventory.exporters.version",
                    status="WARN",
                    message=(
                        f"Exporter {rec.exporter!r} version {rec.installed_version!r} differs from "
                        f"pinned version(s) {sorted(allowed_versions)}."
                    ),
                    remediation="Verify compatibility against docs/metric-compatibility-matrix.md.",
                )
            )
    return len(records), findings


def _audit_monitoring_assets(repo_root: Path) -> list[ReadinessFinding]:
    findings: list[ReadinessFinding] = []
    for rel in (*_EXPECTED_ALERT_FILES, *_EXPECTED_DASHBOARD_FILES):
        asset = repo_root / rel
        if not asset.is_file():
            findings.append(
                ReadinessFinding(
                    host_id="<all>",
                    check="inventory.assets.missing",
                    status="FAIL",
                    message=f"Required monitoring asset missing: {rel}",
                    remediation="Restore the missing alert rule or dashboard definition.",
                )
            )
    return findings


def run_inventory_audit(
    config_path: Path | str,
    *,
    inventory_json: Path | str | None = None,
    exporters_registry: Path | str | None = None,
    staging_dir: Path | str | None = None,
    repo_root: Path | str | None = None,
    strict: bool = False,
    environ: Mapping[str, str] | None = None,
    config: PlatformConfig | None = None,
) -> InventoryAuditReport:
    """Execute a strictly offline inventory, exporter, and safety audit."""
    cfg = config if config is not None else load_config(config_path, environ=environ, require_secrets=False)
    configured_host_ids = {h.host_id.strip().lower() for h in cfg.proxmox_hosts if h.host_id.strip()}

    # 1. Host configuration audit (reuses Stage 1 offline readiness)
    host_reports = validate_hosts_readiness(cfg.proxmox_hosts, mode="offline")
    findings: list[ReadinessFinding] = []
    for hr in host_reports:
        findings.extend(hr.findings)

    # 2. Optional offline guest inventory JSON audit
    guest_summary: GuestInventorySummary | None = None
    if inventory_json is None:
        inventory_status = "NOT_PROVIDED"
        findings.append(
            ReadinessFinding(
                host_id="<all>",
                check="inventory.guests.missing",
                status="WARN",
                message="No local inventory JSON fixture was provided; guest inventory was not audited.",
                remediation="Supply a sanitized local inventory JSON via --inventory-json PATH.",
            )
        )
    else:
        inventory_status = "AUDITED"
        try:
            discoveries = load_discovery_fixtures_json(inventory_json)
        except UnifiedReadinessError as exc:
            raise InventoryAuditError(str(exc)) from exc
        guest_summary, guest_findings = _audit_guests(discoveries, configured_host_ids)
        findings.extend(guest_findings)

    # 3. Optional exporter registry audit
    exporters_count = 0
    if exporters_registry is None:
        exporter_registry_status = "NOT_PROVIDED"
        findings.append(
            ReadinessFinding(
                host_id="<all>",
                check="inventory.exporters.missing",
                status="WARN",
                message="No exporter registry JSON was provided; installed exporter coverage is NOT VERIFIED.",
                remediation="Supply a local exporter registry file via --exporters-registry PATH.",
            )
        )
    else:
        exporter_registry_status = "AUDITED"
        exporters_count, exp_findings = _audit_exporter_registry(exporters_registry)
        findings.extend(exp_findings)

    # 4. Optional staging safety directory scan (reuses check_staging_safety.py)
    if staging_dir is None:
        staging_safety_status = "SKIPPED"
    else:
        violations = _scan_staging_directory(staging_dir)
        if violations:
            staging_safety_status = "FAIL"
            for v in violations:
                findings.append(
                    ReadinessFinding(
                        host_id="<staging>",
                        check="inventory.staging.production_ip",
                        status="FAIL",
                        message=f"Staging safety violation: {v}",
                        remediation="Remove production IP references from staging configs.",
                    )
                )
        else:
            staging_safety_status = "PASS"
            findings.append(
                ReadinessFinding(
                    host_id="<staging>",
                    check="inventory.staging.production_ip",
                    status="PASS",
                    message=f"No forbidden production IPs detected under {staging_dir}.",
                    remediation="",
                )
            )

    # 5. Repository monitoring assets (alerts + core dashboards)
    if repo_root is not None:
        findings.extend(_audit_monitoring_assets(Path(repo_root)))

    # 6. Always surface legacy script external dependency transparently
    findings.append(
        ReadinessFinding(
            host_id="<all>",
            check="inventory.legacy.external_dependency",
            status="WARN",
            message=(
                "External legacy script '/opt/monitoring/automation/proxmox_monitor.py' is not "
                "accessible in this environment and requires operator-supplied review."
            ),
            remediation="Provide a sanitized copy for migration review before live cutover.",
        )
    )

    unique_findings = tuple(
        sorted(set(findings), key=lambda f: (f.host_id, f.check, f.status, f.message))
    )
    has_fail = (
        any(r.fail_count > 0 for r in host_reports)
        or staging_safety_status == "FAIL"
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

    return InventoryAuditReport(
        config_path=str(config_path),
        overall_status=overall_status,
        passed=passed,
        strict=strict,
        inventory_status=inventory_status,
        exporter_registry_status=exporter_registry_status,
        staging_safety_status=staging_safety_status,
        host_reports=host_reports,
        guest_summary=guest_summary,
        exporters_count=exporters_count,
        findings=unique_findings,
    )


def render_inventory_audit_text(report: InventoryAuditReport) -> str:
    """Render a concise, human-readable offline inventory audit report."""
    lines = [
        "Proxmox Offline Inventory Audit",
        f"Config: {report.config_path}",
        f"Overall Status: {report.overall_status} (passed={report.passed}, strict={report.strict})",
        f"Guest Inventory: {report.inventory_status}",
        f"Exporter Registry: {report.exporter_registry_status} (count={report.exporters_count})",
        f"Staging Safety: {report.staging_safety_status}",
        f"Findings Summary: PASS={report.pass_count} WARN={report.warn_count} FAIL={report.fail_count}",
        "",
        "Hosts:",
    ]
    for hr in report.host_reports:
        lines.append(
            f"  - {hr.host_id} ({hr.address}): ready={hr.ready} "
            f"[PASS={hr.pass_count} WARN={hr.warn_count} FAIL={hr.fail_count}]"
        )

    if report.guest_summary is not None:
        gs = report.guest_summary
        lines.append("")
        lines.append(
            f"Guests: qemu={gs.qemu_total} (linux={gs.qemu_linux}, kali={gs.qemu_kali}, "
            f"windows={gs.qemu_windows}, other={gs.qemu_other}) lxc={gs.lxc_total} "
            f"missing_os={gs.missing_os_count} missing_ip={gs.missing_ip_qemu_count} "
            f"unmapped_hosts={gs.unmapped_host_count}"
        )

    non_pass = [f for f in report.findings if f.status != "PASS"]
    if non_pass:
        lines.append("")
        lines.append("Warnings / Failures:")
        for f in non_pass:
            lines.append(f"  [{f.status}] {f.host_id} {f.check}: {f.message}")

    return "\n".join(lines) + "\n"


def format_inventory_audit_json(report: InventoryAuditReport) -> str:
    """Render deterministic, secret-free JSON output."""
    return json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n"
