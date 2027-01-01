"""Command-line interface for the centralized Proxmox monitoring platform."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .api_pilot import (
    ApiPilotError,
    format_api_pilot_preflight_json,
    render_api_pilot_preflight_text,
    run_api_pilot_preflight,
)
from .config import ConfigError, load_config
from .dashboard_generator import (
    DEFAULT_DATASOURCE_UID,
    generate_dashboards,
    write_dashboards,
)
from .dashboard_models import DashboardValidationError, validate_dashboard_json
from .dashboard_registry import DashboardRegistryError, load_registry
from .dashboard_sync import sync_dashboards
from .exporter_coverage import (
    ExporterCoverageError,
    format_exporter_coverage_json,
    render_exporter_coverage_text,
    run_exporter_coverage_report,
)
from .exporter_executor import ExporterExecutionError, MockExporterExecutor
from .exporter_models import ExporterTargetSpec
from .exporter_planner import plan_exporter_installation
from .exporter_profiles import load_exporter_profiles
from .exporter_registry import ExporterRegistryError, load_exporter_registry
from .exporter_rollback import build_rollback_plan
from .exporter_validator import validate_exporter_plan_dict
from .fs_utils import atomic_write_text, create_backup, ensure_not_symlink, list_backups, rollback_file
from .grafana_client import GrafanaAPIError, GrafanaClient
from .host_registry import add_proxmox_host, remove_proxmox_host
from .inventory_audit import (
    InventoryAuditError,
    format_inventory_audit_json,
    render_inventory_audit_text,
    run_inventory_audit,
)
from .logging_utils import configure_logging
from .models import DiscoveredGuest
from .profile_manager import load_profile_config
from .prometheus_readiness import (
    PrometheusReadinessError,
    format_prometheus_readiness_json,
    render_prometheus_readiness_text,
    run_prometheus_readiness,
)
from .proxmox_client import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT_SECONDS,
    discover_all_hosts,
)
from .reports import render_csv_report, render_json_report, write_report
from .target_generator import generate_targets
from .target_sync import TargetSyncError, sync_targets
from .unified_readiness import (
    UnifiedReadinessError,
    format_unified_readiness_json,
    render_unified_readiness_text,
    run_unified_readiness,
)

NOT_YET_IMPLEMENTED_MILESTONE = {
    "install-exporters": "Milestone 5",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="proxmox-mon",
        description="Enterprise centralized monitoring CLI for standalone Proxmox VE hosts.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--config",
        default="config/hosts.yaml",
        help="Path to hosts YAML configuration (default: config/hosts.yaml)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity",
    )
    parser.add_argument(
        "--log-format",
        default="json",
        choices=["json", "text"],
        help="Structured log output format",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview changes without modifying files or remote services",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip interactive confirmation prompts",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    disc_p = sub.add_parser(
        "discover", help="Discover standalone Proxmox hosts, QEMU VMs, LXCs, and storage"
    )
    disc_p.add_argument("--host-id", help="Discover only this logical host ID")
    disc_p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    disc_p.add_argument("--retries", type=int, default=DEFAULT_MAX_RETRIES)
    disc_p.add_argument(
        "--no-os-config",
        action="store_true",
        help="Skip per-guest /config reads for OS metadata",
    )
    disc_p.add_argument(
        "--no-guest-agent",
        action="store_true",
        help="Skip QEMU Guest Agent network interface queries",
    )

    report_p = sub.add_parser("report", help="Export inventory report in CSV or JSON")
    report_p.add_argument("--format", choices=["json", "csv"], default="json")
    report_p.add_argument("--output", help="Optional output file path")
    report_p.add_argument("--host-id", help="Limit report to this logical host ID")
    report_p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    report_p.add_argument("--retries", type=int, default=DEFAULT_MAX_RETRIES)
    report_p.add_argument(
        "--no-os-config",
        action="store_true",
        help="Skip per-guest /config reads for OS metadata",
    )
    report_p.add_argument(
        "--no-guest-agent",
        action="store_true",
        help="Skip QEMU Guest Agent network interface queries",
    )

    add_p = sub.add_parser("add-proxmox", help="Add a standalone Proxmox host to configuration")
    add_p.add_argument("--host-id", required=True, help="Stable logical host ID")
    add_p.add_argument("--address", required=True, help="IP or hostname of Proxmox host")
    add_p.add_argument("--hostname", help="Verified Proxmox hostname")
    add_p.add_argument("--node-name", help="Proxmox node name")
    add_p.add_argument("--api-user", default="monitoring@pve", help="Read-only API user")
    add_p.add_argument("--token-name-env", help="Env var holding the API token name")
    add_p.add_argument("--token-value-env", help="Env var holding the API token secret")
    add_p.add_argument("--exporter-module", help="pve_exporter module name")
    add_p.add_argument("--port", type=int, default=8006)
    add_p.add_argument(
        "--enabled",
        action="store_true",
        help="Enable immediately (default is false until host identity/token are verified)",
    )
    add_p.add_argument("--backup-dir", default="backups", help="Backup destination directory")

    rem_p = sub.add_parser("remove-proxmox", help="Remove a standalone Proxmox host from configuration")
    rem_p.add_argument("--host-id", required=True, help="Logical host ID to remove")
    rem_p.add_argument("--backup-dir", default="backups", help="Backup destination directory")

    inst_p = sub.add_parser(
        "install-exporters",
        help="Disabled by safety policy (use plan-exporter-install / validate-exporter-plan instead)",
    )
    inst_p.add_argument("--host-id", help="Limit to a specific Proxmox host")
    inst_p.add_argument("--vmid", type=int, help="Limit to a specific VMID")

    sync_p = sub.add_parser(
        "sync-targets", help="Generate Prometheus file_sd targets safely"
    )
    sync_p.add_argument("--output-dir", default="targets", help="Directory for managed file_sd JSON files")
    sync_p.add_argument("--profiles", help="Optional exporter profiles YAML file")
    sync_p.add_argument("--backup-dir", default="backups", help="Backup destination directory")
    sync_p.add_argument("--host-id", help="Limit discovery to this logical host ID")
    sync_p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    sync_p.add_argument("--retries", type=int, default=DEFAULT_MAX_RETRIES)
    sync_p.add_argument(
        "--no-os-config",
        action="store_true",
        help="Skip per-guest /config reads for OS metadata",
    )
    sync_p.add_argument(
        "--no-guest-agent",
        action="store_true",
        help="Skip QEMU Guest Agent network interface queries",
    )
    sync_p.add_argument(
        "--allow-remove",
        action="store_true",
        help="Allow removing stale targets for reachable hosts (default preserves existing targets)",
    )
    sync_p.add_argument(
        "--file-mode",
        default="644",
        choices=("644", "640", "600"),
        help="Permissions of target files (default 644 so Prometheus can read them)",
    )
    sd_p = sub.add_parser(
        "sync-dashboards", help="Generate and sync Grafana dashboards (UID-stable)"
    )
    sd_p.add_argument("--grafana-url", help="Override Grafana URL from config")
    sd_p.add_argument("--output-dir", default="grafana", help="Directory for generated dashboard JSON files")
    sd_p.add_argument("--registry", default="grafana/registry.json", help="Managed dashboard ownership registry path")
    sd_p.add_argument("--datasource-uid", default=DEFAULT_DATASOURCE_UID, help="Pin a Prometheus datasource UID (default: selectable ${datasource} variable)")
    sd_p.add_argument("--backup-dir", default="backups", help="Backup destination directory")
    sd_p.add_argument("--include-individual-vms", action="store_true", help="Generate individual QEMU VM dashboards")
    sd_p.add_argument("--inventory-json", help="Local JSON inventory report fixture used when --include-individual-vms is set")
    sd_p.add_argument("--max-individual-vms", type=int, default=100, help="Cap for individual VM dashboards")
    sd_p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)

    vd_p = sub.add_parser(
        "validate-dashboards", help="Validate local Grafana dashboard JSON files"
    )
    vd_p.add_argument("--dir", default="grafana/dashboards", help="Directory containing dashboard JSON files")
    vd_p.add_argument("--datasource-uid", help="Verify dashboards reference this Prometheus datasource UID")

    lm_p = sub.add_parser(
        "list-managed-dashboards", help="List dashboards tracked in the ownership registry"
    )
    lm_p.add_argument("--registry", default="grafana/registry.json", help="Managed dashboard ownership registry path")

    pei_p = sub.add_parser(
        "plan-exporter-install", help="Generate a deterministic exporter installation plan (dry-run by default)"
    )
    pei_p.add_argument("--target-id", required=True, help="Target identifier (e.g. vm-101)")
    pei_p.add_argument("--os", dest="os_family", required=True, choices=["linux", "windows", "proxmox"])
    pei_p.add_argument("--arch", required=True, help="Target architecture (e.g. amd64, arm64)")
    pei_p.add_argument("--profile", required=True, help="Exporter profile name")
    pei_p.add_argument("--profiles-file", help="Optional exporter profiles YAML file")
    pei_p.add_argument("--installed-version", help="Currently installed version (if any)")
    pei_p.add_argument("--has-custom-config", action="store_true", help="Flag existing custom configuration")
    pei_p.add_argument("--unmanaged", action="store_true", help="Flag existing unmanaged installation")
    pei_p.add_argument("--listen-address", help="Override listen address")
    pei_p.add_argument("--port", type=int, help="Override listen port")
    pei_p.add_argument("--format", choices=["json", "text"], default="json")
    pei_p.add_argument("--output", help="Optional path to save generated plan JSON")
    pei_p.add_argument("--simulate-apply", action="store_true", help="Run MockExporterExecutor simulation (requires --yes or TTY approval)")

    vep_p = sub.add_parser(
        "validate-exporter-plan", help="Validate an exported installation plan JSON file"
    )
    vep_p.add_argument("--plan", required=True, help="Path to plan JSON file")

    lme_p = sub.add_parser(
        "list-managed-exporters", help="List managed exporters tracked in the ownership registry"
    )
    lme_p.add_argument("--registry", default="exporters/registry.json", help="Managed exporter registry path")

    rbe_p = sub.add_parser(
        "rollback-exporter", help="Generate a rollback plan for a managed exporter (plan-only)"
    )
    rbe_p.add_argument("--target-id", required=True, help="Managed exporter target identifier")
    rbe_p.add_argument("--registry", default="exporters/registry.json", help="Managed exporter registry path")
    rbe_p.add_argument("--to-version", help="Target version to roll back to")

    sub.add_parser("health-check", help="Validate configuration, targets, and exporter health")

    rd_p = sub.add_parser(
        "readiness",
        help="Run unified offline readiness checks (config, metrics, and staging target validation)",
    )
    rd_p.add_argument(
        "--config",
        default=argparse.SUPPRESS,
        help="Path to hosts YAML configuration (overrides global --config)",
    )
    rd_p.add_argument(
        "--mode",
        choices=["offline"],
        default="offline",
        help="Execution mode (default: offline; live probing is deferred)",
    )
    rd_p.add_argument(
        "--discovery-json",
        help="Optional local JSON discovery fixture for staging target validation",
    )
    rd_p.add_argument(
        "--metric-fixture",
        action="append",
        default=[],
        metavar="HOST_ID:EXPORTER=PATH",
        help="Repeatable local Prometheus exposition fixture for metric compatibility checks",
    )
    rd_p.add_argument(
        "--exporter-version",
        action="append",
        default=[],
        metavar="EXPORTER=VERSION",
        help="Repeatable expected exporter version pin (e.g., node_exporter=1.10.2)",
    )
    rd_p.add_argument(
        "--check-ca-bundle-exists",
        action="store_true",
        help="Verify configured tls_ca_bundle paths exist as regular non-symlink files",
    )
    rd_p.add_argument(
        "--strict",
        action="store_true",
        help="Fail (exit 1) if any WARN findings remain (e.g., missing fixtures, disabled hosts)",
    )
    rd_p.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text)",
    )
    rd_p.add_argument(
        "--output",
        help="Optional output file path (written safely with mode 0600)",
    )

    ia_p = sub.add_parser(
        "inventory-audit",
        help="Run offline inventory, exporter coverage, and staging safety audit",
    )
    ia_p.add_argument(
        "--config",
        default=argparse.SUPPRESS,
        help="Path to hosts YAML configuration (overrides global --config)",
    )
    ia_p.add_argument(
        "--inventory-json",
        help="Optional local JSON inventory fixture for guest/host mapping audit",
    )
    ia_p.add_argument(
        "--exporters-registry",
        help="Optional local exporter registry JSON for version coverage audit",
    )
    ia_p.add_argument(
        "--staging-dir",
        help="Optional staging directory to scan for forbidden production IPs",
    )
    ia_p.add_argument(
        "--check-assets",
        action="store_true",
        help="Verify required alert rule files and core Grafana dashboards exist",
    )
    ia_p.add_argument(
        "--strict",
        action="store_true",
        help="Fail (exit 1) if any WARN findings remain",
    )
    ia_p.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text)",
    )
    ia_p.add_argument(
        "--output",
        help="Optional output file path (written safely with mode 0600)",
    )

    ap_p = sub.add_parser(
        "api-pilot-preflight",
        help="Run offline safety-gate preflight for a future single-host read-only Proxmox API pilot",
    )
    ap_p.add_argument(
        "--config",
        default=argparse.SUPPRESS,
        help="Path to hosts YAML configuration (overrides global --config)",
    )
    ap_p.add_argument(
        "--host-id",
        action="append",
        default=[],
        help="Target exactly one logical host ID for the pilot",
    )
    ap_p.add_argument(
        "--mode",
        choices=["offline"],
        default="offline",
        help="Execution mode (preflight is strictly offline in Stage 4A)",
    )
    ap_p.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="Proposed API request timeout in seconds (1.0-30.0)",
    )
    ap_p.add_argument(
        "--retries",
        type=int,
        default=DEFAULT_MAX_RETRIES,
        help="Proposed API max retries for transient errors (0-3)",
    )
    ap_p.add_argument(
        "--authorize-pilot",
        action="store_true",
        help="Evaluate preflight as if explicit operator change-window authorization is granted (no live call)",
    )
    ap_p.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text)",
    )
    ap_p.add_argument(
        "--output",
        help="Optional output file path (written safely with mode 0600)",
    )

    ec_p = sub.add_parser(
        "exporter-coverage",
        help="Run offline exporter coverage and gap analysis report",
    )
    ec_p.add_argument(
        "--inventory-json",
        help="Optional local JSON inventory fixture",
    )
    ec_p.add_argument(
        "--exporters-registry",
        help="Optional local exporter registry JSON",
    )
    ec_p.add_argument(
        "--metric-fixture",
        action="append",
        default=[],
        metavar="HOST_ID:EXPORTER=PATH",
        help="Repeatable local Prometheus exposition fixture",
    )
    ec_p.add_argument(
        "--strict",
        action="store_true",
        help="Fail (exit 1) if any WARN findings remain",
    )
    ec_p.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text)",
    )
    ec_p.add_argument(
        "--output",
        help="Optional output file path (written safely with mode 0600)",
    )

    pr_p = sub.add_parser(
        "prometheus-readiness",
        help="Run offline Prometheus scrape config, target, TLS, and metric readiness validation",
    )
    pr_p.add_argument(
        "--prometheus-config",
        required=True,
        help="Path to Prometheus YAML configuration file",
    )
    pr_p.add_argument(
        "--targets-dir",
        help="Optional local directory of file_sd JSON target files to validate",
    )
    pr_p.add_argument(
        "--metric-fixture",
        action="append",
        default=[],
        metavar="HOST_ID:EXPORTER=PATH",
        help="Repeatable local Prometheus exposition fixture",
    )
    pr_p.add_argument(
        "--strict",
        action="store_true",
        help="Fail (exit 1) if any WARN findings remain",
    )
    pr_p.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text)",
    )
    pr_p.add_argument(
        "--output",
        help="Optional output file path (written safely with mode 0600)",
    )

    bak_p = sub.add_parser("backup", help="Create a timestamped backup of a configuration file")
    bak_p.add_argument("--file", required=True, help="File path to back up")
    bak_p.add_argument("--backup-dir", default="backups", help="Backup destination directory")
    bak_p.add_argument("--label", help="Optional label appended to backup filename")

    rb_p = sub.add_parser("rollback", help="Restore a configuration file from a backup")
    rb_p.add_argument("--target", required=True, help="Destination file path to restore")
    rb_p.add_argument("--backup", help="Specific backup file (defaults to newest matching backup)")
    rb_p.add_argument("--backup-dir", default="backups", help="Directory to search for backups")

    return parser


def _confirm(prompt: str, *, auto_yes: bool) -> bool:
    if auto_yes:
        return True
    if not sys.stdin.isatty():
        return False
    reply = input(f"{prompt} [y/N]: ").strip().lower()
    return reply in {"y", "yes"}


def _select_hosts(cfg, host_id: str | None):
    hosts = cfg.enabled_hosts()
    if host_id:
        target = host_id.strip().lower()
        hosts = [h for h in hosts if h.host_id == target]
        if not hosts:
            raise ConfigError(f"No enabled Proxmox host found with host_id={host_id!r}")
    return hosts


def _validate_timeout_retries(args: argparse.Namespace, logger) -> bool:
    if args.timeout <= 0:
        logger.error("Invalid --timeout %s: must be > 0", args.timeout)
        return False
    if args.retries < 0:
        logger.error("Invalid --retries %s: must be >= 0", args.retries)
        return False
    return True


def _cmd_discover(args: argparse.Namespace, logger, redactor) -> int:
    if not _validate_timeout_retries(args, logger):
        return 2
    try:
        cfg = load_config(args.config, require_secrets=False)
        redactor.add_secrets(cfg.collect_secrets())
        hosts = _select_hosts(cfg, args.host_id)
    except ConfigError as exc:
        logger.error("Configuration error: %s", exc)
        return 2

    if args.dry_run:
        logger.info("DRY-RUN: would discover %d enabled host(s): %s", len(hosts), [h.host_id for h in hosts])
        return 0

    results = discover_all_hosts(
        hosts,
        timeout=args.timeout,
        max_retries=args.retries,
        fetch_os_config=not args.no_os_config,
        fetch_guest_agent=not args.no_guest_agent,
    )
    print(render_json_report(results), end="")
    failed = sum(1 for r in results if not r.reachable)
    return 1 if failed else 0


def _cmd_report(args: argparse.Namespace, logger, redactor) -> int:
    if not _validate_timeout_retries(args, logger):
        return 2
    try:
        cfg = load_config(args.config, require_secrets=False)
        redactor.add_secrets(cfg.collect_secrets())
        hosts = _select_hosts(cfg, args.host_id)
    except ConfigError as exc:
        logger.error("Configuration error: %s", exc)
        return 2

    if args.dry_run:
        logger.info(
            "DRY-RUN: would generate %s report for %d host(s) (output=%s)",
            args.format,
            len(hosts),
            args.output or "stdout",
        )
        return 0

    results = discover_all_hosts(
        hosts,
        timeout=args.timeout,
        max_retries=args.retries,
        fetch_os_config=not args.no_os_config,
        fetch_guest_agent=not args.no_guest_agent,
    )
    if args.output:
        out_path = write_report(results, fmt=args.format, output_path=args.output)
        logger.info("Wrote %s report to %s", args.format.upper(), out_path)
    else:
        rendered = (
            render_json_report(results)
            if args.format == "json"
            else render_csv_report(results)
        )
        print(rendered, end="")

    failed = sum(1 for r in results if not r.reachable)
    return 1 if failed else 0


def _cmd_add_proxmox(args: argparse.Namespace, logger) -> int:
    if not args.dry_run and not _confirm(
        f"Add Proxmox host {args.host_id!r} ({args.address}) to {args.config}?",
        auto_yes=args.yes,
    ):
        logger.warning("Aborted add-proxmox: confirmation not granted.")
        return 1

    try:
        status, backup = add_proxmox_host(
            args.config,
            host_id=args.host_id,
            address=args.address,
            hostname=args.hostname,
            node_name=args.node_name,
            api_user=args.api_user,
            token_name_env=args.token_name_env,
            token_value_env=args.token_value_env,
            exporter_module=args.exporter_module,
            port=args.port,
            enabled=args.enabled,
            backup_dir=args.backup_dir,
            dry_run=args.dry_run,
        )
    except (ConfigError, ValueError, FileNotFoundError) as exc:
        logger.error("add-proxmox failed: %s", exc)
        return 2

    logger.info(
        "add-proxmox status=%s host_id=%s backup=%s",
        status,
        args.host_id,
        str(backup) if backup else "none",
    )
    return 0


def _cmd_remove_proxmox(args: argparse.Namespace, logger) -> int:
    if not args.dry_run and not _confirm(
        f"Remove Proxmox host {args.host_id!r} from {args.config}?",
        auto_yes=args.yes,
    ):
        logger.warning("Aborted remove-proxmox: confirmation not granted.")
        return 1

    try:
        status, backup = remove_proxmox_host(
            args.config,
            host_id=args.host_id,
            backup_dir=args.backup_dir,
            dry_run=args.dry_run,
        )
    except (ConfigError, ValueError, FileNotFoundError) as exc:
        logger.error("remove-proxmox failed: %s", exc)
        return 2

    logger.info(
        "remove-proxmox status=%s host_id=%s backup=%s",
        status,
        args.host_id,
        str(backup) if backup else "none",
    )
    return 0


def _cmd_sync_targets(args: argparse.Namespace, logger, redactor) -> int:
    if not _validate_timeout_retries(args, logger):
        return 2
    try:
        cfg = load_config(args.config, require_secrets=False)
        redactor.add_secrets(cfg.collect_secrets())
        hosts = _select_hosts(cfg, args.host_id)
        profiles = load_profile_config(args.profiles)
    except ConfigError as exc:
        logger.error("Configuration error: %s", exc)
        return 2

    if not args.dry_run and not _confirm(
        f"Synchronize Prometheus targets into {args.output_dir} for {len(hosts)} enabled host(s)?",
        auto_yes=args.yes,
    ):
        logger.warning("Aborted sync-targets: confirmation not granted.")
        return 1

    if args.dry_run:
        logger.info(
            "DRY-RUN: would discover %d enabled host(s) and diff targets into %s (no network calls made)",
            len(hosts),
            args.output_dir,
        )
        print(
            json.dumps(
                {
                    "dry_run": True,
                    "output_dir": args.output_dir,
                    "enabled_hosts": [h.host_id for h in hosts],
                    "allow_remove": bool(args.allow_remove),
                    "profiles": sorted(profiles.profiles.keys()),
                },
                indent=2,
            )
        )
        return 0

    results = discover_all_hosts(
        hosts,
        timeout=args.timeout,
        max_retries=args.retries,
        fetch_os_config=not args.no_os_config,
        fetch_guest_agent=not args.no_guest_agent,
    )
    generation = generate_targets(results, profiles)
    try:
        plan = sync_targets(
            generation,
            args.output_dir,
            backup_dir=args.backup_dir,
            dry_run=args.dry_run,
            allow_remove=args.allow_remove,
            file_mode=int(args.file_mode, 8),
        )
    except (TargetSyncError, ValueError, OSError) as exc:
        logger.error("sync-targets failed: %s", exc)
        return 2

    logger.info(
        "sync-targets completed applied=%s backups=%d unresolved=%d invalid=%d",
        plan.applied,
        len(plan.backups_created),
        len(plan.unresolved),
        len(plan.invalid),
    )
    print(json.dumps(plan.to_summary_dict(), indent=2))
    return 0


def _cmd_validate_dashboards(args: argparse.Namespace, logger) -> int:
    base = Path(args.dir)
    if not base.is_dir():
        logger.error("Dashboard directory not found: %s", base)
        return 2
    files = sorted(base.rglob("*.json"))
    if not files:
        logger.warning("No dashboard JSON files found under %s", base)
        return 0
    errors: list[str] = []
    seen_uids: set[str] = set()
    for fp in files:
        try:
            doc = json.loads(fp.read_text(encoding="utf-8"))
            validate_dashboard_json(
                doc,
                label=str(fp),
                required_datasource_uid=args.datasource_uid,
            )
            uid = doc["uid"]
            if uid in seen_uids:
                raise DashboardValidationError(f"Duplicate dashboard UID {uid!r} in {fp}")
            seen_uids.add(uid)
        except (ValueError, DashboardValidationError, OSError) as exc:
            errors.append(str(exc))
    if errors:
        for err in errors:
            logger.error("Dashboard validation failed: %s", err)
        return 2
    logger.info("Validated %d dashboard JSON file(s) successfully.", len(files))
    print(json.dumps({"validated": len(files), "uids": sorted(seen_uids)}, indent=2))
    return 0


def _cmd_list_managed_dashboards(args: argparse.Namespace, logger) -> int:
    try:
        records = load_registry(args.registry)
    except (DashboardRegistryError, ValueError) as exc:
        logger.error("Failed to read dashboard registry: %s", exc)
        return 2
    payload = {
        "registry": args.registry,
        "count": len(records),
        "dashboards": [records[uid].to_dict() for uid in sorted(records.keys())],
    }
    print(json.dumps(payload, indent=2))
    return 0


def _load_guests_from_inventory_json(path_str: str) -> list[DiscoveredGuest]:
    """Load discovered guests safely from a local JSON inventory report file."""
    fp = ensure_not_symlink(path_str)
    if not fp.is_file():
        raise ValueError(f"Inventory JSON file not found: {fp}")
    raw = json.loads(fp.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("hosts"), list):
        raise ValueError(f"Invalid inventory JSON schema in {fp}: missing 'hosts' list")

    guests: list[DiscoveredGuest] = []
    for host in raw["hosts"]:
        if not isinstance(host, dict):
            continue
        for g in host.get("guests", []) if isinstance(host.get("guests"), list) else []:
            if not isinstance(g, dict):
                continue
            pve_host_id = str(g.get("pve_host_id") or host.get("pve_host_id") or "").strip()
            vmid = g.get("vmid")
            if not pve_host_id or isinstance(vmid, bool) or not isinstance(vmid, int) or vmid <= 0:
                continue
            guests.append(
                DiscoveredGuest(
                    pve_host_id=pve_host_id,
                    pve_host=str(g.get("pve_host") or host.get("address") or "").strip(),
                    node_name=str(g.get("node_name") or "").strip(),
                    vmid=vmid,
                    name=str(g.get("name") or f"vm-{vmid}").strip(),
                    guest_type=str(g.get("guest_type") or "qemu").strip().lower(),  # type: ignore[arg-type]
                    status=str(g.get("status") or "unknown").strip().lower(),  # type: ignore[arg-type]
                    os_family=str(g.get("os_family") or "other").strip().lower(),  # type: ignore[arg-type]
                    dashboard_uid=g.get("dashboard_uid"),
                )
            )
    return guests


def _cmd_sync_dashboards(args: argparse.Namespace, logger, redactor) -> int:
    if args.timeout <= 0:
        logger.error("Invalid --timeout %s: must be > 0", args.timeout)
        return 2
    if args.max_individual_vms < 0:
        logger.error("Invalid --max-individual-vms %s: must be >= 0", args.max_individual_vms)
        return 2

    guests: list[DiscoveredGuest] = []
    if args.include_individual_vms:
        if not args.inventory_json:
            logger.error("--include-individual-vms requires --inventory-json <local_report.json>")
            return 2
        try:
            guests = _load_guests_from_inventory_json(args.inventory_json)
        except (ValueError, OSError) as exc:
            logger.error("Failed to load inventory JSON: %s", exc)
            return 2

    dashboards = generate_dashboards(
        datasource_uid=args.datasource_uid,
        guests=guests,
        include_individual_vms=bool(args.include_individual_vms),
        max_individual_vms=args.max_individual_vms,
    )

    if args.dry_run:
        logger.info(
            "DRY-RUN: generated %d dashboard(s) locally (no Grafana API calls made)",
            len(dashboards),
        )
        print(
            json.dumps(
                {
                    "dry_run": True,
                    "output_dir": args.output_dir,
                    "datasource_uid": args.datasource_uid,
                    "include_individual_vms": bool(args.include_individual_vms),
                    "dashboards": [
                        {"uid": d.uid, "title": d.title, "type": d.dashboard_type, "path": d.relative_path}
                        for d in dashboards
                    ],
                },
                indent=2,
            )
        )
        return 0

    try:
        cfg = load_config(args.config, require_secrets=False)
        redactor.add_secrets(cfg.collect_secrets())
    except ConfigError as exc:
        logger.error("Configuration error: %s", exc)
        return 2

    grafana_url = (args.grafana_url or cfg.monitoring.grafana_url).strip()
    if not grafana_url:
        logger.error("Grafana URL is required (use --grafana-url or GRAFANA_URL env var)")
        return 2

    if not _confirm(
        f"Synchronize {len(dashboards)} dashboard(s) to {grafana_url} and {args.output_dir}?",
        auto_yes=args.yes,
    ):
        logger.warning("Aborted sync-dashboards: confirmation not granted.")
        return 1

    try:
        client = GrafanaClient(
            grafana_url,
            cfg.monitoring.grafana_api_token,
            timeout=args.timeout,
            protected_uids=cfg.monitoring.protected_dashboard_uids,
        )
        write_dashboards(dashboards, args.output_dir)
        plan = sync_dashboards(
            dashboards,
            client,
            args.registry,
            backup_dir=args.backup_dir,
            protected_uids=cfg.monitoring.protected_dashboard_uids,
            dry_run=False,
        )
    except (GrafanaAPIError, DashboardRegistryError, ValueError, OSError) as exc:
        logger.error("sync-dashboards failed: %s", exc)
        return 2

    print(json.dumps(plan.to_summary_dict(), indent=2))
    return 0


def _cmd_plan_exporter_install(args: argparse.Namespace, logger) -> int:
    try:
        profiles = load_exporter_profiles(args.profiles_file)
    except ConfigError as exc:
        logger.error("Exporter profiles error: %s", exc)
        return 2
    profile = profiles.get(args.profile.strip().lower())
    if profile is None:
        logger.error("Unknown exporter profile: %r", args.profile)
        return 2

    target = ExporterTargetSpec(
        target_id=args.target_id,
        os_family=args.os_family,
        architecture=args.arch,
        profile_name=profile.name,
        installed_version=args.installed_version,
        has_custom_config=args.has_custom_config,
        is_managed=not args.unmanaged,
        listen_address_override=args.listen_address,
        port_override=args.port,
    )
    plan = plan_exporter_installation(target, profile)
    payload: dict[str, object] = plan.to_dict()

    if args.simulate_apply and not args.dry_run:
        if not _confirm(
            f"Run MOCKED simulation for {plan.target_id} ({plan.exporter} v{plan.desired_version}, status={plan.status})?",
            auto_yes=args.yes,
        ):
            logger.warning("Aborted simulated exporter apply: confirmation not granted.")
            return 1
        executor = MockExporterExecutor()
        try:
            sim_result = executor.execute(plan, dry_run=False, approved=True)
        except ExporterExecutionError as exc:
            logger.error("Mock execution error: %s", exc)
            return 2
        payload["mock_execution"] = {
            "simulated": sim_result.simulated,
            "success": sim_result.success,
            "action_taken": sim_result.action_taken,
            "message": sim_result.message,
            "resulting_version": sim_result.resulting_version,
        }

    rendered = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if args.output:
        atomic_write_text(args.output, rendered, mode=0o600)
        logger.info("Wrote exporter installation plan to %s", args.output)

    if args.format == "json":
        print(rendered, end="")
    else:
        print(
            f"Target: {plan.target_id} | OS: {plan.os_family}/{plan.architecture} | "
            f"Exporter: {plan.exporter} {plan.current_version or 'none'} -> {plan.desired_version} | "
            f"Status: {plan.status}"
        )
    return 0


def _cmd_validate_exporter_plan(args: argparse.Namespace, logger) -> int:
    plan_path = Path(args.plan)
    if not plan_path.is_file():
        logger.error("Plan file not found: %s", plan_path)
        return 2
    try:
        doc = json.loads(plan_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        logger.error("Invalid JSON in plan file %s: %s", plan_path, exc)
        return 2
    errors = validate_exporter_plan_dict(doc)
    if errors:
        for err in errors:
            logger.error("Plan validation error: %s", err)
        return 2
    logger.info("Exporter plan %s is valid.", plan_path)
    print(json.dumps({"valid": True, "plan": str(plan_path)}, indent=2))
    return 0


def _cmd_list_managed_exporters(args: argparse.Namespace, logger) -> int:
    try:
        records = load_exporter_registry(args.registry)
    except (ExporterRegistryError, ValueError) as exc:
        logger.error("Failed to read exporter registry: %s", exc)
        return 2
    payload = {
        "registry": args.registry,
        "count": len(records),
        "exporters": [records[tid].to_dict() for tid in sorted(records.keys())],
    }
    print(json.dumps(payload, indent=2))
    return 0


def _cmd_rollback_exporter(args: argparse.Namespace, logger) -> int:
    try:
        records = load_exporter_registry(args.registry)
    except (ExporterRegistryError, ValueError) as exc:
        logger.error("Failed to read exporter registry: %s", exc)
        return 2
    rec = records.get(args.target_id)
    if rec is None:
        logger.error("Managed exporter target not found: %r", args.target_id)
        return 2
    rb_plan = build_rollback_plan(rec, to_version=args.to_version)
    print(json.dumps(rb_plan.to_dict(), indent=2, sort_keys=True))
    return 0 if rb_plan.valid else 1


def _cmd_prometheus_readiness(args: argparse.Namespace, logger) -> int:
    try:
        report = run_prometheus_readiness(
            args.prometheus_config,
            targets_dir=args.targets_dir,
            metric_fixture_specs=args.metric_fixture,
            strict=bool(args.strict),
        )
    except (PrometheusReadinessError, ValueError, OSError) as exc:
        logger.error("Prometheus readiness error: %s", exc)
        return 2

    rendered = (
        format_prometheus_readiness_json(report)
        if args.format == "json"
        else render_prometheus_readiness_text(report)
    )
    if args.output:
        try:
            atomic_write_text(args.output, rendered, mode=0o600)
        except (OSError, ValueError) as exc:
            logger.error("Failed to write Prometheus readiness report to %s: %s", args.output, exc)
            return 2
        logger.info("Wrote Prometheus readiness report to %s", args.output)

    print(rendered, end="")
    return 0 if report.passed else 1


def _cmd_exporter_coverage(args: argparse.Namespace, logger) -> int:
    try:
        report = run_exporter_coverage_report(
            inventory_json=args.inventory_json,
            exporters_registry=args.exporters_registry,
            metric_fixture_specs=args.metric_fixture,
            strict=bool(args.strict),
        )
    except (ExporterCoverageError, ValueError, OSError) as exc:
        logger.error("Exporter coverage error: %s", exc)
        return 2

    rendered = (
        format_exporter_coverage_json(report)
        if args.format == "json"
        else render_exporter_coverage_text(report)
    )
    if args.output:
        try:
            atomic_write_text(args.output, rendered, mode=0o600)
        except (OSError, ValueError) as exc:
            logger.error("Failed to write exporter coverage report to %s: %s", args.output, exc)
            return 2
        logger.info("Wrote exporter coverage report to %s", args.output)

    print(rendered, end="")
    return 0 if report.passed else 1


def _cmd_api_pilot_preflight(args: argparse.Namespace, logger, redactor) -> int:
    try:
        cfg = load_config(args.config, require_secrets=False)
        redactor.add_secrets(cfg.collect_secrets())
        report = run_api_pilot_preflight(
            args.config,
            host_ids=args.host_id,
            mode=args.mode,
            operator_authorized=bool(args.authorize_pilot),
            timeout=args.timeout,
            max_retries=args.retries,
            check_ca_bundle_exists=True,
            config=cfg,
        )
    except (ConfigError, ApiPilotError, ValueError, OSError) as exc:
        logger.error("API pilot preflight error: %s", exc)
        return 2

    rendered = (
        format_api_pilot_preflight_json(report)
        if args.format == "json"
        else render_api_pilot_preflight_text(report)
    )
    if args.output:
        try:
            atomic_write_text(args.output, rendered, mode=0o600)
        except (OSError, ValueError) as exc:
            logger.error("Failed to write API pilot preflight report to %s: %s", args.output, exc)
            return 2
        logger.info("Wrote API pilot preflight report to %s", args.output)

    print(rendered, end="")
    return 0 if report.overall_status == "READY" else 1


def _cmd_inventory_audit(args: argparse.Namespace, logger, redactor) -> int:
    try:
        cfg = load_config(args.config, require_secrets=False)
        redactor.add_secrets(cfg.collect_secrets())
        repo_root = Path(__file__).resolve().parents[2] if args.check_assets else None
        report = run_inventory_audit(
            args.config,
            inventory_json=args.inventory_json,
            exporters_registry=args.exporters_registry,
            staging_dir=args.staging_dir,
            repo_root=repo_root,
            strict=bool(args.strict),
            config=cfg,
        )
    except (ConfigError, InventoryAuditError, ValueError, OSError) as exc:
        logger.error("Inventory audit execution error: %s", exc)
        return 2

    rendered = (
        format_inventory_audit_json(report)
        if args.format == "json"
        else render_inventory_audit_text(report)
    )
    if args.output:
        try:
            atomic_write_text(args.output, rendered, mode=0o600)
        except OSError as exc:
            logger.error("Failed to write inventory audit report to %s: %s", args.output, exc)
            return 2
        logger.info("Wrote inventory audit report to %s", args.output)

    print(rendered, end="")
    return 0 if report.passed else 1


def _cmd_readiness(args: argparse.Namespace, logger, redactor) -> int:
    try:
        # Load secrets strictly for log redaction if present in environment.
        cfg = load_config(args.config, require_secrets=False)
        redactor.add_secrets(cfg.collect_secrets())
        report = run_unified_readiness(
            args.config,
            mode=args.mode,
            discovery_json=args.discovery_json,
            metric_fixture_specs=args.metric_fixture,
            exporter_version_specs=args.exporter_version,
            check_ca_bundle_exists=bool(args.check_ca_bundle_exists),
            strict=bool(args.strict),
            config=cfg,
        )
    except (ConfigError, UnifiedReadinessError, ValueError, OSError) as exc:
        logger.error("Readiness execution error: %s", exc)
        return 2

    rendered = (
        format_unified_readiness_json(report)
        if args.format == "json"
        else render_unified_readiness_text(report)
    )
    if args.output:
        try:
            atomic_write_text(args.output, rendered, mode=0o600)
        except OSError as exc:
            logger.error("Failed to write readiness report to %s: %s", args.output, exc)
            return 2
        logger.info("Wrote readiness report to %s", args.output)

    print(rendered, end="")
    return 0 if report.passed else 1


def _cmd_health_check(args: argparse.Namespace, logger) -> int:
    try:
        cfg = load_config(args.config, require_secrets=False)
    except ConfigError as exc:
        logger.error("Config validation failed: %s", exc)
        return 2

    enabled = cfg.enabled_hosts()
    summary = {
        "status": "config_ok",
        "total_hosts": len(cfg.proxmox_hosts),
        "enabled_hosts": len(enabled),
        "protected_dashboard_uids": list(cfg.monitoring.protected_dashboard_uids),
        "hosts": [h.masked_summary() for h in cfg.proxmox_hosts],
    }
    logger.info(
        "Configuration valid (%d total hosts, %d enabled)",
        len(cfg.proxmox_hosts),
        len(enabled),
    )
    print(json.dumps(summary, indent=2))
    return 0


def _cmd_backup(args: argparse.Namespace, logger) -> int:
    if args.dry_run:
        logger.info("DRY-RUN: would back up %s into %s", args.file, args.backup_dir)
        return 0
    try:
        dest = create_backup(args.file, args.backup_dir, label=args.label)
    except FileNotFoundError as exc:
        logger.error("%s", exc)
        return 1
    logger.info("Backup created: %s", dest)
    print(str(dest))
    return 0


def _cmd_rollback(args: argparse.Namespace, logger) -> int:
    target = Path(args.target)
    if args.backup:
        backup_path = Path(args.backup)
    else:
        candidates = list_backups(args.backup_dir, target.name)
        if not candidates:
            logger.error("No backup found for %s in %s", target.name, args.backup_dir)
            return 1
        backup_path = candidates[0]

    if args.dry_run:
        logger.info("DRY-RUN: would restore %s from %s", target, backup_path)
        return 0

    try:
        restored = rollback_file(backup_path, target)
    except FileNotFoundError as exc:
        logger.error("%s", exc)
        return 1
    logger.info("Restored %s from %s", restored, backup_path)
    return 0


def _cmd_install_exporters(args: argparse.Namespace, logger) -> int:
    logger.error(
        "Remote exporter installation is disabled by safety policy "
        "(target host_id=%s, vmid=%s). Use 'plan-exporter-install', "
        "'validate-exporter-plan', and 'rollback-exporter' for offline planning.",
        args.host_id or "all",
        args.vmid if args.vmid is not None else "all",
    )
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logger, redactor = configure_logging(
        level=args.log_level,
        json_output=(args.log_format == "json"),
    )

    cmd = args.command
    if cmd == "discover":
        return _cmd_discover(args, logger, redactor)
    if cmd == "report":
        return _cmd_report(args, logger, redactor)
    if cmd == "add-proxmox":
        return _cmd_add_proxmox(args, logger)
    if cmd == "remove-proxmox":
        return _cmd_remove_proxmox(args, logger)
    if cmd == "sync-targets":
        return _cmd_sync_targets(args, logger, redactor)
    if cmd == "sync-dashboards":
        return _cmd_sync_dashboards(args, logger, redactor)
    if cmd == "validate-dashboards":
        return _cmd_validate_dashboards(args, logger)
    if cmd == "list-managed-dashboards":
        return _cmd_list_managed_dashboards(args, logger)
    if cmd == "plan-exporter-install":
        return _cmd_plan_exporter_install(args, logger)
    if cmd == "validate-exporter-plan":
        return _cmd_validate_exporter_plan(args, logger)
    if cmd == "list-managed-exporters":
        return _cmd_list_managed_exporters(args, logger)
    if cmd == "rollback-exporter":
        return _cmd_rollback_exporter(args, logger)
    if cmd == "install-exporters":
        return _cmd_install_exporters(args, logger)
    if cmd == "prometheus-readiness":
        return _cmd_prometheus_readiness(args, logger)
    if cmd == "exporter-coverage":
        return _cmd_exporter_coverage(args, logger)
    if cmd == "api-pilot-preflight":
        return _cmd_api_pilot_preflight(args, logger, redactor)
    if cmd == "inventory-audit":
        return _cmd_inventory_audit(args, logger, redactor)
    if cmd == "readiness":
        return _cmd_readiness(args, logger, redactor)
    if cmd == "health-check":
        return _cmd_health_check(args, logger)
    if cmd == "backup":
        return _cmd_backup(args, logger)
    if cmd == "rollback":
        return _cmd_rollback(args, logger)

    milestone = NOT_YET_IMPLEMENTED_MILESTONE.get(cmd, "a future milestone")
    logger.warning("Command %r is scaffolded and scheduled for %s.", cmd, milestone)
    return 0


if __name__ == "__main__":
    sys.exit(main())
