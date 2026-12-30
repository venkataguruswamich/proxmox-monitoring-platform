#!/usr/bin/env python3
"""Portable stdlib secret and example-config hygiene scanner."""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", ".pytest_cache", "dist", "build"}

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("proxmox_inline_token", re.compile(r"PVEAPIToken=[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+![A-Za-z0-9_.-]+=[0-9a-f-]{20,}", re.IGNORECASE)),
    ("grafana_service_token", re.compile(r"\bglsa_[A-Za-z0-9_]{20,}\b")),
    (
        "hardcoded_secret_assignment",
        re.compile(
            r"""(?i)\b(password|passwd|api_secret|client_secret|private_key)\s*[:=]\s*['"](?!REPLACE_WITH_|\$\{|example|placeholder|changeme|dummy|test|mock)[^'"]{8,}['"]"""
        ),
    ),
]

PROD_IP_PATTERN = re.compile(r"\b192\.168\.10\.\d{1,3}\b")

EXAMPLE_CONFIG_GLOBS = (
    "config/*.example*",
    "inventory/*.example*",
    "exporters/*.example*",
    ".env.example",
    "prometheus/*.example*",
    "grafana/provisioning/**/*.example*",
)


def iter_repo_files() -> list[Path]:
    files: list[Path] = []
    for path in sorted(REPO_ROOT.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        files.append(path)
    return files


def scan_secrets(files: list[Path]) -> list[str]:
    findings: list[str] = []
    for path in files:
        rel = path.relative_to(REPO_ROOT)
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for name, pat in SECRET_PATTERNS:
                if pat.search(line):
                    findings.append(f"[SECRET:{name}] {rel}:{lineno}")
    return findings


def scan_example_configs_for_prod_ips() -> list[str]:
    findings: list[str] = []
    seen: set[Path] = set()
    for pattern in EXAMPLE_CONFIG_GLOBS:
        for path in sorted(REPO_ROOT.glob(pattern)):
            if not path.is_file() or path in seen:
                continue
            seen.add(path)
            rel = path.relative_to(REPO_ROOT)
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                if PROD_IP_PATTERN.search(line):
                    findings.append(f"[PROD_IP_IN_EXAMPLE] {rel}:{lineno}: {line.strip()}")
    return findings


def main() -> int:
    files = iter_repo_files()
    findings = scan_secrets(files) + scan_example_configs_for_prod_ips()
    if findings:
        print("Secret/hygiene scan FAILED:")
        for item in findings:
            print(f"  - {item}")
        return 1
    print(f"Secret/hygiene scan PASSED: scanned {len(files)} file(s), 0 findings.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
