"""Immutable data models for offline and live Proxmox readiness validation.

All serialized representations are deterministic and strictly exclude
credentials, API token names/values, or secret material.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ReadinessStatus = Literal["PASS", "WARN", "FAIL"]
ReadinessMode = Literal["offline", "live"]


@dataclass(frozen=True)
class ReadinessFinding:
    """Single structured readiness validation result for a host."""

    host_id: str
    check: str
    status: ReadinessStatus
    message: str
    remediation: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "host_id": self.host_id,
            "check": self.check,
            "status": self.status,
            "message": self.message,
            "remediation": self.remediation,
        }


@dataclass(frozen=True)
class HostReadinessReport:
    """Aggregated readiness report for a single Proxmox VE host."""

    host_id: str
    hostname: str
    address: str
    pve_version: str | None
    expected_version: str | None
    findings: tuple[ReadinessFinding, ...] = ()
    ready: bool = False
    mode: ReadinessMode = "offline"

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
            "host_id": self.host_id,
            "hostname": self.hostname,
            "address": self.address,
            "pve_version": self.pve_version,
            "expected_version": self.expected_version,
            "mode": self.mode,
            "ready": self.ready,
            "summary": {
                "pass": self.pass_count,
                "warn": self.warn_count,
                "fail": self.fail_count,
            },
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclass(frozen=True)
class MetricCompatibilityResult:
    """Compatibility check result for a single expected exporter metric."""

    exporter: str
    metric: str
    present: bool
    required: bool
    status: ReadinessStatus

    def to_dict(self) -> dict[str, object]:
        return {
            "exporter": self.exporter,
            "metric": self.metric,
            "present": self.present,
            "required": self.required,
            "status": self.status,
        }
