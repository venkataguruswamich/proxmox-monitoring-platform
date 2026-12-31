"""Offline Prometheus text exposition parser and exporter compatibility validator.

Safety guarantees:
- Strictly offline: zero network calls, zero shell execution, zero file writes.
- Deterministic: results and issues are sorted independently of input order.
- Secret-safe: never echoes raw sample values or arbitrary comment text in issues.
- Reuses ``MetricCompatibilityResult`` from ``readiness_models``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .readiness_models import MetricCompatibilityResult, ReadinessStatus

_METRIC_NAME_RE = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")
_LABEL_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_VALID_TYPES = frozenset({"counter", "gauge", "histogram", "summary", "untyped"})
_PVE_VERSION_MAJOR_MINOR_RE = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?$")


@dataclass(frozen=True)
class ParsedSample:
    """Single parsed Prometheus sample."""

    metric: str
    labels: tuple[tuple[str, str], ...]
    value: float
    line_number: int


@dataclass(frozen=True)
class CompatibilityIssue:
    """Structured parse or validation issue discovered during compatibility check."""

    code: str
    status: ReadinessStatus
    metric: str
    message: str
    line_number: int | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "status": self.status,
            "metric": self.metric,
            "message": self.message,
            "line_number": self.line_number,
        }


@dataclass(frozen=True)
class ParsedExposition:
    """Result of parsing Prometheus text exposition format."""

    samples: tuple[ParsedSample, ...] = ()
    help_text: tuple[tuple[str, str], ...] = ()
    metric_types: tuple[tuple[str, str], ...] = ()
    issues: tuple[CompatibilityIssue, ...] = ()

    @property
    def metrics_by_name(self) -> dict[str, list[ParsedSample]]:
        grouped: dict[str, list[ParsedSample]] = {}
        for sample in self.samples:
            grouped.setdefault(sample.metric, []).append(sample)
        return grouped


@dataclass(frozen=True)
class MetricCompatibilityReport:
    """Aggregated deterministic compatibility report for a single exporter sample."""

    exporter: str
    version: str | None
    results: tuple[MetricCompatibilityResult, ...] = ()
    issues: tuple[CompatibilityIssue, ...] = ()
    compatible: bool = False

    @property
    def pass_count(self) -> int:
        return sum(1 for r in self.results if r.status == "PASS")

    @property
    def warn_count(self) -> int:
        return sum(1 for r in self.results if r.status == "WARN")

    @property
    def fail_count(self) -> int:
        return sum(1 for r in self.results if r.status == "FAIL")

    def to_dict(self) -> dict[str, object]:
        return {
            "exporter": self.exporter,
            "version": self.version,
            "compatible": self.compatible,
            "summary": {
                "pass": self.pass_count,
                "warn": self.warn_count,
                "fail": self.fail_count,
                "issues": len(self.issues),
            },
            "results": [r.to_dict() for r in self.results],
            "issues": [i.to_dict() for i in self.issues],
        }


@dataclass(frozen=True)
class _MetricSpec:
    name: str
    required: bool = True
    required_labels: tuple[str, ...] = ()
    supported_aliases: tuple[str, ...] = ()


_EXPORTER_SPECS: dict[str, tuple[_MetricSpec, ...]] = {
    "node_exporter": (
        _MetricSpec("node_cpu_seconds_total", required=True, required_labels=("mode",)),
        _MetricSpec("node_memory_MemAvailable_bytes", required=True),
        _MetricSpec("node_memory_MemTotal_bytes", required=True),
        _MetricSpec("node_filesystem_avail_bytes", required=True, required_labels=("fstype", "mountpoint")),
        _MetricSpec("node_filesystem_size_bytes", required=True, required_labels=("fstype", "mountpoint")),
        _MetricSpec("node_disk_read_bytes_total", required=True),
        _MetricSpec("node_disk_written_bytes_total", required=True),
        _MetricSpec("node_network_receive_bytes_total", required=True),
        _MetricSpec("node_network_transmit_bytes_total", required=True),
        _MetricSpec("node_boot_time_seconds", required=True),
        _MetricSpec("node_load1", required=False),
        _MetricSpec("node_uname_info", required=False),
    ),
    "windows_exporter": (
        _MetricSpec("windows_cpu_time_total", required=True, required_labels=("mode",)),
        # Canonical names from the windows_exporter 0.29.2 memory collector; the
        # os/cs names are deprecated there and accepted only as fallbacks.
        _MetricSpec(
            "windows_memory_available_bytes",
            required=True,
            supported_aliases=("windows_os_physical_memory_free_bytes",),
        ),
        _MetricSpec(
            "windows_memory_physical_total_bytes",
            required=True,
            supported_aliases=("windows_cs_physical_memory_bytes",),
        ),
        _MetricSpec("windows_logical_disk_free_bytes", required=True, required_labels=("volume",)),
        _MetricSpec("windows_logical_disk_size_bytes", required=True, required_labels=("volume",)),
        _MetricSpec("windows_net_bytes_received_total", required=True),
        _MetricSpec("windows_net_bytes_sent_total", required=True),
        _MetricSpec("windows_system_system_up_time", required=True),
    ),
    # pve-exporter itself emits only "id" (plus info labels). "host_id" is a
    # Prometheus target label and is checked on the scraped representation only.
    "pve-exporter": (
        _MetricSpec("pve_up", required=True, required_labels=("id",)),
        _MetricSpec("pve_cpu_usage_ratio", required=True, required_labels=("id",)),
        _MetricSpec("pve_cpu_usage_limit", required=False, required_labels=("id",)),
        _MetricSpec("pve_memory_usage_bytes", required=True, required_labels=("id",)),
        _MetricSpec("pve_memory_size_bytes", required=True, required_labels=("id",)),
        _MetricSpec("pve_disk_usage_bytes", required=True, required_labels=("id",)),
        _MetricSpec("pve_disk_size_bytes", required=True, required_labels=("id",)),
    ),
}

# Labels added by Prometheus target configuration (file_sd), never by exporters.
_TARGET_LABELS: tuple[str, ...] = ("host_id",)

_SUPPORTED_VERSION_FAMILIES: dict[str, tuple[int, int]] = {
    "node_exporter": (1, 10),
    "windows_exporter": (0, 29),
}


def _parse_labels(raw: str) -> tuple[tuple[str, str], ...]:
    """Strictly parse Prometheus label set content inside ``{...}``."""
    content = raw.strip()
    if not content:
        return ()

    labels: dict[str, str] = {}
    i = 0
    n = len(content)

    while i < n:
        while i < n and content[i] in " \t":
            i += 1
        if i >= n:
            break

        # Read label name
        name_start = i
        while i < n and (content[i].isalnum() or content[i] == "_"):
            i += 1
        label_name = content[name_start:i]
        if not label_name or not _LABEL_NAME_RE.match(label_name):
            raise ValueError(f"invalid label name at position {name_start}")

        while i < n and content[i] in " \t":
            i += 1
        if i >= n or content[i] != "=":
            raise ValueError(f"expected '=' after label {label_name!r}")
        i += 1

        while i < n and content[i] in " \t":
            i += 1
        if i >= n or content[i] != '"':
            raise ValueError(f"expected quoted value for label {label_name!r}")
        i += 1

        # Read escaped double-quoted string value
        chars: list[str] = []
        closed = False
        while i < n:
            ch = content[i]
            if ch == "\\":
                i += 1
                if i >= n:
                    raise ValueError(f"unterminated escape in label {label_name!r}")
                esc = content[i]
                if esc == "n":
                    chars.append("\n")
                elif esc in ('"', "\\"):
                    chars.append(esc)
                else:
                    raise ValueError(f"unsupported escape '\\{esc}' in label {label_name!r}")
                i += 1
                continue
            if ch == '"':
                closed = True
                i += 1
                break
            chars.append(ch)
            i += 1

        if not closed:
            raise ValueError(f"unclosed quote in label {label_name!r}")
        if label_name in labels:
            raise ValueError(f"duplicate label key {label_name!r}")
        labels[label_name] = "".join(chars)

        while i < n and content[i] in " \t":
            i += 1
        if i < n:
            if content[i] != ",":
                raise ValueError(f"expected ',' after label {label_name!r}")
            i += 1
            # Reject trailing syntax errors without failing a valid trailing comma
            while i < n and content[i] in " \t":
                i += 1

    return tuple(sorted(labels.items()))


def _parse_sample_value(raw_value: str) -> float:
    if "_" in raw_value:
        raise ValueError("underscores not allowed in Prometheus sample values")
    if raw_value == "NaN":
        return math.nan
    if raw_value in ("+Inf", "Inf"):
        return math.inf
    if raw_value == "-Inf":
        return -math.inf
    return float(raw_value)


def parse_prometheus_exposition(text: str) -> ParsedExposition:
    """Safely parse Prometheus text exposition format into samples and metadata."""
    samples: list[ParsedSample] = []
    help_entries: dict[str, str] = {}
    type_entries: dict[str, str] = {}
    issues: list[CompatibilityIssue] = []
    seen_series: set[tuple[str, tuple[tuple[str, str], ...]]] = set()

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue

        if line.startswith("#"):
            parts = line[1:].strip().split(None, 2)
            if not parts:
                continue
            directive = parts[0]
            if directive == "HELP":
                if len(parts) < 2 or not _METRIC_NAME_RE.match(parts[1]):
                    issues.append(
                        CompatibilityIssue(
                            code="malformed_help",
                            status="WARN",
                            metric="",
                            message="Malformed # HELP metadata line.",
                            line_number=line_no,
                        )
                    )
                else:
                    help_entries[parts[1]] = parts[2] if len(parts) >= 3 else ""
            elif directive == "TYPE":
                if len(parts) != 3 or not _METRIC_NAME_RE.match(parts[1]) or parts[2] not in _VALID_TYPES:
                    issues.append(
                        CompatibilityIssue(
                            code="malformed_type",
                            status="WARN",
                            metric=parts[1] if len(parts) >= 2 and _METRIC_NAME_RE.match(parts[1]) else "",
                            message="Malformed # TYPE metadata line.",
                            line_number=line_no,
                        )
                    )
                else:
                    type_entries[parts[1]] = parts[2]
            continue

        # Sample line: metric[{labels}] value [timestamp]
        if "{" in line:
            brace_open = line.find("{")
            metric_name = line[:brace_open].strip()
            if not _METRIC_NAME_RE.match(metric_name):
                issues.append(
                    CompatibilityIssue(
                        code="malformed_metric",
                        status="FAIL",
                        metric="",
                        message="Invalid metric name on sample line.",
                        line_number=line_no,
                    )
                )
                continue
            # Find matching unescaped closing brace
            brace_close = -1
            in_quotes = False
            escaped = False
            for idx in range(brace_open + 1, len(line)):
                ch = line[idx]
                if escaped:
                    escaped = False
                    continue
                if ch == "\\" and in_quotes:
                    escaped = True
                    continue
                if ch == '"':
                    in_quotes = not in_quotes
                    continue
                if ch == "}" and not in_quotes:
                    brace_close = idx
                    break
            if brace_close == -1:
                issues.append(
                    CompatibilityIssue(
                        code="malformed_labels",
                        status="FAIL",
                        metric=metric_name,
                        message="Unclosed label brace on sample line.",
                        line_number=line_no,
                    )
                )
                continue
            raw_labels = line[brace_open + 1 : brace_close]
            rest = line[brace_close + 1 :].strip()
            try:
                labels = _parse_labels(raw_labels)
            except ValueError as exc:
                issues.append(
                    CompatibilityIssue(
                        code="invalid_labels",
                        status="FAIL",
                        metric=metric_name,
                        message=f"Invalid label syntax: {exc}.",
                        line_number=line_no,
                    )
                )
                continue
        else:
            tokens = line.split()
            if len(tokens) < 2:
                issues.append(
                    CompatibilityIssue(
                        code="malformed_metric",
                        status="FAIL",
                        metric="",
                        message="Sample line missing metric name or value.",
                        line_number=line_no,
                    )
                )
                continue
            metric_name = tokens[0]
            if not _METRIC_NAME_RE.match(metric_name):
                issues.append(
                    CompatibilityIssue(
                        code="malformed_metric",
                        status="FAIL",
                        metric="",
                        message="Invalid metric name on sample line.",
                        line_number=line_no,
                    )
                )
                continue
            labels = ()
            rest = " ".join(tokens[1:])

        value_tokens = rest.split()
        if not value_tokens or len(value_tokens) > 2:
            issues.append(
                CompatibilityIssue(
                    code="malformed_value",
                    status="FAIL",
                    metric=metric_name,
                    message="Sample line has missing or extra value/timestamp fields.",
                    line_number=line_no,
                )
            )
            continue

        try:
            value = _parse_sample_value(value_tokens[0])
        except ValueError:
            issues.append(
                CompatibilityIssue(
                    code="malformed_value",
                    status="FAIL",
                    metric=metric_name,
                    message="Sample value is not a valid number.",
                    line_number=line_no,
                )
            )
            continue

        if len(value_tokens) == 2:
            ts = value_tokens[1]
            ts_digits = ts[1:] if ts.startswith("-") else ts
            if not ts_digits or not ts_digits.isdigit():
                issues.append(
                    CompatibilityIssue(
                        code="malformed_timestamp",
                        status="FAIL",
                        metric=metric_name,
                        message="Sample timestamp must be an integer.",
                        line_number=line_no,
                    )
                )
                continue

        series_key = (metric_name, labels)
        if series_key in seen_series:
            issues.append(
                CompatibilityIssue(
                    code="duplicate_sample",
                    status="WARN",
                    metric=metric_name,
                    message=f"Duplicate sample detected for metric {metric_name!r}.",
                    line_number=line_no,
                )
            )
        else:
            seen_series.add(series_key)

        samples.append(
            ParsedSample(
                metric=metric_name,
                labels=labels,
                value=value,
                line_number=line_no,
            )
        )

    samples.sort(key=lambda s: (s.metric, s.labels, s.line_number))
    issues.sort(key=lambda i: (i.status, i.code, i.metric, i.line_number or 0))
    return ParsedExposition(
        samples=tuple(samples),
        help_text=tuple(sorted(help_entries.items())),
        metric_types=tuple(sorted(type_entries.items())),
        issues=tuple(issues),
    )


def _check_version(exporter: str, version: str | None) -> CompatibilityIssue | None:
    if version is None:
        return None
    cleaned = version.strip()
    if not cleaned:
        return None
    match = _PVE_VERSION_MAJOR_MINOR_RE.match(cleaned)
    if not match:
        return CompatibilityIssue(
            code="unsupported_version",
            status="FAIL",
            metric="",
            message=f"Unsupported or invalid version format {cleaned!r} for exporter {exporter!r}.",
        )
    expected_family = _SUPPORTED_VERSION_FAMILIES.get(exporter)
    if expected_family is None:
        return None
    major, minor = int(match.group(1)), int(match.group(2))
    if (major, minor) != expected_family:
        return CompatibilityIssue(
            code="unsupported_version",
            status="FAIL",
            metric="",
            message=(
                f"Exporter {exporter!r} version {cleaned!r} is outside supported "
                f"{expected_family[0]}.{expected_family[1]}.x family."
            ),
        )
    return None


def validate_exporter_metrics(
    exporter: str,
    exposition_text: str,
    *,
    version: str | None = None,
    expected_host_id: str | None = None,
    scraped: bool = False,
) -> MetricCompatibilityReport:
    """Validate Prometheus exposition text against exporter requirements.

    By default the text is what the exporter itself serves. With ``scraped=True``
    it is the series as stored by Prometheus, which must also carry the target
    labels (``host_id``). A ``host_id`` that is present must always match
    ``expected_host_id``.
    """
    norm_exporter = (exporter or "").strip().lower()
    if norm_exporter not in _EXPORTER_SPECS:
        return MetricCompatibilityReport(
            exporter=norm_exporter or "<unknown>",
            version=version,
            results=(),
            issues=(
                CompatibilityIssue(
                    code="unknown_exporter",
                    status="FAIL",
                    metric="",
                    message=f"Unknown exporter family {exporter!r}.",
                ),
            ),
            compatible=False,
        )

    issues: list[CompatibilityIssue] = []
    version_issue = _check_version(norm_exporter, version)
    if version_issue is not None:
        issues.append(version_issue)

    if not exposition_text or not exposition_text.strip():
        issues.append(
            CompatibilityIssue(
                code="empty_exposition",
                status="FAIL",
                metric="",
                message="Exposition input is empty.",
            )
        )
        results = tuple(
            sorted(
                (
                    MetricCompatibilityResult(
                        exporter=norm_exporter,
                        metric=spec.name,
                        present=False,
                        required=spec.required,
                        status="FAIL" if spec.required else "WARN",
                    )
                    for spec in _EXPORTER_SPECS[norm_exporter]
                ),
                key=lambda r: r.metric,
            )
        )
        return MetricCompatibilityReport(
            exporter=norm_exporter,
            version=version,
            results=results,
            issues=tuple(sorted(issues, key=lambda i: (i.status, i.code, i.metric, i.line_number or 0))),
            compatible=False,
        )

    parsed = parse_prometheus_exposition(exposition_text)
    issues.extend(parsed.issues)
    by_name = parsed.metrics_by_name

    # Flag unsupported Windows memory aliases explicitly so they are never silently accepted.
    if norm_exporter == "windows_exporter":
        allowed_windows_mem = {
            "windows_os_physical_memory_free_bytes",
            "windows_cs_physical_memory_bytes",
            "windows_memory_available_bytes",
            "windows_memory_physical_total_bytes",
        }
        for metric_name in sorted(by_name):
            if metric_name.startswith(("windows_memory_", "windows_os_physical_memory_")) and metric_name not in allowed_windows_mem:
                issues.append(
                    CompatibilityIssue(
                        code="unsupported_alias",
                        status="WARN",
                        metric=metric_name,
                        message=f"Metric {metric_name!r} is not an approved windows_exporter memory alias.",
                    )
                )

    results: list[MetricCompatibilityResult] = []
    for spec in _EXPORTER_SPECS[norm_exporter]:
        matched_name: str | None = None
        if spec.name in by_name:
            matched_name = spec.name
        else:
            for alias in spec.supported_aliases:
                if alias in by_name:
                    matched_name = alias
                    issues.append(
                        CompatibilityIssue(
                            code="supported_alias_used",
                            status="WARN",
                            metric=alias,
                            message=(
                                f"Using documented alias {alias!r} for canonical metric {spec.name!r}."
                            ),
                        )
                    )
                    break

        if matched_name is None:
            status: ReadinessStatus = "FAIL" if spec.required else "WARN"
            issues.append(
                CompatibilityIssue(
                    code="missing_metric",
                    status=status,
                    metric=spec.name,
                    message=f"Metric {spec.name!r} is missing from exposition output.",
                )
            )
            results.append(
                MetricCompatibilityResult(
                    exporter=norm_exporter,
                    metric=spec.name,
                    present=False,
                    required=spec.required,
                    status=status,
                )
            )
            continue

        metric_samples = by_name[matched_name]
        metric_failed = False

        # Validate required labels exist and are non-empty on all samples.
        required_labels = spec.required_labels + (_TARGET_LABELS if scraped else ())
        for req_label in required_labels:
            missing_on = [
                s for s in metric_samples if not dict(s.labels).get(req_label, "").strip()
            ]
            if missing_on:
                metric_failed = True
                issues.append(
                    CompatibilityIssue(
                        code="missing_label",
                        status="FAIL",
                        metric=matched_name,
                        message=f"Metric {matched_name!r} is missing required label {req_label!r}.",
                        line_number=missing_on[0].line_number,
                    )
                )

        # Validate exact host_id value for Proxmox metrics when supplied.
        if norm_exporter == "pve-exporter" and expected_host_id is not None:
            expected_norm = expected_host_id.strip()
            mismatched = [
                s
                for s in metric_samples
                if (actual := dict(s.labels).get("host_id", "").strip()) and actual != expected_norm
            ]
            if mismatched:
                metric_failed = True
                actual_val = dict(mismatched[0].labels).get("host_id", "")
                issues.append(
                    CompatibilityIssue(
                        code="invalid_host_id",
                        status="FAIL",
                        metric=matched_name,
                        message=(
                            f"Metric {matched_name!r} has host_id {actual_val!r}, "
                            f"expected {expected_norm!r}."
                        ),
                        line_number=mismatched[0].line_number,
                    )
                )

        results.append(
            MetricCompatibilityResult(
                exporter=norm_exporter,
                metric=spec.name,
                present=True,
                required=spec.required,
                status="FAIL" if metric_failed else "PASS",
            )
        )

    results.sort(key=lambda r: r.metric)
    issues.sort(key=lambda i: (i.status, i.code, i.metric, i.line_number or 0))
    has_fail_result = any(r.status == "FAIL" for r in results)
    has_fail_issue = any(i.status == "FAIL" for i in issues)

    return MetricCompatibilityReport(
        exporter=norm_exporter,
        version=version,
        results=tuple(results),
        issues=tuple(issues),
        compatible=not (has_fail_result or has_fail_issue),
    )
