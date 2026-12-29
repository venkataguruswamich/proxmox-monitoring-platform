"""Data models for exporter installation planning, mock execution, validation, and rollback."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

PlanStatus = Literal[
    "install",
    "noop",
    "upgrade",
    "unsupported_os",
    "unsupported_arch",
    "config_conflict",
    "service_unhealthy",
    "validation_failed",
    "plan_only",
]


@dataclass(frozen=True)
class ExporterInstallProfile:
    name: str
    exporter: str
    os_family: str  # "linux" | "windows" | "proxmox"
    pinned_version: str
    supported_archs: tuple[str, ...]
    install_dir: str
    service_name: str
    service_user: str
    listen_address: str
    port: int
    collectors: tuple[str, ...] = ()
    metrics_path: str = "/metrics"
    notes: str = ""


@dataclass(frozen=True)
class ExporterTargetSpec:
    target_id: str
    os_family: str
    architecture: str
    profile_name: str
    installed_version: str | None = None
    service_healthy: bool | None = None
    has_custom_config: bool = False
    is_managed: bool = True
    listen_address_override: str | None = None
    port_override: int | None = None


@dataclass(frozen=True)
class ExporterInstallPlan:
    target_id: str
    os_family: str
    architecture: str
    exporter: str
    profile_name: str
    current_version: str | None
    desired_version: str
    status: PlanStatus
    service_name: str
    service_user: str
    listen_address: str
    port: int
    install_dir: str
    required_permissions: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    config_changes: tuple[str, ...] = ()
    validation_steps: tuple[str, ...] = ()
    rollback_steps: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    unresolved_requirements: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ExporterExecutionResult:
    target_id: str
    exporter: str
    dry_run: bool
    simulated: bool
    success: bool
    action_taken: str
    message: str
    resulting_version: str | None = None


@dataclass(frozen=True)
class ExporterValidationResult:
    target_id: str
    valid: bool
    service_state: str
    http_status: int | None = None
    metrics_present: bool = False
    errors: tuple[str, ...] = ()


@dataclass(frozen=True)
class ManagedExporterRecord:
    target_id: str
    exporter: str
    os_family: str
    architecture: str
    installed_version: str
    previous_version: str | None
    port: int
    service_name: str
    install_dir: str
    ownership_status: str = "managed"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ManagedExporterRecord":
        return cls(
            target_id=str(raw["target_id"]),
            exporter=str(raw["exporter"]),
            os_family=str(raw["os_family"]),
            architecture=str(raw["architecture"]),
            installed_version=str(raw["installed_version"]),
            previous_version=raw.get("previous_version"),
            port=int(raw["port"]),
            service_name=str(raw["service_name"]),
            install_dir=str(raw["install_dir"]),
            ownership_status=str(raw.get("ownership_status", "managed")),
        )


@dataclass(frozen=True)
class RollbackPlan:
    target_id: str
    exporter: str
    from_version: str
    to_version: str
    service_name: str
    install_dir: str
    steps: tuple[str, ...] = ()
    validation_steps: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    valid: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
