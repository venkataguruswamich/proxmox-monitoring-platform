import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from proxmox_mon.artifact_integrity import (
    ArtifactIntegrityError,
    validate_sha256_digest,
    verify_artifact_sha256,
)


class TestArtifactIntegrity(unittest.TestCase):
    def test_valid_checksum_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "exporter.bin"
            data = b"mock-binary-payload-v1.10.2"
            fp.write_bytes(data)
            expected = hashlib.sha256(data).hexdigest()

            res = verify_artifact_sha256(fp, expected.upper())
            self.assertTrue(res.verified)
            self.assertEqual(res.actual_sha256, expected)

    def test_mismatch_and_malformed_checksum_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "exporter.bin"
            fp.write_bytes(b"actual-content")
            wrong = "0" * 64
            with self.assertRaises(ArtifactIntegrityError):
                verify_artifact_sha256(fp, wrong)

            for bad in ("", "abc123", "g" * 64, 12345):
                with self.assertRaises(ArtifactIntegrityError):
                    validate_sha256_digest(bad)  # type: ignore[arg-type]

    def test_missing_symlink_directory_and_unreadable_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            valid_hash = "a" * 64

            # Missing file
            with self.assertRaises(ArtifactIntegrityError):
                verify_artifact_sha256(root / "missing.bin", valid_hash)

            # Directory path
            sub = root / "dir"
            sub.mkdir()
            with self.assertRaises(ArtifactIntegrityError):
                verify_artifact_sha256(sub, valid_hash)

            # Symlink rejected
            real = root / "real.bin"
            real.write_bytes(b"hello")
            link = root / "link.bin"
            link.symlink_to(real)
            with self.assertRaises(ArtifactIntegrityError):
                verify_artifact_sha256(link, hashlib.sha256(b"hello").hexdigest())

            # Unreadable file
            with patch("pathlib.Path.open", side_effect=PermissionError("denied")):
                with self.assertRaises(ArtifactIntegrityError):
                    verify_artifact_sha256(real, hashlib.sha256(b"hello").hexdigest())


if __name__ == "__main__":
    unittest.main()
