"""Plan or provision a private D1 counter using Wrangler and Workers Free."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tomllib
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import urlsplit
from uuid import UUID

TEMPLATE = Path(__file__).resolve().with_name("worker")
WRANGLER = ["npx", "--yes", "wrangler@4.177.0"]


def project_info(directory):
    project = tomllib.loads((directory / "pyproject.toml").read_text())["project"]
    package = project["name"]
    version = project.get("version", "")
    if not isinstance(package, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._-]*", package
    ):
        raise ValueError("Expected a Python distribution name")
    if (
        not isinstance(version, str)
        or len(version) > 64
        or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
    ):
        raise ValueError("Set a static project.version such as 1.2.3")
    slug = re.sub(r"[-_.]+", "-", package.lower()).rstrip("-")
    if len(slug) > 55:
        raise ValueError("Package name is too long for a workers.dev hostname")
    return package, version, slug


def wrangler(directory, account, *args, receipt=None):
    env = {
        **os.environ,
        "CLOUDFLARE_ACCOUNT_ID": account,
        "WRANGLER_SEND_METRICS": "false",
        "WRANGLER_HIDE_BANNER": "true",
        "NO_COLOR": "1",
    }
    env.pop("WRANGLER_OUTPUT_FILE_PATH", None)
    env.pop("WRANGLER_OUTPUT_FILE_DIRECTORY", None)
    if receipt:
        env["WRANGLER_OUTPUT_FILE_PATH"] = str(receipt)
    login = args[0] == "login"
    result = subprocess.run(
        [*WRANGLER, *args],
        cwd=directory,
        env=env,
        stdin=None if login else subprocess.DEVNULL,
        text=True,
        capture_output=not login,
        check=False,
    )
    if result.returncode:
        # Only Cloudflare's explicit "worker not found" permits creation.
        if args[:2] == ("deployments", "list") and re.search(
            r"\[code: 10007\]", result.stderr + result.stdout
        ):
            return None
        raise RuntimeError(
            f"Wrangler {' '.join(args[:2])} failed. Check access and account."
        )
    if "--json" in args:
        rows = json.loads(result.stdout)
        if not isinstance(rows, list):
            raise ValueError("Unexpected Wrangler response. Check the account.")
        return rows
    return None


def write_json(path, data):
    with NamedTemporaryFile(
        "w", dir=path.parent, encoding="utf-8", delete_on_close=False
    ) as temp:
        json.dump(data, temp, indent=2)
        temp.close()
        Path(temp.name).replace(path)


def check_endpoint(host, package):
    # GET has no access to D1 and cannot create a synthetic crash count.
    with closing(HTTPSConnection(host, timeout=10)) as connection:
        connection.request("GET", f"/v1/{package}")
        response = connection.getresponse()
        if response.status != 405 or response.getheader("X-Pratfall-Counter") != "1":
            raise RuntimeError("Unexpected response. Check workers.dev and rerun.")


def deployment(receipt, name):
    entries = [json.loads(line) for line in receipt.read_text().splitlines()]
    for entry in reversed(entries):
        if entry["type"] == "deploy" and entry["worker_name"] == name:
            for url in entry["targets"]:
                if re.fullmatch(rf"https://{name}\.[a-z0-9-]+\.workers\.dev", url):
                    return entry["version_id"], urlsplit(url).hostname
    raise ValueError("Missing workers.dev target. Inspect the deployment receipt.")


def provision(root, account, config, login):
    name = config["name"]
    database = config["d1_databases"][0]
    db_name = database["database_name"]
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    saved = root / "wrangler.json"
    receipt = root / "deploy.jsonl"

    def run(*args, **kwargs):
        return wrangler(root, account, *args, **kwargs)

    host = None
    old = None
    if not saved.exists() and (root / "worker.mjs").exists():
        raise ValueError("Existing local Worker has no configuration.")
    if saved.exists():
        old = json.loads(saved.read_text())
        old_vars = old["vars"]
        if (
            old["account_id"] != account
            or old["name"] != name
            or old_vars["PACKAGE"] != config["vars"]["PACKAGE"]
            or old_vars["PAUSED"] != "false"
            or old["d1_databases"][0]["database_name"] != db_name
        ):
            raise ValueError(
                "Saved deployment differs or is paused. Check wrangler.json."
            )
        database["database_id"] = old["d1_databases"][0]["database_id"]
        for key in ("VERSIONS", "OPERATIONS"):
            config["vars"][key] = sorted(set(old_vars[key] + config["vars"][key]))

    if login:
        run("login", "--scopes", "workers_scripts:write", "d1:write")
    active = run("deployments", "list", "--name", name, "--json")
    if receipt.exists():
        version, host = deployment(receipt, name)
        if not saved.exists() or not active:
            raise RuntimeError(
                "Missing or inconsistent deployment. Inspect the account."
            )
        versions = active[-1]["versions"]
        if len(versions) != 1 or versions[0]["version_id"] != version:
            raise RuntimeError("Worker changed outside setup. Refusing to replace it.")
    elif active is not None:
        raise RuntimeError("Existing Worker is not managed by this setup.")

    def database_id():
        dbs = run("d1", "list", "--json")
        if dbs is None:
            raise ValueError("Cannot confirm the account's D1 databases.")
        return next((db["uuid"] for db in dbs if db["name"] == db_name), None)

    existing = database_id()
    if saved.exists():
        if not existing or existing != database["database_id"]:
            raise RuntimeError("Saved D1 ID does not match the remote database.")
    elif existing:
        raise RuntimeError("Existing D1 database is not managed by this setup.")

    source = (TEMPLATE / "worker.mjs").read_bytes()
    package = config["vars"]["PACKAGE"]
    worker = root / "worker.mjs"
    if host and old == config and worker.read_bytes() == source:
        check_endpoint(host, package)
        return f"https://{host}/v1/{package}"

    with TemporaryDirectory(dir=root) as directory:
        stage = Path(directory)
        (stage / "worker.mjs").write_bytes(source)
        path = stage / "wrangler.json"
        write_json(path, config)
        run("deploy", "--config", str(path), "--dry-run")
        if not existing:
            run("d1", "create", db_name, "--no-update-config")
            created = database_id()
            if not created:
                raise RuntimeError("Cannot confirm D1 creation. Inspect the account.")
            database["database_id"] = str(UUID(created))
            write_json(path, config)
            write_json(saved, config)
        run(
            "d1",
            "execute",
            db_name,
            "--remote",
            "--config",
            str(path),
            "--file",
            str(TEMPLATE / "schema.sql"),
            "--yes",
        )
        # Schema installation can take time. Recheck ownership just before upload.
        if run("deployments", "list", "--name", name, "--json") != active:
            raise RuntimeError("Worker changed during setup. Refusing to replace it.")
        staged = stage / "deploy.jsonl"
        run("deploy", "--strict", "--config", str(path), receipt=staged)
        _, host = deployment(staged, name)
        staged.replace(receipt)
        write_json(saved, config)
        worker.write_bytes(source)
    check_endpoint(host, package)
    return f"https://{host}/v1/{package}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", nargs="?", type=Path, default=Path.cwd())
    parser.add_argument("--operations", nargs="+", default=[], metavar="FUNCTION")
    parser.add_argument("--account-id")
    parser.add_argument("--apply", action="store_true", help="Create cloud resources")
    parser.add_argument("--login", action="store_true", help="Start scoped OAuth")
    parser.add_argument(
        "--confirm-workers-free",
        action="store_true",
        help="I checked this account uses Workers Free",
    )
    args = parser.parse_args(argv)
    if args.apply and not (
        args.confirm_workers_free
        and re.fullmatch("[a-f0-9]{32}", args.account_id or "")
    ):
        parser.error("--apply requires --account-id and --confirm-workers-free")
    if args.login and not args.apply:
        parser.error("--login requires --apply")
    if not all(
        op.isidentifier() and op.isascii() and len(op) <= 128 for op in args.operations
    ):
        parser.error("Use ASCII function names for --operations")
    try:
        pkg, version, slug = project_info(args.project)
        operations = tuple(sorted(set(args.operations) - {"other"}))
        config = tomllib.loads((TEMPLATE / "wrangler.toml").read_text())
        config.update(
            name=f"{slug}-crashes",
            account_id=args.account_id,
            workers_dev=True,
            vars={
                "PAUSED": "false",
                "PACKAGE": pkg,
                "VERSIONS": [version],
                "OPERATIONS": sorted((*operations, "other")),
            },
        )
        config["ratelimits"][0]["namespace_id"] = str(
            int(hashlib.sha256(slug.encode()).hexdigest()[:7], 16)
        )
        config["d1_databases"][0]["database_name"] = f"{slug}-counts"
        print(f"{pkg} {version}: Worker {slug}-crashes, D1 {slug}-counts")
        if args.apply:
            root = Path.home() / ".config" / "pratfall" / "counters" / slug
            endpoint = provision(root, args.account_id, config, args.login)
        else:
            print("Dry run. No files written or requests sent.")
            endpoint = f"https://{slug}-crashes.<subdomain>.workers.dev/v1/{pkg}"
        print("from pratfall import Reporter")
        print(
            f"reporter = Reporter(pkg={pkg!r}, "
            f"counter_url={endpoint!r}, operations={operations!r})"
        )
        print("feedback = reporter.feedback")
        print("crash_reporting = reporter.crash_reporting")
        print(f"Private counts: python scripts/report.py {slug}")
    except (OSError, HTTPException, KeyError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"Setup stopped: {exc or 'unexpected Wrangler output'}\n")


if __name__ == "__main__":
    main()
