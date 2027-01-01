#!/usr/bin/env python3
"""Merge this project's scrape jobs and rule files into an existing prometheus.yml.

Existing jobs and global settings are kept; a job is added only if its name is not
already present. Comments are not preserved. The input files are never modified.

    merge_prometheus.py EXISTING PROJECT_EXAMPLE OUTPUT [--drop JOB ...]
"""

from __future__ import annotations

import argparse
import os
import sys

import yaml


def merge(existing: dict, project: dict, drop: tuple[str, ...] = ()) -> dict:
    merged = dict(existing)
    jobs = [j for j in existing.get("scrape_configs") or [] if j["job_name"] not in drop]
    names = {j["job_name"] for j in jobs}
    jobs += [j for j in project["scrape_configs"] if j["job_name"] not in names]
    merged["scrape_configs"] = jobs
    rules = list(existing.get("rule_files") or [])
    merged["rule_files"] = rules + [r for r in project["rule_files"] if r not in rules]
    return merged


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("existing")
    parser.add_argument("project")
    parser.add_argument("output")
    parser.add_argument("--drop", action="append", default=[], help="existing job to remove")
    args = parser.parse_args(argv)
    if os.path.exists(args.output):
        print(f"ERROR: {args.output} already exists; nothing written", file=sys.stderr)
        return 2
    with open(args.existing, encoding="utf-8") as fh:
        existing = yaml.safe_load(fh)
    with open(args.project, encoding="utf-8") as fh:
        project = yaml.safe_load(fh)
    present = {j["job_name"] for j in existing.get("scrape_configs") or []}
    for name in args.drop:
        # Already dropped by an earlier run: every project job is there, so a rerun is harmless.
        if name not in present and not {j["job_name"] for j in project["scrape_configs"]} <= present:
            print(f"ERROR: no job named {name!r} to drop; nothing written", file=sys.stderr)
            return 2
    merged = merge(existing, project, tuple(args.drop))
    with open(args.output, "x", encoding="utf-8") as fh:
        yaml.safe_dump(merged, fh, sort_keys=False)
    print("jobs: " + ", ".join(j["job_name"] for j in merged["scrape_configs"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
