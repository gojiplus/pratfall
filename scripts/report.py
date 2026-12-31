"""Summarize private crash counts using Wrangler's authenticated D1 CLI."""

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", help="Package configured by setup_counter.py")
    parser.add_argument("--config", type=Path, help="Manual Wrangler TOML config")
    parser.add_argument("--local", action="store_true", help="Read simulated D1")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument(
        "--format", choices=["summary", "csv", "json"], default="summary"
    )
    args = parser.parse_args()
    if not 1 <= args.days <= 90:
        parser.error("Choose a window from 1 to 90 days")
    if args.config:
        path = args.config.resolve()
        config = tomllib.loads(path.read_text())
        if config["vars"]["PACKAGE"] != args.package:
            parser.error("Package and manual configuration disagree")
    else:
        slug = re.sub(r"[-_.]+", "-", args.package.lower()).rstrip("-")
        if not re.fullmatch("[a-z0-9][a-z0-9-]*", slug):
            parser.error("Invalid package name")
        path = (
            Path.home() / ".config" / "pratfall" / "counters" / slug / "wrangler.json"
        )
        if not path.is_file():
            parser.error("No managed counter. Run setup_counter.py first.")
        config = json.loads(path.read_text())
    database = config["d1_databases"][0]["database_name"]
    env = {
        **os.environ,
        "WRANGLER_SEND_METRICS": "false",
        "WRANGLER_HIDE_BANNER": "true",
    }
    if not args.local:
        env["CLOUDFLARE_ACCOUNT_ID"] = config["account_id"]
    fields = ["day_utc", "version", "operation", "error", "fingerprint", "reports"]
    rows = []
    # A UTC day holds at most 2,000 groups. Bound result sizes for long ranges.
    for last in range(0, args.days, 7):
        first = min(last + 7, args.days) - 1
        query = (
            "SELECT day_utc,version,operation,error,fingerprint,reports "
            f"FROM counts WHERE day_utc BETWEEN date('now','-{first} days') "
            f"AND date('now','-{last} days') ORDER BY day_utc DESC,reports DESC"
        )
        result = subprocess.run(
            [
                "npx",
                "--yes",
                "wrangler@4.177.0",
                "d1",
                "execute",
                database,
                "--config",
                str(path),
                "--local" if args.local else "--remote",
                "--command",
                query,
                "--json",
            ],
            cwd=path.parent,
            env=env,
            check=True,
            text=True,
            stdout=subprocess.PIPE,
        )
        rows.extend(json.loads(result.stdout)[0]["results"])
    if args.format == "csv":
        writer = csv.DictWriter(sys.stdout, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    elif args.format == "json":
        print(json.dumps(rows, indent=2))
    else:
        groups = Counter()
        for row in rows:
            key = tuple(row[field] for field in fields[1:-1])
            groups[key] += row["reports"]
        print(f"{sum(groups.values())} accepted reports over {args.days} UTC days")
        for (version, operation, error, fingerprint), count in groups.most_common(20):
            print(count, version, operation, error, fingerprint[:12])


if __name__ == "__main__":
    main()
