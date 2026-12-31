"""Summarize private Ethnicolr counts using Wrangler's authenticated D1 CLI."""

import argparse
import csv
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="Use Wrangler local D1")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument(
        "--format", choices=["summary", "csv", "json"], default="summary"
    )
    args = parser.parse_args()
    if not 1 <= args.days <= 90:
        parser.error("Choose a window from 1 to 90 days")
    if not args.local and not Path(__file__).with_name("deploy.toml").is_file():
        parser.error("Configure deploy.toml or use --local")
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
                "ethnicolr-counts",
                "--config",
                "wrangler.toml" if args.local else "deploy.toml",
                "--local" if args.local else "--remote",
                "--command",
                query,
                "--json",
            ],
            cwd=Path(__file__).resolve().parent,
            env={
                **os.environ,
                "WRANGLER_SEND_METRICS": "false",
                "WRANGLER_HIDE_BANNER": "true",
            },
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
