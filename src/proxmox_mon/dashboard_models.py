"""Dashboard data models, schema validation, and stable comparison helpers."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any

from .uid import GRAFANA_UID_MAX_LEN

VALID_DASHBOARD_TYPES = frozenset(
    {"overview", "node", "linux_fleet", "windows_fleet", "individual_vm", "prometheus", "exporter_health"}
)
DATASOURCE_VARIABLE_REF = "${datasource}"
_VOLATILE_TOP_KEYS = frozenset({"id", "version", "iteration"})
_FORBIDDEN_SECRET_KEYS = frozenset(
    {"token_value", "token_secret", "api_token", "grafana_api_token", "password"}
)


class DashboardValidationError(ValueError):
    """Raised when a Grafana dashboard JSON document fails validation."""


@dataclass(frozen=True)
class ManagedDashboardRecord:
    uid: str
    title: str
    dashboard_type: str
    local_file: str
    ownership_status: str = "managed"
    host_id: str | None = None
    guest_id: str | None = None
    version: int = 1
    content_hash: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ManagedDashboardRecord":
        return cls(
            uid=str(raw["uid"]),
            title=str(raw["title"]),
            dashboard_type=str(raw["dashboard_type"]),
            local_file=str(raw["local_file"]),
            ownership_status=str(raw.get("ownership_status", "managed")),
            host_id=raw.get("host_id"),
            guest_id=raw.get("guest_id"),
            version=int(raw.get("version", 1)),
            content_hash=str(raw.get("content_hash", "")),
        )


def _scan_for_secret_keys(obj: Any, path: str = "$") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in _FORBIDDEN_SECRET_KEYS:
                raise DashboardValidationError(
                    f"Forbidden secret-like key {k!r} found at {path}"
                )
            _scan_for_secret_keys(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _scan_for_secret_keys(item, f"{path}[{idx}]")


def validate_dashboard_json(
    doc: Any,
    *,
    label: str = "dashboard",
    required_datasource_uid: str | None = None,
) -> dict[str, Any]:
    """Validate structural integrity of a Grafana dashboard JSON mapping."""
    if not isinstance(doc, dict):
        raise DashboardValidationError(f"{label}: dashboard root must be a JSON object")

    uid = doc.get("uid")
    if not isinstance(uid, str) or not uid.strip():
        raise DashboardValidationError(f"{label}: missing or empty 'uid'")
    if len(uid) > GRAFANA_UID_MAX_LEN:
        raise DashboardValidationError(
            f"{label}: uid {uid!r} exceeds Grafana max length {GRAFANA_UID_MAX_LEN}"
        )

    title = doc.get("title")
    if not isinstance(title, str) or not title.strip():
        raise DashboardValidationError(f"{label}: missing or empty 'title'")

    panels = doc.get("panels")
    if not isinstance(panels, list) or not panels:
        raise DashboardValidationError(f"{label}: 'panels' must be a non-empty list")

    schema_version = doc.get("schemaVersion")
    if not isinstance(schema_version, int) or isinstance(schema_version, bool) or schema_version <= 0:
        raise DashboardValidationError(f"{label}: 'schemaVersion' must be a positive integer")

    _scan_for_secret_keys(doc)

    if DATASOURCE_VARIABLE_REF in json.dumps(doc):
        templating = doc.get("templating")
        variables = templating.get("list", []) if isinstance(templating, dict) else []
        if not any(
            isinstance(v, dict) and v.get("type") == "datasource" and v.get("name") == "datasource"
            for v in variables
        ):
            raise DashboardValidationError(
                f"{label}: references {DATASOURCE_VARIABLE_REF!r} without a 'datasource' variable"
            )

    if required_datasource_uid is not None:
        if not required_datasource_uid.strip():
            raise DashboardValidationError(f"{label}: required datasource UID is empty")
        found_ds = False
        for panel in panels:
            if not isinstance(panel, dict):
                continue
            ds = panel.get("datasource")
            if isinstance(ds, dict) and ds.get("uid") == required_datasource_uid:
                found_ds = True
            for target in panel.get("targets", []) if isinstance(panel.get("targets"), list) else []:
                if isinstance(target, dict):
                    tds = target.get("datasource")
                    if isinstance(tds, dict) and tds.get("uid") == required_datasource_uid:
                        found_ds = True
        if not found_ds:
            raise DashboardValidationError(
                f"{label}: missing expected Prometheus datasource UID {required_datasource_uid!r}"
            )

    return doc


def canonical_dashboard_hash(doc: dict[str, Any]) -> str:
    """Return a deterministic SHA-256 digest ignoring Grafana volatile metadata."""
    cleaned = {k: v for k, v in doc.items() if k not in _VOLATILE_TOP_KEYS}
    serialized = json.dumps(cleaned, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
