import json
import logging
import sys
import unittest

from proxmox_mon.logging_utils import (
    JsonFormatter,
    REDACTED,
    RedactingTextFormatter,
    SecretRedactingFilter,
)


class TestLoggingUtils(unittest.TestCase):
    def test_redacts_explicit_secrets_and_kv_patterns(self):
        flt = SecretRedactingFilter(secrets=["super-secret-token-value-123"])
        rec = logging.LogRecord(
            name="proxmox_mon",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="Using super-secret-token-value-123 and password='my-pass' token_value=abc999",
            args=(),
            exc_info=None,
        )
        self.assertTrue(flt.filter(rec))
        msg = rec.getMessage()
        self.assertNotIn("super-secret-token-value-123", msg)
        self.assertNotIn("my-pass", msg)
        self.assertNotIn("abc999", msg)
        self.assertIn(REDACTED, msg)

    def test_short_secret_redacted_with_word_boundaries(self):
        flt = SecretRedactingFilter(secrets=["xy"])
        out = flt.redact("token=xy context=oxygen")
        self.assertNotIn("=xy", out)
        self.assertIn("oxygen", out)
        self.assertIn(REDACTED, out)

    def test_json_formatter_outputs_valid_json(self):
        formatter = JsonFormatter()
        rec = logging.LogRecord(
            name="proxmox_mon",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="hello world",
            args=(),
            exc_info=None,
        )
        parsed = json.loads(formatter.format(rec))
        self.assertEqual(parsed["level"], "INFO")
        self.assertEqual(parsed["msg"], "hello world")
        self.assertIn("ts", parsed)

    def test_exception_traceback_is_redacted(self):
        secret = "EXC_SECRET_TOKEN_789"
        redactor = SecretRedactingFilter(secrets=[secret])
        try:
            raise RuntimeError(f"Header PVEAPIToken=user!tok={secret} failed")
        except RuntimeError:
            exc_info = sys.exc_info()

        rec = logging.LogRecord(
            name="proxmox_mon",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="request failed",
            args=(),
            exc_info=exc_info,
        )
        json_out = JsonFormatter(redactor=redactor).format(rec)
        text_out = RedactingTextFormatter(redactor=redactor).format(rec)
        self.assertNotIn(secret, json_out)
        self.assertNotIn(secret, text_out)
        self.assertIn(REDACTED, json_out)
        self.assertIn(REDACTED, text_out)


if __name__ == "__main__":
    unittest.main()
