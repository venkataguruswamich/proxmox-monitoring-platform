"""Safety guard ensuring staging configs never reference production IPs."""

from __future__ import annotations

import sys
from pathlib import Path

FORBIDDEN_PRODUCTION_IPS = (
    "192.168.10.23",
    "192.168.10.6",
    "192.168.10.4",
    "192.168.10.5",
    "192.168.10.222",
)


def scan_staging_dir(staging_dir: Path | str) -> list[str]:
    """Return violations if any staging file contains a forbidden production IP."""
    base = Path(staging_dir)
    violations: list[str] = []
    scan_exts = {".yml", ".yaml", ".json", ".toml", ".env", ".py"}
    self_path = Path(__file__).resolve()

    for path in sorted(base.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in scan_exts:
            continue
        if path.resolve() == self_path or "tests" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for ip in FORBIDDEN_PRODUCTION_IPS:
            if ip in text:
                violations.append(f"{path}: contains forbidden production IP {ip}")
    return violations


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("staging")
    violations = scan_staging_dir(target)
    if violations:
        for v in violations:
            print("SAFETY VIOLATION:", v, file=sys.stderr)
        return 1
    print(f"Staging safety check PASSED: no production IPs found under {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
