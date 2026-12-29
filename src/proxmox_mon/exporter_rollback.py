"""Rollback plan generator and validator for managed exporter installations."""

from __future__ import annotations

from .exporter_models import ManagedExporterRecord, RollbackPlan


def build_rollback_plan(
    record: ManagedExporterRecord,
    *,
    to_version: str | None = None,
) -> RollbackPlan:
    """Generate a deterministic rollback plan (never executes remote commands)."""
    target_version = to_version or record.previous_version
    if not target_version:
        return RollbackPlan(
            target_id=record.target_id,
            exporter=record.exporter,
            from_version=record.installed_version,
            to_version="",
            service_name=record.service_name,
            install_dir=record.install_dir,
            steps=(),
            validation_steps=(),
            warnings=("No previous_version recorded; rollback requires explicit --to-version or full uninstall review.",),
            valid=False,
        )

    if target_version == record.installed_version:
        return RollbackPlan(
            target_id=record.target_id,
            exporter=record.exporter,
            from_version=record.installed_version,
            to_version=target_version,
            service_name=record.service_name,
            install_dir=record.install_dir,
            steps=(),
            validation_steps=(),
            warnings=("Requested rollback version equals currently installed version.",),
            valid=False,
        )

    steps = (
        f"Stop service {record.service_name}",
        f"Back up current {record.exporter} v{record.installed_version} state in {record.install_dir}",
        f"Restore {record.exporter} v{target_version} binary and configuration",
        f"Start service {record.service_name}",
    )
    validation = (
        f"Verify {record.service_name} is healthy",
        f"Verify {record.exporter} reports version {target_version} and HTTP 200 on port {record.port}",
    )
    return RollbackPlan(
        target_id=record.target_id,
        exporter=record.exporter,
        from_version=record.installed_version,
        to_version=target_version,
        service_name=record.service_name,
        install_dir=record.install_dir,
        steps=steps,
        validation_steps=validation,
        warnings=("Plan only: no remote host commands executed.",),
        valid=True,
    )
