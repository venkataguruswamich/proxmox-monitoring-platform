"""Shared strict validators for host addresses, ports, env vars, and API paths."""

from __future__ import annotations

import ipaddress
import re

_RFC1123_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_ENV_NAME_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
_NODE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")
_API_ENDPOINT_RE = re.compile(r"^/[A-Za-z0-9._/-]+$")


def validate_address(address: str, field_name: str = "address") -> str:
    """Validate an IPv4/IPv6 address or an RFC-1123 DNS hostname."""
    if not isinstance(address, str):
        raise ValueError(f"Invalid {field_name}: must be a string")
    addr = address.strip()
    if not addr:
        raise ValueError(f"{field_name} must not be empty")

    # Separate IP literal validation using stdlib ipaddress.
    try:
        ipaddress.ip_address(addr)
        return addr
    except ValueError:
        pass

    # Reject malformed DNS names (empty labels, leading/trailing dots/hyphens, >253 chars).
    if len(addr) > 253 or addr.startswith(".") or addr.endswith("."):
        raise ValueError(f"Invalid {field_name}: {address!r}")

    labels = addr.split(".")
    if any(not label or len(label) > 63 or not _RFC1123_LABEL_RE.match(label) for label in labels):
        raise ValueError(f"Invalid {field_name}: {address!r}")

    return addr


def validate_port(raw_port: object, field_name: str = "port") -> int:
    """Validate a TCP port number, rejecting booleans and non-integers."""
    if isinstance(raw_port, bool):
        raise ValueError(f"{field_name} must be an integer, not bool")
    if isinstance(raw_port, int):
        port = raw_port
    else:
        raise ValueError(f"{field_name} must be an integer, got {raw_port!r}")
    if not (1 <= port <= 65535):
        raise ValueError(f"{field_name} out of range (1-65535): {port}")
    return port


def validate_env_name(name: str, field_name: str = "env_var") -> str:
    """Validate an uppercase POSIX environment variable identifier."""
    cleaned = name.strip() if isinstance(name, str) else ""
    if not _ENV_NAME_RE.match(cleaned):
        raise ValueError(
            f"{field_name} must match {_ENV_NAME_RE.pattern}, got {name!r}"
        )
    return cleaned


def validate_node_name(node: str) -> str:
    """Validate a Proxmox node name for safe URL path interpolation."""
    if not isinstance(node, str):
        raise ValueError(f"Invalid Proxmox node name: {node!r}")
    cleaned = node.strip()
    if not cleaned or ".." in cleaned or not _NODE_NAME_RE.match(cleaned):
        raise ValueError(f"Invalid Proxmox node name: {node!r}")
    return cleaned


def validate_api_endpoint(endpoint: str) -> str:
    """Validate a relative Proxmox ``/api2/json`` endpoint path.

    Rejects URL schemes, query strings, fragments, backslashes, duplicate slashes,
    and path traversal segments.
    """
    if not isinstance(endpoint, str):
        raise ValueError("API endpoint must be a string")
    if not endpoint or not endpoint.startswith("/"):
        raise ValueError(f"API endpoint must start with '/': {endpoint!r}")
    if any(ch in endpoint for ch in ("?", "#", "\\", "\r", "\n", "\x00", " ")):
        raise ValueError(f"API endpoint contains forbidden characters: {endpoint!r}")
    if "://" in endpoint or "//" in endpoint:
        raise ValueError(f"Malformed API endpoint: {endpoint!r}")
    segments = endpoint.split("/")[1:]
    if any(seg in ("", ".", "..") for seg in segments):
        raise ValueError(f"Path traversal or empty segment in API endpoint: {endpoint!r}")
    if not _API_ENDPOINT_RE.match(endpoint):
        raise ValueError(f"Invalid characters in API endpoint: {endpoint!r}")
    return endpoint
