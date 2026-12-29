"""Deterministic, Grafana-safe dashboard UID generation.

Dashboard identity for QEMU VMs is derived solely from immutable Proxmox host
identity (host_id) and numeric VMID so hostname or IP changes never create
duplicate dashboards.
"""

from __future__ import annotations

import hashlib
import re

GRAFANA_UID_MAX_LEN = 40
OVERVIEW_DASHBOARD_UID = "pve-infra-overview"
_HOST_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,47}$")


def normalize_host_id(host_id: str) -> str:
    """Normalize and validate a Proxmox logical host_id."""
    normalized = host_id.strip().lower()
    if not _HOST_ID_RE.match(normalized):
        raise ValueError(
            f"Invalid host_id {host_id!r}: must match {_HOST_ID_RE.pattern}"
        )
    return normalized


def vm_dashboard_uid(pve_host_id: str, vmid: int) -> str:
    """Return a stable, collision-resistant Grafana UID for a QEMU VM.

    Example: ``pve-vm-3a7f9c12b4d8e01f`` (23 chars, Grafana max is 40).
    """
    if isinstance(vmid, bool) or not isinstance(vmid, int) or vmid <= 0:
        raise ValueError(f"vmid must be a positive integer, got {vmid!r}")
    norm_host = normalize_host_id(pve_host_id)
    digest = hashlib.sha256(f"{norm_host}:{vmid}".encode("utf-8")).hexdigest()[:16]
    uid = f"pve-vm-{digest}"
    assert len(uid) <= GRAFANA_UID_MAX_LEN
    return uid
