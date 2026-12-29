# Trusted Installer Artifact Integrity Design

Builds directly on the existing [artifact_integrity.py](../src/proxmox_mon/artifact_integrity.py) module (no duplication).

> **Important:** Stage 0A does **not** download, execute, or invent checksums for any installer binary.

## 1. Security Requirements
1. **Pinned version:** Every profile (`config/exporters.example.yaml`) must pin an explicit semantic version.
2. **Separate trusted checksum source:** Obtain the expected SHA-256 digest from an official vendor release/advisory source reviewed out-of-band — **never** from the same untrusted download mirror as the artifact.
3. **Strict format validation:** `validate_sha256_digest()` enforces exact 64 hexadecimal characters and rejects empty/malformed values.
4. **Symlink & path protection:** `compute_file_sha256()` rejects symlinks, directories, missing files, and unreadable files.
5. **Constant-time verification:** `verify_artifact_sha256()` compares computed vs. trusted digest using `hmac.compare_digest()`.
6. **Fail closed:** Missing checksum evidence, malformed checksum, or digest mismatch aborts before extraction or execution.

## 2. Audit Evidence Record (For Future Real Executor)
Every future real installation run must record:
- `artifact_source_url`
- `exporter` & `pinned_version`
- `architecture` (`amd64` / `arm64`)
- `trusted_checksum_source` (URL/reference reviewed out-of-band)
- `expected_sha256` & `actual_sha256`
- `verification_result` (`verified` / `rejected`) and UTC timestamp

## 3. Automated Test Coverage (Existing)
Implemented in [test_artifact_integrity.py](../tests/test_artifact_integrity.py):
- Valid checksum match (case-insensitive hex).
- Checksum mismatch rejected (`ArtifactIntegrityError`).
- Malformed checksums rejected (`""`, `"abc123"`, non-hex, non-string).
- Missing file, directory path, symlink, and `PermissionError` rejected.
