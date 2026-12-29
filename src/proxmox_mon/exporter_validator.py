"""Plan schema validation and mocked exporter health validation."""

from __future__ import annotations

from typing import Any

from .exporter_models import ExporterInstallPlan, ExporterValidationResult

_VALID_STATUSES = frozenset(
    {
        "install",
        "noop",
        "upgrade",
        "unsupported_os",
        "unsupported_arch",
        "config_conflict",
        "service_unhealthy",
        "validation_failed",
        "plan_only",
    }
)


def validate_exporter_plan_dict(doc: Any) -> list[str]:
    """Validate serialized ``ExporterInstallPlan`` JSON; return list of errors."""
    errors: list[str] = []
    if not isinstance(doc, dict):
        return ["Plan root must be a JSON object"]

    for field_name in ("target_id", "os_family", "architecture", "exporter", "desired_version", "status", "service_name", "service_user", "listen_address", "install_dir"):
        val = doc.get(field_name)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"Missing or empty string field {field_name!r}")

    port = doc.get("port")
    if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):
        errors.append(f"Invalid port: {port!r}")

    status = doc.get("status")
    if status not in _VALID_STATUSES:
        errors.append(f"Unknown plan status: {status!r}")

    if doc.get("os_family") == "linux" and str(doc.get("service_user", "")).strip().lower() in ("root", "0"):
        errors.append("Linux exporter plan must not run as root")

    return errors


def validate_mocked_exporter_health(
    plan: ExporterInstallPlan,
    *,
    service_state: str,
    http_status: int | None,
    metrics_body: str = "",
) -> ExporterValidationResult:
    """Validate exporter state strictly from mocked probe inputs (no network calls)."""
    errors: list[str] = []
    expected_active = "running" if plan.os_family == "windows" else "active"
    if service_state.strip().lower() != expected_active:
        errors.append(f"Expected service state {expected_active!r}, got {service_state!r}")

    if http_status != 200:
        errors.append(f"Expected HTTP 200 from exporter metrics endpoint, got {http_status!r}")

    metrics_present = bool(metrics_body and ("# HELP " in metrics_body or "# TYPE " in metrics_body))
    if not metrics_present:
        errors.append("Exporter response did not contain Prometheus metric headers (# HELP / # TYPE)")

    return ExporterValidationResult(
        target_id=plan.target_id,
        valid=len(errors) == 0,
        service_state=service_state,
        http_status=http_status,
        metrics_present=metrics_present,
        errors=tuple(errors),
    )
