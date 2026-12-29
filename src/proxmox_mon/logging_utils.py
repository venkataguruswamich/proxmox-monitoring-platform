"""Structured JSON/text logging with automatic secret & traceback redaction."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Iterable

REDACTED = "***REDACTED***"

_SENSITIVE_KV_RE = re.compile(
    r"(?i)(token_value|token_secret|api_token|api_key|password|secret|authorization|bearer|pveapitoken)"
    r"(\s*[:=]\s*|\s+)([\"']?)([^\s\"',;}]+)\3"
)
_PVE_TOKEN_HEADER_RE = re.compile(
    r"(?i)(PVEAPIToken=)([^\s\"',;}]+)"
)


class SecretRedactingFilter(logging.Filter):
    """Filter that masks known secret values and sensitive key/value patterns."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._secrets: set[str] = set()
        self._short_secrets: set[str] = set()
        self.add_secrets(secrets)

    def add_secrets(self, secrets: Iterable[str]) -> None:
        for s in secrets:
            if not s:
                continue
            if len(s) >= 4:
                self._secrets.add(s)
            else:
                self._short_secrets.add(s)

    def redact(self, text: str) -> str:
        result = _PVE_TOKEN_HEADER_RE.sub(
            lambda m: f"{m.group(1)}{REDACTED}",
            text,
        )
        result = _SENSITIVE_KV_RE.sub(
            lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}{REDACTED}{m.group(3)}",
            result,
        )
        for secret in sorted(self._secrets, key=len, reverse=True):
            if secret in result:
                result = result.replace(secret, REDACTED)
        # For short secrets (1-3 chars), replace only bounded occurrences to
        # preserve readable diagnostic text while preventing raw token leaks.
        for short in sorted(self._short_secrets, key=len, reverse=True):
            pattern = re.compile(r"(?<![A-Za-z0-9])" + re.escape(short) + r"(?![A-Za-z0-9])")
            result = pattern.sub(REDACTED, result)
        return result

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        record.msg = self.redact(msg)
        record.args = ()
        if record.exc_info and not record.exc_text:
            formatter = logging.Formatter()
            record.exc_text = formatter.formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = self.redact(record.exc_text)
        return True


class JsonFormatter(logging.Formatter):
    """Emit one JSON object per log record with traceback redaction."""

    def __init__(self, redactor: SecretRedactingFilter | None = None) -> None:
        super().__init__()
        self._redactor = redactor

    def format(self, record: logging.LogRecord) -> str:
        msg = record.getMessage()
        exc_text: str | None = None
        if record.exc_text:
            exc_text = record.exc_text
        elif record.exc_info:
            exc_text = self.formatException(record.exc_info)

        if self._redactor is not None:
            msg = self._redactor.redact(msg)
            if exc_text is not None:
                exc_text = self._redactor.redact(exc_text)

        payload: dict[str, object] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": msg,
        }
        if exc_text:
            payload["exc"] = exc_text
        return json.dumps(payload, ensure_ascii=False)


class RedactingTextFormatter(logging.Formatter):
    """Human-readable formatter that always redacts message and exception text."""

    def __init__(self, redactor: SecretRedactingFilter) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s: %(message)s")
        self._redactor = redactor

    def format(self, record: logging.LogRecord) -> str:
        return self._redactor.redact(super().format(record))


def configure_logging(
    level: str = "INFO",
    json_output: bool = True,
    secrets: Iterable[str] = (),
) -> tuple[logging.Logger, SecretRedactingFilter]:
    """Configure root logger for proxmox_mon with redaction enabled."""
    logger = logging.getLogger("proxmox_mon")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.handlers.clear()
    logger.propagate = False

    redactor = SecretRedactingFilter(secrets)
    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(redactor)
    if json_output:
        handler.setFormatter(JsonFormatter(redactor=redactor))
    else:
        handler.setFormatter(RedactingTextFormatter(redactor=redactor))
    logger.addHandler(handler)
    return logger, redactor
