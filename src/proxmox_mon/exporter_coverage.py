"""Offline exporter coverage and gap analysis report generator.

Safety guarantees:
- Strictly offline: zero network calls, zero SSH, zero exporter installation.
- Zero writes to production Prometheus, Grafana, or target directories.
- Reuses existing exporter profiles, registry, discovery loader, metric
  compatibility validator, and target generator without duplicating logic.
- Unknown or missing host/metric/version data remains explicitly unverified.
- Deterministic, secret-free JSON and human-readable text output.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

from .exporter_profiles import default_exporter_profiles
from .exporter_registry import ExporterRegistryError, load_exporter_registry
from .fs_utils import ensure_not_symlink
from .metric_compatibility import validate_exporter_metrics
from .models import HostDiscoveryResult
from .readiness_models import ReadinessFinding, ReadinessStatus
from .target_generator import generate_targets
from .unified_readiness import UnifiedReadinessError, load_discovery_fixtures_json

_REQUIRED_TARGET_LABELS = ("host_id", "guest_type", "os_family", "exporter", "environment")
_EXPORTER_ALIAS_MAP = {
    "linux_node_exporter": "node_exporter",
    "pve_exporter": "pve-exporter",
}


class ExporterCoverageError(ValueError):
    """Raised when exporter coverage inputs or files are invalid."""


@dataclass(frozen=True)
class ExporterCoverageSummary:
    """Deterministic host/guest/exporter coverage counts."""

    total_proxmox_hosts: int = 0
    total_qemu_guests: int = 0
    linux_guests: int = 0
    windows_guests: int = 0
    other_unverified_guests: int = 0
    lxc_containers: int = 0
    assigned_exporters: int = 0
    unassigned_targets: int = 0
    unsupported_versions: int = 0
    missing_metrics_failures: int = 0
    duplicate_targets: int = 0
    missing_label_targets: int = 0
    unverified_hosts: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "total_proxmox_hosts": self.total_proxmox_hosts,
            "total_qemu_guests": self.total_qemu_guests,
            "linux_guests": self.linux_guests,
            "windows_guests": self.windows_guests,
            "other_unverified_guests": self.other_unverified_guests,
            "lxc_containers": self.lxc_containers,
            "assigned_exporters": self.assigned_exporters,
            "unassigned_targets": self.unassigned_targets,
            "unsupported_versions": self.unsupported_versions,
            "missing_metrics_failures": self.missing_metrics_failures,
            "duplicate_targets": self.duplicate_targets,
            "missing_label_targets": self.missing_label_targets,
            "unverified_hosts": self.unverified_hosts,
        }


@dataclass(frozen=True)
class ExporterCoverageReport:
    """Consolidated, deterministic, secret-free offline exporter coverage report."""

    overall_status: ReadinessStatus
    passed: bool
    strict: bool
    inventory_status: str  # "AUDITED" | "NOT_PROVIDED"
    registry_status: str  # "AUDITED" | "NOT_PROVIDED"
    metrics_status: str  # "PASS" | "FAIL" | "NOT_PROVIDED"
    summary: ExporterCoverageSummary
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
            "overall_status": self.overall_status,
            "passed": self.passed,
            "strict": self.strict,
            "inventory_status": self.inventory_status,
            "registry_status": self.registry_status,
            "metrics_status": self.metrics_status,
            "summary": self.summary.to_dict(),
            "findings_summary": {
                "pass": self.pass_count,
                "warn": self.warn_count,
                "fail": self.fail_count,
            },
            "findings": [f.to_dict() for f in self.findings],
        }


def _parse_metric_fixture(spec: str) -> tuple[str, str, Path]:
    if "=" not in spec or ":" not in spec.split("=", 1)[0]:
        raise ExporterCoverageError(
            f"Invalid --metric-fixture {spec!r}: expected HOST_ID:EXPORTER=PATH"
        )
    lhs, raw_path = spec.split("=", 1)
    hid, exp = lhs.split(":", 1)
    hid = hid.strip().lower()
    exp = _EXPORTER_ALIAS_MAP.get(exp.strip().lower(), exp.strip().lower())
    fp = ensure_not_symlink(raw_path.strip())
    if not hid or not exp or not fp.is_file():
        raise ExporterCoverageError(f"Metric fixture invalid or not found: {spec!r}")
    return hid, exp, fp


def run_exporter_coverage_report(
    *,
    inventory_json: Path | str | None = None,
    exporters_registry: Path | str | None = None,
    metric_fixture_specs: Sequence[str] = (),
    exporter_versions: Mapping[str, str] | None = None,
    strict: bool = False,
) -> ExporterCoverageReport:
    """Compute an offline exporter coverage and gap analysis report."""
    findings: list[ReadinessFinding] = []
    pinned_by_exporter: dict[str, set[str]] = {}
    for prof in default_exporter_profiles().values():
        pinned_by_exporter.setdefault(prof.exporter, set()).add(prof.pinned_version)

    # 1. Registry coverage & version checks
    registry_records: dict[str, object] = {}
    unsupported_versions = 0
    if exporters_registry is None:
        registry_status = "NOT_PROVIDED"
        findings.append(
            ReadinessFinding(
                host_id="<all>",
                check="coverage.registry.missing",
                status="WARN",
                message="No exporter registry JSON provided; installed exporters remain NOT VERIFIED.",
                remediation="Supply a local exporter registry file via --exporters-registry PATH.",
            )
        )
    else:
        registry_status = "AUDITED"
        reg_path = ensure_not_symlink(exporters_registry)
        if not reg_path.is_file():
            raise ExporterCoverageError(f"Exporter registry not found: {reg_path}")
        try:
            registry_records = load_exporter_registry(reg_path)
        except (ExporterRegistryError, ValueError, OSError) as exc:
            raise ExporterCoverageError(f"Invalid exporter registry {reg_path}: {exc}") from exc

        for tid, rec in sorted(registry_records.items()):
            allowed = pinned_by_exporter.get(rec.exporter, set())  # type: ignore[attr-defined]
            inst_ver = rec.installed_version  # type: ignore[attr-defined]
            if not allowed or inst_ver not in allowed:
                unsupported_versions += 1
                findings.append(
                    ReadinessFinding(
                        host_id=tid,
                        check="coverage.exporter.version",
                        status="WARN",
                        message=(
                            f"Exporter {rec.exporter!r} version {inst_ver!r} is unsupported or "  # type: ignore[attr-defined]
                            f"differs from pinned version(s) {sorted(allowed)}."
                        ),
                        remediation="Verify compatibility against docs/metric-compatibility-matrix.md.",
                    )
                )

    # 2. Inventory & target mapping checks
    discoveries: tuple[HostDiscoveryResult, ...] = ()
    total_hosts = 0
    total_qemu = 0
    linux_guests = 0
    windows_guests = 0
    other_guests = 0
    lxc_total = 0
    unverified_hosts = 0
    duplicate_targets = 0
    missing_label_targets = 0
    unassigned_targets = 0

    if inventory_json is None:
        inventory_status = "NOT_PROVIDED"
        findings.append(
            ReadinessFinding(
                host_id="<all>",
                check="coverage.inventory.missing",
                status="WARN",
                message="No local inventory JSON provided; host and VM exporter coverage is NOT VERIFIED.",
                remediation="Supply a sanitized local inventory JSON via --inventory-json PATH.",
            )
        )
    else:
        inventory_status = "AUDITED"
        try:
            discoveries = load_discovery_fixtures_json(inventory_json)
        except UnifiedReadinessError as exc:
            raise ExporterCoverageError(str(exc)) from exc

        total_hosts = len(discoveries)
        for disc in discoveries:
            if not disc.reachable or not disc.pve_version or not disc.nodes:
                unverified_hosts += 1
                findings.append(
                    ReadinessFinding(
                        host_id=disc.pve_host_id,
                        check="coverage.host.unverified",
                        status="WARN",
                        message=f"Host {disc.pve_host_id!r} is unreachable or missing version/node metadata.",
                        remediation="Verify host identity and discovery data before assigning exporters.",
                    )
                )
            for g in disc.guests:
                if g.guest_type == "lxc":
                    lxc_total += 1
                    continue
                total_qemu += 1
                os_fam = (g.os_family or "other").strip().lower()
                if os_fam in ("linux", "kali"):
                    linux_guests += 1
                elif os_fam == "windows":
                    windows_guests += 1
                else:
                    other_guests += 1
                    findings.append(
                        ReadinessFinding(
                            host_id=g.pve_host_id,
                            check="coverage.guest.os_unverified",
                            status="WARN",
                            message=f"Guest vmid={g.vmid} ({g.name}) has unverified os_family={os_fam!r}.",
                            remediation="Confirm guest OS family before assigning an exporter.",
                        )
                    )

        gen = generate_targets(discoveries)
        for inv in gen.invalid:
            if "duplicate target endpoint" in inv.reason.lower():
                duplicate_targets += 1
                findings.append(
                    ReadinessFinding(
                        host_id=inv.host_id,
                        check="coverage.target.duplicate",
                        status="FAIL",
                        message=inv.reason,
                        remediation="Ensure every scrape endpoint is unique.",
                    )
                )
            else:
                findings.append(
                    ReadinessFinding(
                        host_id=inv.host_id,
                        check="coverage.target.invalid",
                        status="FAIL",
                        message=inv.reason,
                        remediation="Fix invalid target address or port.",
                    )
                )

        unassigned_targets = len(gen.unresolved)
        for unres in gen.unresolved:
            findings.append(
                ReadinessFinding(
                    host_id=unres.host_id,
                    check="coverage.target.unassigned",
                    status="WARN",
                    message=f"Candidate {unres.guest_id or 'node'} unassigned: {unres.reason}",
                    remediation="Resolve guest IP/OS or configure explicit override before deployment.",
                )
            )

        for fname, entries in sorted(gen.files_map().items()):
            for entry in entries:
                labels = entry.get("labels", {})
                lbl_map = labels if isinstance(labels, dict) else {}
                missing = [lbl for lbl in _REQUIRED_TARGET_LABELS if not str(lbl_map.get(lbl, "")).strip()]
                if missing:
                    missing_label_targets += 1
                    findings.append(
                        ReadinessFinding(
                            host_id=str(lbl_map.get("host_id", "<missing>")),
                            check=f"coverage.labels.{fname}",
                            status="FAIL",
                            message=f"Target missing required label(s): {missing}.",
                            remediation="Ensure all required monitoring labels are populated.",
                        )
                    )

    # 3. Metric compatibility checks (missing fixtures never treated as PASS)
    missing_metrics_failures = 0
    versions = exporter_versions or {}
    if not metric_fixture_specs:
        metrics_status = "NOT_PROVIDED"
        findings.append(
            ReadinessFinding(
                host_id="<all>",
                check="coverage.metrics.missing",
                status="WARN",
                message="No local metric fixtures provided; required exporter metrics are NOT VERIFIED.",
                remediation="Supply local exposition fixtures via --metric-fixture HOST_ID:EXPORTER=PATH.",
            )
        )
    else:
        seen_keys: set[tuple[str, str]] = set()
        for spec in metric_fixture_specs:
            hid, exp, fp = _parse_metric_fixture(spec)
            if (hid, exp) in seen_keys:
                raise ExporterCoverageError(
                    f"Duplicate --metric-fixture for host_id={hid!r} and exporter={exp!r}"
                )
            seen_keys.add((hid, exp))
            try:
                text = fp.read_text(encoding="utf-8")
            except OSError as exc:
                raise ExporterCoverageError(f"Failed to read metric fixture {fp}: {exc}") from exc
            rep = validate_exporter_metrics(
                exp,
                text,
                version=versions.get(exp),
                expected_host_id=hid if exp == "pve-exporter" else None,
            )
            if not rep.compatible:
                missing_metrics_failures += 1
                findings.append(
                    ReadinessFinding(
                        host_id=hid,
                        check=f"coverage.metrics.{rep.exporter}",
                        status="FAIL",
                        message=f"Metric compatibility failed for {rep.exporter!r} ({rep.fail_count} failing check(s)).",
                        remediation="Resolve missing required metrics, labels, or unsupported version.",
                    )
                )
        metrics_status = "FAIL" if missing_metrics_failures > 0 else "PASS"

    unique_findings = tuple(
        sorted(set(findings), key=lambda f: (f.host_id, f.check, f.status, f.message))
    )
    has_fail = any(f.status == "FAIL" for f in unique_findings)
    has_warn = any(f.status == "WARN" for f in unique_findings)

    if has_fail:
        overall_status: ReadinessStatus = "FAIL"
        passed = False
    elif has_warn:
        overall_status = "WARN"
        passed = not strict
    else:
        overall_status = "PASS"
        passed = True

    summary = ExporterCoverageSummary(
        total_proxmox_hosts=total_hosts,
        total_qemu_guests=total_qemu,
        linux_guests=linux_guests,
        windows_guests=windows_guests,
        other_unverified_guests=other_guests,
        lxc_containers=lxc_total,
        assigned_exporters=len(registry_records),
        unassigned_targets=unassigned_targets,
        unsupported_versions=unsupported_versions,
        missing_metrics_failures=missing_metrics_failures,
        duplicate_targets=duplicate_targets,
        missing_label_targets=missing_label_targets,
        unverified_hosts=unverified_hosts,
    )

    return ExporterCoverageReport(
        overall_status=overall_status,
        passed=passed,
        strict=strict,
        inventory_status=inventory_status,
        registry_status=registry_status,
        metrics_status=metrics_status,
        summary=summary,
        findings=unique_findings,
    )


def render_exporter_coverage_text(report: ExporterCoverageReport) -> str:
    """Render a concise, human-readable offline exporter coverage report."""
    s = report.summary
    lines = [
        "Proxmox Offline Exporter Coverage Report",
        f"Overall Status: {report.overall_status} (passed={report.passed}, strict={report.strict})",
        f"Inventory: {report.inventory_status} | Registry: {report.registry_status} | Metrics: {report.metrics_status}",
        f"Hosts: total={s.total_proxmox_hosts} unverified={s.unverified_hosts}",
        f"Guests: qemu={s.total_qemu_guests} (linux={s.linux_guests}, windows={s.windows_guests}, other={s.other_unverified_guests}) lxc={s.lxc_containers}",
        f"Exporters: assigned={s.assigned_exporters} unassigned_targets={s.unassigned_targets} unsupported_versions={s.unsupported_versions}",
        f"Defects: duplicate_targets={s.duplicate_targets} missing_labels={s.missing_label_targets} metric_failures={s.missing_metrics_failures}",
        f"Findings Summary: PASS={report.pass_count} WARN={report.warn_count} FAIL={report.fail_count}",
    ]
    non_pass = [f for f in report.findings if f.status != "PASS"]
    if non_pass:
        lines.append("")
        lines.append("Warnings / Failures:")
        for f in non_pass:
            lines.append(f"  [{f.status}] {f.host_id} {f.check}: {f.message}")
    return "\n".join(lines) + "\n"


def format_exporter_coverage_json(report: ExporterCoverageReport) -> str:
    """Render deterministic, secret-free JSON output."""
    return json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n"
