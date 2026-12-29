"""Command-line interface for the centralized Proxmox monitoring platform."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .config import ConfigError, load_config
from .fs_utils import create_backup, list_backups, rollback_file
from .host_registry import add_proxmox_host, remove_proxmox_host
from .logging_utils import configure_logging
from .profile_manager import load_profile_config
from .proxmox_client import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT_SECONDS,
    discover_all_hosts,
)
from .reports import render_csv_report, render_json_report, write_report
from .target_generator import generate_targets
from .target_sync import TargetSyncError, sync_targets

NOT_YET_IMPLEMENTED_MILESTONE = {
    "sync-dashboards": "Milestone 4",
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

    inst_p = sub.add_parser("install-exporters", help="Plan/install guest exporters (approval required)")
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
    sub.add_parser("sync-dashboards", help="Generate and sync Grafana dashboards (UID-stable)")
    sub.add_parser("health-check", help="Validate configuration, targets, and exporter health")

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
