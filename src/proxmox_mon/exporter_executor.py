"""Execution abstraction for exporter plans (strictly mocked implementation only)."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .exporter_models import ExporterExecutionResult, ExporterInstallPlan


class ExporterExecutionError(RuntimeError):
    """Raised when simulated execution is refused or misconfigured."""


class ExporterExecutor(ABC):
    """Abstract interface for executing exporter installation plans."""

    @abstractmethod
    def execute(
        self,
        plan: ExporterInstallPlan,
        *,
        dry_run: bool = True,
        approved: bool = False,
    ) -> ExporterExecutionResult:
        """Execute or simulate an ``ExporterInstallPlan``."""


class MockExporterExecutor(ExporterExecutor):
    """In-memory mock executor that NEVER executes SSH, WinRM, Ansible, or shell commands."""

    def __init__(self, *, fail_targets: set[str] | None = None) -> None:
        self._fail_targets = fail_targets or set()
        self.executed_plans: list[tuple[str, str, bool]] = []

    def execute(
        self,
        plan: ExporterInstallPlan,
        *,
        dry_run: bool = True,
        approved: bool = False,
    ) -> ExporterExecutionResult:
        if dry_run:
            return ExporterExecutionResult(
                target_id=plan.target_id,
                exporter=plan.exporter,
                dry_run=True,
                simulated=True,
                success=True,
                action_taken="dry_run",
                message=f"DRY-RUN: would perform status={plan.status} for {plan.exporter} v{plan.desired_version}",
                resulting_version=plan.current_version,
            )

        if not approved:
            raise ExporterExecutionError(
                "Simulated apply requires explicit approval (approved=True)"
            )

        if plan.status in (
            "unsupported_os",
            "unsupported_arch",
            "config_conflict",
            "validation_failed",
            "plan_only",
        ):
            return ExporterExecutionResult(
                target_id=plan.target_id,
                exporter=plan.exporter,
                dry_run=False,
                simulated=True,
                success=False,
                action_taken="refused",
                message=f"Refused to execute plan with status={plan.status}",
                resulting_version=plan.current_version,
            )

        self.executed_plans.append((plan.target_id, plan.status, True))

        if plan.target_id in self._fail_targets:
            return ExporterExecutionResult(
                target_id=plan.target_id,
                exporter=plan.exporter,
                dry_run=False,
                simulated=True,
                success=False,
                action_taken=plan.status,
                message=f"Simulated execution failure for target {plan.target_id}",
                resulting_version=plan.current_version,
            )

        if plan.status == "noop":
            return ExporterExecutionResult(
                target_id=plan.target_id,
                exporter=plan.exporter,
                dry_run=False,
                simulated=True,
                success=True,
                action_taken="noop",
                message="Already installed at desired pinned version",
                resulting_version=plan.current_version,
            )

        return ExporterExecutionResult(
            target_id=plan.target_id,
            exporter=plan.exporter,
            dry_run=False,
            simulated=True,
            success=True,
            action_taken=plan.status,
            message=f"Simulated {plan.status} of {plan.exporter} v{plan.desired_version}",
            resulting_version=plan.desired_version,
        )
