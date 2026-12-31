"""Controlled preparation and offline preflight for a one-host Proxmox API pilot.

Safety guarantees:
- Strictly offline preflight: performs ZERO network calls, ZERO sockets, ZERO SSH.
- Reuses ``readiness.validate_host_readiness`` and ``api_readiness.probe_proxmox_api_readiness``
  (never duplicates ProxmoxClient or creates another HTTP client).
- Strictly single-host pilot scope (exactly one explicitly selected host_id).
- No insecure TLS fallback or bypass flag (``tls_verify`` must be ``True``).
- Endpoint allowlist locked to the four documented read-only GET endpoints.
- Strict timeout (1.0..30.0s) and retry (0..3) bounds.
- Missing credentials, missing CA bundle, or missing authorization produce
  ``BLOCKED`` / ``FAIL``, never a false ``READY``.
- Secret-free, deterministic JSON and human-readable text output.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence

import requests

from .api_readiness import probe_proxmox_api_readiness
from .config import load_config
from .models import PlatformConfig, ProxmoxHostConfig
from .proxmox_client import DEFAULT_BACKOFF_SECONDS, DEFAULT_MAX_RETRIES, DEFAULT_TIMEOUT_SECONDS
from .readiness import validate_host_readiness
from .readiness_models import HostReadinessReport, ReadinessFinding
from .validators import validate_api_endpoint, validate_node_name

APPROVED_PILOT_ENDPOINTS: tuple[str, ...] = (
    "/version",
    "/nodes",
    "/nodes/{node}/status",
    "/nodes/{node}/storage",
)

MIN_TIMEOUT_SECONDS = 1.0
MAX_TIMEOUT_SECONDS = 30.0
MAX_PILOT_RETRIES = 3


class ApiPilotError(ValueError):
    """Raised when pilot preflight inputs or safety gates are invalid."""


@dataclass(frozen=True)
class ApiPilotPreflightReport:
    """Deterministic, secret-free preflight report for a single-host API pilot."""

    config_path: str
    target_host_ids: tuple[str, ...]
    mode: str
    operator_authorized: bool
    endpoints: tuple[str, ...]
    timeout_seconds: float
    max_retries: int
    overall_status: str  # "READY" | "BLOCKED" | "FAIL"
    live_execution_allowed: bool
    host_report: HostReadinessReport | None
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
            "target_host_ids": list(self.target_host_ids),
            "mode": self.mode,
            "operator_authorized": self.operator_authorized,
            "endpoints": list(self.endpoints),
            "timeout_seconds": self.timeout_seconds,
            "max_retries": self.max_retries,
            "overall_status": self.overall_status,
            "live_execution_allowed": self.live_execution_allowed,
            "summary": {
                "pass": self.pass_count,
                "warn": self.warn_count,
                "fail": self.fail_count,
            },
            "host_report": self.host_report.to_dict() if self.host_report is not None else None,
            "findings": [f.to_dict() for f in self.findings],
        }


def _validate_endpoint_allowlist(
    host_id: str,
    node_name: str,
    endpoints: Sequence[str],
) -> list[ReadinessFinding]:
    findings: list[ReadinessFinding] = []
    if not endpoints:
        findings.append(
            ReadinessFinding(
                host_id=host_id,
                check="pilot.endpoints",
                status="FAIL",
                message="Pilot endpoint allowlist must not be empty.",
                remediation="Use APPROVED_PILOT_ENDPOINTS only.",
            )
        )
        return findings

    approved_set = set(APPROVED_PILOT_ENDPOINTS)
    invalid = [ep for ep in endpoints if ep not in approved_set]
    if invalid:
        findings.append(
            ReadinessFinding(
                host_id=host_id,
                check="pilot.endpoints",
                status="FAIL",
                message=f"Endpoint(s) outside approved read-only pilot allowlist: {sorted(invalid)}.",
                remediation=f"Restrict endpoints strictly to {list(APPROVED_PILOT_ENDPOINTS)}.",
            )
        )
        return findings

    try:
        safe_node = validate_node_name(node_name)
    except ValueError as exc:
        findings.append(
            ReadinessFinding(
                host_id=host_id,
                check="pilot.endpoints",
                status="FAIL",
                message=f"Cannot render node endpoint allowlist: {exc}",
                remediation="Configure a valid Proxmox node_name before running the pilot.",
            )
        )
        return findings

    for template in endpoints:
        rendered = template.replace("{node}", safe_node)
        try:
            validate_api_endpoint(rendered)
        except ValueError as exc:
            findings.append(
                ReadinessFinding(
                    host_id=host_id,
                    check="pilot.endpoints",
                    status="FAIL",
                    message=f"Invalid endpoint path {rendered!r}: {exc}",
                    remediation="Ensure endpoint templates use only approved relative paths.",
                )
            )
            return findings

    findings.append(
        ReadinessFinding(
            host_id=host_id,
            check="pilot.endpoints",
            status="PASS",
            message=f"Endpoint allowlist verified ({len(endpoints)} read-only GET endpoint(s)).",
            remediation="",
        )
    )
    return findings


def run_api_pilot_preflight(
    config_path: Path | str,
    *,
    host_ids: Sequence[str] = (),
    mode: str = "offline",
    operator_authorized: bool = False,
    endpoints: Sequence[str] = APPROVED_PILOT_ENDPOINTS,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    max_retries: int = DEFAULT_MAX_RETRIES,
    check_ca_bundle_exists: bool = True,
    environ: Mapping[str, str] | None = None,
    config: PlatformConfig | None = None,
) -> ApiPilotPreflightReport:
    """Validate all safety gates for a future one-host read-only Proxmox API pilot.

    Performs ZERO network connections regardless of ``mode``.
    """
    norm_mode = (mode or "offline").strip().lower()
    norm_host_ids = tuple(h.strip().lower() for h in host_ids if h.strip())
    norm_endpoints = tuple(endpoints)
    findings: list[ReadinessFinding] = []
    blocked = False

    cfg = config if config is not None else load_config(config_path, environ=environ, require_secrets=False)

    # 1. Strict single-host scope gate
    scope_id = norm_host_ids[0] if len(norm_host_ids) == 1 else "<pilot>"
    selected_host: ProxmoxHostConfig | None = None
    if len(norm_host_ids) != 1:
        blocked = True
        findings.append(
            ReadinessFinding(
                host_id=scope_id,
                check="pilot.scope",
                status="FAIL",
                message=(
                    f"Pilot must target exactly one host_id; got {len(norm_host_ids)} "
                    f"({list(norm_host_ids)})."
                ),
                remediation="Specify exactly one approved host with --host-id <HOST_ID>.",
            )
        )
    else:
        matches = [h for h in cfg.proxmox_hosts if h.host_id.strip().lower() == scope_id]
        if not matches:
            blocked = True
            findings.append(
                ReadinessFinding(
                    host_id=scope_id,
                    check="pilot.scope",
                    status="FAIL",
                    message=f"Selected pilot host_id {scope_id!r} not found in configuration.",
                    remediation="Verify host_id in hosts.yaml before running pilot preflight.",
                )
            )
        elif not matches[0].enabled:
            blocked = True
            selected_host = matches[0]
            findings.append(
                ReadinessFinding(
                    host_id=scope_id,
                    check="pilot.scope",
                    status="FAIL",
                    message=f"Selected pilot host_id {scope_id!r} is disabled (enabled: false).",
                    remediation="Complete host verification and enable it only during an approved change window.",
                )
            )
        else:
            selected_host = matches[0]
            findings.append(
                ReadinessFinding(
                    host_id=scope_id,
                    check="pilot.scope",
                    status="PASS",
                    message=f"Single-host pilot scope verified for host_id {scope_id!r}.",
                    remediation="",
                )
            )

    # 2. Explicit operator authorization gate
    if not operator_authorized:
        blocked = True
        findings.append(
            ReadinessFinding(
                host_id=scope_id,
                check="pilot.authorization",
                status="WARN",
                message="Explicit operator authorization is NOT set; live pilot execution is BLOCKED.",
                remediation="Obtain change-window approval and pass explicit authorization only when running a live pilot.",
            )
        )
    else:
        findings.append(
            ReadinessFinding(
                host_id=scope_id,
                check="pilot.authorization",
                status="PASS",
                message="Explicit operator authorization flag is set.",
                remediation="",
            )
        )

    # 3. Mode gate
    if norm_mode not in ("offline", "live"):
        blocked = True
        findings.append(
            ReadinessFinding(
                host_id=scope_id,
                check="pilot.mode",
                status="FAIL",
                message=f"Unsupported pilot mode {mode!r}; expected 'offline' or 'live'.",
                remediation="Default to 'offline' for preflight checks.",
            )
        )
    elif norm_mode != "live":
        blocked = True
        findings.append(
            ReadinessFinding(
                host_id=scope_id,
                check="pilot.mode",
                status="WARN",
                message="Preflight is running in default 'offline' mode; live execution requires explicit mode='live'.",
                remediation="Keep offline mode for preflight; enable live mode only in a separately approved Stage 4B window.",
            )
        )
    else:
        findings.append(
            ReadinessFinding(
                host_id=scope_id,
                check="pilot.mode",
                status="PASS",
                message="Explicit live mode selected for gate evaluation (no network calls performed by preflight).",
                remediation="",
            )
        )

    # 4. Strict timeout and retry bounds
    if not (MIN_TIMEOUT_SECONDS <= timeout <= MAX_TIMEOUT_SECONDS):
        blocked = True
        findings.append(
            ReadinessFinding(
                host_id=scope_id,
                check="pilot.timeout",
                status="FAIL",
                message=(
                    f"Timeout {timeout}s outside allowed pilot bounds "
                    f"[{MIN_TIMEOUT_SECONDS}, {MAX_TIMEOUT_SECONDS}]."
                ),
                remediation=f"Set timeout between {MIN_TIMEOUT_SECONDS} and {MAX_TIMEOUT_SECONDS} seconds.",
            )
        )
    else:
        findings.append(
            ReadinessFinding(
                host_id=scope_id,
                check="pilot.timeout",
                status="PASS",
                message=f"Timeout {timeout}s is within strict pilot bounds.",
                remediation="",
            )
        )

    if max_retries < 0 or max_retries > MAX_PILOT_RETRIES:
        blocked = True
        findings.append(
            ReadinessFinding(
                host_id=scope_id,
                check="pilot.retries",
                status="FAIL",
                message=f"max_retries {max_retries} outside allowed pilot bounds [0, {MAX_PILOT_RETRIES}].",
                remediation=f"Set max_retries between 0 and {MAX_PILOT_RETRIES}.",
            )
        )
    else:
        findings.append(
            ReadinessFinding(
                host_id=scope_id,
                check="pilot.retries",
                status="PASS",
                message=f"max_retries={max_retries} is within strict pilot bounds.",
                remediation="",
            )
        )

    # 5. Selected host readiness, TLS, CA bundle, credentials, and endpoint allowlist
    host_report: HostReadinessReport | None = None
    if selected_host is not None:
        host_report = validate_host_readiness(
            selected_host,
            mode="live",
            check_ca_bundle_exists=check_ca_bundle_exists,
        )
        findings.extend(host_report.findings)

        # Strict pilot rule: NO insecure TLS fallback allowed even with tls_insecure_reason.
        if not selected_host.tls_verify:
            blocked = True
            findings.append(
                ReadinessFinding(
                    host_id=scope_id,
                    check="pilot.tls.strict",
                    status="FAIL",
                    message="Pilot requires tls_verify=true; insecure TLS fallback is forbidden.",
                    remediation="Install a trusted CA bundle and set tls_verify: true.",
                )
            )
        else:
            findings.append(
                ReadinessFinding(
                    host_id=scope_id,
                    check="pilot.tls.strict",
                    status="PASS",
                    message="Strict TLS verification is enforced (no insecure fallback).",
                    remediation="",
                )
            )

        # Endpoint allowlist check
        ep_findings = _validate_endpoint_allowlist(
            scope_id,
            selected_host.node_name,
            norm_endpoints,
        )
        findings.extend(ep_findings)
        if any(f.status == "FAIL" for f in ep_findings):
            blocked = True

    # 6. Always surface conservative least-privilege permission note
    findings.append(
        ReadinessFinding(
            host_id=scope_id,
            check="pilot.permissions.scope",
            status="WARN",
            message=(
                "HTTP 200 on the four readiness GET endpoints does NOT conclusively prove "
                "least-privilege Proxmox token permissions (Sys.Audit, Datastore.Audit, VM.Audit, VM.Monitor)."
            ),
            remediation="Have the Proxmox administrator manually verify monitoring@pve role privileges.",
        )
    )

    unique_findings = tuple(
        sorted(set(findings), key=lambda f: (f.host_id, f.check, f.status, f.message))
    )
    has_fail = any(f.status == "FAIL" for f in unique_findings)

    if has_fail:
        overall_status = "FAIL"
        live_execution_allowed = False
    elif blocked:
        overall_status = "BLOCKED"
        live_execution_allowed = False
    else:
        overall_status = "READY"
        live_execution_allowed = True

    return ApiPilotPreflightReport(
        config_path=str(config_path),
        target_host_ids=norm_host_ids,
        mode=norm_mode,
        operator_authorized=operator_authorized,
        endpoints=norm_endpoints,
        timeout_seconds=timeout,
        max_retries=max_retries,
        overall_status=overall_status,
        live_execution_allowed=live_execution_allowed,
        host_report=host_report,
        findings=unique_findings,
    )


def execute_authorized_pilot(
    config_path: Path | str,
    *,
    host_ids: Sequence[str],
    mode: str = "offline",
    operator_authorized: bool = False,
    endpoints: Sequence[str] = APPROVED_PILOT_ENDPOINTS,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
    check_ca_bundle_exists: bool = True,
    session: requests.Session | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    environ: Mapping[str, str] | None = None,
    config: PlatformConfig | None = None,
) -> HostReadinessReport:
    """Gate-checked pilot runner reusing ``api_readiness.probe_proxmox_api_readiness``.

    In Stage 4A, live network execution without an explicit mocked ``session``
    is blocked to guarantee zero accidental connections to production Proxmox hosts.
    """
    cfg = config if config is not None else load_config(config_path, environ=environ, require_secrets=False)
    preflight = run_api_pilot_preflight(
        config_path,
        host_ids=host_ids,
        mode=mode,
        operator_authorized=operator_authorized,
        endpoints=endpoints,
        timeout=timeout,
        max_retries=max_retries,
        check_ca_bundle_exists=check_ca_bundle_exists,
        config=cfg,
    )
    if not preflight.live_execution_allowed:
        raise ApiPilotError(
            f"Pilot execution blocked (status={preflight.overall_status}): "
            "all safety gates (single host, authorization, live mode, TLS, credentials, allowlist) must pass."
        )
    if set(endpoints) != set(APPROVED_PILOT_ENDPOINTS):
        raise ApiPilotError(
            "Stage 4A pilot runner requires the exact APPROVED_PILOT_ENDPOINTS set "
            "(subset probing is not supported by probe_proxmox_api_readiness)."
        )
    if session is None or isinstance(session, requests.Session):
        raise ApiPilotError(
            "Live network execution is disabled in Stage 4A (supply a mocked non-requests.Session object for testing only)."
        )

    target_id = preflight.target_host_ids[0]
    host = next(h for h in cfg.proxmox_hosts if h.host_id.strip().lower() == target_id)
    return probe_proxmox_api_readiness(
        host,
        timeout=timeout,
        max_retries=max_retries,
        backoff_seconds=backoff_seconds,
        session=session,
        sleep_fn=sleep_fn,
    )


def render_api_pilot_preflight_text(report: ApiPilotPreflightReport) -> str:
    """Render a concise, human-readable API pilot preflight report."""
    lines = [
        f"Proxmox API Pilot Preflight (mode={report.mode})",
        f"Config: {report.config_path}",
        f"Target Host(s): {', '.join(report.target_host_ids) if report.target_host_ids else '<none>'}",
        f"Operator Authorized: {report.operator_authorized}",
        f"Overall Status: {report.overall_status} (live_execution_allowed={report.live_execution_allowed})",
        f"Endpoints Allowlist: {', '.join(report.endpoints)}",
        f"Limits: timeout={report.timeout_seconds}s max_retries={report.max_retries}",
        f"Findings Summary: PASS={report.pass_count} WARN={report.warn_count} FAIL={report.fail_count}",
    ]
    non_pass = [f for f in report.findings if f.status != "PASS"]
    if non_pass:
        lines.append("")
        lines.append("Warnings / Blockers / Failures:")
        for f in non_pass:
            lines.append(f"  [{f.status}] {f.host_id} {f.check}: {f.message}")
    return "\n".join(lines) + "\n"


def format_api_pilot_preflight_json(report: ApiPilotPreflightReport) -> str:
    """Render deterministic, secret-free JSON output."""
    return json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n"
