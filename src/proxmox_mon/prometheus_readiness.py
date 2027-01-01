"""Offline Prometheus configuration and scrape-readiness validator.

Safety guarantees:
- Strictly offline: zero network calls, zero SSH, zero live scrapes.
- Zero writes to production Prometheus, Grafana, or target directories.
- Reuses ``fs_utils``, ``staging_readiness``, ``target_sync``,
  ``metric_compatibility``, and ``readiness_models`` without duplicating logic.
- Never echoes raw bearer tokens, passwords, or secret values in findings.
- Deterministic, secret-free JSON and human-readable text output.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import yaml

from .fs_utils import ensure_not_symlink
from .metric_compatibility import validate_exporter_metrics
from .readiness_models import ReadinessFinding, ReadinessStatus
from .staging_readiness import _check_forbidden_ip, _load_forbidden_production_ips
from .target_sync import TargetSyncError, validate_file_sd_payload

_KNOWN_JOBS = frozenset(
    {
        "prometheus",
        "grafana",
        "pve-exporter",
        "proxmox-pve",
        "proxmox-nodes",
        "proxmox-linux",
        "proxmox-windows",
    }
)
_SUPPORTED_EXPORTERS = frozenset({"node_exporter", "windows_exporter", "pve-exporter", "pve_exporter"})
_ENV_PLACEHOLDER_RE = re.compile(r"^\$\{[A-Z_][A-Z0-9_]*\}$")
_EXPORTER_ALIAS_MAP = {
    "linux_node_exporter": "node_exporter",
    "pve_exporter": "pve-exporter",
}


class PrometheusReadinessError(ValueError):
    """Raised when Prometheus readiness inputs or YAML files are invalid."""


@dataclass(frozen=True)
class PrometheusReadinessSummary:
    """Deterministic counts for a Prometheus readiness validation run."""

    jobs_total: int = 0
    duplicate_jobs: int = 0
    static_targets_total: int = 0
    duplicate_targets: int = 0
    malformed_targets: int = 0
    missing_label_targets: int = 0
    unsupported_exporters: int = 0
    tls_issues: int = 0
    metric_failures: int = 0
    forbidden_ip_hits: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "jobs_total": self.jobs_total,
            "duplicate_jobs": self.duplicate_jobs,
            "static_targets_total": self.static_targets_total,
            "duplicate_targets": self.duplicate_targets,
            "malformed_targets": self.malformed_targets,
            "missing_label_targets": self.missing_label_targets,
            "unsupported_exporters": self.unsupported_exporters,
            "tls_issues": self.tls_issues,
            "metric_failures": self.metric_failures,
            "forbidden_ip_hits": self.forbidden_ip_hits,
        }


@dataclass(frozen=True)
class PrometheusReadinessReport:
    """Consolidated, deterministic, secret-free Stage 6 readiness report."""

    config_path: str
    overall_status: ReadinessStatus
    passed: bool
    strict: bool
    metrics_status: str  # "PASS" | "FAIL" | "NOT_PROVIDED"
    targets_status: str  # "PASS" | "FAIL" | "NOT_PROVIDED"
    summary: PrometheusReadinessSummary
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
            "metrics_status": self.metrics_status,
            "targets_status": self.targets_status,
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
        raise PrometheusReadinessError(
            f"Invalid --metric-fixture {spec!r}: expected HOST_ID:EXPORTER=PATH"
        )
    lhs, raw_path = spec.split("=", 1)
    hid, exp = lhs.split(":", 1)
    hid = hid.strip().lower()
    exp = _EXPORTER_ALIAS_MAP.get(exp.strip().lower(), exp.strip().lower())
    fp = ensure_not_symlink(raw_path.strip())
    if not hid or not exp or not fp.is_file():
        raise PrometheusReadinessError(f"Metric fixture invalid or not found: {spec!r}")
    return hid, exp, fp


def run_prometheus_readiness(
    config_path: Path | str,
    *,
    targets_dir: Path | str | None = None,
    metric_fixture_specs: Sequence[str] = (),
    check_forbidden_ips: bool = True,
    strict: bool = False,
) -> PrometheusReadinessReport:
    """Validate a Prometheus YAML configuration strictly offline."""
    cfg_fp = ensure_not_symlink(config_path)
    if not cfg_fp.is_file():
        raise PrometheusReadinessError(f"Prometheus config not found: {cfg_fp}")
    try:
        raw = yaml.safe_load(cfg_fp.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise PrometheusReadinessError(f"Invalid Prometheus YAML {cfg_fp}: {exc}") from exc

    if not isinstance(raw, dict):
        raise PrometheusReadinessError(f"Prometheus config root must be a mapping in {cfg_fp}")

    scrape_configs = raw.get("scrape_configs")
    if not isinstance(scrape_configs, list) or not scrape_configs:
        raise PrometheusReadinessError(
            f"Prometheus config {cfg_fp} must define a non-empty 'scrape_configs' list"
        )

    forbidden_ips = _load_forbidden_production_ips() if check_forbidden_ips else ()
    findings: list[ReadinessFinding] = []
    seen_jobs: set[str] = set()
    seen_targets: set[tuple[str, str]] = set()

    jobs_total = 0
    duplicate_jobs = 0
    static_targets_total = 0
    duplicate_targets = 0
    malformed_targets = 0
    missing_label_targets = 0
    unsupported_exporters = 0
    tls_issues = 0
    forbidden_ip_hits = 0

    for idx, job in enumerate(scrape_configs):
        if not isinstance(job, dict):
            findings.append(
                ReadinessFinding(
                    host_id="<prometheus>",
                    check=f"prometheus.job[{idx}]",
                    status="FAIL",
                    message=f"scrape_configs[{idx}] must be a mapping.",
                    remediation="Define every scrape job as a YAML mapping.",
                )
            )
            continue

        job_name = str(job.get("job_name", "")).strip()
        if not job_name:
            findings.append(
                ReadinessFinding(
                    host_id="<prometheus>",
                    check=f"prometheus.job[{idx}].name",
                    status="FAIL",
                    message=f"scrape_configs[{idx}] is missing a non-empty 'job_name'.",
                    remediation="Assign a unique job_name to every scrape job.",
                )
            )
            continue

        jobs_total += 1
        if job_name in seen_jobs:
            duplicate_jobs += 1
            findings.append(
                ReadinessFinding(
                    host_id=job_name,
                    check="prometheus.job.duplicate",
                    status="FAIL",
                    message=f"Duplicate scrape job_name detected: {job_name!r}.",
                    remediation="Ensure every scrape job_name is unique.",
                )
            )
        seen_jobs.add(job_name)

        if job_name not in _KNOWN_JOBS:
            findings.append(
                ReadinessFinding(
                    host_id=job_name,
                    check="prometheus.job.unknown",
                    status="WARN",
                    message=f"Scrape job {job_name!r} is outside the standard monitoring job list.",
                    remediation=f"Confirm intentional custom job (standard: {sorted(_KNOWN_JOBS)}).",
                )
            )

        # TLS & authentication safety checks (never emit raw secret values)
        scheme = str(job.get("scheme", "http")).strip().lower()
        tls_cfg = job.get("tls_config")
        if isinstance(tls_cfg, dict):
            if tls_cfg.get("insecure_skip_verify") is True:
                tls_issues += 1
                findings.append(
                    ReadinessFinding(
                        host_id=job_name,
                        check="prometheus.tls.insecure",
                        status="FAIL",
                        message=f"Scrape job {job_name!r} sets tls_config.insecure_skip_verify=true.",
                        remediation="Configure a trusted ca_file and set insecure_skip_verify: false.",
                    )
                )
        elif scheme == "https":
            tls_issues += 1
            findings.append(
                ReadinessFinding(
                    host_id=job_name,
                    check="prometheus.tls.missing",
                    status="WARN",
                    message=f"HTTPS scrape job {job_name!r} does not define tls_config.",
                    remediation="Specify tls_config.ca_file explicitly for internal Proxmox CAs.",
                )
            )

        if "bearer_token" in job and job["bearer_token"]:
            val = str(job["bearer_token"]).strip()
            if not _ENV_PLACEHOLDER_RE.match(val):
                findings.append(
                    ReadinessFinding(
                        host_id=job_name,
                        check="prometheus.auth.inline_secret",
                        status="FAIL",
                        message=f"Scrape job {job_name!r} contains an inline bearer_token (redacted).",
                        remediation="Use bearer_token_file or an environment-variable placeholder.",
                    )
                )

        basic_auth = job.get("basic_auth")
        if isinstance(basic_auth, dict) and basic_auth.get("password"):
            pw = str(basic_auth["password"]).strip()
            if not _ENV_PLACEHOLDER_RE.match(pw):
                findings.append(
                    ReadinessFinding(
                        host_id=job_name,
                        check="prometheus.auth.inline_secret",
                        status="FAIL",
                        message=f"Scrape job {job_name!r} contains an inline basic_auth password (redacted).",
                        remediation="Use password_file or an environment-variable placeholder.",
                    )
                )

        # Validate static_configs targets & labels
        static_configs = job.get("static_configs", [])
        if static_configs and not isinstance(static_configs, list):
            findings.append(
                ReadinessFinding(
                    host_id=job_name,
                    check="prometheus.static_configs",
                    status="FAIL",
                    message=f"Scrape job {job_name!r} static_configs must be a list.",
                    remediation="Provide static_configs as a YAML list.",
                )
            )
            continue

        for sc in static_configs or []:
            if not isinstance(sc, dict):
                continue
            targets = sc.get("targets", [])
            labels = sc.get("labels", {})
            lbl_map = labels if isinstance(labels, dict) else {}

            if job_name.startswith("proxmox-"):
                if not str(lbl_map.get("host_id", "")).strip():
                    missing_label_targets += 1
                    findings.append(
                        ReadinessFinding(
                            host_id=job_name,
                            check="prometheus.labels.host_id",
                            status="FAIL",
                            message=f"Static target group in {job_name!r} is missing required label 'host_id'.",
                            remediation="Add canonical host_id label to every Proxmox target group.",
                        )
                    )
                exp_val = str(lbl_map.get("exporter", "")).strip().lower()
                if exp_val and exp_val not in _SUPPORTED_EXPORTERS:
                    unsupported_exporters += 1
                    findings.append(
                        ReadinessFinding(
                            host_id=job_name,
                            check="prometheus.exporter.unsupported",
                            status="FAIL",
                            message=f"Unsupported exporter assignment {exp_val!r} in job {job_name!r}.",
                            remediation=f"Use a supported exporter: {sorted(_SUPPORTED_EXPORTERS)}.",
                        )
                    )

            for raw_target in targets if isinstance(targets, list) else []:
                target_str = str(raw_target).strip()
                static_targets_total += 1
                bad_ips, err = _check_forbidden_ip(target_str, forbidden_ips) if forbidden_ips else _check_forbidden_ip(target_str, ())
                if err is not None:
                    malformed_targets += 1
                    findings.append(
                        ReadinessFinding(
                            host_id=job_name,
                            check="prometheus.target.malformed",
                            status="FAIL",
                            message=f"Malformed target endpoint {target_str!r} in job {job_name!r} ({err}).",
                            remediation="Use valid host:port or [ipv6]:port syntax.",
                        )
                    )
                elif bad_ips:
                    forbidden_ip_hits += 1
                    findings.append(
                        ReadinessFinding(
                            host_id=job_name,
                            check="prometheus.target.production_ip",
                            status="FAIL",
                            message=f"Target {target_str!r} in job {job_name!r} references forbidden production IP(s).",
                            remediation="Use RFC 5737 documentation IPs in offline validation configs.",
                        )
                    )

                dup_key = (job_name, target_str)
                if dup_key in seen_targets:
                    duplicate_targets += 1
                    findings.append(
                        ReadinessFinding(
                            host_id=job_name,
                            check="prometheus.target.duplicate",
                            status="FAIL",
                            message=f"Duplicate target {target_str!r} in job {job_name!r}.",
                            remediation="Remove duplicate target entries.",
                        )
                    )
                seen_targets.add(dup_key)

    # Optional file_sd targets directory validation
    if targets_dir is None:
        targets_status = "NOT_PROVIDED"
    else:
        tdir = ensure_not_symlink(targets_dir)
        if not tdir.is_dir():
            raise PrometheusReadinessError(f"Targets directory not found: {tdir}")
        t_failed = False
        for fp in sorted(tdir.glob("*.json")):
            safe_fp = ensure_not_symlink(fp)
            try:
                data = json.loads(safe_fp.read_text(encoding="utf-8"))
                validate_file_sd_payload(data, safe_fp.name)
            except (ValueError, TargetSyncError, OSError) as exc:
                t_failed = True
                findings.append(
                    ReadinessFinding(
                        host_id="<file_sd>",
                        check=f"prometheus.file_sd.{safe_fp.name}",
                        status="FAIL",
                        message=f"Invalid file_sd target file {safe_fp.name}: {exc}",
                        remediation="Fix file_sd JSON schema or duplicate targets.",
                    )
                )
        targets_status = "FAIL" if t_failed else "PASS"

    # Optional metric compatibility fixture validation (missing never PASS)
    metric_failures = 0
    if not metric_fixture_specs:
        metrics_status = "NOT_PROVIDED"
        findings.append(
            ReadinessFinding(
                host_id="<all>",
                check="prometheus.metrics.missing",
                status="WARN",
                message="No local metric fixtures provided; scrape metric compatibility is NOT VERIFIED.",
                remediation="Supply local exposition fixtures via --metric-fixture HOST_ID:EXPORTER=PATH.",
            )
        )
    else:
        seen_fixtures: set[tuple[str, str]] = set()
        for spec in metric_fixture_specs:
            hid, exp, fp = _parse_metric_fixture(spec)
            if (hid, exp) in seen_fixtures:
                raise PrometheusReadinessError(
                    f"Duplicate --metric-fixture for host_id={hid!r} and exporter={exp!r}"
                )
            seen_fixtures.add((hid, exp))
            text = fp.read_text(encoding="utf-8")
            rep = validate_exporter_metrics(
                exp,
                text,
                expected_host_id=hid if exp == "pve-exporter" else None,
            )
            if not rep.compatible:
                metric_failures += 1
                findings.append(
                    ReadinessFinding(
                        host_id=hid,
                        check=f"prometheus.metrics.{rep.exporter}",
                        status="FAIL",
                        message=f"Metric compatibility failed for {rep.exporter!r} ({rep.fail_count} failing check(s)).",
                        remediation="Resolve missing metrics, labels, or host_id mismatch.",
                    )
                )
        metrics_status = "FAIL" if metric_failures > 0 else "PASS"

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

    summary = PrometheusReadinessSummary(
        jobs_total=jobs_total,
        duplicate_jobs=duplicate_jobs,
        static_targets_total=static_targets_total,
        duplicate_targets=duplicate_targets,
        malformed_targets=malformed_targets,
        missing_label_targets=missing_label_targets,
        unsupported_exporters=unsupported_exporters,
        tls_issues=tls_issues,
        metric_failures=metric_failures,
        forbidden_ip_hits=forbidden_ip_hits,
    )

    return PrometheusReadinessReport(
        config_path=str(config_path),
        overall_status=overall_status,
        passed=passed,
        strict=strict,
        metrics_status=metrics_status,
        targets_status=targets_status,
        summary=summary,
        findings=unique_findings,
    )


def render_prometheus_readiness_text(report: PrometheusReadinessReport) -> str:
    """Render a concise, human-readable Prometheus readiness report."""
    s = report.summary
    lines = [
        "Proxmox Offline Prometheus Readiness Report",
        f"Config: {report.config_path}",
        f"Overall Status: {report.overall_status} (passed={report.passed}, strict={report.strict})",
        f"Targets Dir: {report.targets_status} | Metrics: {report.metrics_status}",
        f"Jobs: total={s.jobs_total} duplicates={s.duplicate_jobs}",
        f"Targets: static={s.static_targets_total} duplicates={s.duplicate_targets} malformed={s.malformed_targets} missing_labels={s.missing_label_targets} forbidden_ips={s.forbidden_ip_hits}",
        f"TLS Issues: {s.tls_issues} | Unsupported Exporters: {s.unsupported_exporters} | Metric Failures: {s.metric_failures}",
        f"Findings Summary: PASS={report.pass_count} WARN={report.warn_count} FAIL={report.fail_count}",
    ]
    non_pass = [f for f in report.findings if f.status != "PASS"]
    if non_pass:
        lines.append("")
        lines.append("Warnings / Failures:")
        for f in non_pass:
            lines.append(f"  [{f.status}] {f.host_id} {f.check}: {f.message}")
    return "\n".join(lines) + "\n"


def format_prometheus_readiness_json(report: PrometheusReadinessReport) -> str:
    """Render deterministic, secret-free JSON output."""
    return json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n"
