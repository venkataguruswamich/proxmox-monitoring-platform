"""Trusted SHA-256 artifact integrity verification (never downloads or executes).

Important:
- Always obtain ``expected_sha256`` from an independent, trusted official
  release source reviewed out-of-band — never from the same untrusted download
  location as the artifact itself.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass
from pathlib import Path

from .fs_utils import ensure_not_symlink

_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_READ_CHUNK_BYTES = 65536


class ArtifactIntegrityError(ValueError):
    """Raised when an artifact fails integrity, path, or checksum validation."""


@dataclass(frozen=True)
class ArtifactVerificationResult:
    path: str
    expected_sha256: str
    actual_sha256: str
    verified: bool


def validate_sha256_digest(expected_sha256: str) -> str:
    """Validate and normalize a 64-character hexadecimal SHA-256 digest."""
    if not isinstance(expected_sha256, str):
        raise ArtifactIntegrityError("Expected SHA-256 checksum must be a string")
    cleaned = expected_sha256.strip().lower()
    if not _SHA256_HEX_RE.match(cleaned):
        raise ArtifactIntegrityError(
            f"Malformed SHA-256 checksum {expected_sha256!r}: must be 64 hexadecimal characters"
        )
    return cleaned


def compute_file_sha256(artifact_path: Path | str) -> str:
    """Compute lowercase SHA-256 digest for a local non-symlink regular file."""
    try:
        path = ensure_not_symlink(artifact_path)
    except ValueError as exc:
        raise ArtifactIntegrityError(str(exc)) from exc

    if not path.exists():
        raise ArtifactIntegrityError(f"Artifact file not found: {path}")
    if not path.is_file():
        raise ArtifactIntegrityError(f"Artifact path is not a regular file: {path}")

    hasher = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(_READ_CHUNK_BYTES)
                if not chunk:
                    break
                hasher.update(chunk)
    except OSError as exc:
        raise ArtifactIntegrityError(f"Unable to read artifact file {path}: {exc}") from exc

    return hasher.hexdigest().lower()


def verify_artifact_sha256(
    artifact_path: Path | str,
    expected_sha256: str,
) -> ArtifactVerificationResult:
    """Verify a local artifact's SHA-256 against an explicitly supplied trusted digest."""
    expected = validate_sha256_digest(expected_sha256)
    actual = compute_file_sha256(artifact_path)
    if not hmac.compare_digest(actual, expected):
        raise ArtifactIntegrityError(
            f"SHA-256 mismatch for {artifact_path}: expected {expected}, got {actual}"
        )
    return ArtifactVerificationResult(
        path=str(artifact_path),
        expected_sha256=expected,
        actual_sha256=actual,
        verified=True,
    )
