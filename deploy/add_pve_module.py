#!/usr/bin/env python3
"""Add one Proxmox node's API token and CA to the running pve-exporter configuration.

    sudo python3 -I add_pve_module.py token.json pve-root-ca.pem MODULE [--base DIR]

Files are rewritten in place, which keeps owner, mode and the container bind mount.
Safe to rerun. The token secret is never printed.
"""

from __future__ import annotations

import argparse
import json
import sys

import yaml


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("token_json", help="output of 'pveum user token add --output-format json'")
    parser.add_argument("ca_file", help="the node's /etc/pve/pve-root-ca.pem")
    parser.add_argument("module", help="pve.yml module name, e.g. pve-4")
    parser.add_argument("--base", default="/opt/monitoring/proxmox-exporter")
    args = parser.parse_args(argv)
    with open(args.token_json, encoding="utf-8") as fh:
        token = json.load(fh)
    user, name = token["full-tokenid"].split("!")
    with open(args.ca_file, encoding="utf-8") as fh:
        ca = fh.read()
    with open(f"{args.base}/pve.yml", "r+", encoding="utf-8") as fh:
        config = yaml.safe_load(fh) or {}
        config[args.module] = {"user": user, "token_name": name, "token_value": token["value"], "verify_ssl": True}
        fh.seek(0)
        fh.truncate()
        yaml.safe_dump(config, fh, sort_keys=False)
    with open(f"{args.base}/certs/pve-root-ca.pem", "r+", encoding="utf-8") as fh:
        if ca not in fh.read():
            fh.write(ca)
    print("modules: " + ", ".join(config))
    return 0


if __name__ == "__main__":
    sys.exit(main())
